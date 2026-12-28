"""Testy heurystyki H i H₀ (backend/app/optimizer/heuristic.py, plan w optimizer/plan_ewaluacji.md)."""

from __future__ import annotations

import math
import random

import pytest
from app.optimizer.heuristic import (
    budget_per_hour,
    continuous_intervals,
    heuristic,
    heuristic_h0,
)
from app.optimizer.solver import SECONDS_PER_HOUR, Target, optimize

T = (15, 20, 30, 60, 120, 300, 600)


def _random_targets(seed: int, n: int = 30) -> list[Target]:
    rng = random.Random(seed)
    targets = []
    for i in range(n):
        kind = rng.random()
        if kind < 0.6:
            intervals = T
        elif kind < 0.9:
            intervals = (300, 600)
        else:
            intervals = (15, 20, 30, 60)
        targets.append(Target(f"cel{i:03d}", weight=rng.randint(1, 10), intervals=intervals))
    return targets


def _feasible_range(targets: list[Target]) -> tuple[float, float]:
    """(B_min, B_max) w sprawdzeniach na minutę."""
    b_min = sum(60 / max(target.intervals) for target in targets)
    b_max = sum(60 / min(target.intervals) for target in targets)
    return b_min, b_max


def _budgets(targets: list[Target]) -> list[float]:
    b_min, b_max = _feasible_range(targets)
    fractions = (0.0, 0.01, 0.05, 0.2, 0.5, 0.9, 1.0)
    integral = [math.floor(60 * (b_min + a * (b_max - b_min))) / 60 for a in fractions]
    return [*integral, round(b_min + 0.37, 2), round((b_min + b_max) / 3, 1)]


