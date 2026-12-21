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
        "Home holidays", "Away", "Home holidays", "Away / Home working"]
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


def test_calendar_only_profiles():
    rules = {k: v for k, v in RULES.items() if k not in ("workdays", "office_first", "office_second")}
    def plan(*tags):
        return decision(NOW, rules, [(t, 0, 3e9) for t in tags], None)
    assert plan()["people"] == {"first": "Home working", "second": "Home working"}
    assert plan("first_away")["roles"]["office"] == "Week"
    assert plan("first_away", "second_off")["roles"]["living"] == "sat"
    assert plan("first_off")["roles"]["bedroom"] == "Comfort"
    assert plan("first_off", "second_off") == plan("both")
    assert plan("first_away", "second_away") == plan("away")
    assert plan("first_away", "first_off")["people"]["first"] == "Away"
    assert plan("both", "away")["name"] == "Everyone away"
    start = NOW.timestamp()
    assert decision(NOW, rules, [("first_away", 0, start+150),
        ("second_away", 0, start+90)], None)["away_end"] == start+90


async def test_aliases_and_frost(tmp_path):
    from homeassistant.helpers.template import Template
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    await hass.config.async_set_time_zone("Europe/Madrid")
    path = Path(__file__).parents[1] / "blueprints/heating_modes.yaml"
    bp = Blueprint(parse_yaml(path.read_text()), expected_domain="automation", schema=BLUEPRINT_SCHEMA)
    values = dict(calendar_entity="calendar.test", planner="sensor.plan", living=["climate.test"],
                  office=["climate.office"], other=["climate.gym"], tag_first_away=["Work trip", "Office day"],
                  tag_second_away=["Visiting"], tag_both=[])
    inputs = BlueprintInputs(bp, {"use_blueprint": {"input": values}})
    inputs.validate()
    cfg = inputs.async_substitute()
    hass.states.async_set("calendar.test", "on")
    valid = Template(cfg["conditions"][0]["value_template"], hass)
    assert valid.async_render(cfg["variables"])
    duplicate = dict(cfg["variables"]["labels"], both=["  OFFICE DAY "])
    assert not valid.async_render(dict(cfg["variables"], labels=duplicate))
    await async_validate_config_item(hass, "planner", cfg)
    sensor = HeatingPlan("test")
    sensor.hass = hass
    sensor.entity_id = "sensor.plan"
    sensor.async_write_ha_state = lambda: hass.states.async_set(
        sensor.entity_id, sensor.native_value, sensor.extra_state_attributes)
    events = [dict(summary=s, start="2020-01-01", end="2099-01-01")
              for s in [" office DAY ", "Visiting", "Work trip later"]]
    calls = []

    async def calendar(call):
        return {"calendar.test": {"events": events}}

    async def refresh(call):
        assert len(call.data["events"]) == (2 if len(events) == 3 else 1)
        await sensor.async_refresh_modes(call.data["rules"], call.data["events"])

    async def command(call):
        calls.append(call.data.get("temperature"))

    hass.services.async_register("calendar", "get_events", calendar, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("climastar_avant", "refresh_modes", refresh)
    hass.services.async_register("climastar_avant", "temporary_target", command)
    for heater, level in [("climate.test", 2), ("climate.gym", 0), ("climate.office", 1)]:
        hass.states.async_set(heater, "auto", dict(program_units="C",
            weekly_program={str(d): [level]*24 for d in range(7)}, program_temperatures=[5, 17, 22]))
    script = Script(hass, PLATFORM_SCHEMA(cfg)["actions"], "test", "automation")
    await script.async_run(dict(cfg["variables"]), Context())
    assert calls == [17]  # Only the Comfort slot needs an Eco hold.
    assert sensor.native_value == "Everyone away"

    # Replay the holiday office scenario with no absences.
    events[:] = [dict(summary="Holiday", start="2020-01-01", end="2099-01-01")]
    cfg["variables"]["labels"]["both"] = ["Holiday"]
    calls.clear()
    await script.async_run(dict(cfg["variables"]), Context())
    assert sensor.native_value == "Home holidays"
    assert calls == []
    office = dict(hass.states.get("climate.office").attributes)
    office["weekly_program"] = {str(d): [2]*24 for d in range(7)}
    hass.states.async_set("climate.office", "auto", office)
    await script.async_run(dict(cfg["variables"]), Context())
    assert calls == [17]
    calls.clear()
    for hold in [{}, {"pause_until": "later"}, {"boost_until": "later"}]:
        hass.states.async_set("climate.office", "heat", dict(office, **hold))
        await script.async_run(dict(cfg["variables"]), Context())
    assert calls == []
    office["weekly_program"] = {str(d): [1]*24 for d in range(7)}
    hass.states.async_set("climate.office", "heat", dict(office, temporary_target_until="later"))
    await script.async_run(dict(cfg["variables"]), Context())
    assert calls == [None]  # Release only the calendar-owned hold.


def test_person_labels_for_both_blueprints():
    for rules in [RULES, {k: v for k, v in RULES.items() if k != "workdays"}]:
        for tag in ["both", "second_off", "away", "first_away", "first_office"]:
            events = [(tag, 0, 3e9)]
            plan = decision(NOW, rules, events, None)
            assert set(plan["people"].values()) <= {"Home working", "Home holidays", "Away"}
            if tag == "both":
                assert plan["name"] == "Home holidays"
            assert " off" not in str(forecast(NOW, rules, events, None)).lower()
