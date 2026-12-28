"""Uruchomienie optymalizatora dla celów z bazy (F8, docs/api.md, „Optymalizator”).

Zbiór J_i celu to wartości z ALLOWED_INTERVALS w jego widełkach min_interval_seconds–
max_interval_seconds, budżet B to check_budget_per_minute z ustawień. Model i solver są
w app/optimizer/ (model z docs/zalozenia.md).

Przy optimizer_enabled backend uruchamia optymalizator sam (run_if_enabled) po zmianach celów
i budżetu. Zastosowany wynik rozkłada też terminy sprawdzeń w czasie (spread_next_checks).
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models.optimizer_run import OptimizerRun
from app.models.target import Target
from app.optimizer.heuristic import heuristic
from app.optimizer.solver import SECONDS_PER_HOUR, optimize
from app.optimizer.solver import Target as ModelTarget
from app.services.settings import get_settings

ALLOWED_INTERVALS = (15, 20, 30, 60, 120, 300, 600)
"""Zbiór T z optimizer/plan_ewaluacji.md i zakres z założeń (15 s – 10 min). Dzielniki 3600 s."""

SOLVER_TIME_LIMIT_S = 5.0
"""Po tym czasie bez rozwiązania używamy heurystyki (cel: 100 celów poniżej 10 s)."""

MODEL_FIELDS = frozenset({"weight", "min_interval_seconds", "max_interval_seconds", "is_active"})
"""Pola celu, od których zależy wynik optymalizatora. Ich zmiana uruchamia go przy optimizer_enabled."""

logger = logging.getLogger("uptime.optimizer")


class OptimizerError(Exception):
    """Brak rozwiązania dopuszczalnego. API zwraca 409, interwały zostają bez zmian."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class EmptyIntervalSetError(OptimizerError):
    """W widełkach celu nie ma żadnego interwału z ALLOWED_INTERVALS."""


class InfeasibleError(OptimizerError):
    """Nawet najdłuższe dopuszczalne interwały przekraczają budżet."""


def interval_set(target: Target) -> tuple[int, ...]:
    """J_i: dozwolone interwały w widełkach celu."""
    return tuple(
        t
        for t in ALLOWED_INTERVALS
        if target.min_interval_seconds <= t <= target.max_interval_seconds
    )


def run_optimizer(db: Session, *, apply: bool) -> OptimizerRun:
    """Dobiera interwały aktywnych celów i zapisuje wynik (przy apply także w celach).

    Przy braku rozwiązania rzuca OptimizerError, zanim cokolwiek zmieni w bazie.
    """
    settings = get_settings(db)
    budget = settings.check_budget_per_minute
    targets = (
        db.query(Target)
        .filter(Target.is_active.is_(True))
        .order_by(Target.created_at, Target.id)
        .all()
    )

    model_targets = []
    for target in targets:
        intervals = interval_set(target)
        if not intervals:
            raise EmptyIntervalSetError(
                f"Cel „{target.name}” nie ma dopuszczalnego interwału w widełkach "
                f"{target.min_interval_seconds}–{target.max_interval_seconds} s "
                f"(dozwolone: {', '.join(map(str, ALLOWED_INTERVALS))} s)"
            )
        # Nazwy celów mogą się powtarzać, więc w modelu kluczem jest id.
        model_targets.append(ModelTarget(str(target.id), target.weight, intervals))

    min_per_hour = sum(SECONDS_PER_HOUR // max(t.intervals) for t in model_targets)
    if min_per_hour > budget * 60:
        raise InfeasibleError(
            "Brak rozwiązania dopuszczalnego: nawet najdłuższe interwały przekraczają budżet "
            f"{budget} sprawdzeń/min. Potrzebny budżet co najmniej "
            f"{math.ceil(min_per_hour / 60)} sprawdzeń/min"
        )

    chosen, method = _solve(model_targets, budget)

    assignments = []
    for target in targets:
        interval = chosen[str(target.id)]
        assignments.append(
            {
                "target_id": str(target.id),
                "target_name": target.name,
                "weight": target.weight,
                "interval_seconds": interval,
                "previous_interval_seconds": target.check_interval_seconds,
            }
        )
        if apply:
            target.check_interval_seconds = interval

    now = datetime.now(UTC)
    if apply:
        spread_next_checks(targets, now)

    run = OptimizerRun(
        run_at=now,
        method=method,
        applied=apply,
        budget_per_minute=budget,
        budget_used=sum(60 / a["interval_seconds"] for a in assignments),
        objective=float(sum(a["weight"] * a["interval_seconds"] for a in assignments)),
        assignments=assignments,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def spread_next_checks(targets: list[Target], now: datetime) -> None:
    """Rozsuwa terminy sprawdzeń, żeby cele nie startowały jednocześnie (docs/api.md, apply).

    Cel i dostaje fazę i/n swojego interwału: termin now + interwał · i/n. Termin nigdy nie
    przesuwa się na później, więc cel czekający na sprawdzenie (np. nowy) zostaje „na teraz”,
    a cel z krótszym interwałem nie czeka do starego, odległego terminu.
    """
    count = len(targets)
    for index, target in enumerate(targets):
        spread = now + timedelta(seconds=target.check_interval_seconds * index / count)
        current = target.next_check_at
        if current is not None and current.tzinfo is None:
            current = current.replace(tzinfo=UTC)  # SQLite w testach zwraca czas bez strefy
        if current is None or spread < current:
            target.next_check_at = spread


def run_if_enabled(db: Session, reason: str) -> OptimizerRun | None:
    """Uruchamia optymalizator z apply, gdy w ustawieniach jest optimizer_enabled.

    Wołane po zapisaniu zmiany celu lub ustawień, więc brak rozwiązania nie cofa tej zmiany:
    interwały zostają bez zmian, a powód trafia do logu backendu.
    """
    if not get_settings(db).optimizer_enabled:
        return None
    try:
        run = run_optimizer(db, apply=True)
    except OptimizerError as exc:
        db.rollback()
        logger.warning("automatyczny optymalizator (%s) bez zmian: %s", reason, exc.detail)
        return None
    logger.info("automatyczny optymalizator (%s): metoda %s", reason, run.method)
    return run


def _solve(model_targets: list[ModelTarget], budget: int) -> tuple[dict[str, int], str]:
    if not model_targets:
        return {}, "solver"
    solution = optimize(model_targets, budget, time_limit_s=SOLVER_TIME_LIMIT_S)
    if solution.is_feasible:
        return solution.intervals, "solver"
    # UNKNOWN: solver nie znalazł rozwiązania w limicie czasu. Budżet sprawdziliśmy wcześniej,
    # więc rozwiązanie istnieje i heurystyka je znajdzie.
    fallback = heuristic(model_targets, budget)
    if not fallback.is_feasible:
        raise InfeasibleError(
            f"Brak rozwiązania dopuszczalnego przy budżecie {budget} sprawdzeń/min"
        )
    return fallback.intervals, "heuristic"


def latest_run(db: Session) -> OptimizerRun | None:
    return db.query(OptimizerRun).order_by(OptimizerRun.run_at.desc()).first()
