"""Check the optional blueprint using Home Assistant's actual YAML loader."""

from pathlib import Path

from homeassistant.components.automation.config import PLATFORM_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import HomeAssistant
from homeassistant.util.yaml import parse_yaml


async def test_calendar_blueprint(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    await hass.config.async_set_time_zone("UTC")
    path = Path(__file__).parents[1] / "blueprints/heating_calendar.yaml"
    bp = Blueprint(
        parse_yaml(path.read_text()), expected_domain="automation", schema=BLUEPRINT_SCHEMA
    )
    for calendar, title in [("calendar.one", "Away today"), ("calendar.two", "Viaje")]:
        values = {
            "calendar_entity": calendar,
            "tag_trip": title,
            "office": ["climate.desk"],
        }
        inputs = BlueprintInputs(bp, {"use_blueprint": {"input": values}})
        inputs.validate()
        config = inputs.async_substitute()
        PLATFORM_SCHEMA(config)
        assert config["variables"]["labels"]["trip"] == title
        assert config["variables"]["living"] == []
        assert config["variables"]["office"] == ["climate.desk"]
        assert config["variables"]["calendar_id"] == calendar
        assert config["actions"][0]["target"]["entity_id"] == calendar
        assert [t["entity_id"] for t in config["triggers"] if "entity_id" in t] == [
            calendar,
            calendar,
        ]
