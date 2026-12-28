"""Przejścia stanu celu bez bazy danych (F6)."""

import pytest
from app.services.target_state import Transition, next_state


@pytest.mark.parametrize(
    ("status", "ok", "confirmed", "expected"),
    [
        ("unknown", True, False, Transition("up")),
        ("up", True, False, Transition("up")),
        ("down", True, False, Transition("up", "up")),
        ("unknown", False, True, Transition("down", "down")),
        ("up", False, True, Transition("down", "down")),
        ("down", False, True, Transition("down")),
        ("unknown", False, False, Transition("unknown")),
        ("up", False, False, Transition("up")),
        ("down", False, False, Transition("down")),
    ],
)
def test_next_state(status: str, ok: bool, confirmed: bool, expected: Transition) -> None:
    assert next_state(status, ok, confirmed) == expected
