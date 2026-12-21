"""Climastar Avant WiFi integration setup."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client, device_registry as dr

from .api import ClimastarApiClient, ClimastarAuthError
from .const import CONF_EMAIL, CONF_PASSWORD, DOMAIN, PLATFORMS
from .models import Gateway
from .runtime import ClimastarRuntime

_LOGGER = logging.getLogger(__name__)
type ClimastarConfigEntry = ConfigEntry[ClimastarRuntime]


async def async_setup_entry(hass: HomeAssistant, entry: ClimastarConfigEntry) -> bool:
    """Set up one account and start its shared push runtime."""
    client = ClimastarApiClient(aiohttp_client.async_get_clientsession(hass))
    try:
        await client.async_login(entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])
    except ClimastarAuthError:
        _LOGGER.warning("Climastar account requires reauthentication")
        hass.async_create_task(hass.config_entries.async_start_reauth(entry))
        return False
    except Exception as err:  # Setup must not leak auth details to logs/UI.
        _LOGGER.warning("Could not authenticate Climastar account: %s", type(err).__name__)
        return False

    def start_reauth() -> None:
        hass.async_create_task(hass.config_entries.async_start_reauth(entry))

    device_registry = dr.async_get(hass)

    def register_gateway(gateway: Gateway) -> str:
        """Register the parent before any platform discovers its children."""
        device = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, gateway.device_id)},
            name=gateway.name,
            manufacturer="Climastar",
            model="Climastar Avant WiFi Gateway",
            sw_version=gateway.firmware,
        )
        return device.id

    runtime = ClimastarRuntime(client, start_reauth, register_gateway)
    entry.runtime_data = runtime
    await runtime.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ClimastarConfigEntry) -> bool:
    """Stop the WebSocket task before unloading platforms."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Serve the optional schedule editor once across accounts."""
    from pathlib import Path
    from homeassistant.components.http import StaticPathConfig

    import voluptuous as vol
    from homeassistant.helpers.service import async_register_platform_entity_service

    async_register_platform_entity_service(
        hass, DOMAIN, "set_week", entity_domain="climate", func="async_set_week",
        schema={vol.Required("program"): dict, vol.Optional("expected"): dict},
    )
    async_register_platform_entity_service(
        hass, DOMAIN, "boost", entity_domain="climate", func="async_boost",
        schema={vol.Required("minutes"): vol.All(vol.Any(int, str), vol.Coerce(int), vol.In([30, 60, 120]))},
    )
    async_register_platform_entity_service(
        hass, DOMAIN, "cancel_boost", entity_domain="climate", func="async_cancel_boost",
        schema={},
    )
    async_register_platform_entity_service(
        hass, DOMAIN, "pause_heating", entity_domain="climate", func="async_pause_heating",
        schema={vol.Required("minutes"): vol.All(vol.Any(int, str), vol.Coerce(int), vol.In([30, 60, 120]))},
    )
    async_register_platform_entity_service(
        hass, DOMAIN, "resume_heating", entity_domain="climate", func="async_resume_heating",
        schema={},
    )
    from homeassistant.helpers import config_validation as cv

    async_register_platform_entity_service(
        hass, DOMAIN, "temporary_target", entity_domain="climate",
        func="async_temporary_target",
        schema={vol.Optional("temperature"): vol.Coerce(float), vol.Optional("until"): cv.datetime},
    )
    from .planner import CHOICES
    async_register_platform_entity_service(
        hass, DOMAIN, "choose_plan", entity_domain="sensor", func="async_choose",
        schema={vol.Required("choice"): vol.In(CHOICES), vol.Optional("until"): cv.datetime},
    )
    async_register_platform_entity_service(
        hass, DOMAIN, "refresh_plan", entity_domain="sensor", func="async_refresh_plan",
        schema={vol.Required("rules"): dict, vol.Required("events"): list},
    )
    async_register_platform_entity_service(
        hass, DOMAIN, "refresh_modes", entity_domain="sensor", func="async_refresh_modes",
        schema={vol.Required("rules"): dict, vol.Required("events"): list},
    )
    await hass.http.async_register_static_paths([
        StaticPathConfig(f"/climastar_avant/{name}", str(Path(__file__).with_name(name)), False)
        for name in ("week.js", "analytics.js", "planner.js")
    ])
    return True
