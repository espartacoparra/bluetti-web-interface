"""SQLite statistics store: one database file, created on first run and reopened afterwards.

The energy integration mirrors the browser logic it replaces (bluetti_monitor/web/stats.js):
  Wh += W * seconds / 3600, between two consecutive readings no more than 60 s apart.
Output power = AC output + DC output; a reading is "charging" when AC input > 0.
Failed reads and out-of-order readings change nothing.
"""

from __future__ import annotations

import json
import math
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

MAX_GAP_MS = 60_000
SAMPLE_EVERY_MS = 10_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS days (
    station_id TEXT NOT NULL,
    day TEXT NOT NULL,
    out_no_charge_wh REAL NOT NULL DEFAULT 0,
    out_charge_wh REAL NOT NULL DEFAULT 0,
    in_wh REAL NOT NULL DEFAULT 0,
    sec_charging REAL NOT NULL DEFAULT 0,
    sec_idle REAL NOT NULL DEFAULT 0,
    soc_min INTEGER,
    soc_max INTEGER,
    PRIMARY KEY (station_id, day)
);
CREATE TABLE IF NOT EXISTS samples (
    station_id TEXT NOT NULL,
    t_ms INTEGER NOT NULL,
    soc INTEGER,
    ac_in REAL,
    ac_out REAL,
    dc_out REAL,
    PRIMARY KEY (station_id, t_ms)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS station_state (
    station_id TEXT PRIMARY KEY,
    last_t_ms INTEGER,
    last_json TEXT,
    last_sample_t_ms INTEGER
);
"""

DAY_FIELDS = ("out_no_charge_wh", "out_charge_wh", "in_wh", "sec_charging", "sec_idle", "soc_min", "soc_max")
# Browser (localStorage) names of the day and sample fields, in the order the store writes them.
IMPORT_DAY_KEYS = ("outNoChargeWh", "outChargeWh", "inWh", "secCharging", "secIdle", "socMin", "socMax")
IMPORT_SAMPLE_KEYS = ("soc", "acIn", "acOut", "dcOut")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validated_import(station_id, days, samples) -> tuple[list[tuple], list[tuple]]:
    """Checks browser-saved statistics and returns them as table rows; raises ValueError."""
    if not isinstance(station_id, str) or not station_id:
        raise ValueError("station must be a non-empty string")
    if not isinstance(days, dict):
        raise ValueError("days must be an object")
    if not isinstance(samples, list):
        raise ValueError("samples must be a list")

    day_rows = []
    for day_key, day in days.items():
        try:
            datetime.strptime(day_key, "%Y-%m-%d")
        except (TypeError, ValueError):
            raise ValueError(f"invalid day {day_key!r}") from None
        if not isinstance(day, dict) or set(day) != set(IMPORT_DAY_KEYS):
            raise ValueError(f"day {day_key} must have exactly the statistics fields")
        values = []
        for key in IMPORT_DAY_KEYS:
            value = day[key]
            if value is not None and not _is_number(value):
                raise ValueError(f"day {day_key}: {key} must be a number or null")
            values.append(value)
        day_rows.append((station_id, day_key, *values))

    sample_rows = []
    for sample in samples:
        if not isinstance(sample, dict) or set(sample) != {"t", *IMPORT_SAMPLE_KEYS}:
            raise ValueError("each sample must have exactly t, soc, acIn, acOut and dcOut")
        t = sample["t"]
        if not isinstance(t, int) or isinstance(t, bool):
            raise ValueError("sample t must be an integer")
        values = []
        for key in IMPORT_SAMPLE_KEYS:
            value = sample[key]
            if value is not None and not _is_number(value):
                raise ValueError(f"sample {key} must be a number or null")
            values.append(value)
        sample_rows.append((station_id, t, *values))
    return day_rows, sample_rows


def _day_key(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).date().isoformat()


def _empty_day() -> dict:
    return {
        "outNoChargeWh": 0.0,
        "outChargeWh": 0.0,
        "inWh": 0.0,
        "secCharging": 0.0,
        "secIdle": 0.0,
        "socMin": None,
        "socMax": None,
    }


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._db.commit()
        # Per station: last accepted reading, time of last stored sample, and pending writes.
        self._last: dict[str, dict] = {}
        self._last_sample: dict[str, int | None] = {}
        self._days: dict[tuple[str, str], dict] = {}
        self._samples: list[tuple] = []
        self._loaded: set[str] = set()

    # ---------- recording ----------

    def _ensure_station(self, station_id: str) -> None:
        if station_id in self._loaded:
            return
        row = self._db.execute(
            "SELECT last_t_ms, last_json, last_sample_t_ms FROM station_state WHERE station_id = ?",
            (station_id,),
        ).fetchone()
        if row and row[1]:
            self._last[station_id] = {"t": row[0], **json.loads(row[1])}
        self._last_sample[station_id] = row[2] if row else None
        self._loaded.add(station_id)

    def _day(self, station_id: str, ms: int) -> dict:
        key = (station_id, _day_key(ms))
        if key not in self._days:
            stored = self._db.execute(
                "SELECT out_no_charge_wh, out_charge_wh, in_wh, sec_charging, sec_idle, soc_min, soc_max "
                "FROM days WHERE station_id = ? AND day = ?",
                key,
            ).fetchone()
            day = _empty_day()
            if stored:
                day.update(
                    outNoChargeWh=stored[0],
                    outChargeWh=stored[1],
                    inWh=stored[2],
                    secCharging=stored[3],
                    secIdle=stored[4],
                    socMin=stored[5],
                    socMax=stored[6],
                )
            self._days[key] = day
        return self._days[key]

    def record(self, station_id: str, reading: dict, now_ms: int) -> None:
        """Apply one reading taken at `now_ms` (epoch milliseconds)."""
        self._ensure_station(station_id)
        if not reading.get("connected", True):
            return
        last = self._last.get(station_id)
        if last is not None and now_ms <= last["t"]:
            return

        current = {
            "soc": reading.get("soc"),
            "acIn": reading.get("acIn") or 0,
            "acOut": reading.get("acOut") or 0,
            "dcOut": reading.get("dcOut") or 0,
        }

        if last is not None:
            dt = (now_ms - last["t"]) / 1000
            if 0 < dt <= MAX_GAP_MS / 1000:
                day = self._day(station_id, last["t"])
                out_wh = ((last["acOut"] + last["dcOut"]) * dt) / 3600
                if last["acIn"] > 0:
                    day["outChargeWh"] += out_wh
                    day["inWh"] += (last["acIn"] * dt) / 3600
                    day["secCharging"] += dt
                else:
                    day["outNoChargeWh"] += out_wh
                    day["secIdle"] += dt

        if current["soc"] is not None:
            day = self._day(station_id, now_ms)
            soc = current["soc"]
            day["socMin"] = soc if day["socMin"] is None else min(day["socMin"], soc)
            day["socMax"] = soc if day["socMax"] is None else max(day["socMax"], soc)

        last_sample = self._last_sample.get(station_id)
        if last_sample is None or now_ms - last_sample >= SAMPLE_EVERY_MS:
            self._samples.append((station_id, now_ms, current["soc"], current["acIn"], current["acOut"], current["dcOut"]))
            self._last_sample[station_id] = now_ms

        self._last[station_id] = {"t": now_ms, **current}

    # ---------- persistence ----------

    def flush(self) -> None:
        """Write pending days, samples and per-station state in one transaction."""
        with self._db:
            for (station_id, day_key), d in self._days.items():
                self._db.execute(
                    "INSERT INTO days (station_id, day, out_no_charge_wh, out_charge_wh, in_wh, "
                    "sec_charging, sec_idle, soc_min, soc_max) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (station_id, day) DO UPDATE SET "
                    "out_no_charge_wh = excluded.out_no_charge_wh, out_charge_wh = excluded.out_charge_wh, "
                    "in_wh = excluded.in_wh, sec_charging = excluded.sec_charging, sec_idle = excluded.sec_idle, "
                    "soc_min = excluded.soc_min, soc_max = excluded.soc_max",
                    (
                        station_id,
                        day_key,
                        d["outNoChargeWh"],
                        d["outChargeWh"],
                        d["inWh"],
                        d["secCharging"],
                        d["secIdle"],
                        d["socMin"],
                        d["socMax"],
                    ),
                )
            self._db.executemany(
                "INSERT OR REPLACE INTO samples (station_id, t_ms, soc, ac_in, ac_out, dc_out) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                self._samples,
            )
            for station_id, last in self._last.items():
                last_t = last["t"]
                body = {k: v for k, v in last.items() if k != "t"}
                self._db.execute(
                    "INSERT OR REPLACE INTO station_state (station_id, last_t_ms, last_json, last_sample_t_ms) "
                    "VALUES (?, ?, ?, ?)",
                    (station_id, last_t, json.dumps(body), self._last_sample.get(station_id)),
                )
        self._days.clear()
        self._samples.clear()

    def import_station(self, station_id: str, days: dict, samples: list) -> bool:
        """Store statistics saved by the browser, once per station.

        Returns False and writes nothing when the station already has day rows.
        Raises ValueError, writing nothing, when the data does not have the expected shape.
        """
        day_rows, sample_rows = _validated_import(station_id, days, samples)
        # Pending recorder writes go first: the check below then sees them, and a later
        # flush cannot overwrite the imported days.
        self.flush()
        with self._db:
            if self._db.execute("SELECT 1 FROM days WHERE station_id = ? LIMIT 1", (station_id,)).fetchone():
                return False
            self._db.executemany(
                "INSERT INTO days (station_id, day, out_no_charge_wh, out_charge_wh, in_wh, "
                "sec_charging, sec_idle, soc_min, soc_max) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                day_rows,
            )
            self._db.executemany(
                "INSERT OR REPLACE INTO samples (station_id, t_ms, soc, ac_in, ac_out, dc_out) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                sample_rows,
            )
        return True

    def load(self, station_id: str) -> dict:
        """Stored statistics for one station, in the shape stats.js displays."""
        days = {}
        for row in self._db.execute(
            "SELECT day, out_no_charge_wh, out_charge_wh, in_wh, sec_charging, sec_idle, soc_min, soc_max "
            "FROM days WHERE station_id = ? ORDER BY day",
            (station_id,),
        ):
            days[row[0]] = {
                "outNoChargeWh": row[1],
                "outChargeWh": row[2],
                "inWh": row[3],
                "secCharging": row[4],
                "secIdle": row[5],
                "socMin": row[6],
                "socMax": row[7],
            }
        samples = [
            {"t": r[0], "soc": r[1], "acIn": r[2], "acOut": r[3], "dcOut": r[4]}
            for r in self._db.execute(
                "SELECT t_ms, soc, ac_in, ac_out, dc_out FROM samples WHERE station_id = ? ORDER BY t_ms",
                (station_id,),
            )
        ]
        return {"days": days, "samples": samples}

    def close(self) -> None:
        self.flush()
        self._db.close()


class StatsRecorder:
    """Turns each good snapshot into a stored reading; flushes to disk every `flush_every` seconds.

    Keyed by the station serial, the same key the UI uses for its statistics.
    """

    def __init__(self, store: Store, *, clock: Callable[[], float] = time.time, flush_every: float = 10.0):
        self._store = store
        self._clock = clock
        self._flush_every = flush_every
        self._last_flush = clock()

    def __call__(self, snapshot) -> None:
        if not snapshot.connected or snapshot.device is None or not snapshot.device.serial:
            return
        now_ms = int(datetime.fromisoformat(snapshot.updated_at.replace("Z", "+00:00")).timestamp() * 1000)
        reading = {
            "connected": True,
            "soc": snapshot.battery_soc,
            "acIn": snapshot.ac_input_power,
            "acOut": snapshot.ac_output_power,
            "dcOut": snapshot.dc_output_power,
        }
        self._store.record(snapshot.device.serial, reading, now_ms)
        now = self._clock()
        if now - self._last_flush >= self._flush_every:
            self._store.flush()
            self._last_flush = now
