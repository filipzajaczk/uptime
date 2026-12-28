"""Heurystyka przypisywania interwałów: metody H i H₀ z optimizer/plan_ewaluacji.md (sekcja 3).

Heurystyka jest metodą odniesienia dla solvera z app/optimizer/solver.py. Rozwiązuje to samo
zadanie (te same cele, zbiory J_i i budżet B), ale bez programowania całkowitoliczbowego.

1. Rozwiązanie ciągłe bez granic. Minimalizujemy sum_i w_i * t_i przy sum_i 60 / t_i <= B.
   Z warunku Lagrange'a w_i - 60 * lam / t_i**2 = 0, więc t_i = sqrt(60 * lam / w_i), czyli
   t_i ~ 1 / sqrt(w_i), a koszt c_i = 60 / t_i ~ sqrt(w_i). Ważniejszy cel jest sprawdzany
   częściej, ale nie proporcjonalnie do wagi.
2. Granice. t_i(lam) = clip(sqrt(lam / w_i), min J_i, max J_i). Łączny koszt jest nierosnący
   względem lam, więc lam wyznaczamy bisekcją tak, aby koszt nie przekraczał budżetu i był mu
   możliwie bliski. Cele, które trafiły w granicę, mają stały koszt, a pozostałe dzielą resztę
   budżetu w proporcji sqrt(w_i) (ponowny rozdział budżetu, nie samo przycięcie wyniku).
3. Niewykonalność. Gdy sum_i 60 / max J_i > B, żadne przypisanie nie dotrzyma budżetu: status
   INFEASIBLE jest wtedy dowodem.
4a. Dyskretyzacja: dla każdego celu najmniejszy t z J_i, który nie jest krótszy od t_i z kroku 2.
    Koszt żadnego celu nie rośnie, więc budżet jest zachowany. Na tym kończy się H₀.
4b. Dopełnienie budżetu (tylko H): dopóki jakaś zamiana interwału na następny krótszy z J_i
    mieści się w budżecie, wykonujemy tę o największym stosunku w_i * dt / dc. Remisy
    rozstrzyga nazwa celu, więc wynik jest deterministyczny.

Budżet porównujemy w liczbach całkowitych (sprawdzenia na godzinę), tak jak solver. Wynik
nie gwarantuje optimum zadania dyskretnego, dlatego status rozwiązania to FEASIBLE.
"""

from __future__ import annotations

import math
from fractions import Fraction

from app.optimizer.solver import SECONDS_PER_HOUR, Solution, Target, _validate

_BISECTION_STEPS = 200
# Względna tolerancja przy zaokrąglaniu w górę (krok 4a): wynik bisekcji równy np. 60,0000001 s
# traktujemy jak 60 s, o ile nie narusza to budżetu.
_ROUNDING_TOLERANCE = 1e-9


def budget_per_hour(budget_per_minute: float) -> int:
    """Budżet w sprawdzeniach na godzinę, zaokrąglony w dół, bez błędu reprezentacji float.

    Liczba jest przeliczana z zapisu dziesiętnego, więc 4,1/min daje 246/h (a nie 245).
    """
    return math.floor(Fraction(str(budget_per_minute)) * 60)


def _hourly_cost(interval: int) -> int:
    return SECONDS_PER_HOUR // interval


