"""Verified configuration switches for Climastar heaters."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ClimastarHeaterEntity
from .runtime import ClimastarRuntime

DESCRIPTIONS = (
    SwitchEntityDescription(key="locked", name="Keypad lock", entity_category=EntityCategory.CONFIG),
    SwitchEntityDescription(key="max_stemp_limit", name="Maximum temperature limit", entity_category=EntityCategory.CONFIG),
    SwitchEntityDescription(
        key="window_mode_enabled",
        translation_key="window_mode",
        entity_category=EntityCategory.CONFIG,
    ),
    SwitchEntityDescription(
        key="true_radiant_enabled",
        translation_key="true_radiant",
        entity_category=EntityCategory.CONFIG,
    ),
)

_CAPABILITY_FIELDS = {
    "window_mode_enabled": "window_mode_available",
    "true_radiant_enabled": "true_radiant_available",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[ClimastarRuntime],
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one switch for every verified writable setup capability."""
    runtime = entry.runtime_data
    added: set[tuple[str, int, str]] = set()

    def discover() -> None:
        new_entities = []
        for gateway in runtime.gateways.values():
            for heater in gateway.heaters.values():
                for description in DESCRIPTIONS:
                    if description.key in ("locked","max_stemp_limit") and heater.version.get("pid") != "0308":
                        continue
                    if description.key == "locked":
                        if type(heater.status.get("locked")) is not bool:
                            continue
                    elif description.key not in heater.setup:
                        continue
                    capability = _CAPABILITY_FIELDS.get(description.key)
                    factory_options = heater.setup.get("factory_options", {})
                    if capability and isinstance(factory_options, dict) and not factory_options.get(
                        capability, False
                    ):
                        continue
                    key = (gateway.device_id, heater.address, description.key)
                    if key not in added:
                        added.add(key)
                        new_entities.append(
                            ClimastarSetupSwitch(
                                runtime, gateway.device_id, heater.address, description
                            )
                        )
        if new_entities:
            async_add_entities(new_entities)

    runtime.add_listener(discover)
    discover()


class ClimastarSetupSwitch(ClimastarHeaterEntity, SwitchEntity):
    """A setup flag with a confirmed REST write payload."""

    def __init__(
        self,
        runtime: ClimastarRuntime,
        gateway_id: str,
        address: int,
        description: SwitchEntityDescription,
    ) -> None:
        self.entity_description = description
        self._key = description.key
        super().__init__(runtime, gateway_id, address)

    @property
    def is_on(self) -> bool | None:
        if self._key == "locked":
            return self.heater.status.get("locked")
        value = self.heater.setup.get(self._key)
        if self._key == "max_stemp_limit":
            return float(value or 0) > 0
        return bool(value) if value is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_enabled(False)

    async def _async_set_enabled(self, enabled: bool) -> None:
        if self.is_on == enabled:
            return
        if self._key == "locked":
            async with self._runtime.settings_locks[self._gateway_id, self._address]:
                await self.async_confirm_settings("status", {"locked": enabled}, {"locked": enabled})
            return
        value = enabled
        if self._key == "max_stemp_limit":
            value = "30.0" if enabled else "0.0"
        await self.async_write_setup({self._key: value})
