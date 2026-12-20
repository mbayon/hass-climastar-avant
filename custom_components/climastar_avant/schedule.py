"""Validation and one-slot updates for the Climastar weekly program."""

from __future__ import annotations

from typing import Any

DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
MODES = ("Frost", "Eco", "Comfort")


def normalized_program(raw: Any) -> dict[str, list[int]] | None:
    """Accept only a complete seven-day, 24-hour vendor program."""
    if not isinstance(raw, dict):
        return None
    if isinstance(raw.get("prog"), dict):
        raw = raw["prog"]
    if {str(key) for key in raw} != {str(day) for day in range(7)}:
        return None
    result: dict[str, list[int]] = {}
    for day in range(7):
        slots = raw.get(str(day), raw.get(day))
        if (
            not isinstance(slots, list)
            or len(slots) != 24
            or any(type(value) is not int or value not in range(3) for value in slots)
        ):
            return None
        result[str(day)] = slots.copy()
    return result


def changed_slot(
    raw: Any, day: int, hour: int, mode: int
) -> dict[str, list[int]]:
    """Build the full write payload while changing exactly one slot."""
    program = normalized_program(raw)
    if program is None:
        raise ValueError("Heater schedule is incomplete; wait for cloud sync")
    if day not in range(7) or hour not in range(24) or mode not in range(3):
        raise ValueError("Invalid schedule day, hour, or mode")
    program[str(day)][hour] = mode
    return program
