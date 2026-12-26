"""Wire formats for Custom mode schedules and Storm Warning windows."""

from dataclasses import dataclass
from datetime import time
from typing import Any

TYPE_SCHEDULE = 104
TYPE_STORM_SET = 40
TYPE_STORM_DELETE = 41
TYPE_STORM_QUERY = 42
TYPE_STORM_LIST = 43

ACTION_SAVE = 1
ACTION_DELETE = 2
ACTION_LIST = 4
TASK_TYPE_SCHEDULE = 2
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ALL_DAYS = tuple(range(7))

MAX_SCHEDULE_POWER = 2500
MAX_SCHEDULES = 20
MAX_STORM_WINDOWS = 10
MAX_SCHEDULE_ID = 12
MAX_STORM_ID = 23
# Leave room for timezone conversion at the end of Python's datetime range.
MAX_WINDOW_TIMESTAMP = 253402214399


@dataclass(frozen=True, slots=True)
class Schedule:
    id: str
    start: time
    end: time
    days: tuple[int, ...]
    power: int
    enabled: bool


@dataclass(frozen=True, slots=True)
class StormWindow:
    id: str
    start: int
    end: int
    status: int = 0


def valid_id(value: str, max_length: int) -> bool:
    """Device IDs fit fixed buffers and cannot contain control characters."""
    return 0 < len(value) <= max_length and value.isascii() and value.isprintable()


def wire_int(value: Any) -> int:
    """Accept an integer or its string representation, without truncation."""
    if type(value) not in (int, str):
        raise ValueError
    return int(value)


def _wire_id(value: Any, max_length: int) -> str:
    if type(value) not in (str, int) or not valid_id(str(value), max_length):
        raise ValueError
    return str(value)


def _wall_time(value: str) -> time:
    parsed = time.fromisoformat(value)
    if parsed.strftime("%H:%M") != value:
        raise ValueError
    return parsed


def parse_schedules(body: dict[str, Any]) -> dict[str, Schedule] | None:
    """Only action 4 contains the whole list. Reject incomplete snapshots."""
    tasks = body.get("tasks")
    if (
        body.get("actionType") != ACTION_LIST
        or body.get("taskType") != TASK_TYPE_SCHEDULE
        or not isinstance(tasks, list)
    ):
        return None
    plans: dict[str, Schedule] = {}
    try:
        for item in tasks:
            plan_id = _wire_id(item["tid"], MAX_SCHEDULE_ID)
            mode = wire_int(item["mode"])
            power = wire_int(item["pw"])
            loops = item["loops"]
            enabled = wire_int(item.get("sysSwitch", 1))
            if (
                plan_id in plans
                or mode not in (1, 2)
                or power < 0
                or not isinstance(loops, str)
                or len(loops) != 7
                or set(loops) - {"0", "1"}
                or enabled not in (0, 1)
            ):
                return None
            plans[plan_id] = Schedule(
                plan_id,
                _wall_time(item["start"]),
                _wall_time(item["end"]),
                tuple(index for index, flag in enumerate(loops) if flag == "1"),
                -power if mode == 1 else power,
                bool(enabled),
            )
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return plans


def schedule_request(action: int, plan: Schedule | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"actionType": action, "taskType": TASK_TYPE_SCHEDULE}
    if plan is not None:
        # Even a partial Home Assistant update sends the complete device entry.
        body["tasks"] = [
            {
                "tid": plan.id,
                "loops": "".join("1" if day in plan.days else "0" for day in ALL_DAYS),
                "start": plan.start.strftime("%H:%M"),
                "end": plan.end.strftime("%H:%M"),
                "mode": 1 if plan.power < 0 else 2,
                "pw": abs(plan.power),
                "sysSwitch": int(plan.enabled),
            }
        ]
    return body


def parse_storm_windows(body: dict[str, Any]) -> dict[str, StormWindow] | None:
    """Read the device's list of one-off windows in Unix seconds."""
    items = body.get("storm")
    if not isinstance(items, list):
        return None
    plans: dict[str, StormWindow] = {}
    try:
        for item in items:
            plan_id = _wire_id(item["alertId"], MAX_STORM_ID)
            start = wire_int(item["startTs"])
            end = wire_int(item["endTs"])
            if plan_id in plans or not 0 <= start < end <= MAX_WINDOW_TIMESTAMP:
                return None
            plans[plan_id] = StormWindow(plan_id, start, end, wire_int(item.get("status", 0)))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return plans


def storm_window_request(window: StormWindow) -> dict[str, Any]:
    return {"alertId": window.id, "manual": 1, "startTs": window.start, "endTs": window.end}


def schedule_minutes(plan: Schedule) -> set[int]:
    """Firmware checks overlap by time of day, ignoring weekdays and enabled."""
    start = plan.start.hour * 60 + plan.start.minute
    end = plan.end.hour * 60 + plan.end.minute
    if end <= start:
        end += 1440
    return {minute % 1440 for minute in range(start, end)}
