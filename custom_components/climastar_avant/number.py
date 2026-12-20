"""Temperature settings for Avant triac heaters."""

from homeassistant.components.number import NumberEntity
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError

from .entity import ClimastarHeaterEntity

PROFILE = ("ice_temp", "eco_temp", "comf_temp")
FIELDS = {
    "ice_temp": ("Frost temperature", 5, 10),
    "eco_temp": ("Eco temperature", 5.5, 29.5),
    "comf_temp": ("Comfort temperature", 6, 30),
    "away_offset": ("Away reduction", 0, 5),
    "max_stemp_limit": ("Maximum temperature", 16, 30),
}


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    added = set()

    def discover():
        new = []
        for gateway in runtime.gateways.values():
            for heater in gateway.heaters.values():
                if heater.version.get("pid") != "0308":
                    continue
                for field in FIELDS:
                    key = (gateway.device_id, heater.address, field)
                    source = heater.status if field in PROFILE else heater.setup
                    if field in source and key not in added:
                        added.add(key)
                        new.append(TemperatureSetting(runtime, *key))
        if new:
            async_add_entities(new)

    entry.async_on_unload(runtime.add_listener(discover))
    discover()


class TemperatureSetting(ClimastarHeaterEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, runtime, gateway, address, field):
        self._key = field
        self._attr_name, self._attr_native_min_value, self._attr_native_max_value = FIELDS[field]
        super().__init__(runtime, gateway, address)

    @property
    def available(self):
        return super().available and self.heater.unit == "C" and self.heater.setup.get("units") == "C"

    @property
    def native_value(self):
        source = self.heater.status if self._key in PROFILE else self.heater.setup
        try:
            value = float(source[self._key])
        except (KeyError, ValueError, TypeError):
            return None
        return value if self.native_min_value <= value <= self.native_max_value else None

    async def async_set_native_value(self, value):
        if not self.available or not self.native_min_value <= value <= self.native_max_value or value % 0.5:
            raise HomeAssistantError("Check heater units and temperature range")
        if self._key not in PROFILE:
            changes = {self._key: f"{value:.1f}"}
            if self._key == "away_offset":
                changes["units"] = "C"
            await self.async_write_setup(changes)
            return
        async with self._runtime.settings_locks[self._gateway_id, self._address]:
            await self._write_value(value)

    async def _write_value(self, value):
        try:
            frost, eco, comfort = [
                value if key == self._key else float(self.heater.status[key])
                for key in PROFILE
            ]
            cap = float(self.heater.setup.get("max_stemp_limit") or 0) or 30
        except (KeyError, ValueError, TypeError) as err:
            raise HomeAssistantError("Wait for all profile temperatures") from err
        if not frost < eco < comfort <= cap:
            raise HomeAssistantError("Keep Frost below Eco and Eco below Comfort within the limit")
        payload = {key: f"{temp:.1f}" for key, temp in zip(PROFILE, (frost, eco, comfort), strict=True)}
        payload["units"] = "C"
        await self.async_confirm_settings("status", {self._key: payload[self._key]}, payload)
