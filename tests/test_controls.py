"""Tests for the public automation interface."""
from unittest.mock import Mock, AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.climastar_avant.api import ClimastarApiClient
from custom_components.climastar_avant.models import Gateway, Heater
from custom_components.climastar_avant.runtime import ClimastarRuntime
from custom_components.climastar_avant.number import TemperatureSetting
from custom_components.climastar_avant.climate import ClimastarClimate


@pytest.fixture
def runtime():
    runtime = ClimastarRuntime(AsyncMock(), Mock())
    h = Heater("g", 1, "Room", installed=True,
               status=dict(ice_temp="5", eco_temp="17", comf_temp="21", mode="auto"),
               setup=dict(units="C", max_stemp_limit="25.0"),
               prog={str(i): [1]*24 for i in range(7)})
    runtime.gateways["g"] = Gateway("g", "Home", connected=True, heaters={1:h})
    runtime.connected = True
    return runtime


async def test_week(runtime):
    climate = ClimastarClimate(runtime, "g", 1)
    original = climate.extra_state_attributes["weekly_program"]
    draft = climate.extra_state_attributes["weekly_program"]
    draft["1"][20:22] = [2,2]
    draft["2"] = draft["1"].copy()
    await climate.async_set_week(draft, original)
    runtime.client.async_update_heater_program.assert_awaited_once_with("g", 1, draft)
    with pytest.raises(HomeAssistantError):
        await climate.async_set_week(original, original)
    with pytest.raises(HomeAssistantError):
        await climate.async_set_week({"1": [2]})
    assert runtime.client.async_update_heater_program.await_count == 1


async def test_profile(runtime):
    entity = TemperatureSetting(runtime, "g", 1, "eco_temp")
    with pytest.raises(HomeAssistantError):
        await entity.async_set_native_value(22)
    def push(gateway, address, payload):
        runtime.async_apply_update(gateway, "/htr/1/status", payload)
    runtime.client.async_update_heater_status.side_effect = push
    await entity.async_set_native_value(16.5)
    runtime.client.async_update_heater_status.assert_awaited_once_with(
        "g", 1, dict(units="C", ice_temp="5.0", eco_temp="16.5", comf_temp="21.0")
    )


async def test_counter():
    client = MagicMock()
    client.async_access_token = AsyncMock()
    response = client._session.get.return_value.__aenter__.return_value
    response.status = 200
    response.json = AsyncMock(return_value={"samples":[
        {"t":"9","counter":100}, {"t":10,"counter":"234"}, {"t":11,"counter":None},
        {"t":12,"counter":-1}]})
    assert await ClimastarApiClient.async_get_heater_energy_sample(client, "g", 1) == (10, 234)


@pytest.fixture
def meter(monkeypatch):
    from custom_components.climastar_avant import sensor

    store = AsyncMock()
    store.async_load.return_value = None
    registry = Mock()
    registry.async_get_entity_id.return_value = None
    monkeypatch.setattr(sensor.er, "async_get", Mock(return_value=registry))
    monkeypatch.setattr(sensor, "Store", Mock(return_value=store))
    return store, registry


async def test_energy_discovery(runtime, meter):
    from custom_components.climastar_avant.sensor import async_setup_entry

    add = Mock()
    await async_setup_entry(None, Mock(runtime_data=runtime), add)
    (energy,), update_first = add.call_args.args
    assert update_first is True
    runtime.client.async_get_heater_energy_sample.return_value = (1, 12345)
    await energy.async_update()
    assert energy.native_value == 12.345
    runtime.client.async_get_heater_energy_sample.return_value = None
    await energy.async_update()
    assert energy.native_value == 12.345


async def test_setup_preserves_siblings(runtime):
    from custom_components.climastar_avant.entity import _SETUP_FIELDS
    from custom_components.climastar_avant.select import Setting

    heater = runtime.get_heater("g", 1)
    heater.setup = dict.fromkeys(_SETUP_FIELDS, 0)
    heater.setup.update(sync_status="ok", units="C", priority="low", extra_options={"private": True})
    def push(gateway, address, payload):
        runtime.async_apply_update(gateway, "/htr/1/setup", payload)
    runtime.client.async_update_heater_setup.side_effect = push
    await Setting(runtime,"g",1,"priority").async_select_option("high")
    sent = runtime.client.async_update_heater_setup.await_args.args[2]
    assert sent["priority"] == "high" and sent["units"] == "C"
    assert "extra_options" not in sent


async def test_energy_device_link_before_climate_setup(monkeypatch, meter):
    from custom_components.climastar_avant import entity, sensor

    runtime = ClimastarRuntime(AsyncMock(), Mock(), lambda gateway: "registry-id")
    add = Mock()
    await sensor.async_setup_entry(None, Mock(runtime_data=runtime), add)
    runtime.async_apply_all_data({
        "dev_id": "gateway", "devData": {"nodes": [
            {"type": "htr", "addr": 1, "uid": "stable"}
        ]}
    })
    (energy,), update_first = add.call_args.args
    assert update_first and energy.unique_id == "stable-energy_consumption"
    monkeypatch.setitem(entity.DeviceInfo.__annotations__, "via_device_id", str)
    info = energy.device_info
    assert info["via_device_id"] == "registry-id"
    assert "via_device" not in info
    monkeypatch.delitem(entity.DeviceInfo.__annotations__, "via_device_id")
    assert energy.device_info["via_device"] == ("climastar_avant", "gateway")


async def test_upgrade_restart_and_reset(runtime, meter):
    from custom_components.climastar_avant.sensor import async_setup_entry

    store, registry = meter
    registry.async_get_entity_id.return_value = "sensor.existing"

    async def discover():
        add = Mock()
        await async_setup_entry(None, Mock(runtime_data=runtime), add)
        return add.call_args.args[0][0]

    energy = await discover()
    fetch = runtime.client.async_get_heater_energy_sample
    fetch.side_effect = [None, (10, 123456), (11, 131350)]
    await energy.async_update()
    assert energy.native_value is None
    await energy.async_update()
    assert energy.native_value == 12.3456
    await energy.async_update()
    assert energy.native_value == pytest.approx(12.3456 + 7.894)
    store.async_load.return_value = store.async_save.call_args.args[0]
    energy = await discover()
    fetch.side_effect = [(10, 123456), (11, 131350), (12, 132350), (13, 500)]
    for expected in [20.2396, 20.2396, 21.2396, 21.7396]:
        await energy.async_update()
        assert energy.native_value == expected
    assert store.async_save.await_count == 4