def continuous_intervals(
    targets: list[Target], budget_per_minute: float
) -> dict[str, float] | None:
    """Rozwiązanie ciągłe z granicami (kroki 1–3). None, gdy budżet jest niewykonalny."""
    _validate_heuristic_input(targets, budget_per_minute)
    budget = budget_per_hour(budget_per_minute)
    t_min = {target.name: min(target.intervals) for target in targets}
    t_max = {target.name: max(target.intervals) for target in targets}

    if sum(SECONDS_PER_HOUR / t_max[name] for name in t_max) > budget:
        return None
    if sum(SECONDS_PER_HOUR / t_min[name] for name in t_min) <= budget:
        return {name: float(t) for name, t in t_min.items()}

    def intervals_for(lam: float) -> dict[str, float]:
        return {
            target.name: min(
                max(math.sqrt(lam / target.weight), t_min[target.name]), t_max[target.name]
            )
            for target in targets
        }

    def cost(lam: float) -> float:
        return sum(SECONDS_PER_HOUR / t for t in intervals_for(lam).values())

    # Dla lo wszystkie cele są na dolnej granicy (koszt > budżet), dla hi na górnej (koszt <= budżet).
    lo = min(t_min[target.name] ** 2 * target.weight for target in targets)
    hi = max(t_max[target.name] ** 2 * target.weight for target in targets)
    for _ in range(_BISECTION_STEPS):
        mid = math.sqrt(lo * hi)
        if cost(mid) > budget:
            lo = mid
        else:
            hi = mid
    return intervals_for(hi)


def heuristic(
    targets: list[Target], budget_per_minute: float, *, fill_budget: bool = True
) -> Solution:
    """Metoda H (z dopełnieniem budżetu) albo H₀ (fill_budget=False)."""
    continuous = continuous_intervals(targets, budget_per_minute)
    if continuous is None:
        return Solution(status="INFEASIBLE")
    budget = budget_per_hour(budget_per_minute)

    chosen = _round_up(targets, continuous, _ROUNDING_TOLERANCE)
    if _total_cost(chosen) > budget:
        chosen = _round_up(targets, continuous, 0.0)
    if fill_budget:
        _fill_budget(targets, chosen, budget)

    weights = {target.name: target.weight for target in targets}
    return Solution(
        status="FEASIBLE",
        intervals=chosen,
        objective=float(sum(weights[name] * t for name, t in chosen.items())),
        checks_per_minute=sum(60 / t for t in chosen.values()),
    )


def heuristic_h0(targets: list[Target], budget_per_minute: float) -> Solution:
    """Metoda H₀: heurystyka bez dopełnienia budżetu (kroki 1–4a)."""
    return heuristic(targets, budget_per_minute, fill_budget=False)


def _validate_heuristic_input(targets: list[Target], budget_per_minute: float) -> None:
    _validate(targets, budget_per_minute)
    for target in targets:
        if target.weight <= 0:
            raise ValueError(f"cel {target.name}: waga musi być dodatnia")


def _round_up(
    targets: list[Target], continuous: dict[str, float], tolerance: float
) -> dict[str, int]:
    chosen = {}
    for target in targets:
        threshold = continuous[target.name] * (1 - tolerance)
        chosen[target.name] = min(t for t in target.intervals if t >= threshold)
    return chosen


def _total_cost(chosen: dict[str, int]) -> int:
    return sum(_hourly_cost(t) for t in chosen.values())


def _fill_budget(targets: list[Target], chosen: dict[str, int], budget: int) -> None:
    """Krok 4b: zachłanne skracanie interwałów, dopóki mieści się to w budżecie (zmienia chosen)."""
    ordered = {target.name: sorted(set(target.intervals)) for target in targets}
    weights = {target.name: target.weight for target in targets}
    remaining = budget - _total_cost(chosen)
    while True:
        best: tuple[Fraction, str, int, int] | None = None  # (zysk/koszt, nazwa, nowy t, koszt)
        for name in sorted(chosen):
            current = chosen[name]
            shorter = [t for t in ordered[name] if t < current]
            if not shorter:
                continue
            candidate = shorter[-1]
            extra_cost = _hourly_cost(candidate) - _hourly_cost(current)
            if extra_cost > remaining:
                continue
            gain = Fraction(weights[name] * (current - candidate), extra_cost)
            # Ostra nierówność: przy remisie zostaje wcześniejsza nazwa (iterujemy po posortowanych).
            if best is None or gain > best[0]:
                best = (gain, name, candidate, extra_cost)
        if best is None:
            return
        _, name, candidate, extra_cost = best
        chosen[name] = candidate
        remaining -= extra_cost
