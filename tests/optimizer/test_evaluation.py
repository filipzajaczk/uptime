"""Testy ewaluacji offline (optimizer/evaluation.py, plan w optimizer/plan_ewaluacji.md, sekcja 8)."""

from __future__ import annotations

import itertools
import math
import random
from fractions import Fraction

import pytest
from app.optimizer.heuristic import budget_per_hour
from app.optimizer.solver import Solution, Target, optimize

from optimizer import evaluation as ev


def _replication(
    targets: list[Target], outages: list[ev.Outage], phases: dict[str, float]
) -> ev.Replication:
    return ev.Replication("test", 0, tuple(targets), tuple(outages), phases)


# --- Scenariusze ---


def test_same_seed_gives_same_replication() -> None:
    for scenario in ev.SCENARIOS:
        assert ev.make_replication(scenario, 1000) == ev.make_replication(scenario, 1000)
        assert ev.make_replication(scenario, 1000) != ev.make_replication(scenario, 1001)


def test_scenarios_share_weights_and_outages() -> None:
    a = ev.make_replication("A", 1003)
    b = ev.make_replication("B", 1003)
    assert [t.weight for t in a.targets] == [t.weight for t in b.targets]
    assert a.outages == b.outages
    assert a.phases == b.phases


def test_scenario_a_targets() -> None:
    targets = ev.generate_targets("A", 1000)
    assert len(targets) == ev.N_TARGETS
    assert all(t.intervals == ev.INTERVALS for t in targets)
    assert {t.weight for t in targets} <= set(ev.WEIGHTS)


@pytest.mark.parametrize("seed", [1000, 1001, 1002])
def test_scenario_b_class_counts(seed: int) -> None:
    targets = ev.generate_targets("B", seed)
    counts = {
        intervals: sum(t.intervals == intervals for t in targets)
        for _, intervals in ev.SCENARIO_B_CLASSES
    }
    assert counts == {ev.INTERVALS: 60, (300, 600): 30, (15, 20, 30, 60): 10}


def test_scenario_b_classes_are_randomly_assigned() -> None:
    first = [t.intervals for t in ev.generate_targets("B", 1000)]
    second = [t.intervals for t in ev.generate_targets("B", 1001)]
    assert first != second


def test_unknown_scenario() -> None:
    with pytest.raises(ValueError):
        ev.generate_targets("C", 1000)


def test_outages_are_valid_and_alternate() -> None:
    replication = ev.make_replication("A", 1000)
    per_target: dict[str, list[ev.Outage]] = {}
    for outage in replication.outages:
        assert 0 < outage.start < ev.HORIZON_S
        assert ev.DOWNTIME_MIN_S <= outage.length <= ev.DOWNTIME_MAX_S
        per_target.setdefault(outage.target, []).append(outage)
    for outages in per_target.values():
        for earlier, later in itertools.pairwise(outages):
            assert earlier.start + earlier.length < later.start
    # Średnio ok. 30 awarii na cel w 30 dniach.
    assert 25 < len(replication.outages) / ev.N_TARGETS < 35


