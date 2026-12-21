"""Small, useful diagnostic sensors for Climastar heaters."""

from __future__ import annotations

import hashlib
import logging
from datetime import timedelta

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ClimastarHeaterEntity
from .runtime import ClimastarRuntime

_LOGGER = logging.getLogger(__name__)
SCAN_INTERVAL = timedelta(hours=1)

DESCRIPTIONS = (
    SensorEntityDescription(
        key="energy_consumption",
        translation_key="energy_consumption",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SensorEntityDescription(key="pcb_temperature", translation_key="pcb_temperature", device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement=UnitOfTemperature.CELSIUS, entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="rated_power", translation_key="rated_power", device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.WATT, entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="duty", state_class=SensorStateClass.MEASUREMENT, translation_key="duty", native_unit_of_measurement="%", entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="error_code", translation_key="error_code", entity_category=EntityCategory.DIAGNOSTIC),
)

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[ClimastarRuntime], async_add_entities: AddEntitiesCallback) -> None:
    runtime = entry.runtime_data
    from .planner import HeatingPlan
    async_add_entities([HeatingPlan(entry.entry_id)])
    added: set[tuple[str, int, str]] = set()
    def discover() -> None:
        new = []
        for gateway in runtime.gateways.values():
            for heater in gateway.heaters.values():
                for description in DESCRIPTIONS:
                    key = (gateway.device_id, heater.address, description.key)
                    if key in added:
                        continue
                    sensor = ClimastarSensor(runtime, gateway.device_id, heater.address, description)
                    if sensor.should_poll:
                        sensor.prepare_meter(hass)
                    added.add(key)
                    new.append(sensor)
        if new:
            async_add_entities([e for e in new if not e.should_poll])
            async_add_entities([e for e in new if e.should_poll], True)
    runtime.add_listener(discover); discover()

class ClimastarSensor(ClimastarHeaterEntity, SensorEntity):
    def __init__(self, runtime: ClimastarRuntime, gateway_id: str, address: int, description: SensorEntityDescription) -> None:
        self.entity_description = description; self._key = description.key
        self._energy_kwh: float | None = None
        super().__init__(runtime, gateway_id, address)

    def prepare_meter(self, hass: HomeAssistant) -> None:
        """Check registration before HA creates an entry for a new heater."""
        uid = self._attr_unique_id
        self._existing = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, uid) is not None
        key = hashlib.sha256(uid.encode()).hexdigest()
        self._store = Store(hass, 1, f"{DOMAIN}.energy.{key}", atomic_writes=True)
        self._checkpoint: dict[str, int] | None = None

    async def _record_sample(self, timestamp: int, wh: int) -> None:
        """Keep the original statistic and count subsequent Wh at full scale."""
        previous = self._checkpoint
        if previous is None:
            previous = await self._store.async_load()
        if previous is None:
            # Legacy sensors published Wh / 10000 kWh. Keep that starting
            # value exactly, including its fractional Wh, across upgrades.
            tenths = wh if self._existing else wh * 10
        elif timestamp <= previous["timestamp"]:
            self._energy_kwh = previous["tenths"] / 10_000
            return
        else:
            delta = wh - previous["wh"]
            # A hardware reset starts a new counter cycle.
            tenths = previous["tenths"] + 10 * (delta if delta >= 0 else wh)
        checkpoint = {"timestamp": timestamp, "wh": wh, "tenths": tenths}
        # Persist before publishing so a restart cannot repeat the cutover.
        await self._store.async_save(checkpoint)
        self._checkpoint = checkpoint
        self._energy_kwh = tenths / 10_000

    @property
    def should_poll(self) -> bool:
        """Only the cloud energy-history endpoint needs periodic polling."""
        return self._key == "energy_consumption"

    async def async_update(self) -> None:
        """Refresh the vendor's cumulative energy measurement."""
        if self._key != "energy_consumption":
            return
        try:
            sample = await self._runtime.client.async_get_heater_energy_sample(
                self._gateway_id, self._address
            )
        except Exception as err:  # Keep the last valid total during a cloud outage.
            _LOGGER.debug("Could not refresh energy for Climastar heater %s: %s", self._address, err)
            return
        if sample is not None:
            await self._record_sample(*sample)

    @property
    def native_value(self):
        if self._key == "energy_consumption":
            return self._energy_kwh
        value = {"pcb_temperature": self.heater.status.get("pcb_temp"), "rated_power": self.heater.setup.get("power", self.heater.status.get("power")), "duty": self.heater.status.get("duty"), "error_code": self.heater.status.get("error_code")}[self._key]
        try: return float(value) if self._key != "error_code" else int(value)
        except (TypeError, ValueError): return None
