"""Calendars for the two local Jackery plan types."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEntityFeature, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .entities.plans import JackeryPlanEntity, add_when_supported
from .plans import plan_error
from .protocol.plans import ALL_DAYS, Schedule, StormWindow
from .sensor import JackeryDataCoordinator

_WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_DISABLED = "⏸"
_TITLE = re.compile(r"\s*([+\-−–]?)\s*([0-9]{1,6})\s*[wW]?\s*(⏸\ufe0f?)?\s*")
_STORM_SUMMARY = {"de": "Sturmwarnung", "fr": "Alerte tempête"}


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
            lambda: [JackeryScheduleCalendar(coordinator, entry.entry_id)],
        )
    )
    entry.async_on_unload(
        add_when_supported(
            coordinator.plans.storm,
            async_add_entities,
            lambda: [JackeryStormCalendar(coordinator, entry.entry_id)],
        )
    )


class JackeryPlanCalendar(JackeryPlanEntity, CalendarEntity):
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT | CalendarEntityFeature.UPDATE_EVENT | CalendarEntityFeature.DELETE_EVENT
    )

    def _presentation(self) -> CalendarEvent | None:
        return self.event

    def _refresh(self) -> None:
        # Older HA versions update the state entity but have no way to push
        # changes to an already open calendar view.
        if getattr(self, "_last_plans", None) != self._state.plans:
            self._last_plans = self._state.plans
            notify = getattr(self, "async_update_event_listeners", None)
            if callable(notify):
                notify()
        super()._refresh()


class JackeryStormCalendar(JackeryPlanCalendar):
    _attr_icon = "mdi:weather-lightning"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "storm_warning", coordinator.plans.storm)

    def _event(self, plan: StormWindow) -> CalendarEvent:
        return CalendarEvent(
            summary=_STORM_SUMMARY.get(self.hass.config.language, "Storm Warning"),
            start=dt_util.as_local(dt_util.utc_from_timestamp(plan.start)),
            end=dt_util.as_local(dt_util.utc_from_timestamp(plan.end)),
            uid=plan.id,
        )

    @property
    def event(self) -> CalendarEvent | None:
        if not self.available:
            return None
        now = dt_util.utcnow().timestamp()
        plan = min(
            (plan for plan in self._plans.storm.plans.values() if plan.end > now),
            key=lambda item: (item.start, item.id),
            default=None,
        )
        return None if plan is None else self._event(plan)

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        if not self.available:
            return []
        start, end = start_date.timestamp(), end_date.timestamp()
        return sorted(
            (self._event(plan) for plan in self._plans.storm.plans.values() if plan.end > start and plan.start < end),
            key=lambda event: event.start,
        )

    async def async_create_event(self, **kwargs: Any) -> None:
        await self._plans.async_save_storm(*_storm_times(kwargs))

    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        if recurrence_id or recurrence_range:
            raise plan_error("storm_only_single_events")
        await self._plans.async_save_storm(*_storm_times(event), uid, require_existing=True)

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        if recurrence_id or recurrence_range:
            raise plan_error("storm_only_single_events")
        await self._plans.async_delete_storm(uid)


def _storm_times(event: dict[str, Any]) -> tuple[int, int]:
    start, end = event.get("dtstart"), event.get("dtend")
    if event.get("rrule") or not isinstance(start, datetime) or not isinstance(end, datetime):
        raise plan_error("storm_only_single_events")
    return int(dt_util.as_utc(start).timestamp()), int(dt_util.as_utc(end).timestamp())


class JackeryScheduleCalendar(JackeryPlanCalendar):
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "schedule", coordinator.plans.schedules)

    def _events(self, first: datetime, last: datetime, *, enabled_only: bool = False) -> list[CalendarEvent]:
        if not self.available:
            return []
        plans = self._plans.schedules.plans.values()
        tz = dt_util.get_default_time_zone()
        day = dt_util.as_local(first).date() - timedelta(days=1)
        last_day = dt_util.as_local(last).date()
        events = []
        while day <= last_day:
            for plan in plans:
                if day.weekday() not in plan.days or (enabled_only and not plan.enabled):
                    continue
                start = datetime.combine(day, plan.start, tz)
                end_day = day + timedelta(days=1) if plan.end <= plan.start else day
                end = datetime.combine(end_day, plan.end, tz)
                if end.timestamp() > first.timestamp() and start.timestamp() < last.timestamp():
                    events.append(_schedule_event(plan, start, end))
            day += timedelta(days=1)
        return sorted(events, key=lambda event: event.start)

    @property
    def event(self) -> CalendarEvent | None:
        now = dt_util.now()
        return next(iter(self._events(now, now + timedelta(days=8), enabled_only=True)), None)

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        return self._events(start_date, end_date)

    async def async_create_event(self, **kwargs: Any) -> None:
        await self._plans.async_save_schedule(**_schedule_values(kwargs))

    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        _require_series(recurrence_id, recurrence_range)
        await self._plans.async_save_schedule(uid, require_existing=True, **_schedule_values(event))

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        _require_series(recurrence_id, recurrence_range)
        await self._plans.async_delete_schedule(uid)


def _schedule_event(plan: Schedule, start: datetime, end: datetime) -> CalendarEvent:
    rule = (
        "FREQ=DAILY" if plan.days == ALL_DAYS else "FREQ=WEEKLY;BYDAY=" + ",".join(_WEEKDAYS[day] for day in plan.days)
    )
    return CalendarEvent(
        summary=f"{plan.power} W" + ("" if plan.enabled else f" {_DISABLED}"),
        start=start,
        end=end,
        uid=plan.id,
        rrule=rule,
        recurrence_id=start.strftime("%Y%m%dT%H%M%S"),
    )


def _require_series(recurrence_id: str | None, recurrence_range: str | None) -> None:
    if recurrence_id and recurrence_range != "THISANDFUTURE":
        raise plan_error("schedule_only_series")


def _schedule_values(event: dict[str, Any]) -> dict[str, Any]:
    start, end = event.get("dtstart"), event.get("dtend")
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        raise plan_error("schedule_times")
    start, end = dt_util.as_local(start), dt_util.as_local(end)
    if not timedelta() < end.replace(tzinfo=None) - start.replace(tzinfo=None) < timedelta(days=1):
        raise plan_error("schedule_times")
    title = event.get("summary")
    if not isinstance(title, str) or (match := _TITLE.fullmatch(title)) is None:
        raise plan_error("schedule_invalid_title")
    sign, watts, disabled = match.groups()
    return {
        "start": start.time(),
        "end": end.time(),
        "days": _recurrence_days(event.get("rrule"), start),
        "power": -int(watts) if sign in ("-", "−", "–") else int(watts),
        "enabled": disabled is None,
    }


def _recurrence_days(rule: str | None, start: datetime) -> tuple[int, ...]:
    if not rule:
        raise plan_error("schedule_repeat_required")
    parts: dict[str, str] = {}
    for field in rule.upper().split(";"):
        key, sep, value = field.partition("=")
        if not sep or key in parts or not value:
            raise plan_error("schedule_repeat_unsupported")
        parts[key] = value
    frequency = parts.pop("FREQ", None)
    interval = parts.pop("INTERVAL", "1")
    # Week-start does not change the selected weekdays at an interval of one.
    week_start = parts.pop("WKST", "MO")
    days = parts.pop("BYDAY", None)
    if frequency not in ("DAILY", "WEEKLY") or interval != "1" or week_start not in _WEEKDAYS or parts:
        raise plan_error("schedule_repeat_unsupported")
    if days is None:
        return ALL_DAYS if frequency == "DAILY" else (start.weekday(),)
    try:
        return tuple(sorted({_WEEKDAYS.index(day) for day in days.split(",")}))
    except ValueError as err:
        raise plan_error("schedule_repeat_unsupported") from err