def test_downtime_distribution_median() -> None:
    lengths = sorted(
        o.length for seed in range(1000, 1005) for o in ev.make_replication("A", seed).outages
    )
    median = lengths[len(lengths) // 2]
    assert 270 < median < 330


# --- Budżety ---


def test_budgets_scenario_a() -> None:
    targets = ev.generate_targets("A", 1000)
    assert ev.budget_range_per_hour(targets) == (600, 24000)
    assert [ev.budget_for(targets, alpha) for alpha in ev.ALPHAS] == [29.5, 88.0, 205.0]


def test_budgets_scenario_b() -> None:
    targets = ev.generate_targets("B", 1000)
    # B_min = 60·0,1 + 30·0,1 + 10·1 = 19/min, B_max = 60·4 + 30·0,2 + 10·4 = 286/min.
    assert ev.budget_range_per_hour(targets) == (19 * 60, 286 * 60)
    assert [ev.budget_for(targets, alpha) for alpha in ev.ALPHAS] == pytest.approx(
        [32.35, 72.4, 152.5]
    )


@pytest.mark.parametrize("scenario", ev.SCENARIOS)
@pytest.mark.parametrize("seed", range(1000, 1030))
def test_budget_is_exact_for_solver_and_heuristic(scenario: str, seed: int) -> None:
    # Zgodność limitów: int(B · 60) solvera i budżet heurystyki muszą być równe.
    targets = ev.generate_targets(scenario, seed)
    for alpha in ev.ALPHAS:
        budget = ev.budget_for(targets, alpha)
        assert int(budget * 60) == budget_per_hour(budget)


# --- Metoda R ---


def test_equal_intervals_picks_shortest_affordable() -> None:
    targets = list(ev.generate_targets("A", 1000))
    # 100 celów przy 29,5/min: 60/t · 100 <= 29,5, więc t >= 203,4 s, czyli 300 s.
    solution = ev.equal_intervals(targets, 29.5)
    assert set(solution.intervals.values()) == {300}
    assert set(ev.equal_intervals(targets, 88).intervals.values()) == {120}
    assert set(ev.equal_intervals(targets, 205).intervals.values()) == {30}


def test_equal_intervals_not_applicable() -> None:
    # Brak wspólnego interwału (scenariusz B).
    assert ev.equal_intervals(list(ev.generate_targets("B", 1000)), 154) is None
    # Wspólny interwał istnieje, ale nie mieści się w budżecie.
    targets = [Target("a", 1, (60, 600)), Target("b", 1, (60, 300))]
    assert ev.equal_intervals(targets, 1.5) is None
    assert ev.equal_intervals(targets, 2).intervals == {"a": 60, "b": 60}


# --- Kontrola przypisań ---


def test_check_assignment_detects_violations() -> None:
    targets = [Target("a", 1, (60, 600)), Target("b", 1, (60, 600))]
    ev.check_assignment(targets, {"a": 60, "b": 60}, 2)
    with pytest.raises(ev.EvaluationError, match="budżet"):
        ev.check_assignment(targets, {"a": 60, "b": 60}, 1.9)
    with pytest.raises(ev.EvaluationError, match="J_i"):
        ev.check_assignment(targets, {"a": 60, "b": 300}, 2)
    with pytest.raises(ev.EvaluationError, match="wszystkich"):
        ev.check_assignment(targets, {"a": 60}, 2)


# --- Symulacja i metryki ---


def test_hand_computed_case() -> None:
    targets = [Target("a", 9, (60,)), Target("b", 1, (600,))]
    phases = {"a": 0.5, "b": 0.0}  # sprawdzenia "a" w 30, 90, 150, …; "b" w 0, 600, 1200, …
    outages = [
        ev.Outage("a", 100, 700),  # najbliższe sprawdzenie 150: d = 50, wykryta
        ev.Outage("a", 200, 5),  # najbliższe 210: d = 10 >= 5, niewykryta
        ev.Outage("b", 1000, 1000),  # najbliższe 1200: d = 200, wykryta
        ev.Outage("b", 50, 100),  # najbliższe 600: d = 550, niewykryta
    ]
    m = ev.simulate(
        _replication(targets, outages, phases), {"a": 60, "b": 600}, budget_per_minute=2
    )
    assert m.d_w == pytest.approx((9 * 50 + 1 * 200) / 10)
    assert m.d_w_an == pytest.approx((9 * 60 + 1 * 600) / (2 * 10))
    assert m.m_w == pytest.approx((9 + 1) / 20)
    assert m.d_w_penalty == pytest.approx((9 * 50 + 9 * 5 + 1 * 200 + 1 * 100) / 20)
    assert m.d_crit == pytest.approx(50)
    assert m.total_delay_s == pytest.approx(50 + 5 + 200 + 100)
    assert m.utilization == pytest.approx((1 + 0.1) / 2)


def test_detection_delay() -> None:
    assert ev.detection_delay(start=100, phase=30, interval=60) == pytest.approx(50)
    assert ev.detection_delay(start=90, phase=30, interval=60) == 0  # sprawdzenie w chwili początku
    assert ev.detection_delay(start=0, phase=30, interval=60) == pytest.approx(30)


def test_outage_ending_exactly_at_check_is_missed() -> None:
    targets = [Target("a", 1, (60,))]
    outages = [ev.Outage("a", 0, 30)]  # sprawdzenie w 30 s, awaria trwa [0, 30)
    m = ev.simulate(_replication(targets, outages, {"a": 0.5}), {"a": 60}, 1)
    assert m.m_w == 1
    assert math.isnan(m.d_w)
    assert m.d_w_penalty == pytest.approx(30)


def test_no_events_gives_nan() -> None:
    targets = [Target("a", 1, (60,))]
    m = ev.simulate(_replication(targets, [], {"a": 0.3}), {"a": 60}, 1)
    assert math.isnan(m.d_w) and math.isnan(m.m_w) and math.isnan(m.d_crit)
    assert m.total_delay_s == 0


@pytest.mark.parametrize("interval", [15, 60, 600])
def test_mean_delay_converges_to_half_interval(interval: int) -> None:
    rng = random.Random(interval)
    targets = [Target("a", 1, (interval,))]
    outages = [ev.Outage("a", rng.uniform(0, 1e7), 10_000) for _ in range(20_000)]
    m = ev.simulate(_replication(targets, outages, {"a": 0.37}), {"a": interval}, 60)
    assert m.d_w == pytest.approx(interval / 2, rel=0.02)
    assert m.d_w_an == interval / 2
    assert m.m_w == 0


def test_simulation_matches_analytic_value() -> None:
    replication = ev.make_replication("A", 1000)
    for t in (30, 120, 600):
        intervals = {target.name: t for target in replication.targets}
        m = ev.simulate(replication, intervals, 400)
        assert m.d_w == pytest.approx(m.d_w_an, rel=0.1)


def test_shorter_interval_misses_fewer_outages() -> None:
    replication = ev.make_replication("A", 1000)
    missed = [
        ev.simulate(replication, {target.name: t for target in replication.targets}, 400).m_w
        for t in (15, 60, 600)
    ]
    assert 0 < missed[0] < missed[1] < missed[2] < 1


def test_long_undetected_outage_is_an_error() -> None:
    targets = [Target("a", 1, (3600,))]
    outages = [ev.Outage("a", 0, ev.LONG_OUTAGE_S)]
    with pytest.raises(ev.EvaluationError):
        ev.simulate(_replication(targets, outages, {"a": 0.9}), {"a": 3600}, 1)


# --- Przebieg ---


def test_replication_is_deterministic() -> None:
    first = ev.run_replication("A", ev.ALPHAS[0], 1000)
    second = ev.run_replication("A", ev.ALPHAS[0], 1000)
    assert first.statuses == second.statuses
    assert first.statuses["S"] == "OPTIMAL"
    assert set(first.metrics) == set(ev.METHODS)
    # Pełna równość także dla S: domyślny solver ewaluacji działa w trybie interleave_search.
    assert first.metrics == second.metrics


@pytest.mark.parametrize("scenario", ev.SCENARIOS)
@pytest.mark.parametrize("alpha", ev.ALPHAS)
def test_solver_is_not_worse_analytically(scenario: str, alpha: Fraction) -> None:
    # Sekcja 7: przy statusie OPTIMAL S <= H <= H₀ i S <= R dla D_w^an. Nierówności nie zależą od
    # wyboru między remisami, więc test używa szybszego trybu domyślnego.
    result = ev.run_replication(scenario, alpha, 1001, solver=optimize)
    an = {method: m.d_w_an for method, m in result.metrics.items()}
    assert an["S"] <= an["H"] + 1e-9
    assert an["H"] <= an["H0"] + 1e-9
    if scenario == "A":
        assert an["S"] <= an["R"] + 1e-9
    else:
        assert result.statuses["R"] == ev.NOT_APPLICABLE
        assert "R" not in result.metrics


def test_solver_without_solution_is_excluded() -> None:
    result = ev.run_replication(
        "A", ev.ALPHAS[1], 1000, solver=lambda targets, budget: Solution("UNKNOWN")
    )
    assert result.statuses["S"] == "UNKNOWN"
    assert "S" not in result.metrics
    assert {"H", "H0", "R"} <= set(result.metrics)


def test_budget_violation_stops_experiment() -> None:
    def greedy(targets: list[Target], budget: float) -> Solution:
        return Solution("OPTIMAL", intervals={t.name: min(t.intervals) for t in targets})

    with pytest.raises(ev.EvaluationError, match="budżet"):
        ev.run_replication("A", ev.ALPHAS[0], 1000, solver=greedy)


# --- Statystyka ---


@pytest.mark.parametrize(
    ("df", "expected"),
    [
        (1, 12.7062047),
        (2, 4.3026527),
        (4, 2.7764451),
        (29, 2.0452296),
        (30, 2.0422725),
        (1000, 1.9623391),
    ],
)
def test_t_quantile(df: int, expected: float) -> None:
    assert ev.t_quantile(0.975, df) == pytest.approx(expected, abs=1e-6)


def test_t_quantile_invalid() -> None:
    with pytest.raises(ValueError):
        ev.t_quantile(0.4, 10)
    with pytest.raises(ValueError):
        ev.t_quantile(0.975, 0)


def test_summarize() -> None:
    s = ev.summarize([1, 2, 3, 4, 5])
    assert (s.n, s.mean, s.minimum, s.maximum) == (5, 3, 1, 5)
    assert s.sd == pytest.approx(math.sqrt(2.5))
    half = 2.7764451 * math.sqrt(2.5) / math.sqrt(5)
    assert (s.ci_low, s.ci_high) == pytest.approx((3 - half, 3 + half))
    single = ev.summarize([2.0])
    assert single.mean == 2 and math.isnan(single.ci_low)
    assert ev.summarize([]).n == 0


def _result(seed: int, d_w: dict[str, float]) -> ev.ReplicationResult:
    metrics = {method: ev.Metrics(v, v, 0, v, v, v, 1) for method, v in d_w.items()}
    return ev.ReplicationResult(seed, 10, {}, metrics, 0)


def test_paired_differences_skip_missing_methods() -> None:
    results = [
        _result(1, {"H": 100, "S": 90}),
        _result(2, {"H": 50}),
        _result(3, {"H": 40, "S": 40}),
    ]
    relative, absolute = ev.paired_differences(results, "H", "S")
    assert relative == pytest.approx([0.1, 0.0])
    assert absolute == pytest.approx([10, 0])


def _summary(low: float, high: float) -> ev.Summary:
    return ev.Summary(30, (low + high) / 2, 1, low, high, low, high)


@pytest.mark.parametrize(
    ("rel", "abs_", "expected"),
    [
        ((0.06, 0.10), (1.5, 3.0), ev.VERDICT_CONFIRMED),
        ((0.06, 0.10), (0.5, 0.9), ev.VERDICT_NO_ADVANTAGE),  # luźny budżet: < 1 s mimo > 5%
        ((0.01, 0.04), (5.0, 9.0), ev.VERDICT_NO_ADVANTAGE),  # ciasny budżet: > 1 s, ale < 5%
        ((0.04, 0.07), (2.0, 4.0), ev.VERDICT_INCONCLUSIVE),
        ((0.06, 0.10), (0.8, 1.2), ev.VERDICT_INCONCLUSIVE),
    ],
)
def test_verdict_with_combined_threshold(rel: tuple, abs_: tuple, expected: str) -> None:
    assert ev.verdict(_summary(*rel), _summary(*abs_)) == expected


def test_verdict_without_data() -> None:
    assert ev.verdict(ev.summarize([0.1]), ev.summarize([3.0])) == ev.VERDICT_NO_DATA


# --- Raport ---


def test_default_solver_uses_interleave_search(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        ev, "optimize", lambda *args, **kwargs: calls.append(kwargs) or Solution("UNKNOWN")
    )
    ev.default_solver(3.0)([Target("a", 1, (60,))], 1)
    assert calls == [{"time_limit_s": 3.0, "interleave_search": True}]


def test_main_writes_report(tmp_path, monkeypatch) -> None:
    # Przebieg próbny z szybszym trybem domyślnym; tryb solvera sprawdza test powyżej.
    monkeypatch.setattr(ev, "default_solver", lambda time_limit_s: optimize)
    output = tmp_path / "wyniki.md"
    ev.main(["--reps", "2", "--output", str(output)])
    report = output.read_text(encoding="utf-8")
    assert report.startswith("# Wyniki ewaluacji optymalizatora")
    assert "## Podsumowanie hipotez" in report
    assert report.count("## Scenariusz ") == len(ev.SCENARIOS) * len(ev.ALPHAS)
    assert "B = 29,50/min" in report
    assert ev.NOT_APPLICABLE in report  # metoda R w scenariuszu B
    assert "ziarna 1000–1001" in report
    assert "[wnioski_ewaluacji.md](wnioski_ewaluacji.md)" in report
