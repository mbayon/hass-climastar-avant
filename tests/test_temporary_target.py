"""Calendar targets share the persisted recovery mechanism with user boosts."""

from datetime import timedelta

from homeassistant.util import dt as dt_util
import pytest

from custom_components.climastar_avant.comfort import Comfort
from test_comfort import room


async def test_eco_and_release(room):
    room.heater.status["stemp"] = "21"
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
    room.heater.status["stemp"] = "21"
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
    room.heater.status["stemp"] = "21"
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


@pytest.mark.parametrize("scheduled", ["21.5", "21"])
async def test_auto_at_hour_boundary(room, scheduled):
    """Previous Eco target still reported when the holiday calendar fires."""
    hold = Comfort(room)
    await hold.setup()
    client = room._runtime.client
    now = dt_util.utcnow()
    end = now + timedelta(minutes=30)
    await hold.temporary(17, end)
    assert hold.attributes["temporary_target_monitoring"]
    assert not hold.attributes["temporary_target_active"]
    await hold.tick(now + timedelta(seconds=1))
    client.async_set_target_temperature.assert_not_awaited()

    restored = Comfort(room)
    await restored.setup()
    room.heater.status.update(stemp=scheduled)
    await restored.tick(now + timedelta(seconds=31))
    assert "temporary_target_monitoring" not in restored.attributes
    client.async_set_target_temperature.assert_awaited_once()
    assert client.async_set_target_temperature.await_args.args[-2:] == (17, "C")
    room.heater.status.update(mode="manual", stemp="17")
    await restored.tick(now + timedelta(minutes=2))
    assert restored.attributes["temporary_target_active"]
    room.heater.status.update(stemp="20")
    assert not restored.attributes["temporary_target_active"]
    room.heater.status.update(stemp="17")
    await restored.tick(end)
    client.async_set_heater_mode.assert_awaited_once()


@pytest.mark.parametrize("event", ["release", "expiry", "manual", "lock", "window"])
async def test_unwritten_auto_target_never_releases_manual(room, event):
    hold = Comfort(room)
    await hold.setup()
    now = dt_util.utcnow()
    await hold.temporary(17, now + timedelta(minutes=30))
    if event == "release":
        await hold.temporary()
    elif event == "manual":
        room.heater.status.update(mode="manual", stemp="17")
    elif event == "lock":
        room.heater.status.update(locked=True, stemp="21")
    elif event == "window":
        room.heater.status.update(window_open=True, stemp="21")
    elif event == "expiry":
        room.heater.status.update(stemp="21")
        now += timedelta(minutes=31)
    await hold.tick(now)
    assert not hold.pending
    room._runtime.client.async_set_heater_mode.assert_not_awaited()
    room._runtime.client.async_set_target_temperature.assert_not_awaited()


@pytest.mark.parametrize("action", ["pause", "start"])
async def test_user_can_replace_monitored_target(room, action):
    hold = Comfort(room)
    await hold.setup()
    room.heater.status.update(ice_temp="5")
    await hold.temporary(17, dt_util.utcnow() + timedelta(minutes=30))
    await getattr(hold, action)(30)
    assert not hold.watching_auto and "prior" not in hold.pending
    room._runtime.client.async_set_target_temperature.assert_awaited_once()


async def test_calendar_replaces_or_shortens_watch(room):
    hold = Comfort(room)
    await hold.setup()
    now = dt_util.utcnow()
    await hold.temporary(17, now + timedelta(minutes=30))
    shorter = now + timedelta(minutes=10)
    await hold.temporary(17, shorter)
    assert hold.attributes["temporary_target_until"] == shorter.isoformat()
    await hold.temporary(21.5, now + timedelta(minutes=30))
    assert not hold.watching_auto
    assert "prior" not in hold.pending
    assert hold.attributes["temporary_target"] == 21.5
    room._runtime.client.async_set_target_temperature.assert_awaited_once()


async def test_reconnect_after_watch_deadline(room):
    hold = Comfort(room)
    await hold.setup()
    now = dt_util.utcnow()
    await hold.temporary(17, now + timedelta(minutes=30))
    room.available = False
    room.heater.status.update(stemp="21")
    await hold.tick(now + timedelta(minutes=10))
    room.available = True
    await hold.tick(now + timedelta(minutes=31))
    assert not hold.pending
    room._runtime.client.async_set_target_temperature.assert_not_awaited()
