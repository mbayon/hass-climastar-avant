"""Temporary ownership of a manual temperature target and recovery measurements."""

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import ClimastarError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


def comfort_target(heater):
    """Only Celsius Comfort profiles have a verified manual conversion."""
    try:
        return float(heater.status["comf_temp"]) if heater.unit == "C" else None
    except (KeyError, ValueError, TypeError):
        return None


class Comfort:
    def __init__(self, entity):
        self.entity = entity
        self.lock = asyncio.Lock()
        self.pending = None
        self.recovery = None

    async def setup(self):
        entity = self.entity
        key = hashlib.sha256(entity.unique_id.encode()).hexdigest()
        self.store = Store(entity.hass, 1, f"{DOMAIN}.comfort.{key}", atomic_writes=True)
        self.pending = await self.store.async_load() or None
        entity.async_on_remove(
            async_track_time_interval(entity.hass, self.tick, timedelta(seconds=30))
        )
        self.observe(dt_util.utcnow())

    @property
    def attributes(self):
        values = {}
        if self.pending:
            if self.pending.get("paused"):
                values["pause_until"] = self.pending["until"]
                values["pause_target"] = self.pending["target"]
            elif self.pending.get("scheduled"):
                values["temporary_target_until"] = self.pending["until"]
                values["temporary_target"] = self.pending["target"]
                values["temporary_target_active"] = self.owns_target()
                if self.watching_auto:
                    values["temporary_target_monitoring"] = True
            else:
                values["boost_until"] = self.pending["until"]
        if self.recovery:
            values["comfort_recovery"] = dict(self.recovery)
        return values

    def observe(self, now):
        """Measure the first observed arrival within half a degree of Comfort."""
        heater = self.entity.heater
        target = comfort_target(heater)
        temp = heater.current_temperature
        if temp is None or heater.target_temperature is None:
            return
        if target is None or heater.target_temperature != target:
            if self.recovery and not self.recovery.get("ended"):
                self.recovery["ended"] = now.isoformat()
            return
        if not self.recovery or self.recovery.get("ended") or self.recovery["target"] != target:
            self.recovery = {"started": now.isoformat(), "initial": temp, "target": target}
        if temp >= target - 0.5 and "minutes" not in self.recovery:
            elapsed = now - datetime.fromisoformat(self.recovery["started"])
            self.recovery["minutes"] = round(elapsed.total_seconds() / 60, 1)

    async def clear(self):
        if self.pending:
            await self.store.async_save({})
            self.pending = None

    @property
    def watching_auto(self):
        """A matching Auto setpoint requires no manual write or release."""
        return bool(self.pending and self.pending.get("watch_auto"))

    async def start(self, minutes):
        async with self.lock:
            entity = self.entity
            heater = entity.heater
            target = comfort_target(heater)
            owned = self.owns_target()
            if ((self.pending and not self.watching_auto and not owned) or not entity.available
                    or (not owned and heater.status.get("mode") != "auto")
                    or heater.status.get("window_open") or heater.status.get("locked")
                    or target is None or not 6 <= target <= entity.max_temp
                    or heater.target_temperature is None or target < heater.target_temperature
                    or minutes not in (30, 60, 120)):
                raise HomeAssistantError("Boost needs Auto, a closed window and a valid Comfort target")
            await self._hold(target, dt_util.utcnow() + timedelta(minutes=minutes), False)

    async def pause(self, minutes):
        """Hold Frost in this room, including during adaptive preheating."""
        async with self.lock:
            entity = self.entity
            heater = entity.heater
            try:
                frost = float(heater.status["ice_temp"])
            except (KeyError, ValueError, TypeError) as err:
                raise HomeAssistantError("Frost temperature unavailable") from err
            if (not entity.available or heater.unit != "C" or heater.status.get("locked")
                    or heater.status.get("window_open") or minutes not in (30, 60, 120)
                    or not 5 <= frost <= min(10, entity.max_temp)
                    or not (frost * 2).is_integer() or heater.target_temperature is None
                    or frost > heater.target_temperature):
                raise HomeAssistantError("Pause needs a valid Frost setting and an unlocked heater with a closed window")
            if self.pending and not self.watching_auto:
                if (self.pending.get("paused") or heater.status.get("mode") != "manual"
                        or heater.target_temperature != self.pending["target"]):
                    raise HomeAssistantError("Check the existing hold before pausing")
            elif heater.status.get("mode") != "auto":
                raise HomeAssistantError("Select Auto before pausing")
            await self._hold(frost, dt_util.utcnow() + timedelta(minutes=minutes), False, paused=True)

    def owns_target(self):
        heater = self.entity.heater
        return bool(self.pending and not self.watching_auto and self.pending.get("scheduled")
                    and heater.status.get("mode") == "manual" and heater.unit == "C"
                    and heater.target_temperature == self.pending["target"])

    async def temporary(self, temperature=None, until=None):
        """Apply an automation-owned hold or release only that hold."""
        async with self.lock:
            entity = self.entity
            heater = entity.heater
            now = dt_util.utcnow()
            if not entity.available or (self.pending and not self.pending.get("scheduled")):
                return
            if temperature is None and until is None:
                if self.pending:
                    await self.reconcile(now, cancel=True)
                    entity.async_write_ha_state()
                return
            if (temperature is None or until is None or until.tzinfo is None
                    or not now < until <= now + timedelta(days=32)
                    or heater.unit != "C" or not 5 <= temperature <= entity.max_temp
                    or not (temperature * 2).is_integer()):
                raise HomeAssistantError("Expected a valid Celsius target and future deadline")
            if heater.status.get("locked") or heater.status.get("window_open"):
                return
            if self.pending and not self.watching_auto:
                if not self.owns_target():
                    return
                if self.pending["target"] == temperature:
                    remaining = datetime.fromisoformat(self.pending["until"])
                    if until < remaining or remaining <= now + timedelta(minutes=15):
                        if abs((until - remaining).total_seconds()) >= 30:
                            await self._save({**self.pending, "until": until.isoformat()})
                    return
            elif heater.status.get("mode") != "auto":
                return
            elif heater.target_temperature == temperature:
                # A command sent before the hourly program update can recall
                # an unrelated saved manual temperature. Wait for divergence.
                if self.watching_auto and self.pending["target"] == temperature:
                    remaining = datetime.fromisoformat(self.pending["until"])
                    if until == remaining or (until > remaining > now + timedelta(minutes=15)):
                        return
                await self._save({"target": temperature, "until": until.isoformat(),
                                  "scheduled": True, "watch_auto": True,
                                  "confirm_by": now.isoformat()})
                return
            await self._hold(temperature, until, True)

    async def _save(self, record):
        await self.store.async_save(record)
        if await self.store.async_load() != record:
            raise HomeAssistantError("Could not save temporary target expiry")
        self.pending = record
        self.entity.async_write_ha_state()

    async def _hold(self, target, until, scheduled, *, paused=False):
        # A request can time out after reaching the device. Arm recovery first.
        now = dt_util.utcnow()
        previous = None if self.watching_auto else self.pending
        record = {"target": target, "until": until.isoformat(), "scheduled": scheduled,
                  "confirm_by": (now + timedelta(seconds=60)).isoformat()}
        if paused:
            record["paused"] = True
        if previous:
            record["prior"] = {k: v for k, v in previous.items() if k != "prior"}
        await self._save(record)
        entity = self.entity
        await entity._runtime.client.async_set_target_temperature(
            entity._gateway_id, entity._address, target, "C"
        )

    async def reconcile(self, now, cancel=False):
        entity = self.entity
        heater = entity.heater
        record = self.pending
        if not record or not entity.available:
            return
        mode = heater.status.get("mode")
        if self.watching_auto:
            until = datetime.fromisoformat(record["until"])
            if (cancel or now >= until or mode != "auto" or heater.unit != "C"
                    or heater.status.get("locked") or heater.status.get("window_open")
                    or record["target"] > entity.max_temp):
                await self.clear()
            elif (heater.target_temperature is not None
                  and heater.target_temperature != record["target"]):
                await self._hold(record["target"], until, True)
            return
        prior = record.get("prior")
        unchanged = (prior and mode == "manual" and heater.target_temperature == prior["target"]
                     and heater.target_temperature != record["target"])
        if (mode == "auto" or unchanged) and now < datetime.fromisoformat(record["confirm_by"]):
            if cancel:
                record = {**record, "until": now.isoformat()}
                await self.store.async_save(record)
                self.pending = record
            return
        if unchanged:
            await self._save(prior)
            record = prior
        elif prior and mode == "manual" and heater.target_temperature == record["target"]:
            record = {k: v for k, v in record.items() if k != "prior"}
            await self._save(record)
        if mode is None or (mode == "manual" and heater.target_temperature is None):
            return
        if (mode != "manual" or heater.unit != "C"
                or heater.target_temperature != record["target"]):
            # Someone changed the setting. Do not undo their choice.
            await self.clear()
            return
        if (cancel or (heater.status.get("window_open") and not record.get("paused"))
                or now >= datetime.fromisoformat(record["until"])):
            if now < datetime.fromisoformat(record["until"]):
                self.pending = {**record, "until": now.isoformat()}
                await self.store.async_save(self.pending)
            # Retain ownership until the cloud reports Auto, retrying on later ticks.
            await entity._runtime.client.async_set_heater_mode(
                entity._gateway_id, entity._address, "auto"
            )

    async def tick(self, now):
        async with self.lock:
            if not self.entity.available:
                return
            before = self.attributes
            self.observe(now)
            try:
                await self.reconcile(now)
            except (ClimastarError, TimeoutError):
                _LOGGER.warning("Unable to reconcile temporary temperature hold, checking in 30 seconds")
            if before != self.attributes:
                self.entity.async_write_ha_state()
