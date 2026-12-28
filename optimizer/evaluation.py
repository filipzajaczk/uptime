"""Ewaluacja offline optymalizatora: porównanie metod S, H, H₀ i R (optimizer/plan_ewaluacji.md).

Symulacja zdarzeń bez sieci: każdy cel jest sprawdzany co t_i sekund z losową fazą, awarie
następują naprzemiennie z okresami działania, a dla każdej awarii liczymy czas do pierwszego
sprawdzenia w czasie jej trwania. Wszystkie metody dostają w powtórzeniu te same cele, awarie
i fazy (wspólne liczby losowe), więc różnice liczymy w parach.

Solver i heurystyka leżą w backendzie (backend/app/optimizer/), więc katalog backend/ musi być
w PYTHONPATH. Uruchomienie z katalogu głównego repozytorium (PowerShell):

    $env:PYTHONPATH="backend"
    python -m optimizer.evaluation                  # pełny eksperyment, zapisuje wyniki_ewaluacji.md
    python -m optimizer.evaluation --reps 2 --output proba.md   # szybki przebieg próbny

Doprecyzowania planu przyjęte w implementacji (wypisywane też w raporcie):
- w scenariuszu B liczności klas są stałe (60/30/10 na 100 celów), a losowane jest przypisanie
  klas do celów, więc B_min i B_max (a zatem budżety) są takie same w każdym powtórzeniu,
- rozkład długości awarii jest obcięty przez ponowne losowanie wartości spoza [10 s, 4 h],
- każdy cel zaczyna horyzont w stanie „działa”; liczą się awarie, które zaczęły się przed końcem
  horyzontu (ich wykrycie może nastąpić po nim),
- generatory losowe powtórzenia mają ziarna tekstowe "<ziarno>/<strumień>"; wagi i awarie nie
  zależą od scenariusza, więc scenariusze A i B w tym samym powtórzeniu mają te same wagi i awarie.
"""

from __future__ import annotations

import argparse
import logging
import math
import platform
import random
import statistics
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from app.optimizer.heuristic import budget_per_hour, heuristic, heuristic_h0
from app.optimizer.solver import INTERLEAVE_WORKERS, SECONDS_PER_HOUR, Solution, Target, optimize

log = logging.getLogger(__name__)

# --- Parametry z planu (sekcje 2, 3, 5, 6, 7) ---

INTERVALS = (15, 20, 30, 60, 120, 300, 600)
N_TARGETS = 100
WEIGHTS = tuple(range(1, 11))
CRITICAL_WEIGHT = 8
"""Cele z wagą większą od tej wartości są krytyczne (metryka D_kryt)."""

SCENARIOS = ("A", "B")
SCENARIO_B_CLASSES = (
    (Fraction(6, 10), INTERVALS),
    (Fraction(3, 10), (300, 600)),
    (Fraction(1, 10), (15, 20, 30, 60)),
)
"""Scenariusz B: (udział celów, zbiór J_i). Pierwsza klasa przejmuje resztę z zaokrągleń."""

ALPHAS = (Fraction(5, 100), Fraction(20, 100), Fraction(50, 100))
BUDGET_LABELS = {ALPHAS[0]: "ciasny", ALPHAS[1]: "średni", ALPHAS[2]: "luźny"}

MEAN_UPTIME_S = 24 * 3600.0
DOWNTIME_MEDIAN_S = 300.0
DOWNTIME_SIGMA = 1.0
DOWNTIME_MIN_S = 10.0
DOWNTIME_MAX_S = 4 * 3600.0
HORIZON_S = 30 * 24 * 3600.0
LONG_OUTAGE_S = float(max(INTERVALS))
"""Metryka główna D_w liczona jest po awariach co najmniej tak długich (sekcja 4)."""

REPLICATIONS = 30
SEED_BASE = 1000
SOLVER_TIME_LIMIT_S = 10.0

