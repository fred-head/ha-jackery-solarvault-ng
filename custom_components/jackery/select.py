"""Jackery Select Platform."""
from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DOMAIN
from .entities.sensor_definitions import WORK_MODE_MAP as _WORK_MODE_OPTIONS
from .identity import auto_standby_select_unique_id

if TYPE_CHECKING:
    from .sensor import JackeryDataCoordinator

_LOGGER = logging.getLogger(__name__)

# autoStandby: 0=Invalid, 1=Standby, 2=On
_AUTO_STANDBY_OPTIONS: dict[str, int] = {
    "invalid": 0,
    "standby": 1,
    "on": 2,
}
_AUTO_STANDBY_VALUE_TO_OPTION: dict[int, str] = {v: k for k, v in _AUTO_STANDBY_OPTIONS.items()}

_WORK_MODE_OPTION_TO_VALUE: dict[str, int] = {v: k for k, v in _WORK_MODE_OPTIONS.items()}

# These language-independent option IDs map only to the four choices exposed
# by the official Jackery app. The device field itself is an integer minute
# count; unsupported reported values are preserved but never rounded.
OFF_GRID_AUTO_SHUTDOWN_TIMER_OPTIONS: dict[str, int] = {
    "two_hours": 120,
    "eight_hours": 480,
    "twelve_hours": 720,
    "twenty_four_hours": 1440,
}
_OFF_GRID_AUTO_SHUTDOWN_TIMER_VALUE_TO_OPTION = {
    value: option for option, value in OFF_GRID_AUTO_SHUTDOWN_TIMER_OPTIONS.items()
}
_OFF_GRID_TIMER_REPEAT_WINDOW = 15.0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Jackery select entities."""
    coordinator: JackeryDataCoordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    if coordinator is None:
        _LOGGER.warning("Coordinator not ready for selects")
        return

    async_add_entities([
        JackeryAutoStandbySelect(coordinator=coordinator, config_entry_id=config_entry.entry_id),
        JackeryWorkModeSelect(coordinator=coordinator, config_entry_id=config_entry.entry_id),
        JackeryOffGridAutoShutdownTimerSelect(
            coordinator=coordinator, config_entry_id=config_entry.entry_id
        ),
    ])


def _exact_integer(value: object) -> int | None:
    """Parse an integer-valued protocol field without truncating fractions."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except (ValueError, OverflowError):
            return None
    return None


class JackeryOffGridAutoShutdownTimerSelect(SelectEntity):
    """Four-choice timer for the off-grid automatic shutdown setting."""

    def __init__(self, coordinator: JackeryDataCoordinator, config_entry_id: str) -> None:
        self._coordinator = coordinator
        self._reported_value: object | None = None
        self._reported_minutes: int | None = None
        self._pending_minutes: int | None = None
        self._pending_at = 0.0
        device_sn = coordinator._device_sn or config_entry_id
        self._attr_translation_key = "off_grid_auto_shutdown_timer"
        self._attr_icon = "mdi:timer-outline"
        self._attr_options = list(OFF_GRID_AUTO_SHUTDOWN_TIMER_OPTIONS)
        self._attr_has_entity_name = True
        self._attr_unique_id = f"jackery_{device_sn}_off_grid_auto_shutdown_timer_select"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, device_sn)},
            "name": "Jackery",
            "manufacturer": "Jackery",
            "model": "Energy Monitor",
        }

    @property
    def should_poll(self) -> bool:
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._reported_value is None:
            return {}
        supported = self._reported_minutes in _OFF_GRID_AUTO_SHUTDOWN_TIMER_VALUE_TO_OPTION
        attributes: dict[str, Any] = {"reported_value_supported": supported}
        if not supported:
            attributes["unsupported_device_value"] = self._reported_value
        return attributes

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._coordinator.register_sensor("main_select_offGridTime", self)

    async def async_will_remove_from_hass(self) -> None:
        self._coordinator.unregister_sensor("main_select_offGridTime")
        await super().async_will_remove_from_hass()

    def _update_from_coordinator(self, data: dict) -> None:
        if "offGridTime" not in data or data["offGridTime"] is None:
            return

        self._reported_value = data["offGridTime"]
        self._reported_minutes = _exact_integer(self._reported_value)
        self._pending_minutes = None
        self._attr_current_option = (
            _OFF_GRID_AUTO_SHUTDOWN_TIMER_VALUE_TO_OPTION.get(self._reported_minutes)
            if self._reported_minutes is not None
            else None
        )
        self._attr_available = True
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        value = OFF_GRID_AUTO_SHUTDOWN_TIMER_OPTIONS.get(option)
        if value is None:
            return

        # A reported current value is the only basis for suppressing a write.
        # The pending window only prevents duplicate publishes when no device
        # read-back has arrived yet; it never changes the displayed state/cache.
        if self._reported_minutes == value:
            return
        if _exact_integer(self._coordinator._data_cache.get("offGridDown")) != 1:
            raise HomeAssistantError(
                "Enable Off-grid Auto Shutdown before changing its timer."
            )

        now = time.monotonic()
        if (
            self._pending_minutes == value
            and now - self._pending_at < _OFF_GRID_TIMER_REPEAT_WINDOW
        ):
            return

        self._pending_minutes = value
        self._pending_at = now
        try:
            await self._coordinator.async_control_off_grid_auto_shutdown("offGridTime", value)
        except BaseException:
            self._pending_minutes = None
            raise


