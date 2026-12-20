"""Native schedule selectors for Climastar heaters."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ClimastarHeaterEntity
from .runtime import ClimastarRuntime
from .schedule import DAYS, MODES, normalized_program

_HOURS = tuple(f"{hour:02d}:00" for hour in range(24))
_OPTIONS = {"day": DAYS, "hour": _HOURS, "mode": MODES}
_NAMES = {"day": "Schedule day", "hour": "Schedule hour", "mode": "Scheduled mode"}
_ICONS = {"day": "mdi:calendar-week", "hour": "mdi:clock-outline", "mode": "mdi:radiator"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[ClimastarRuntime],
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Discover three selectors for each heater with a complete program."""
    runtime = entry.runtime_data
    added: set[tuple[str, int]] = set()

    def discover() -> None:
        new = []
        for gateway in runtime.gateways.values():
            for heater in gateway.heaters.values():
                key = (gateway.device_id, heater.address)
                if key in added or normalized_program(heater.prog) is None:
                    continue
                added.add(key)
                for kind in _OPTIONS:
                    new.append(ClimastarScheduleSelect(runtime, *key, kind))
        if new:
            async_add_entities(new)

    runtime.add_listener(discover)
    discover()


class ClimastarScheduleSelect(ClimastarHeaterEntity, SelectEntity):
    """Choose a day, hour, then the heating program for that slot."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, runtime: ClimastarRuntime, gateway_id: str, address: int, kind: str
    ) -> None:
        self._kind = kind
        self._key = f"schedule_{kind}"
        self._attr_name = _NAMES[kind]
        self._attr_icon = _ICONS[kind]
        self._attr_options = list(_OPTIONS[kind])
        super().__init__(runtime, gateway_id, address)

    @property
    def available(self) -> bool:
        return super().available and normalized_program(self.heater.prog) is not None

    @property
    def current_option(self) -> str | None:
        day, hour = self._runtime.schedule_selection.get(
            (self._gateway_id, self._address), (0, 0)
        )
        if self._kind == "day":
            return DAYS[day]
        if self._kind == "hour":
            return _HOURS[hour]
        program = normalized_program(self.heater.prog)
        return MODES[program[str(day)][hour]] if program is not None else None

    async def async_select_option(self, option: str) -> None:
        if option not in _OPTIONS[self._kind]:
            raise HomeAssistantError(f"Unknown schedule option: {option}")
        index = _OPTIONS[self._kind].index(option)
        if self._kind == "day":
            self._runtime.set_schedule_selection(
                self._gateway_id, self._address, day=index
            )
        elif self._kind == "hour":
            self._runtime.set_schedule_selection(
                self._gateway_id, self._address, hour=index
            )
        else:
            try:
                await self._runtime.async_set_schedule_mode(
                    self._gateway_id, self._address, index
                )
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
