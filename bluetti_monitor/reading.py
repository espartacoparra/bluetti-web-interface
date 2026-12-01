"""Decode raw bluetti-bt-lib output into dashboard values (spec S4).

Invalid or missing values become None instead of raising, so one bad
register never hides the rest of the reading.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

MAX_SOC = 100


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    return None


def _battery_soc(value: Any) -> int | None:
    soc = _as_int(value)
    if soc is None or not 0 <= soc <= MAX_SOC:
        return None
    return soc


def _power(value: Any) -> int | None:
    watts = _as_int(value)
    if watts is None or watts < 0:
        return None
    return watts


def _hours(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    return float(value)


def decode_reading(parsed: dict) -> dict:
    """Map bluetti-bt-lib keys (e.g. total_battery_percent) to dashboard fields."""
    serial = parsed.get("device_sn")
    return {
        "battery_soc": _battery_soc(parsed.get("total_battery_percent")),
        "time_remaining_hours": _hours(parsed.get("time_remaining")),
        "ac_input_power": _power(parsed.get("ac_input_power")),
        "ac_output_power": _power(parsed.get("ac_output_power")),
        "dc_output_power": _power(parsed.get("dc_output_power")),
        "device_name": parsed.get("device_type") or None,
        "device_serial": str(serial) if serial is not None else None,
    }
