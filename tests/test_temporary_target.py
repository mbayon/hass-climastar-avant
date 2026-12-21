"""Calendar targets share the persisted recovery mechanism with user boosts."""

from datetime import timedelta

from homeassistant.util import dt as dt_util
import pytest

from custom_components.climastar_avant.comfort import Comfort
from test_comfort import room


async def test_eco_and_release(room):
    hold = Comfort(room)
    await hold.setup()
    now = dt_util.utcnow()
    await hold.temporary(17.0, now + timedelta(hours=8))
    assert "boost_until" not in hold.attributes
    room.heater.status.update(mode="manual", stemp="17")
    await hold.temporary(17.0, now + timedelta(hours=8))
    room._runtime.client.async_set_target_temperature.assert_awaited_once()
    after_restart = Comfort(room)
    await after_restart.setup()
    await after_restart.temporary()
    room._runtime.client.async_set_heater_mode.assert_awaited_once()
    room.heater.status.update(mode="auto")
    await after_restart.tick(now + timedelta(minutes=2))
    assert not after_restart.pending


async def test_human_priority(room):
    hold = Comfort(room)
    await hold.setup()
    end = dt_util.utcnow() + timedelta(hours=1)
    room.heater.status["mode"] = "manual"
    await hold.temporary(17.0, end)
    assert not hold.pending
    room.heater.status["mode"] = "auto"
    await hold.temporary(17.0, end)
    room.heater.status.update(mode="manual", stemp="17")
    await hold.start(30)
    room.heater.status["stemp"] = "22"
    await hold.temporary(17.0, end)
    await hold.temporary()
    assert "boost_until" in hold.attributes
    room._runtime.client.async_set_heater_mode.assert_not_awaited()


async def test_failed_replacement_preserves_expiry(room):
    hold = Comfort(room)
    await hold.setup()
    end = dt_util.utcnow() + timedelta(hours=1)
    await hold.temporary(17.0, end)
    room.heater.status.update(mode="manual", stemp="17")
    room._runtime.client.async_set_target_temperature.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        await hold.temporary(22.0, end)
    await hold.tick(end + timedelta(minutes=1))
    room._runtime.client.async_set_heater_mode.assert_awaited_once()
