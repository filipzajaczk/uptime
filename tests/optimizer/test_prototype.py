"""Testy modelu optymalizatora (docs/zalozenia.md)."""

from __future__ import annotations

import pytest
from app.optimizer.solver import Target, contract_example, optimize


def test_contract_example() -> None:
    # Przykład z założeń: Cel 1 co 15 s, Cel 2 co 60 s, budżet zużyty w całości (4 + 1 = 5).
    solution = contract_example(budget_per_minute=5)
    assert solution.status == "OPTIMAL"
    assert solution.intervals == {"Cel 1": 15, "Cel 2": 60}
    assert solution.objective == 5 * 15 + 1 * 60
    assert solution.checks_per_minute == 5


def test_infeasible_budget() -> None:
    # Nawet najrzadsze interwały (2 x 1/min) przekraczają budżet 1/min.
    solution = contract_example(budget_per_minute=1)
    assert solution.status == "INFEASIBLE"
    assert not solution.is_feasible
    assert solution.intervals is None


def test_large_budget_gives_shortest_intervals() -> None:
    solution = contract_example(budget_per_minute=100)
    assert solution.intervals == {"Cel 1": 15, "Cel 2": 15}


def test_minimal_budget_gives_longest_intervals() -> None:
    solution = contract_example(budget_per_minute=2)
    assert solution.intervals == {"Cel 1": 60, "Cel 2": 60}


def test_intervals_stay_within_allowed_range() -> None:
    targets = [
        Target("ważny", weight=10, intervals=(15, 30, 60)),
        Target("zewnętrzny", weight=10, intervals=(300, 600)),  # dolna granica dla cudzej strony
    ]
    solution = optimize(targets, budget_per_minute=100)
    assert solution.intervals == {"ważny": 15, "zewnętrzny": 300}


def test_budget_is_respected_for_many_targets() -> None:
    targets = [
        Target(f"cel{i}", weight=i % 10 + 1, intervals=(15, 30, 60, 120, 300, 600))
        for i in range(100)
    ]
    solution = optimize(targets, budget_per_minute=60)
    assert solution.is_feasible
    assert len(solution.intervals) == 100
    assert solution.checks_per_minute <= 60


def test_higher_weight_gets_shorter_interval() -> None:
    targets = [
        Target("krytyczny", weight=9, intervals=(15, 60, 300)),
        Target("zwykły", weight=1, intervals=(15, 60, 300)),
    ]
    solution = optimize(targets, budget_per_minute=4.5)
    assert solution.intervals["krytyczny"] < solution.intervals["zwykły"]


def test_interleave_search_is_deterministic() -> None:
    # Wiele celów o tych samych wagach daje dużo remisów między optymalnymi przypisaniami.
    targets = [
        Target(f"cel{i:02d}", weight=i % 3 + 1, intervals=(15, 30, 60, 120, 300, 600))
        for i in range(40)
    ]
    first = optimize(targets, budget_per_minute=25, interleave_search=True)
    assert first.status == "OPTIMAL"
    for _ in range(3):
        assert optimize(targets, budget_per_minute=25, interleave_search=True) == first
    assert first.objective == optimize(targets, budget_per_minute=25).objective


@pytest.mark.parametrize(
    ("targets", "budget"),
    [
        ([Target("a", 1, (7,))], 10),  # 7 s nie dzieli 3600
        ([Target("a", 1, ())], 10),
        ([Target("a", 1, (60,)), Target("a", 1, (60,))], 10),
        ([Target("a", 1, (60,))], -1),
    ],
)
def test_invalid_input(targets: list[Target], budget: float) -> None:
    with pytest.raises(ValueError):
        optimize(targets, budget)
