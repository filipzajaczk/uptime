"""Solver doboru interwałów sprawdzeń w OR-Tools (CP-SAT).

Implementuje model z docs/zalozenia.md, sekcja „Komponent optymalizacji”:

    min  sum_i sum_j  x_ij * w_i * t_ij
    p.o. sum_j x_ij = 1                      dla każdego celu i
         sum_i sum_j x_ij * c_ij <= B,       c_ij = 60 / t_ij  (sprawdzeń na minutę)
         x_ij in {0, 1}

Uruchomienie przykładu liczbowego z założeń (z katalogu backend/):

    python -m app.optimizer.solver
"""

from __future__ import annotations

from dataclasses import dataclass

from ortools.sat.python import cp_model

# CP-SAT działa na liczbach całkowitych, więc koszt liczymy w sprawdzeniach na godzinę
# (3600 / t zamiast 60 / t). Dlatego interwał musi być dzielnikiem 3600 s.
SECONDS_PER_HOUR = 3600

# Liczba wątków w trybie interleave_search. Musi być stała, bo wynik zależy od liczby wątków.
INTERLEAVE_WORKERS = 8


@dataclass(frozen=True)
class Target:
    name: str
    weight: int
    intervals: tuple[int, ...]
    """Dopuszczalne interwały w sekundach (zbiór J_i, w widełkach wybranych przez administratora)."""


@dataclass(frozen=True)
class Solution:
    status: str
    """OPTIMAL, FEASIBLE albo INFEASIBLE (nazwa statusu z CP-SAT)."""
    intervals: dict[str, int] | None = None
    objective: float | None = None
    checks_per_minute: float | None = None

    @property
    def is_feasible(self) -> bool:
        return self.intervals is not None


def _validate(targets: list[Target], budget_per_minute: float) -> None:
    if budget_per_minute < 0:
        raise ValueError("budżet nie może być ujemny")
    if len({target.name for target in targets}) != len(targets):
        raise ValueError("nazwy celów muszą być unikalne")
    for target in targets:
        if not target.intervals:
            raise ValueError(f"cel {target.name}: brak dopuszczalnych interwałów")
        for t in target.intervals:
            if t <= 0 or SECONDS_PER_HOUR % t:
                raise ValueError(f"cel {target.name}: interwał {t} s nie jest dzielnikiem 3600 s")


def optimize(
    targets: list[Target],
    budget_per_minute: float,
    time_limit_s: float = 10.0,
    *,
    interleave_search: bool = False,
) -> Solution:
    """Dobiera jeden interwał dla każdego celu, minimalizując sumę w_i * t_ij przy budżecie B.

    Domyślny tryb wielowątkowy przy remisach (kilka przypisań o tej samej funkcji celu) może
    zwracać różne przypisania w kolejnych wywołaniach. interleave_search=True włącza
    deterministyczny tryb CP-SAT (INTERLEAVE_WORKERS wątków): to samo wejście daje ten sam wynik,
    o ile nie zadziała limit czasu, ale rozwiązanie trwa dłużej.
    """
    _validate(targets, budget_per_minute)
    model = cp_model.CpModel()
    x = {
        (target.name, t): model.NewBoolVar(f"x[{target.name},{t}]")
        for target in targets
        for t in target.intervals
    }

    for target in targets:
        model.AddExactlyOne(x[target.name, t] for t in target.intervals)

    budget_per_hour = int(budget_per_minute * 60)
    model.Add(
        sum(
            x[target.name, t] * (SECONDS_PER_HOUR // t)
            for target in targets
            for t in target.intervals
        )
        <= budget_per_hour
    )

    model.Minimize(
        sum(x[target.name, t] * target.weight * t for target in targets for t in target.intervals)
    )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    if interleave_search:
        solver.parameters.num_workers = INTERLEAVE_WORKERS
        solver.parameters.interleave_search = True
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution(status=solver.StatusName(status))

    chosen = {
        target.name: next(t for t in target.intervals if solver.Value(x[target.name, t]))
        for target in targets
    }
    return Solution(
        status=solver.StatusName(status),
        intervals=chosen,
        objective=solver.ObjectiveValue(),
        checks_per_minute=sum(60 / t for t in chosen.values()),
    )


def contract_example(budget_per_minute: float = 5) -> Solution:
    """Przykład liczbowy z założeń: 2 cele (wagi 5 i 1), interwały 15 s i 60 s, B = 5."""
    targets = [
        Target("Cel 1", weight=5, intervals=(15, 60)),
        Target("Cel 2", weight=1, intervals=(15, 60)),
    ]
    return optimize(targets, budget_per_minute)


def _print_solution(budget: float, solution: Solution) -> None:
    print(f"Budżet {budget} sprawdzeń/min: {solution.status}")
    if solution.is_feasible:
        for name, t in solution.intervals.items():
            print(f"  {name}: co {t} s")
        print(
            f"  funkcja celu = {solution.objective:g}, zużycie budżetu = {solution.checks_per_minute:g}/min"
        )


if __name__ == "__main__":
    for budget in (5, 1):
        _print_solution(budget, contract_example(budget))
