"""Normalize live battery measurements from a Type-101 battery pack row."""

import math
from dataclasses import dataclass
from typing import Any


def _measurement(value: Any) -> float | None:
    """Accept finite, nonnegative JSON numbers, including zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _temperature(value: Any) -> float | None:
    """Accept finite JSON temperatures, including values below zero Celsius."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


@dataclass(frozen=True, slots=True)
class BatteryPackReport:
    """Keep the wire row alongside the validated measurements."""

    raw: dict[str, Any]
    values: dict[str, float | None]
    disconnected: bool


def parse_battery_pack(row: dict[str, Any]) -> BatteryPackReport | None:
    """Accept actual measurements or an explicit disconnect indication."""
    comm_state = row.get("commState")
    if comm_state is not None and (type(comm_state) is not int or comm_state not in (0, 1)):
        return None
    if comm_state == 0:
        return BatteryPackReport(row, {}, disconnected=True)

    soc = _measurement(row.get("batSoc"))
    values = {
        "batSoc": soc if soc is not None and soc <= 100 else None,
        "inPw": _measurement(row.get("inPw")),
        "outPw": _measurement(row.get("outPw")),
        "cellTemp": _temperature(row.get("cellTemp")),
    }
    if all(value is None for value in values.values()):
        return None

    # An idle BP2500 omits the power fields. An explicitly invalid value is
    # still missing data, and an empty row cannot make a pack appear online.
    for key in ("inPw", "outPw"):
        if key not in row:
            values[key] = 0.0
    return BatteryPackReport(row, values, disconnected=False)
