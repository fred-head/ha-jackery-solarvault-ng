"""HTO906A detection, identity, HTTP state and failure recovery."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.jackery import sensor as sensor_module
from custom_components.jackery.devices.classification import DeviceModel, classify_device
from custom_components.jackery.entities.sensor_definitions import SMARTMETER_1P_HTTP_SENSOR_CONFIGS
from custom_components.jackery.identity import sm1p_http_unique_id
from custom_components.jackery.sensor import JackeryDataCoordinator, JackerySmartMeter1PHttpSensor


def test_hto906a_classification_and_http_target():
    coordinator = JackeryDataCoordinator(None, "hb", "token", "localhost", "MAIN")
    coordinator._data_cache["cts"] = [
        {"devType": 3, "subType": 5, "deviceSn": "THREE", "wip": "192.0.2.3"},
        {"devType": 3, "subType": 4, "deviceSn": "ONE", "wip": "192.0.2.4"},
    ]
    assert classify_device(coordinator._data_cache["cts"][1]).model is DeviceModel.HTO906A
    assert coordinator._find_sm1p_ip_and_sn() == ("192.0.2.4", "ONE")
    coordinator._data_cache["cts"][1]["wip"] = None
    assert coordinator._find_sm1p_ip_and_sn() == (None, None)


def test_hto906a_entity_identity_and_values(monkeypatch):
    coordinator = JackeryDataCoordinator(None, "hb", "token", "localhost", "MAIN")
    entity = JackerySmartMeter1PHttpSensor(
        "ONE", "power_factor", SMARTMETER_1P_HTTP_SENSOR_CONFIGS["power_factor"],
        coordinator, "ENTRY",
    )
    monkeypatch.setattr(entity, "async_write_ha_state", Mock())
    assert entity.unique_id == "jackery_MAIN_http_sm1p_ONE_power_factor"
    assert entity.translation_key == "http_sm1p_power_factor"
    assert entity.device_info["model"] == "SmartMeter HTO906A"
    assert sm1p_http_unique_id("MAIN_http_sm1p_X", "ONE", "power_factor").startswith("jackery_child:")
    entity._update_from_http({"fact": 0})
    assert entity.native_value == 0
    assert entity.available
    entity._update_from_http({"fact": 950})
    assert entity.native_value == pytest.approx(0.95)
    entity.mark_http_unavailable()
    assert not entity.available
    entity._update_from_http({"fact": 1000})
    assert entity.available


async def test_hto906a_creates_nine_http_entities_once():
    coordinator = JackeryDataCoordinator(None, "hb", "token", "localhost", "MAIN")
    coordinator.config_entry_id = "ENTRY"
    added = []
    coordinator.add_entities_callback = added.extend
    await coordinator._create_sm1p_http_sensors("ONE")
    assert len(added) == 9
    assert {entity.unique_id for entity in added} == {
        sm1p_http_unique_id("MAIN", "ONE", key)
        for key in SMARTMETER_1P_HTTP_SENSOR_CONFIGS
    }


async def test_hto906a_poll_failure_threshold_and_recovery(monkeypatch):
    coordinator = JackeryDataCoordinator(None, "hb", "token", "localhost", "MAIN")
    coordinator.config_entry_id = "entry-sm1p"
    coordinator._data_cache["cts"] = [
        {"devType": 3, "subType": 4, "deviceSn": "ONE", "wip": "192.0.2.4"}
    ]
    coordinator._http_sm1p_sensor_sns_created.add("ONE")
    entity = JackerySmartMeter1PHttpSensor(
        "ONE", "power", SMARTMETER_1P_HTTP_SENSOR_CONFIGS["power"], coordinator, "entry-sm1p"
    )
    coordinator.hass = SimpleNamespace(config_entries=SimpleNamespace(
        async_get_entry=lambda entry_id: SimpleNamespace(options={"smartmeter_poll_interval": 10})
    ))
    states = []
    monkeypatch.setattr(entity, "async_write_ha_state", lambda: states.append((entity.available, entity.native_value)))
    coordinator.register_sensor("http_sm1p_ONE_power", entity)
    responses = [
        SimpleNamespace(data={"power": -123}),
        SimpleNamespace(data=None), SimpleNamespace(data=None), SimpleNamespace(data=None),
        SimpleNamespace(data={"power": 0}),
    ]
    transport = SimpleNamespace(fetch_measurement=AsyncMock(side_effect=responses))
    monkeypatch.setattr(sensor_module, "SmartMeterHttpTransport", lambda session: transport)
    monkeypatch.setattr(sensor_module, "async_get_clientsession", lambda hass: object())
    sleeps = 0
    original_sleep = asyncio.sleep

    async def stop_after_five_polls(seconds):
        nonlocal sleeps
        await original_sleep(0)
        assert seconds == 10
        sleeps += 1
        if sleeps == 5:
            raise asyncio.CancelledError

    monkeypatch.setattr(sensor_module.asyncio, "sleep", stop_after_five_polls)
    await coordinator._sm1p_http_poll_loop()
    assert states == [(True, -123.0), (False, -123.0), (True, 0.0), (False, 0.0)]
    assert transport.fetch_measurement.await_count == 5
    coordinator.unregister_sensor("http_sm1p_ONE_power")
