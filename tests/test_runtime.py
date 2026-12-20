"""Push snapshot and incremental update tests."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from custom_components.climastar_avant.runtime import ClimastarRuntime


def test_snapshot_and_incremental_update() -> None:
    runtime = ClimastarRuntime(Mock(), Mock())
    snapshot = json.loads((Path(__file__).parent / "fixtures" / "all_data.json").read_text())["data"]
    runtime.async_apply_all_data(snapshot)
    assert set(runtime.gateways) == {"e106b5d318f0819bef", "second-gateway"}
    runtime.async_apply_update("e106b5d318f0819bef", "/htr/2/status", {"stemp": "20.5", "active": True})
    heater = runtime.get_heater("e106b5d318f0819bef", 2)
    assert heater and heater.target_temperature == 20.5 and heater.status["active"] is True


async def test_schedule_write_preserves_other_days_and_accepts_push() -> None:
    client = Mock()
    client.async_update_heater_program = AsyncMock()
    runtime = ClimastarRuntime(client, Mock())
    snapshot = json.loads((Path(__file__).parent / "fixtures" / "all_data.json").read_text())["data"]
    runtime.async_apply_all_data(snapshot)
    runtime.connected = True
    heater = runtime.get_heater("e106b5d318f0819bef", 2)
    assert heater is not None
    heater.prog = {str(day): [0] * 24 for day in range(7)}
    heater.prog["2"][12] = 2
    runtime.set_schedule_selection("e106b5d318f0819bef", 2, day=1, hour=23)

    await runtime.async_set_schedule_mode("e106b5d318f0819bef", 2, 1)
    sent = client.async_update_heater_program.await_args.args[2]
    assert sent["1"][23] == 1
    assert sent["2"][12] == 2

    runtime.async_apply_update(
        "e106b5d318f0819bef", "/htr/2/prog", {"prog": sent}
    )
    assert heater.prog["1"][23] == 1
