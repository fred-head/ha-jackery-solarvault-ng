"""Home Assistant actions that edit the SolarVault's local plans."""

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .plans import JackeryPlans, plan_error
from .protocol.plans import WEEKDAYS, wire_int


def _integer(value: object) -> int:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        return wire_int(value)
    except ValueError as err:
        raise vol.Invalid("expected a whole number") from err


SET_SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Optional("id"): cv.string,
        vol.Optional("power"): _integer,
        vol.Optional("start"): cv.time,
        vol.Optional("end"): cv.time,
        vol.Optional("days"): vol.All(cv.ensure_list, [vol.In(WEEKDAYS)]),
        vol.Optional("enabled"): cv.boolean,
        vol.Optional("config_entry_id"): cv.string,
    }
)
SET_STORM_SCHEMA = vol.Schema(
    {
        vol.Required("start"): cv.datetime,
        vol.Required("end"): cv.datetime,
        vol.Optional("id"): cv.string,
        vol.Optional("config_entry_id"): cv.string,
    }
)
DELETE_SCHEMA = vol.Schema(
    {
        vol.Required("id"): cv.string,
        vol.Optional("config_entry_id"): cv.string,
    }
)


def _plans(hass: HomeAssistant, call: ServiceCall) -> JackeryPlans:
    loaded = {
        entry.entry_id: data["coordinator"].plans
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
        and (data := hass.data.get(DOMAIN, {}).get(entry.entry_id)) is not None
    }
    entry_id = call.data.get("config_entry_id")
    if entry_id is None and len(loaded) == 1:
        return next(iter(loaded.values()))
    if entry_id not in loaded:
        raise plan_error("plan_select_device")
    return loaded[entry_id]


@callback
def async_register_services(hass: HomeAssistant) -> None:
    async def set_schedule(call: ServiceCall) -> None:
        days = call.data.get("days")
        await _plans(hass, call).async_save_schedule(
            call.data.get("id"),
            start=call.data.get("start"),
            end=call.data.get("end"),
            power=call.data.get("power"),
            enabled=call.data.get("enabled"),
            days=None if days is None else tuple(WEEKDAYS.index(day) for day in days),
        )

    async def delete_schedule(call: ServiceCall) -> None:
        await _plans(hass, call).async_delete_schedule(call.data["id"])

    async def set_storm(call: ServiceCall) -> None:
        await _plans(hass, call).async_save_storm(
            int(dt_util.as_utc(call.data["start"]).timestamp()),
            int(dt_util.as_utc(call.data["end"]).timestamp()),
            call.data.get("id"),
        )

    async def delete_storm(call: ServiceCall) -> None:
        await _plans(hass, call).async_delete_storm(call.data["id"])

    hass.services.async_register(DOMAIN, "set_schedule", set_schedule, schema=SET_SCHEDULE_SCHEMA)
    hass.services.async_register(DOMAIN, "delete_schedule", delete_schedule, schema=DELETE_SCHEMA)
    hass.services.async_register(DOMAIN, "set_storm_warning", set_storm, schema=SET_STORM_SCHEMA)
    hass.services.async_register(DOMAIN, "delete_storm_warning", delete_storm, schema=DELETE_SCHEMA)