class JackeryAutoStandbySelect(SelectEntity):
    """Auto Standby mode selector (autoStandby field, cmd=5)."""

    def __init__(self, coordinator: JackeryDataCoordinator, config_entry_id: str) -> None:
        self._coordinator = coordinator
        self._config_entry_id = config_entry_id
        device_sn = coordinator._device_sn or config_entry_id
        self._attr_translation_key = "auto_standby"
        self._attr_icon = "mdi:power-sleep"
        self._attr_options = list(_AUTO_STANDBY_OPTIONS.keys())
        self._attr_has_entity_name = True
        self._attr_unique_id = auto_standby_select_unique_id(device_sn)
        self._attr_device_info = {
            "identifiers": {(DOMAIN, device_sn)},
            "name": "Jackery",
            "manufacturer": "Jackery",
            "model": "Energy Monitor",
        }

    @property
    def should_poll(self) -> bool:
        return False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._coordinator.register_sensor("main_select_autoStandby", self)

    async def async_will_remove_from_hass(self) -> None:
        self._coordinator.unregister_sensor("main_select_autoStandby")
        await super().async_will_remove_from_hass()

    def _update_from_coordinator(self, data: dict) -> None:
        val = data.get("autoStandby")
        if val is None:
            return
        try:
            option = _AUTO_STANDBY_VALUE_TO_OPTION.get(int(val))
            if option is not None:
                self._attr_current_option = option
                self._attr_available = True
                self.async_write_ha_state()
        except (TypeError, ValueError):
            pass

    async def async_select_option(self, option: str) -> None:
        value = _AUTO_STANDBY_OPTIONS.get(option)
        if value is None:
            return
        # Fix B1: optimistic cache update prevents _distribute_data reverting state (v1.3.1 pattern)
        self._attr_current_option = option
        self.async_write_ha_state()
        self._coordinator._data_cache["autoStandby"] = value
        await self._coordinator.async_control_main_device({"autoStandby": value})


class JackeryWorkModeSelect(SelectEntity):
    """Operating mode selector (workModel field, cmd=5).

    Type-106 reports this as `workModel`; the coordinator aliases it to `workMode`.
    Writes use `workModel` as the device field name.
    Option keys are translation keys (e.g. "self_consumption") mapped to device integers.
    """

    def __init__(self, coordinator: JackeryDataCoordinator, config_entry_id: str) -> None:
        self._coordinator = coordinator
        device_sn = coordinator._device_sn or config_entry_id
        self._attr_translation_key = "work_mode"
        self._attr_icon = "mdi:cog-outline"
        self._attr_options = list(_WORK_MODE_OPTIONS.values())
        self._attr_has_entity_name = True
        self._attr_unique_id = f"jackery_{device_sn}_work_mode_select"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, device_sn)},
            "name": "Jackery",
            "manufacturer": "Jackery",
            "model": "Energy Monitor",
        }

    @property
    def should_poll(self) -> bool:
        return False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._coordinator.register_sensor("main_select_workModel", self)

    async def async_will_remove_from_hass(self) -> None:
        self._coordinator.unregister_sensor("main_select_workModel")
        await super().async_will_remove_from_hass()

    def _update_from_coordinator(self, data: dict) -> None:
        val = data.get("workMode")
        if val is None:
            return
        try:
            option = _WORK_MODE_OPTIONS.get(int(val))
            if option is not None:
                self._attr_current_option = option
                self._attr_available = True
                self.async_write_ha_state()
        except (TypeError, ValueError):
            pass

    async def async_select_option(self, option: str) -> None:
        value = _WORK_MODE_OPTION_TO_VALUE.get(option)
        if value is None:
            return
        # Optimistic: update UI and coordinator cache immediately so periodic
        # _distribute_data calls don't revert the state before type-106 confirms.
        self._attr_current_option = option
        self.async_write_ha_state()
        self._coordinator._data_cache["workMode"] = value
        self._coordinator._data_cache["workModel"] = value
        await self._coordinator.async_control_main_device({"workModel": value})


