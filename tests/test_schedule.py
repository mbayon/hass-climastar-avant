"""The schedule writer preserves every other hour and rejects partial snapshots."""

from __future__ import annotations

import pytest

from custom_components.climastar_avant.schedule import changed_slot, normalized_program


def test_changes_only_selected_hour_in_full_program() -> None:
    original = {str(day): [0] * 24 for day in range(7)}
    original["2"][12] = 2
    changed = changed_slot(original, day=1, hour=23, mode=1)

    assert changed["1"][23] == 1
    assert changed["2"][12] == 2
    assert original["1"][23] == 0
    assert all(len(slots) == 24 for slots in changed.values())


def test_accepts_wrapped_vendor_program() -> None:
    original = {str(day): [0] * 24 for day in range(7)}
    assert normalized_program({"prog": original}) == original


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"0": [0] * 24},
        {str(day): [0] * 23 for day in range(7)},
        {str(day): [3] * 24 for day in range(7)},
        {str(day): [True] * 24 for day in range(7)},
        {**{str(day): [0] * 24 for day in range(7)}, "new_field": 1},
    ],
)
def test_rejects_incomplete_or_unknown_program(bad: object) -> None:
    assert normalized_program(bad) is None
    with pytest.raises(ValueError):
        changed_slot(bad, day=1, hour=23, mode=1)
