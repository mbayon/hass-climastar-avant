"""Temporary ownership of a manual Comfort target and recovery measurements."""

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

    async def start(self, minutes):
        async with self.lock:
            entity = self.entity
            heater = entity.heater
            target = comfort_target(heater)
            if (self.pending or not entity.available or heater.status.get("mode") != "auto"
                    or heater.status.get("window_open") or heater.status.get("locked")
                    or target is None or not 6 <= target <= entity.max_temp
                    or heater.target_temperature is None or target < heater.target_temperature
                    or minutes not in (30, 60, 120)):
                raise HomeAssistantError("Boost needs Auto, a closed window and a valid Comfort target")
            now = dt_util.utcnow()
            record = {"target": target, "until": (now + timedelta(minutes=minutes)).isoformat(),
                      "confirm_by": (now + timedelta(seconds=60)).isoformat()}
            # A request can time out after reaching the device. Arm recovery first.
            await self.store.async_save(record)
            if await self.store.async_load() != record:
                raise HomeAssistantError("Could not save boost expiry")
            self.pending = record
            entity.async_write_ha_state()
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
        if mode == "auto" and now < datetime.fromisoformat(record["confirm_by"]):
            if cancel:
                record = {**record, "until": now.isoformat()}
                await self.store.async_save(record)
                self.pending = record
            return
        if mode is None or (mode == "manual" and heater.target_temperature is None):
            return
        if (mode != "manual" or heater.unit != "C"
                or heater.target_temperature != record["target"]):
            # Someone changed the setting. Do not undo their choice.
            await self.clear()
            return
        if cancel or heater.status.get("window_open") or now >= datetime.fromisoformat(record["until"]):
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
                _LOGGER.warning("Unable to end Comfort boost, retrying in 30 seconds")
            if before != self.attributes:
                self.entity.async_write_ha_state()
