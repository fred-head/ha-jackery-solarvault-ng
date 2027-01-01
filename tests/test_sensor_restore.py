"""Restoration of cumulative MQTT energy sensor values."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.sensor import RestoreSensor

from custom_components.jackery.entities.sensor_definitions import SUBDEVICE_SENSORS
from custom_components.jackery.sensor import JackerySensor, JackerySubDeviceSensor


@pytest.fixture
def last_sensor_data(monkeypatch):
    """Stub Home Assistant's restore storage for direct entity lifecycle tests."""
    monkeypatch.setattr(RestoreSensor, "async_added_to_hass", AsyncMock())

    def provide(entity, value):
        getter = AsyncMock(return_value=SimpleNamespace(native_value=value))
        monkeypatch.setattr(entity, "async_get_last_sensor_data", getter)
        return getter

    return provide


@pytest.mark.asyncio
async def test_main_energy_sensor_restores_last_value(coordinator, last_sensor_data):
    """Restore a host cumulative counter before it receives new MQTT data."""
    sensor = JackerySensor("solar_energy", coordinator, "ENTRY")
    last_sensor_data(sensor, "123.45")

    await sensor.async_added_to_hass()

    assert sensor.native_value == 123.45


@pytest.mark.asyncio
async def test_child_energy_sensor_restores_last_value(coordinator, last_sensor_data):
    """Restore a child cumulative counter using its stable entity identity."""
    sensor = JackerySubDeviceSensor(
        "PLUG001",
        1,
        "energy",
        SUBDEVICE_SENSORS["plug"]["energy"],
        coordinator,
        "ENTRY",
    )
    last_sensor_data(sensor, "14.25")

    await sensor.async_added_to_hass()

    assert sensor.native_value == 14.25


@pytest.mark.asyncio
async def test_measurement_sensor_does_not_restore(coordinator, last_sensor_data):
    """Live measurements such as battery SOC wait for fresh telemetry."""
    sensor = JackerySensor("battery_soc", coordinator, "ENTRY")
    getter = last_sensor_data(sensor, "73")

    await sensor.async_added_to_hass()

    assert sensor.native_value is None
    getter.assert_not_awaited()


@pytest.mark.asyncio
async def test_current_zero_value_is_not_replaced(coordinator, last_sensor_data):
    """A current zero reading is a value and must take precedence over history."""
    sensor = JackerySensor("solar_energy", coordinator, "ENTRY")
    sensor._attr_native_value = 0.0
    getter = last_sensor_data(sensor, "12.5")

    await sensor.async_added_to_hass()

    assert sensor.native_value == 0.0
    getter.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "restored_value",
    [None, date(2027, 1, 1), "not a number", float("nan"), float("inf"), -1],
)
async def test_invalid_restored_energy_is_ignored(
    coordinator, last_sensor_data, restored_value
):
    """Ignore absent, non-numeric, malformed, and impossible increasing totals."""
    sensor = JackerySensor("solar_energy", coordinator, "ENTRY")
    last_sensor_data(sensor, restored_value)

    await sensor.async_added_to_hass()

    assert sensor.native_value is None
