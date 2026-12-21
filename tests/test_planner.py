from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from homeassistant import loader
from homeassistant.components.automation.config import PLATFORM_SCHEMA, async_validate_config_item
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.helpers.script import Script
from homeassistant.util.yaml import parse_yaml

from custom_components.climastar_avant.planner import decision, forecast, HeatingPlan

NOW = datetime(2026, 12, 23, 9, tzinfo=ZoneInfo("Europe/Madrid"))
RULES = dict(workdays=["wed"], two_people=True, office_first=["wed"], office_second=[],
             source_day="sat", morning_start="08:00", morning_end="10:00",
             lunch_start="11:00", lunch_end="14:00")


def test_profiles():
    def plan(*tags, hour=9):
        return decision(NOW.replace(hour=hour), RULES, [(t, 0, 3e9) for t in tags], None)
    assert plan()["roles"]["office"] == "Week"
    assert plan("second_office")["roles"]["office"] == "Eco"
    assert plan("second_office", "first_home")["roles"]["office"] == "Week"
    assert plan("first_off")["roles"]["bedroom"] == "Comfort"
    assert plan("first_off", hour=10)["roles"]["bedroom"] == "Week"
    assert plan("second_off", hour=11)["roles"]["living"] == "Comfort"
    assert plan("first_off", "second_off")["roles"]["living"] == "sat"
    assert plan("trip", "both")["roles"]["living"] == "Eco"


def test_preview():
    start = NOW.timestamp()
    events = [("away", start+90, start+150)]
    days = forecast(NOW, RULES, events, {"choice": "both", "end": start+180})
    assert len(days) == 7
    assert [r[1].split(" ·")[0] for r in days[0][1]] == [
        "Everyone off", "Away", "Everyone off", "Workday"]
    assert days[1][1][0][1] == "Rest day"


async def test_script(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    await hass.config.async_set_time_zone("Europe/Madrid")
    path = Path(__file__).parents[1] / "blueprints/heating_planner.yaml"
    bp = Blueprint(parse_yaml(path.read_text()), expected_domain="automation", schema=BLUEPRINT_SCHEMA)
    values = dict(calendar_entity="calendar.test", planner="sensor.plan", living=["climate.test"])
    inputs = BlueprintInputs(bp, {"use_blueprint": {"input": values}})
    inputs.validate()
    cfg = inputs.async_substitute()
    await async_validate_config_item(hass, "planner", cfg)
    sensor = HeatingPlan("test")
    sensor.hass = hass
    sensor.entity_id = "sensor.plan"
    sensor.async_write_ha_state = lambda: hass.states.async_set(
        sensor.entity_id, sensor.native_value, sensor.extra_state_attributes)
    events = [dict(summary="Heat - Trip", start="2020-01-01", end="2099-01-01"),
              dict(summary="Private", start="2020-01-01", end="2099-01-01")]
    calls = []

    async def calendar(call):
        return {"calendar.test": {"events": events}}

    async def refresh(call):
        await sensor.async_refresh_plan(call.data["rules"], call.data["events"])

    async def command(call):
        calls.append(dict(call.data))

    hass.services.async_register("calendar", "get_events", calendar, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("climastar_avant", "refresh_plan", refresh)
    hass.services.async_register("climastar_avant", "temporary_target", command)
    hass.states.async_set("climate.test", "auto", dict(program_units="C",
        weekly_program={str(d): [2]*24 for d in range(7)}, program_temperatures=[5, 17, 22]))
    script = Script(hass, PLATFORM_SCHEMA(cfg)["actions"], "test", "automation")
    await script.async_run(dict(cfg["variables"]), Context())
    assert calls[-1]["temperature"] == 17
    assert sensor.native_value == "Trip" and "Private" not in str(sensor.extra_state_attributes)
    events.clear()
    from homeassistant.util import dt as dt_util
    from datetime import timedelta
    await sensor.async_choose("trip", dt_util.now() + timedelta(hours=2))
    assert sensor.override["choice"] == "trip"
    sensor._cancel()
    sensor._expire(dt_util.now())
    assert sensor.override is None
    await sensor.async_choose("away")
    await script.async_run(dict(cfg["variables"]), Context())
    assert sensor.native_value == "Away"
    await sensor.async_choose("calendar")
    hass.states.async_set("climate.test", "heat", dict(program_units="C", temporary_target_until="later"))
    await script.async_run(dict(cfg["variables"]), Context())
    assert "temperature" not in calls[-1]
