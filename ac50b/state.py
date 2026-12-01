"""Snapshot model and its JSON contract (spec S3, S5).

The snapshot lives only in memory. A failed poll keeps the last good values
("stale-but-useful") and only updates the attempt timestamp and error.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone


@dataclass(frozen=True)
class DeviceInfo:
    name: str | None
    serial: str | None
    address: str | None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Snapshot:
    connected: bool
    source: str
    device: DeviceInfo | None
    battery_soc: int | None = None
    time_remaining_hours: float | None = None
    ac_input_power: int | None = None
    ac_output_power: int | None = None
    dc_output_power: int | None = None
    updated_at: str | None = None
    last_attempt_at: str | None = None
    error: str | None = None
    poll_interval: float = 20.0

    def to_dict(self) -> dict:
        return {
            "connected": self.connected,
            "source": self.source,
            "device": self.device.to_dict() if self.device else None,
            "battery_soc": self.battery_soc,
            "time_remaining_hours": self.time_remaining_hours,
            "ac_input_power": self.ac_input_power,
            "ac_output_power": self.ac_output_power,
            "dc_output_power": self.dc_output_power,
            "updated_at": self.updated_at,
            "last_attempt_at": self.last_attempt_at,
            "error": self.error,
            "poll_interval": self.poll_interval,
        }

    def as_disconnected(self, error: str, attempt_at: str) -> "Snapshot":
        """Mark a failed attempt while keeping the last good reading."""
        return replace(self, connected=False, error=error, last_attempt_at=attempt_at)


def utc_now_iso() -> str:
    """Current UTC time as ISO 8601 with millisecond precision and a 'Z' suffix."""
    now = datetime.now(timezone.utc)
    return now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