DELTA_REL = 0.05
DELTA_ABS_S = 1.0
"""Próg praktycznej istotności: 5% i 1 s jednocześnie (sekcja 7)."""
CONFIDENCE = 0.95

METHODS = ("S", "H", "H0", "R")
METHOD_LABELS = {"S": "S (solver)", "H": "H (heurystyka)", "H0": "H₀ (bez dopełnienia)", "R": "R (równe)"}
COMPARED_SOLVER_STATUSES = ("OPTIMAL", "FEASIBLE")
NOT_APPLICABLE = "nie dotyczy"

DEFAULT_OUTPUT = Path(__file__).with_name("wyniki_ewaluacji.md")
CONCLUSIONS_FILE = "wnioski_ewaluacji.md"

SolverFn = Callable[[list[Target], float], Solution]


class EvaluationError(RuntimeError):
    """Błąd implementacji wykryty w trakcie eksperymentu (np. przekroczony budżet)."""


# --- Scenariusze ---


@dataclass(frozen=True)
class Outage:
    target: str
    start: float
    length: float


@dataclass(frozen=True)
class Replication:
    """Jedno powtórzenie: cele, awarie i losy faz u_i wspólne dla wszystkich metod."""

    scenario: str
    seed: int
    targets: tuple[Target, ...]
    outages: tuple[Outage, ...]
    phases: dict[str, float]
    """u_i ~ U[0, 1); faza pierwszego sprawdzenia to u_i * t_i."""


def seed_for(replication_index: int) -> int:
    return SEED_BASE + replication_index


def _rng(seed: int, stream: str) -> random.Random:
    return random.Random(f"{seed}/{stream}")


def _class_counts(n: int) -> list[int]:
    counts = [math.floor(share * n) for share, _ in SCENARIO_B_CLASSES]
    counts[0] += n - sum(counts)
    return counts


def generate_targets(scenario: str, seed: int, n: int = N_TARGETS) -> tuple[Target, ...]:
    weight_rng = _rng(seed, "wagi")
    weights = [weight_rng.choice(WEIGHTS) for _ in range(n)]
    if scenario == "A":
        interval_sets = [INTERVALS] * n
    elif scenario == "B":
        interval_sets = [
            intervals
            for count, (_, intervals) in zip(_class_counts(n), SCENARIO_B_CLASSES, strict=True)
            for _ in range(count)
        ]
        _rng(seed, "klasy").shuffle(interval_sets)
    else:
        raise ValueError(f"nieznany scenariusz: {scenario}")
    return tuple(
        Target(f"cel{i:03d}", weight=weights[i], intervals=interval_sets[i]) for i in range(n)
    )


def _downtime(rng: random.Random) -> float:
    while True:
        length = rng.lognormvariate(math.log(DOWNTIME_MEDIAN_S), DOWNTIME_SIGMA)
        if DOWNTIME_MIN_S <= length <= DOWNTIME_MAX_S:
            return length


def generate_outages(names: Sequence[str], seed: int, horizon_s: float = HORIZON_S) -> tuple[Outage, ...]:
    """Naprzemienne okresy działania (wykładnicze) i awarii (log-normalne, obcięte) dla każdego celu."""
    rng = _rng(seed, "awarie")
    outages = []
    for name in names:
        now = 0.0
        while True:
            now += rng.expovariate(1 / MEAN_UPTIME_S)
            if now >= horizon_s:
                break
            length = _downtime(rng)
            outages.append(Outage(name, now, length))
            now += length
    return tuple(outages)


def make_replication(scenario: str, seed: int, n: int = N_TARGETS, horizon_s: float = HORIZON_S) -> Replication:
    targets = generate_targets(scenario, seed, n)
    names = [target.name for target in targets]
    phase_rng = _rng(seed, "fazy")
    return Replication(
        scenario=scenario,
        seed=seed,
        targets=targets,
        outages=generate_outages(names, seed, horizon_s),
        phases={name: phase_rng.random() for name in names},
    )