@pytest.mark.parametrize("fill_budget", [True, False])
@pytest.mark.parametrize("seed", range(20))
def test_budget_and_bounds_are_respected(seed: int, fill_budget: bool) -> None:
    targets = _random_targets(seed)
    for budget in _budgets(targets):
        solution = heuristic(targets, budget, fill_budget=fill_budget)
        assert solution.status == "FEASIBLE"
        assert set(solution.intervals) == {target.name for target in targets}
        for target in targets:
            assert solution.intervals[target.name] in target.intervals
        hourly = sum(SECONDS_PER_HOUR // t for t in solution.intervals.values())
        assert hourly <= budget_per_hour(budget)


def test_infeasible_just_below_threshold() -> None:
    # Najrzadsze sprawdzenia: 60/600 + 60/300 = 0,3/min, czyli 18/h.
    targets = [Target("a", 1, (60, 600)), Target("b", 5, (30, 300))]
    assert heuristic(targets, 0.3).intervals == {"a": 600, "b": 300}
    assert heuristic(targets, 0.29).status == "INFEASIBLE"
    assert not heuristic_h0(targets, 0.29).is_feasible
    assert continuous_intervals(targets, 0.29) is None


def test_fractional_budget_is_converted_exactly() -> None:
    # 15 s i 600 s to 240 + 6 = 246 sprawdzeń/h = 4,1/min.
    assert budget_per_hour(4.1) == 246
    assert budget_per_hour(4.09) == 245
    targets = [Target("a", 1, (15,)), Target("b", 1, (600,))]
    assert heuristic(targets, 4.1).intervals == {"a": 15, "b": 600}
    assert heuristic(targets, 4.09).status == "INFEASIBLE"


def test_continuous_solution_without_active_bounds() -> None:
    # Szerokie widełki, żaden cel nie trafia w granicę: t_i * sqrt(w_i) = const i budżet wykorzystany.
    wide = tuple(t for t in range(1, SECONDS_PER_HOUR + 1) if SECONDS_PER_HOUR % t == 0)
    targets = [Target(f"c{w}", weight=w, intervals=wide) for w in (1, 2, 4, 9)]
    budget = 30  # sprawdzeń/min
    continuous = continuous_intervals(targets, budget)
    products = [continuous[f"c{w}"] * math.sqrt(w) for w in (1, 2, 4, 9)]
    assert max(products) == pytest.approx(min(products), rel=1e-9)
    assert sum(60 / t for t in continuous.values()) == pytest.approx(budget, rel=1e-9)
    # Koszt proporcjonalny do sqrt(w): c_i = B * sqrt(w_i) / sum_j sqrt(w_j).
    total_sqrt = sum(math.sqrt(w) for w in (1, 2, 4, 9))
    for w in (1, 2, 4, 9):
        assert 60 / continuous[f"c{w}"] == pytest.approx(budget * math.sqrt(w) / total_sqrt)


def test_upper_bound_takes_budget_from_others() -> None:
    # Bez granic oba cele dostałyby po 100 s (72/h). Cel "a" nie może być rzadziej niż co 60 s,
    # więc kosztuje 60/h, a "b" dostaje resztę: 12/h, czyli 300 s. Samo przycięcie dałoby
    # 60 s i 100 s, czyli 96/h > 72/h.
    targets = [Target("a", 1, (15, 20, 30, 60)), Target("b", 1, T)]
    continuous = continuous_intervals(targets, 72 / 60)
    assert continuous["a"] == pytest.approx(60)
    assert continuous["b"] == pytest.approx(300)
    assert heuristic_h0(targets, 72 / 60).intervals == {"a": 60, "b": 300}


def test_lower_bound_frees_budget_for_others() -> None:
    # Bez granic po 100 s. Cel "a" nie może być częściej niż co 300 s (12/h), więc "b" dostaje 60/h.
    targets = [Target("a", 1, (300, 600)), Target("b", 1, T)]
    continuous = continuous_intervals(targets, 72 / 60)
    assert continuous["a"] == pytest.approx(300)
    assert continuous["b"] == pytest.approx(60)
    assert heuristic(targets, 72 / 60).intervals == {"a": 300, "b": 60}


def test_large_budget_gives_shortest_intervals() -> None:
    targets = _random_targets(7)
    _, b_max = _feasible_range(targets)
    for method in (heuristic, heuristic_h0):
        solution = method(targets, b_max + 1)
        assert solution.intervals == {target.name: min(target.intervals) for target in targets}


def test_higher_weight_never_gets_longer_interval() -> None:
    targets = [Target(f"c{w}", weight=w, intervals=T) for w in range(1, 11)]
    for budget in (2, 5, 10, 20):
        for method in (heuristic, heuristic_h0):
            intervals = method(targets, budget).intervals
            ordered = [intervals[f"c{w}"] for w in range(1, 11)]
            assert ordered == sorted(ordered, reverse=True)


@pytest.mark.parametrize("seed", range(10))
def test_fill_never_worsens_and_leaves_no_affordable_step(seed: int) -> None:
    targets = _random_targets(seed)
    for budget in _budgets(targets):
        h = heuristic(targets, budget)
        h0 = heuristic_h0(targets, budget)
        assert h.objective <= h0.objective
        # Po dopełnieniu żadne skrócenie interwału o jeden krok nie mieści się w budżecie.
        remaining = budget_per_hour(budget) - sum(
            SECONDS_PER_HOUR // t for t in h.intervals.values()
        )
        for target in targets:
            current = h.intervals[target.name]
            shorter = [t for t in target.intervals if t < current]
            if shorter:
                extra = SECONDS_PER_HOUR // max(shorter) - SECONDS_PER_HOUR // current
                assert extra > remaining


def test_result_is_deterministic_and_independent_of_order() -> None:
    targets = _random_targets(3)
    budget = 20
    first = heuristic(targets, budget)
    assert heuristic(targets, budget) == first
    assert heuristic(list(reversed(targets)), budget).intervals == first.intervals


@pytest.mark.parametrize("seed", range(5))
def test_solver_is_not_worse_than_heuristics(seed: int) -> None:
    # Budżety z B * 60 całkowitym (solver liczy int(B * 60)), więc solver i heurystyka mają ten sam limit.
    targets = _random_targets(seed, n=12)
    for budget in _budgets(targets)[:7]:
        solver = optimize(targets, budget)
        assert solver.status == "OPTIMAL"
        assert solver.objective <= heuristic(targets, budget).objective
        assert solver.objective <= heuristic_h0(targets, budget).objective


def test_contract_example() -> None:
    targets = [Target("Cel 1", 5, (15, 60)), Target("Cel 2", 1, (15, 60))]
    assert heuristic(targets, 5).intervals == {"Cel 1": 15, "Cel 2": 60}


@pytest.mark.parametrize(
    ("targets", "budget"),
    [
        ([Target("a", 0, (60,))], 10),
        ([Target("a", -1, (60,))], 10),
        ([Target("a", 1, (7,))], 10),
        ([Target("a", 1, ())], 10),
        ([Target("a", 1, (60,)), Target("a", 1, (60,))], 10),
        ([Target("a", 1, (60,))], -1),
    ],
)
def test_invalid_input(targets: list[Target], budget: float) -> None:
    with pytest.raises(ValueError):
        heuristic(targets, budget)
