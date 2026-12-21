"""Simulate timed overrides without sending heater commands."""
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.climastar_avant import comfort
from custom_components.climastar_avant.models import Heater


@pytest.fixture
def room(monkeypatch):
    entity = Mock(unique_id="room", available=True, max_temp=30)
    entity.heater = Heater("gw", 1, "Room", status={
        "mode": "auto", "comf_temp": "22", "mtemp": "18", "stemp": "17"
    })
    entity._runtime.client = AsyncMock()
    store = AsyncMock()
    store.async_load.return_value = None

    async def save(data):
        store.async_load.return_value = data

    store.async_save.side_effect = save
    monkeypatch.setattr(comfort, "Store", Mock(return_value=store))
    monkeypatch.setattr(comfort, "async_track_time_interval", Mock())
    return entity


@pytest.mark.parametrize("minutes", [30, 60, 120])
async def test_restart_expiry_and_retry(room, minutes):
    boost = comfort.Comfort(room)
    await boost.setup()
    await boost.start(minutes)
    room._runtime.client.async_set_target_temperature.assert_awaited_once()
    room.heater.status.update(mode="manual", stemp="22")
    restarted = comfort.Comfort(room)
    await restarted.setup()
    now = dt_util.utcnow()
    resume = room._runtime.client.async_set_heater_mode
    await restarted.tick(now + timedelta(minutes=minutes-1))
    resume.assert_not_awaited()
    room.available = False
    await restarted.tick(now + timedelta(minutes=minutes))
    resume.assert_not_awaited()
    room.available = True
    resume.side_effect = [TimeoutError, None]
    await restarted.tick(now + timedelta(minutes=minutes+1))
    await restarted.tick(now + timedelta(minutes=minutes+2))
    assert resume.await_count == 2 and resume.await_args.args[-1] == "auto"
    room.heater.status.update(mode="auto", stemp="17")
    await restarted.tick(now + timedelta(minutes=minutes+3))
    assert not restarted.pending


async def test_manual_override_and_guards(room):
    boost = comfort.Comfort(room)
    await boost.setup()
    for key, value in [("mode", "manual"), ("window_open", True),
                       ("locked", True), ("comf_temp", 31), ("units", "F")]:
        original = room.heater.status.copy()
        room.heater.status[key] = value
        with pytest.raises(HomeAssistantError):
            await boost.start(30)
        room.heater.status = original
    await boost.start(60)
    with pytest.raises(HomeAssistantError):
        await boost.start(30)
    room.heater.status.update(mode="manual", stemp="20")
    await boost.tick(dt_util.utcnow() + timedelta(hours=2))
    assert not boost.pending
    room._runtime.client.async_set_heater_mode.assert_not_awaited()


async def test_recovery_and_cancel(room):
    boost = comfort.Comfort(room)
    await boost.setup()
    await boost.start(60)
    now = dt_util.utcnow()
    room.heater.status.update(mode="manual", stemp="22")
    await boost.tick(now)
    room.heater.status.update(mtemp="21.5")
    await boost.tick(now + timedelta(minutes=23))
    assert boost.attributes["comfort_recovery"]["minutes"] == 23
    await boost.reconcile(now + timedelta(minutes=24), cancel=True)
    room._runtime.client.async_set_heater_mode.assert_awaited_once()


async def test_storage_failure_prevents_manual_hold(room):
    boost = comfort.Comfort(room)
    await boost.setup()
    boost.store.async_save.side_effect = None
    with pytest.raises(HomeAssistantError):
        await boost.start(30)
    room._runtime.client.async_set_target_temperature.assert_not_awaited()


@pytest.mark.parametrize("minutes", [30, 60, 120])
async def test_pause_survives_restart_and_calendar(room, minutes):
    room.heater.status.update(ice_temp="5.5")
    hold = comfort.Comfort(room)
    await hold.setup()
    await hold.pause(minutes)
    client = room._runtime.client
    assert client.async_set_target_temperature.await_args.args[-2:] == (5.5, "C")
    assert "boost_until" not in hold.attributes
    room.heater.status.update(mode="manual", stemp="5.5")
    restored = comfort.Comfort(room)
    await restored.setup()
    assert restored.attributes["pause_target"] == 5.5
    await restored.temporary(22, dt_util.utcnow() + timedelta(hours=1))
    await restored.temporary()
    client.async_set_target_temperature.assert_awaited_once()
    client.async_set_heater_mode.assert_not_awaited()
    await restored.tick(dt_util.utcnow() + timedelta(minutes=minutes))
    assert client.async_set_heater_mode.await_args.args[-1] == "auto"
    room.heater.status.update(mode="auto")
    await restored.tick(dt_util.utcnow() + timedelta(minutes=minutes+1))
    assert "pause_until" not in restored.attributes


@pytest.mark.parametrize("scheduled", [False, True])
async def test_pause_replaces_owned_hold_and_resumes_early(room, scheduled):
    from custom_components.climastar_avant.climate import ClimastarClimate
    room.heater.status.update(ice_temp="5")
    hold = room.comfort = comfort.Comfort(room)
    await hold.setup()
    if scheduled:
        await hold.temporary(22, dt_util.utcnow() + timedelta(hours=1))
    else:
        await hold.start(30)
    room.heater.status.update(mode="manual", stemp="22")
    await hold.pause(60)
    room.heater.status.update(stemp="5")
    await ClimastarClimate._end_hold(room, "boost_until")
    room._runtime.client.async_set_heater_mode.assert_not_awaited()
    await ClimastarClimate._end_hold(room, "pause_until")
    room._runtime.client.async_set_heater_mode.assert_awaited_once()


async def test_pause_respects_manual(room):
    hold = comfort.Comfort(room)
    await hold.setup()
    with pytest.raises(HomeAssistantError):
        await hold.pause(60)
    room.heater.status.update(ice_temp="5", mode="manual")
    with pytest.raises(HomeAssistantError):
        await hold.pause(60)
    room.heater.status.update(mode="auto")
    await hold.pause(60)
    room.heater.status.update(mode="manual", stemp="19")
    await hold.tick(dt_util.utcnow() + timedelta(hours=2))
    assert not hold.pending
    room._runtime.client.async_set_heater_mode.assert_not_awaited()