def budget_range_per_hour(targets: Sequence[Target]) -> tuple[int, int]:
    """(60 · B_min, 60 · B_max): przedział wykonalności w sprawdzeniach na godzinę."""
    b_min = sum(SECONDS_PER_HOUR // max(target.intervals) for target in targets)
    b_max = sum(SECONDS_PER_HOUR // min(target.intervals) for target in targets)
    return b_min, b_max


def budget_for(targets: Sequence[Target], alpha: Fraction) -> float:
    """B(α) = ⌊60 · (B_min + α (B_max − B_min))⌋ / 60 sprawdzeń na minutę (sekcja 5).

    Sprawdza, że solver (int(B · 60)) i heurystyka widzą ten sam limit na godzinę.
    """
    b_min, b_max = budget_range_per_hour(targets)
    hourly = math.floor(b_min + Fraction(alpha) * (b_max - b_min))
    budget = hourly / 60
    if budget_per_hour(budget) != hourly or int(budget * 60) != hourly:
        raise EvaluationError(f"budżet {budget} nie przelicza się dokładnie na {hourly}/h")
    return budget


# --- Metody ---


def equal_intervals(targets: Sequence[Target], budget_per_minute: float) -> Solution | None:
    """Metoda R: najkrótszy wspólny interwał mieszczący się w budżecie, None gdy nie dotyczy."""
    common = set.intersection(*(set(target.intervals) for target in targets)) if targets else set()
    hourly_budget = budget_per_hour(budget_per_minute)
    for t in sorted(common):
        if len(targets) * (SECONDS_PER_HOUR // t) <= hourly_budget:
            intervals = {target.name: t for target in targets}
            return Solution(
                status="FEASIBLE",
                intervals=intervals,
                objective=float(sum(target.weight * t for target in targets)),
                checks_per_minute=len(targets) * 60 / t,
            )
    return None


def check_assignment(targets: Sequence[Target], intervals: dict[str, int], budget_per_minute: float) -> None:
    """Przypisanie musi obejmować każdy cel, trzymać się J_i i budżetu (sekcja 6, krok 3)."""
    if set(intervals) != {target.name for target in targets}:
        raise EvaluationError("przypisanie nie obejmuje dokładnie wszystkich celów")
    for target in targets:
        if intervals[target.name] not in target.intervals:
            raise EvaluationError(f"cel {target.name}: interwał {intervals[target.name]} s spoza J_i")
    hourly = sum(SECONDS_PER_HOUR // t for t in intervals.values())
    if hourly > budget_per_hour(budget_per_minute):
        raise EvaluationError(f"przekroczony budżet: {hourly}/h > {budget_per_hour(budget_per_minute)}/h")


# --- Symulacja i metryki (sekcja 4) ---


@dataclass(frozen=True)
class Metrics:
    d_w: float
    """Ważony średni czas wykrycia po awariach z L_e >= LONG_OUTAGE_S [s]."""
    d_w_an: float
    """Wartość analityczna sum w_i t_i / (2 sum w_i) [s]."""
    m_w: float
    """Ważony odsetek awarii niewykrytych, po wszystkich awariach (0–1)."""
    d_w_penalty: float
    """Ważona średnia min(d_e, L_e) po wszystkich awariach [s]."""
    d_crit: float
    """Średni czas wykrycia dla celów z wagą > CRITICAL_WEIGHT, zdarzenia jak w d_w [s]."""
    total_delay_s: float
    """Nieważona suma min(d_e, L_e) po wszystkich awariach [s]."""
    utilization: float
    """Wykorzystanie budżetu (0–1)."""


def detection_delay(start: float, phase: float, interval: float) -> float:
    """d_e = (φ_i − s_e) mod t_i: czas od początku awarii do najbliższego sprawdzenia."""
    return (phase - start) % interval


def analytic_delay(targets: Sequence[Target], intervals: dict[str, int]) -> float:
    total_weight = sum(target.weight for target in targets)
    return sum(target.weight * intervals[target.name] for target in targets) / (2 * total_weight)


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else math.nan


def simulate(replication: Replication, intervals: dict[str, int], budget_per_minute: float) -> Metrics:
    weights = {target.name: target.weight for target in replication.targets}
    all_weight = missed_weight = penalty_sum = total_delay = 0.0
    long_weight = long_sum = 0.0
    critical_delays = []
    for outage in replication.outages:
        weight = weights[outage.target]
        interval = intervals[outage.target]
        delay = detection_delay(outage.start, replication.phases[outage.target] * interval, interval)
        detected = delay < outage.length
        capped = min(delay, outage.length)
        all_weight += weight
        penalty_sum += weight * capped
        total_delay += capped
        if not detected:
            missed_weight += weight
        if outage.length >= LONG_OUTAGE_S:
            if not detected:
                raise EvaluationError(f"niewykryta długa awaria celu {outage.target} (t = {interval} s)")
            long_weight += weight
            long_sum += weight * delay
            if weight > CRITICAL_WEIGHT:
                critical_delays.append(delay)
    return Metrics(
        d_w=_ratio(long_sum, long_weight),
        d_w_an=analytic_delay(replication.targets, intervals),
        m_w=_ratio(missed_weight, all_weight),
        d_w_penalty=_ratio(penalty_sum, all_weight),
        d_crit=statistics.fmean(critical_delays) if critical_delays else math.nan,
        total_delay_s=total_delay,
        utilization=sum(60 / t for t in intervals.values()) / budget_per_minute,
    )


# --- Przebieg eksperymentu (sekcja 6) ---


@dataclass(frozen=True)
class ReplicationResult:
    seed: int
    budget: float
    statuses: dict[str, str]
    """Status każdej metody; dla R "nie dotyczy", gdy metoda nie spełnia ograniczeń."""
    metrics: dict[str, Metrics]
    """Metryki metod, które wchodzą do porównań w tym powtórzeniu."""
    solver_time_s: float


@dataclass(frozen=True)
class ConfigurationResult:
    scenario: str
    alpha: Fraction
    replications: tuple[ReplicationResult, ...]


def default_solver(time_limit_s: float = SOLVER_TIME_LIMIT_S) -> SolverFn:
    """Solver w trybie deterministycznym (interleave_search), żeby ziarna odtwarzały wyniki S."""
    return lambda targets, budget: optimize(targets, budget, time_limit_s=time_limit_s, interleave_search=True)


def run_replication(scenario: str, alpha: Fraction, seed: int, solver: SolverFn | None = None) -> ReplicationResult:
    solver = solver or default_solver()
    replication = make_replication(scenario, seed)
    targets = list(replication.targets)
    budget = budget_for(targets, alpha)

    started = time.perf_counter()
    solutions: dict[str, Solution | None] = {"S": solver(targets, budget)}
    solver_time = time.perf_counter() - started
    solutions["H"] = heuristic(targets, budget)
    solutions["H0"] = heuristic_h0(targets, budget)
    solutions["R"] = equal_intervals(targets, budget)

    statuses = {}
    metrics = {}
    for method in METHODS:
        solution = solutions[method]
        statuses[method] = NOT_APPLICABLE if solution is None else solution.status
        if solution is None or not solution.is_feasible:
            continue
        if method == "S" and solution.status not in COMPARED_SOLVER_STATUSES:
            continue
        check_assignment(targets, solution.intervals, budget)
        metrics[method] = simulate(replication, solution.intervals, budget)
    if "H" not in metrics or "H0" not in metrics:
        raise EvaluationError(f"heurystyka bez rozwiązania przy budżecie z przedziału wykonalności ({seed})")
    return ReplicationResult(seed, budget, statuses, metrics, solver_time)


def run_configuration(
    scenario: str, alpha: Fraction, replications: int = REPLICATIONS, solver: SolverFn | None = None
) -> ConfigurationResult:
    results = []
    for r in range(replications):
        result = run_replication(scenario, alpha, seed_for(r), solver)
        log.info(
            "scenariusz %s, alfa = %s, ziarno %d: B = %.4g/min, S %s (%.2f s), R %s",
            scenario, float(alpha), result.seed, result.budget,
            result.statuses["S"], result.solver_time_s, result.statuses["R"],
        )
        results.append(result)
    return ConfigurationResult(scenario, alpha, tuple(results))


# --- Statystyka ---


def _t_two_sided_mass(t: float, df: int) -> float:
    """P(|T| < t) dla rozkładu t-Studenta o df stopniach swobody (Abramowitz i Stegun, 26.7.3–4)."""
    theta = math.atan(t / math.sqrt(df))
    s, c2 = math.sin(theta), math.cos(theta) ** 2
    if df % 2 == 0:
        term = total = 1.0
        for k in range(df // 2 - 1):
            term *= (2 * k + 1) / (2 * k + 2) * c2
            total += term
        return s * total
    total = 0.0
    if df > 1:
        term = total = math.cos(theta)
        for k in range(1, (df - 1) // 2):
            term *= (2 * k) / (2 * k + 1) * c2
            total += term
    return 2 / math.pi * (theta + s * total)


def t_quantile(probability: float, df: int) -> float:
    """Kwantyl rzędu probability (0,5 < p < 1) rozkładu t-Studenta, liczony bisekcją."""
    if not 0.5 < probability < 1 or df < 1:
        raise ValueError("wymagane 0,5 < p < 1 i df >= 1")
    mass = 2 * probability - 1
    lo, hi = 0.0, 1.0
    while _t_two_sided_mass(hi, df) < mass:
        lo, hi = hi, hi * 2
    for _ in range(200):
        mid = (lo + hi) / 2
        if _t_two_sided_mass(mid, df) < mass:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@dataclass(frozen=True)
class Summary:
    n: int
    mean: float
    sd: float
    minimum: float
    maximum: float
    ci_low: float
    ci_high: float


def summarize(values: Sequence[float], confidence: float = CONFIDENCE) -> Summary:
    """Średnia, odchylenie standardowe (n − 1), min, max i przedział ufności średniej (t-Student)."""
    n = len(values)
    if n == 0:
        return Summary(0, *([math.nan] * 6))
    mean = statistics.fmean(values)
    if n < 2:
        return Summary(n, mean, math.nan, values[0], values[0], math.nan, math.nan)
    sd = statistics.stdev(values)
    half = t_quantile((1 + confidence) / 2, n - 1) * sd / math.sqrt(n)
    return Summary(n, mean, sd, min(values), max(values), mean - half, mean + half)


@dataclass(frozen=True)
class Comparison:
    label: str
    baseline: str
    """Metoda X (odniesienie): różnica to (X − Y) / X, czyli względna poprawa Y nad X."""
    improved: str
    hypothesis: str | None


COMPARISONS = (
    Comparison("S względem H", "H", "S", "H1"),
    Comparison("S względem R", "R", "S", "H2"),
    Comparison("S względem H₀", "H0", "S", None),
    Comparison("H względem H₀ (dopełnienie)", "H0", "H", None),
)


def paired_differences(
    replications: Sequence[ReplicationResult], baseline: str, improved: str, attribute: str = "d_w"
) -> tuple[list[float], list[float]]:
    """Różnice w parach (względne, bezwzględne w sekundach) po powtórzeniach z obiema metodami."""
    relative, absolute = [], []
    for result in replications:
        if baseline in result.metrics and improved in result.metrics:
            x = getattr(result.metrics[baseline], attribute)
            y = getattr(result.metrics[improved], attribute)
            relative.append((x - y) / x)
            absolute.append(x - y)
    return relative, absolute


VERDICT_CONFIRMED = "potwierdzona"
VERDICT_NO_ADVANTAGE = "brak praktycznej przewagi"
VERDICT_INCONCLUSIVE = "nierozstrzygający"
VERDICT_NO_DATA = "brak danych"


def verdict(relative: Summary, absolute: Summary, delta_rel: float = DELTA_REL, delta_abs: float = DELTA_ABS_S) -> str:
    """Decyzja wg sekcji 7 dla progu łączonego: poprawa istotna, gdy >= δ względnie i >= 1 s.

    Potwierdzona, gdy oba przedziały ufności leżą w całości powyżej swoich progów. Brak przewagi,
    gdy którykolwiek leży w całości poniżej progu (wtedy łączny warunek nie może być spełniony).
    """
    if relative.n < 2 or math.isnan(relative.ci_low):
        return VERDICT_NO_DATA
    if relative.ci_low > delta_rel and absolute.ci_low > delta_abs:
        return VERDICT_CONFIRMED
    if relative.ci_high < delta_rel or absolute.ci_high < delta_abs:
        return VERDICT_NO_ADVANTAGE
    return VERDICT_INCONCLUSIVE


# --- Raport ---


def _num(value: float, digits: int = 2) -> str:
    if value is None or math.isnan(value):
        return "—"
    return f"{value:.{digits}f}".replace(".", ",")


def _pct(value: float, digits: int = 2) -> str:
    return "—" if math.isnan(value) else f"{_num(100 * value, digits)}%"


def _mean_sd(values: Sequence[float], digits: int = 2, scale: float = 1.0) -> str:
    values = [v * scale for v in values if not math.isnan(v)]
    if not values:
        return "—"
    if len(values) < 2:
        return _num(values[0], digits)
    return f"{_num(statistics.fmean(values), digits)} ± {_num(statistics.stdev(values), digits)}"


def _ortools_version() -> str:
    try:
        return version("ortools")
    except PackageNotFoundError:
        return "nieznana"


def _config_title(result: ConfigurationResult) -> str:
    budget = result.replications[0].budget
    return (
        f"Scenariusz {result.scenario}, budżet {BUDGET_LABELS.get(result.alpha, '')} "
        f"(α = {_num(float(result.alpha))}, B = {_num(budget)}/min)"
    )


def _hypothesis_verdict(result: ConfigurationResult, comparison: Comparison) -> str:
    relative, absolute = paired_differences(result.replications, comparison.baseline, comparison.improved)
    return verdict(summarize(relative), summarize(absolute))


def _render_configuration(result: ConfigurationResult) -> list[str]:
    reps = result.replications
    lines = [f"## {_config_title(result)}", ""]

    statuses = Counter(r.statuses["S"] for r in reps)
    excluded = sum(n for status, n in statuses.items() if status not in COMPARED_SOLVER_STATUSES)
    times = [r.solver_time_s for r in reps]
    lines += [
        f"Solver: OPTIMAL {statuses.get('OPTIMAL', 0)}, FEASIBLE (limit czasu) {statuses.get('FEASIBLE', 0)}, "
        f"wyłączone z porównań {excluded}"
        + (f" ({', '.join(f'{s}: {n}' for s, n in statuses.items() if s not in COMPARED_SOLVER_STATUSES)})"
           if excluded else "")
        + f". Czas rozwiązania: średnio {_num(statistics.fmean(times), 3)} s, maks. {_num(max(times), 3)} s.",
        "",
        "### Metryki (średnia ± odchylenie standardowe po powtórzeniach)",
        "",
        "| Metoda | n | `D_w` [s] | `D_w^an` [s] | `M_w` | `D_w^kara` [s] | `D_kryt` [s] | Σ opóźnień [h] | `U` |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for method in METHODS:
        values = [r.metrics[method] for r in reps if method in r.metrics]
        if not values:
            lines.append(f"| {METHOD_LABELS[method]} | 0 | {NOT_APPLICABLE} |  |  |  |  |  |  |")
            continue
        cells = [
            _mean_sd([m.d_w for m in values]),
            _mean_sd([m.d_w_an for m in values]),
            _mean_sd([m.m_w for m in values], scale=100) + "%",
            _mean_sd([m.d_w_penalty for m in values]),
            _mean_sd([m.d_crit for m in values]),
            _mean_sd([m.total_delay_s for m in values], scale=1 / 3600),
            _mean_sd([m.utilization for m in values], digits=1, scale=100) + "%",
        ]
        lines.append(f"| {METHOD_LABELS[method]} | {len(values)} | " + " | ".join(cells) + " |")

    lines += [
        "",
        "### Różnice w parach",
        "",
        (
            "Różnica względna `(D_w^X − D_w^Y) / D_w^X` (poprawa Y nad X) i bezwzględna `D_w^X − D_w^Y` "
            f"w sekundach. Przedziały ufności {int(CONFIDENCE * 100)}% dla średniej (t-Student)."
        ),
        "",
        "| Porównanie | `D_w` | n | średnia | odch. std. | min | max | PU średniej | średnia [s] | PU średniej [s] | Werdykt |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for comparison in COMPARISONS:
        for attribute, label in (("d_w", "symulacja"), ("d_w_an", "analityczna")):
            relative, absolute = paired_differences(reps, comparison.baseline, comparison.improved, attribute)
            if not relative:
                lines.append(f"| {comparison.label} | {label} | 0 | {NOT_APPLICABLE} |  |  |  |  |  |  |  |")
                continue
            rel, ab = summarize(relative), summarize(absolute)
            decision = (
                f"{comparison.hypothesis}: {verdict(rel, ab)}"
                if comparison.hypothesis and attribute == "d_w" else "—"
            )
            lines.append(
                f"| {comparison.label} | {label} | {rel.n} | {_pct(rel.mean)} | {_pct(rel.sd)} | "
                f"{_pct(rel.minimum)} | {_pct(rel.maximum)} | [{_pct(rel.ci_low)}; {_pct(rel.ci_high)}] | "
                f"{_num(ab.mean)} | [{_num(ab.ci_low)}; {_num(ab.ci_high)}] | {decision} |"
            )
    lines.append("")
    return lines


def render_report(results: Sequence[ConfigurationResult], replications: int, time_limit_s: float) -> str:
    seeds = [seed_for(r) for r in range(replications)]
    scenario_b = [
        f"{_num(float(share) * 100, 0)}% celów: {{{', '.join(map(str, intervals))}}}"
        for share, intervals in SCENARIO_B_CLASSES
    ]
    lines = [
        "# Wyniki ewaluacji optymalizatora",
        "",
        (
            "Raport wygenerowany przez `python -m optimizer.evaluation` zgodnie z "
            "[planem ewaluacji](plan_ewaluacji.md). "
            "Wyniki dotyczą modelu offline (sekcja 1 planu), nie całego systemu."
        ),
        "",
        (
            f"Ocena adekwatności modelu i wnioski: [{CONCLUSIONS_FILE}]({CONCLUSIONS_FILE}) "
            "(plik pisany ręcznie, nie jest nadpisywany przez ten skrypt)."
        ),
        "",
        "## Parametry",
        "",
        f"- Data: {date.today().isoformat()}, Python {platform.python_version()}, ortools {_ortools_version()}.",
        f"- Powtórzenia: {replications} na konfigurację, ziarna {seeds[0]}–{seeds[-1]}.",
        (
            f"- Cele: n = {N_TARGETS}, wagi jednostajnie z {{{WEIGHTS[0]}, …, {WEIGHTS[-1]}}}, "
            f"krytyczne: waga > {CRITICAL_WEIGHT}. Interwały `T` = {{{', '.join(map(str, INTERVALS))}}} s."
        ),
        "- Scenariusz B: " + "; ".join(scenario_b) + ".",
        (
            f"- Awarie: działanie ~ Exp(średnia {MEAN_UPTIME_S / 3600:g} h), "
            f"awaria ~ LogN(mediana {DOWNTIME_MEDIAN_S:g} s, σ = {_num(DOWNTIME_SIGMA, 1)}) "
            f"obcięty do [{DOWNTIME_MIN_S:g} s, {DOWNTIME_MAX_S / 3600:g} h], "
            f"horyzont {HORIZON_S / 86400:g} dni. `D_w` liczone po awariach ≥ {LONG_OUTAGE_S:g} s."
        ),
        (
            f"- Solver: `optimize(..., interleave_search=True)` (tryb deterministyczny, "
            f"{INTERLEAVE_WORKERS} wątków), limit czasu {time_limit_s:g} s."
        ),
        (
            f"- Próg praktycznej istotności: {_num(DELTA_REL * 100, 0)}% i {_num(DELTA_ABS_S, 0)} s "
            f"jednocześnie (oba warunki weryfikowane na {int(CONFIDENCE * 100)}% przedziale ufności "
            "średniej różnicy)."
        ),
        "",
        "Doprecyzowania planu przyjęte w implementacji:",
        "",
        "- w scenariuszu B liczności klas są stałe (60/30/10), losowane jest przypisanie klas do celów,",
        "- obcięcie rozkładu długości awarii przez ponowne losowanie wartości spoza przedziału,",
        "- każdy cel zaczyna horyzont w stanie „działa”; liczą się awarie rozpoczęte przed końcem horyzontu,",
        "- wagi i awarie zależą tylko od ziarna, więc scenariusze A i B w tym samym powtórzeniu mają te same wagi i awarie.",
        "",
        "## Podsumowanie hipotez",
        "",
        "Werdykt na podstawie `D_w` z symulacji, osobno dla każdej konfiguracji (sekcja 7 planu).",
        "",
        "| Konfiguracja | H1: S względem H | H2: S względem R |",
        "|---|---|---|",
    ]
    for result in results:
        cells = []
        for comparison in COMPARISONS:
            if comparison.hypothesis is None:
                continue
            relative, _ = paired_differences(result.replications, comparison.baseline, comparison.improved)
            cells.append(_hypothesis_verdict(result, comparison) if relative else NOT_APPLICABLE)
        lines.append(f"| {_config_title(result)} | " + " | ".join(cells) + " |")
    lines.append("")
    for result in results:
        lines += _render_configuration(result)
    return "\n".join(lines) + "\n"


def run_all(replications: int = REPLICATIONS, time_limit_s: float = SOLVER_TIME_LIMIT_S) -> list[ConfigurationResult]:
    solver = default_solver(time_limit_s)
    return [
        run_configuration(scenario, alpha, replications, solver)
        for scenario in SCENARIOS
        for alpha in ALPHAS
    ]


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Ewaluacja offline optymalizatora.")
    parser.add_argument("--reps", type=int, default=REPLICATIONS, help="liczba powtórzeń na konfigurację")
    parser.add_argument("--time-limit", type=float, default=SOLVER_TIME_LIMIT_S, help="limit czasu solvera [s]")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="plik raportu")
    args = parser.parse_args(argv)
    if args.reps < 1:
        parser.error("--reps musi być dodatnie")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log.info("ortools %s, Python %s, powtórzenia %d", _ortools_version(), platform.python_version(), args.reps)
    results = run_all(args.reps, args.time_limit)
    args.output.write_text(render_report(results, args.reps, args.time_limit), encoding="utf-8")
    log.info("zapisano %s", _display_path(args.output))


def _display_path(path: Path) -> str:
    """Ścieżka względem bieżącego katalogu, jeśli się da (log nie zawiera katalogu domowego)."""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path)


if __name__ == "__main__":
    main()
