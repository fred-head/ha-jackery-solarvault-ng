"""Device-confirmed state and write orchestration for local Jackery plans."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import time as WallTime
from typing import Any

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .protocol.plans import (
    ACTION_DELETE,
    ACTION_LIST,
    ACTION_SAVE,
    ALL_DAYS,
    MAX_SCHEDULE_ID,
    MAX_SCHEDULE_POWER,
    MAX_SCHEDULES,
    MAX_STORM_ID,
    MAX_STORM_WINDOWS,
    MAX_WINDOW_TIMESTAMP,
    TYPE_SCHEDULE,
    TYPE_STORM_DELETE,
    TYPE_STORM_QUERY,
    TYPE_STORM_SET,
    Schedule,
    StormWindow,
    parse_schedules,
    parse_storm_windows,
    schedule_minutes,
    schedule_request,
    storm_window_request,
    valid_id,
    wire_int,
)

# Two missed full-state polls make the list stale, regardless of other telemetry.
PLAN_TIMEOUT = 75
CONFIRM_TIMEOUT = 8
SCHEDULE_STORE_DELAY = 2
STORM_STORE_DELAY = 1


def plan_error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain="jackery",
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


class PlanList[Plan]:
    """Last complete list from the device and its platform listeners."""

    def __init__(self) -> None:
        self.plans: dict[str, Plan] = {}
        self.revision = 0
        self.received_at: float | None = None
        self._listeners: list[Callable[[], None]] = []

    @property
    def supported(self) -> bool:
        return self.revision > 0

    @property
    def available(self) -> bool:
        return self.received_at is not None and time.monotonic() - self.received_at < PLAN_TIMEOUT

    def listen(self, callback: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(callback)
        callback()
        return lambda: self._listeners.remove(callback)

    def notify(self) -> None:
        for callback in tuple(self._listeners):
            callback()

    def receive(self, plans: dict[str, Plan]) -> None:
        self.plans = plans
        self.revision += 1
        self.received_at = time.monotonic()
        self.notify()


class JackeryPlans:
    """Keep schedule, window and switch state scoped to a single SolarVault."""

    def __init__(
        self,
        publish: Callable[[int, dict[str, Any]], Awaitable[None]],
        control: Callable[[dict[str, Any]], Awaitable[None]],
        query_settings: Callable[[], Awaitable[None]],
    ) -> None:
        self.schedules = PlanList[Schedule]()
        self.storm = PlanList[StormWindow]()
        self._publish = publish
        self._control = control
        self._query_settings = query_settings
        self._lock = asyncio.Lock()
        self._changed = asyncio.Event()
        self._stopped = False
        self._work_mode: int | None = None
        self._work_mode_at = -float("inf")
        self._wps: bool | None = None
        self._wps_at = -float("inf")
        self._wps_revision = 0

    def start(self) -> None:
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True
        self.schedules.received_at = self.storm.received_at = None
        self._wps_at = self._work_mode_at = -float("inf")
        self._changed.set()

    @property
    def custom_mode(self) -> bool | None:
        if self._work_mode is None or time.monotonic() - self._work_mode_at >= PLAN_TIMEOUT:
            return None
        return self._work_mode == 4

    @property
    def storm_enabled(self) -> bool | None:
        if time.monotonic() - self._wps_at >= PLAN_TIMEOUT:
            return None
        return self._wps

    @property
    def running_window(self) -> StormWindow | None:
        if self.storm_enabled is not True:
            return None
        now = time.time()
        return next(
            (plan for plan in self.storm.plans.values() if plan.status == 1 and plan.start <= now < plan.end), None
        )

    def refresh_entities(self) -> None:
        """Check time-based availability and calendar transitions on the host timer."""
        self.schedules.notify()
        self.storm.notify()

    def observe_host(self, body: dict[str, Any]) -> None:
        """Observe only fields on this status message, never values from the cache."""
        now = time.monotonic()
        if "workMode" in body or "workModel" in body:
            old_mode = self.custom_mode
            mode = body.get("workMode")
            try:
                self._work_mode = wire_int(body.get("workModel") if mode is None else mode)
            except ValueError:
                self._work_mode = None
            self._work_mode_at = now
            if self.custom_mode != old_mode:
                self.schedules.notify()
        if "wps" in body:
            try:
                value = wire_int(body["wps"])
            except ValueError:
                return
            if value in (0, 1):
                old_wps = self.storm_enabled
                self._wps = bool(value)
                self._wps_at = now
                self._wps_revision += 1
                self._changed.set()
                if self.storm_enabled != old_wps:
                    self.storm.notify()

    def receive_schedules(self, body: dict[str, Any]) -> None:
        if (plans := parse_schedules(body)) is not None:
            self.schedules.receive(plans)
            self._changed.set()

    def receive_storm(self, body: dict[str, Any]) -> None:
        if (plans := parse_storm_windows(body)) is not None:
            self.storm.receive(plans)
            self._changed.set()

    async def async_query_schedules(self) -> None:
        await self._publish(TYPE_SCHEDULE, schedule_request(ACTION_LIST))

    async def async_query_storm(self) -> None:
        await self._publish(TYPE_STORM_QUERY, {})

    def _ensure_running(self) -> None:
        if self._stopped:
            raise plan_error("plan_device_unavailable")

    async def _wait_until(self, predicate: Callable[[], bool]) -> None:
        try:
            async with asyncio.timeout(CONFIRM_TIMEOUT):
                while True:
                    self._ensure_running()
                    if predicate():
                        return
                    self._changed.clear()
                    await self._changed.wait()
        except TimeoutError as err:
            raise HomeAssistantError(translation_domain="jackery", translation_key="plan_not_confirmed") from err

    async def _ensure_current(self, state: PlanList, query: Callable[[], Awaitable[None]], error: str) -> None:
        self._ensure_running()
        if not state.supported:
            raise plan_error(error)
        if not state.available:
            await query()
            await self._wait_until(lambda: state.available)

    async def _write_list(
        self,
        state: PlanList,
        query: Callable[[], Awaitable[None]],
        msg_type: int,
        body: dict[str, Any],
        confirmed: Callable[[], bool],
        store_delay: int,
    ) -> None:
        revision = state.revision

        def updated() -> bool:
            return state.revision > revision and confirmed()

        try:
            await self._publish(msg_type, body)
            if not updated():
                await asyncio.sleep(store_delay)
                self._ensure_running()
                await query()
            await self._wait_until(updated)
        except (Exception, asyncio.CancelledError):
            # A failed readback leaves the actual result unknown. Re-read before
            # the next edit, so retrying does not duplicate a write that landed.
            if not updated():
                state.received_at = None
                state.notify()
            raise

    async def async_save_schedule(
        self,
        plan_id: str | None = None,
        *,
        start: WallTime | None = None,
        end: WallTime | None = None,
        power: int | None = None,
        days: tuple[int, ...] | None = None,
        enabled: bool | None = None,
        require_existing: bool = False,
        require_custom: bool = False,
    ) -> str:
        async with self._lock:
            await self._ensure_current(self.schedules, self.async_query_schedules, "schedule_not_supported")
            if require_custom and self.custom_mode is not True:
                raise plan_error("schedule_custom_required")
            plans = self.schedules.plans
            if not plan_id:
                plan_id = _new_id(plans)
            if not valid_id(plan_id, MAX_SCHEDULE_ID):
                raise plan_error("schedule_invalid_id", max=str(MAX_SCHEDULE_ID))
            old = plans.get(plan_id)
            if require_existing and old is None:
                raise plan_error("schedule_unknown_id", id=plan_id)
            if old is None:
                if start is None or end is None or power is None:
                    raise plan_error("schedule_incomplete")
                old = Schedule(plan_id, start, end, ALL_DAYS, power, True)
            plan = replace(
                old,
                start=(start if start is not None else old.start).replace(second=0, microsecond=0, tzinfo=None),
                end=(end if end is not None else old.end).replace(second=0, microsecond=0, tzinfo=None),
                power=old.power if power is None else power,
                days=old.days if days is None else tuple(sorted(set(days))),
                enabled=old.enabled if enabled is None else enabled,
            )
            if plan == plans.get(plan_id):
                return plan_id
            _validate_schedule(plan, plans)
            await self._write_list(
                self.schedules,
                self.async_query_schedules,
                TYPE_SCHEDULE,
                schedule_request(ACTION_SAVE, plan),
                lambda: self.schedules.plans.get(plan_id) == plan,
                SCHEDULE_STORE_DELAY,
            )
            return plan_id

    async def async_delete_schedule(self, plan_id: str) -> None:
        async with self._lock:
            await self._ensure_current(self.schedules, self.async_query_schedules, "schedule_not_supported")
            if (plan := self.schedules.plans.get(plan_id)) is None:
                raise plan_error("schedule_unknown_id", id=plan_id)
            await self._write_list(
                self.schedules,
                self.async_query_schedules,
                TYPE_SCHEDULE,
                schedule_request(ACTION_DELETE, plan),
                lambda: plan_id not in self.schedules.plans,
                SCHEDULE_STORE_DELAY,
            )

    async def _set_storm_enabled(self, enabled: bool) -> None:
        if self.storm_enabled is enabled:
            return
        if self.storm_enabled is None:
            await self._query_settings()
            await self._wait_until(lambda: self.storm_enabled is not None)
            if self.storm_enabled is enabled:
                return
        revision = self._wps_revision
        try:
            await self._control({"wps": int(enabled)})
            if self._wps_revision == revision or self.storm_enabled is not enabled:
                await self._query_settings()
            await self._wait_until(lambda: self._wps_revision > revision and self.storm_enabled is enabled)
        except (Exception, asyncio.CancelledError):
            if self._wps_revision == revision or self.storm_enabled is not enabled:
                self._wps_at = -float("inf")
                self.storm.notify()
            raise

    async def async_set_storm_enabled(self, enabled: bool) -> None:
        async with self._lock:
            await self._ensure_current(self.storm, self.async_query_storm, "storm_not_supported")
            await self._set_storm_enabled(enabled)

    async def async_save_storm(
        self,
        start: int,
        end: int,
        plan_id: str | None = None,
        *,
        require_existing: bool = False,
    ) -> str:
        async with self._lock:
            await self._ensure_current(self.storm, self.async_query_storm, "storm_not_supported")
            if not plan_id:
                plan_id = _new_id(self.storm.plans)
            if not valid_id(plan_id, MAX_STORM_ID):
                raise plan_error("storm_invalid_id", max=str(MAX_STORM_ID))
            if end <= start:
                raise plan_error("storm_end_before_start")
            if end <= time.time():
                raise plan_error("storm_end_in_past")
            if start < 0 or end > MAX_WINDOW_TIMESTAMP:
                raise plan_error("storm_invalid_timestamp")
            old = self.storm.plans.get(plan_id)
            if old is None:
                if require_existing:
                    raise plan_error("storm_unknown_id", id=plan_id)
                if len(self.storm.plans) >= MAX_STORM_WINDOWS:
                    raise plan_error("storm_too_many", max=str(MAX_STORM_WINDOWS))
            await self._set_storm_enabled(True)

            def matches() -> bool:
                plan = self.storm.plans.get(plan_id)
                return plan is not None and (plan.start, plan.end) == (start, end)

            if not matches():
                await self._write_list(
                    self.storm,
                    self.async_query_storm,
                    TYPE_STORM_SET,
                    storm_window_request(StormWindow(plan_id, start, end)),
                    matches,
                    STORM_STORE_DELAY,
                )
            return plan_id

    async def async_delete_storm(self, plan_id: str) -> None:
        async with self._lock:
            await self._ensure_current(self.storm, self.async_query_storm, "storm_not_supported")
            if plan_id not in self.storm.plans:
                raise plan_error("storm_unknown_id", id=plan_id)
            await self._write_list(
                self.storm,
                self.async_query_storm,
                TYPE_STORM_DELETE,
                {"alertId": plan_id},
                lambda: plan_id not in self.storm.plans,
                STORM_STORE_DELAY,
            )


def _new_id(plans: dict[str, Any]) -> str:
    value = int(time.time())
    while str(value) in plans:
        value += 1
    return str(value)


def _validate_schedule(plan: Schedule, others: dict[str, Schedule]) -> None:
    if not 0 < abs(plan.power) <= MAX_SCHEDULE_POWER:
        raise plan_error("schedule_invalid_power", max=str(MAX_SCHEDULE_POWER))
    if plan.start == plan.end:
        raise plan_error("schedule_same_start_end")
    if not plan.days or set(plan.days) - set(ALL_DAYS):
        raise plan_error("schedule_no_day")
    if plan.id not in others and len(others) >= MAX_SCHEDULES:
        raise plan_error("schedule_too_many", max=str(MAX_SCHEDULES))
    minutes = schedule_minutes(plan)
    for other in others.values():
        if other.id != plan.id and minutes & schedule_minutes(other):
            raise plan_error("schedule_overlap", other=f"{other.start:%H:%M}-{other.end:%H:%M}")
