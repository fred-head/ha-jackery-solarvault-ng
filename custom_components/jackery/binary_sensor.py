"""Binary sensors for local schedules and Storm Warning windows."""

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .entities.plans import JackeryPlanEntity, add_when_supported
from .sensor import JackeryDataCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entry.async_on_unload(
        add_when_supported(
            coordinator.plans.schedules,
            async_add_entities,
            lambda: [JackerySchedulesActive(coordinator, entry.entry_id)],
        )
    )
    entry.async_on_unload(
        add_when_supported(
            coordinator.plans.storm,
            async_add_entities,
            lambda: [JackeryStormRunning(coordinator, entry.entry_id)],
        )
    )


class JackerySchedulesActive(JackeryPlanEntity, BinarySensorEntity):
    """Whether the device is in the mode that executes schedules."""

    _attr_icon = "mdi:calendar-check-outline"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "schedules_active", coordinator.plans.schedules)

    @property
    def is_on(self) -> bool | None:
        return self._plans.custom_mode

    def _presentation(self) -> bool | None:
        return self.is_on


class JackeryStormRunning(JackeryPlanEntity, BinarySensorEntity):
    """A window reports running and the device's Storm Warning switch is on."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:weather-lightning-rainy"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "storm_warning_running", coordinator.plans.storm)

    @property
    def is_on(self) -> bool | None:
        if self._plans.storm_enabled is None:
            return None
        return self._plans.running_window is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (window := self._plans.running_window) is None:
            return {}
        return {
            "id": window.id,
            "start": dt_util.utc_from_timestamp(window.start).isoformat(),
            "end": dt_util.utc_from_timestamp(window.end).isoformat(),
        }

    def _presentation(self) -> tuple[bool | None, Any]:
        return self.is_on, self._plans.running_window
