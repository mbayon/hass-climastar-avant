"""Native climate entities for Climastar heaters."""

from __future__ import annotations

from .comfort import Comfort
from .schedule import normalized_program
from homeassistant.util import dt as dt_util
from homeassistant.components.climate import ClimateEntity, HVACAction, HVACMode
from homeassistant.components.climate.const import ClimateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ClimastarHeaterEntity
from .runtime import ClimastarRuntime


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[ClimastarRuntime], async_add_entities: AddEntitiesCallback) -> None:
    runtime = entry.runtime_data
    entities: dict[tuple[str, int], ClimastarClimate] = {}
    def discover() -> None:
        new = []
        for gateway in runtime.gateways.values():
            for heater in gateway.heaters.values():
                key = (gateway.device_id, heater.address)
                if key not in entities:
                    entities[key] = ClimastarClimate(runtime, *key)
                    new.append(entities[key])
        if new: async_add_entities(new)
    runtime.add_listener(discover)
    discover()


class ClimastarClimate(ClimastarHeaterEntity, ClimateEntity):
    """A heater represented with the limited, verified climate API surface."""

    _key = "climate"
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE
    # Both values are verified in the official web application's API traffic.
    _attr_hvac_modes = [HVACMode.AUTO, HVACMode.HEAT]
    _attr_target_temperature_step = 0.5

    def __init__(self, runtime, gateway_id, address):
        super().__init__(runtime, gateway_id, address)
        self.comfort = Comfort(self)

    async def async_added_to_hass(self):
        await self.comfort.setup()
        await super().async_added_to_hass()

    async def async_boost(self, minutes):
        await self.comfort.start(minutes)

    async def async_temporary_target(self, temperature=None, until=None):
        await self.comfort.temporary(temperature, until)

    async def async_pause_heating(self, minutes):
        await self.comfort.pause(minutes)

    async def async_resume_heating(self):
        await self._end_hold("pause_until")

    async def async_cancel_boost(self):
        await self._end_hold("boost_until")

    async def _end_hold(self, attribute):
        async with self.comfort.lock:
            if attribute in self.comfort.attributes:
                await self.comfort.reconcile(dt_util.utcnow(), cancel=True)
            self.async_write_ha_state()

    @property
    def name(self) -> str: return self.heater.name
    @property
    def hvac_mode(self) -> HVACMode | None:
        """Map the verified cloud schedule/manual modes to HA semantics."""
        if self.heater.status.get("mode") == "auto":
            return HVACMode.AUTO
        if self.heater.status.get("mode") in {"manual", "modified_auto"}:
            return HVACMode.HEAT
        return None
    @property
    def temperature_unit(self) -> str:
        return UnitOfTemperature.FAHRENHEIT if self.heater.unit == "F" else UnitOfTemperature.CELSIUS
    @property
    def current_temperature(self) -> float | None: return self.heater.current_temperature
    @property
    def target_temperature(self) -> float | None: return self.heater.target_temperature
    @property
    def hvac_action(self) -> HVACAction | None:
        return HVACAction.HEATING if self.heater.status.get("active") else HVACAction.IDLE
    @property
    def min_temp(self):
        return 41 if self.heater.unit == "F" else 5

    @property
    def max_temp(self):
        try:
            cap = float(self.heater.setup.get("max_stemp_limit") or 0)
        except (ValueError, TypeError):
            cap = 0
        limit = cap if 16 <= cap <= 30 else 30
        return limit * 1.8 + 32 if self.heater.unit == "F" else limit

    async def async_set_week(self, program, expected=None):
        try:
            await self._runtime.async_set_week(
                self._gateway_id, self._address, program, expected
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    @property
    def extra_state_attributes(self) -> dict:
        mode = self.heater.status.get("mode")
        return {
            "native_mode": mode,
            **self.comfort.attributes,
            "weekly_program": normalized_program(self.heater.prog),
            "program_temperatures": [
                self.heater.status.get(k) for k in ("ice_temp", "eco_temp", "comf_temp")
            ],
            "program_units": self.heater.unit,
            **{k: self.heater.status[k] for k in (
                "true_radiant_active", "boost", "runback", "presence", "locked"
            ) if k in self.heater.status},
        }

    async def async_set_temperature(self, **kwargs: float) -> None:
        temperature = kwargs.get("temperature")
        if temperature is None: return
        async with self.comfort.lock:
            await self._runtime.client.async_set_target_temperature(
                self._gateway_id, self._address, temperature, self.heater.unit
            )
            await self.comfort.clear()
            self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Select the heater's verified program or manual control mode."""
        async with self.comfort.lock:
            await self._set_mode(hvac_mode)
            await self.comfort.clear()
            self.async_write_ha_state()

    async def _set_mode(self, hvac_mode):
        if hvac_mode == HVACMode.AUTO:
            await self._runtime.client.async_set_heater_mode(
                self._gateway_id, self._address, "auto"
            )
            return
        if hvac_mode == HVACMode.HEAT and self.target_temperature is not None:
            await self._runtime.client.async_set_heater_mode(
                self._gateway_id,
                self._address,
                "manual",
                self.target_temperature,
                self.heater.unit,
            )
            return
        raise HomeAssistantError("The heater has no target temperature for manual mode")
