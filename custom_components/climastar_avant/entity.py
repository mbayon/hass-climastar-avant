"""Shared entity helpers."""

from __future__ import annotations

import asyncio

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .models import Heater
from .runtime import ClimastarRuntime


_SETUP_FIELDS = frozenset(
    {
        "revision",
        "sync_status",
        "control_mode",
        "units",
        "power",
        "offset",
        "priority",
        "away_mode",
        "away_offset",
        "modified_auto_span",
        "window_mode_enabled",
        "true_radiant_enabled",
        "max_stemp_limit",
    }
)

class ClimastarHeaterEntity(Entity):
    """Base class tied to a single normalized heater."""

    _attr_has_entity_name = True

    def __init__(self, runtime: ClimastarRuntime, gateway_id: str, address: int) -> None:
        self._runtime, self._gateway_id, self._address = runtime, gateway_id, address
        heater = self.heater
        self._attr_unique_id = f"{heater.stable_id}-{self._key}"

    @property
    def heater(self) -> Heater:
        heater = self._runtime.get_heater(self._gateway_id, self._address)
        if heater is None: raise RuntimeError("Heater disappeared from normalized state")
        return heater

    @property
    def available(self) -> bool:
        heater = self.heater
        gateway = self._runtime.gateways[self._gateway_id]
        return bool(self._runtime.connected and gateway.connected and heater.installed and not heater.lost and heater.status.get("sync_status") != "lost")

    @property
    def device_info(self) -> DeviceInfo:
        heater, gateway = self.heater, self._runtime.gateways[self._gateway_id]
        info = DeviceInfo(
            identifiers={(DOMAIN, f"heater-{heater.stable_id}")},
            name=heater.name,
            manufacturer="Climastar",
            model="Climastar Avant WiFi Heater",
            hw_version=str(heater.version.get("hw_version")) if heater.version.get("hw_version") else None,
            sw_version=str(heater.version.get("fw_version")) if heater.version.get("fw_version") else None,
        )
        if "via_device_id" in DeviceInfo.__annotations__:
            if parent := self._runtime.gateway_registry_ids.get(gateway.device_id):
                info["via_device_id"] = parent
        else:
            # Older HA releases resolve the gateway by identifier.
            info["via_device"] = (DOMAIN, gateway.device_id)
        return info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._runtime.add_listener(self.async_write_ha_state))

    async def async_write_setup(self, changes):
        """Use the verified full setup envelope, excluding factory and private data."""
        async with self._runtime.settings_locks[self._gateway_id, self._address]:
            setup = self.heater.setup
            if not self.available or not _SETUP_FIELDS.issubset(setup) or setup["sync_status"] != "ok":
                raise HomeAssistantError("Wait for heater setup to sync")
            payload = {key: setup[key] for key in _SETUP_FIELDS}
            payload.update(changes)
            await self.async_confirm_settings("setup", changes, payload)

    async def async_confirm_settings(self, resource, changes, payload):
        """Keep the per-heater lock until push confirms the requested fields."""
        event = asyncio.Event()

        def check():
            current = getattr(self.heater, resource)
            if all(current.get(k) == v for k, v in changes.items()):
                event.set()

        check()
        if event.is_set():
            return
        remove = self._runtime.add_listener(check)
        try:
            client = self._runtime.client
            write = client.async_update_heater_setup if resource == "setup" else client.async_update_heater_status
            await write(self._gateway_id, self._address, payload)
            try:
                await asyncio.wait_for(event.wait(), 20)
            except TimeoutError as err:
                raise HomeAssistantError("Update sent but not confirmed. Check device before retrying.") from err
        finally:
            remove()
