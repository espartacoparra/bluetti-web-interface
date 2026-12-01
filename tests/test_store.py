"""Tests for the SQLite statistics store: creation, reopen, energy integration (spec S5, revised)."""

from bluetti_monitor.store import Store


def reading(t_ms, *, soc=50, ac_in=0, ac_out=0, dc_out=0, connected=True):
    return {
        "t": t_ms,
        "connected": connected,
        "soc": soc,
        "acIn": ac_in,
        "acOut": ac_out,
        "dcOut": dc_out,
    }


def test_creates_database_file_on_first_open(tmp_path):
    path = tmp_path / "data" / "bluetti-monitor.sqlite3"

    store = Store(path)
    store.close()

    assert path.is_file()


def test_reopening_keeps_stored_days_and_samples(tmp_path):
    path = tmp_path / "bluetti-monitor.sqlite3"
    first = Store(path)
    first.record("SER1", reading(0, ac_out=100), now_ms=0)
    first.record("SER1", reading(10_000, ac_out=100), now_ms=10_000)
    first.flush()
    first.close()

    second = Store(path)
    state = second.load("SER1")
    second.close()

    assert len(state["samples"]) >= 1
    assert sum(d["outNoChargeWh"] for d in state["days"].values()) > 0


def test_energy_is_integrated_from_power_over_time(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    # 100 W output during one hour, read every 60 s -> 100 Wh without charging.
    for i in range(61):
        store.record("SER1", reading(i * 60_000, ac_out=100), now_ms=i * 60_000)
    store.flush()
    state = store.load("SER1")
    store.close()

    day = next(iter(state["days"].values()))
    assert round(day["outNoChargeWh"]) == 100


def test_charging_counts_as_charge_consumption(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    for i in range(3):
        store.record("SER1", reading(i * 60_000, ac_in=200, ac_out=50), now_ms=i * 60_000)
    store.flush()
    state = store.load("SER1")
    store.close()

    day = next(iter(state["days"].values()))
    assert day["outChargeWh"] > 0
    assert day["outNoChargeWh"] == 0
    assert day["inWh"] > 0


def test_gaps_longer_than_sixty_seconds_are_not_integrated(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.record("SER1", reading(0, ac_out=100), now_ms=0)
    store.record("SER1", reading(3_600_000, ac_out=100), now_ms=3_600_000)
    store.flush()
    state = store.load("SER1")
    store.close()

    assert sum(d["outNoChargeWh"] for d in state["days"].values()) == 0


def test_failed_reads_do_not_change_stats(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.record("SER1", reading(0, ac_out=100), now_ms=0)
    store.record("SER1", reading(60_000, ac_out=100, connected=False), now_ms=60_000)
    store.flush()
    state = store.load("SER1")
    store.close()

    assert sum(d["outNoChargeWh"] for d in state["days"].values()) == 0


def test_stations_are_stored_separately(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.record("SER1", reading(0, soc=80), now_ms=0)
    store.record("SER2", reading(0, soc=20), now_ms=0)
    store.flush()
    a = store.load("SER1")
    b = store.load("SER2")
    store.close()

    assert next(iter(a["days"].values()))["socMin"] == 80
    assert next(iter(b["days"].values()))["socMin"] == 20


def test_samples_are_written_every_ten_seconds(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    for i in range(0, 61):  # one reading per second for a minute
        store.record("SER1", reading(i * 1000, ac_out=10), now_ms=i * 1000)
    store.flush()
    state = store.load("SER1")
    store.close()

    assert len(state["samples"]) == 7  # t = 0, 10, 20, ..., 60 s


class FakeStore:
    def __init__(self):
        self.records = []
        self.flushes = 0

    def record(self, station_id, reading, now_ms):
        self.records.append((station_id, now_ms, reading["connected"]))

    def flush(self):
        self.flushes += 1


def test_recorder_uses_serial_and_flushes_every_ten_seconds():
    from bluetti_monitor.state import DeviceInfo, Snapshot
    from bluetti_monitor.store import StatsRecorder

    clock = {"now": 0.0}
    store = FakeStore()
    recorder = StatsRecorder(store, clock=lambda: clock["now"], flush_every=10.0)

    snap = Snapshot(
        connected=True,
        source="ble",
        device=DeviceInfo(name="AC50B", serial="2408000123456", address="AA:BB"),
        battery_soc=70,
        ac_output_power=100,
        updated_at="2025-01-01T00:00:00.000Z",
    )
    recorder(snap)
    assert store.records == [("2408000123456", 1735689600000, True)]
    assert store.flushes == 0  # first reading: no flush yet

    clock["now"] = 10.0
    recorder(snap)
    assert store.flushes == 1  # 10 s later: flushed

    failed = Snapshot(connected=False, source="ble", device=snap.device)
    recorder(failed)
    assert len(store.records) == 2  # a failed poll is not recorded


async def test_poll_once_passes_each_good_reading_to_on_reading():
    from bluetti_monitor.poller import StateHub, poll_once
    from bluetti_monitor.state import Snapshot

    seen = []
    hub = StateHub(Snapshot(connected=False, source="ble", device=None))

    async def good():
        return {"device_name": "AC50B", "device_serial": 2408000123456, "total_battery_percent": 50}

    async def none():
        return None

    await poll_once(hub, good, address="AA:BB", source="ble", interval=20.0, on_reading=seen.append)
    await poll_once(hub, none, address="AA:BB", source="ble", interval=20.0, on_reading=seen.append)

    assert len(seen) == 1
    assert seen[0].connected is True


async def test_poll_once_readings_reach_the_database_after_reopen(tmp_path):
    from bluetti_monitor.poller import StateHub, poll_once
    from bluetti_monitor.state import Snapshot
    from bluetti_monitor.store import StatsRecorder

    path = tmp_path / "bluetti-monitor.sqlite3"
    store = Store(path)
    hub = StateHub(Snapshot(connected=False, source="ble", device=None))

    async def read():
        return {
            "device_name": "AC50B",
            "device_sn": 2408000123456,
            "total_battery_percent": 66,
            "ac_output_power": 120,
            "dc_output_power": 22,
            "ac_input_power": 0,
        }

    for _ in range(3):
        await poll_once(hub, read, address="AA:BB", source="ble", interval=0.3, on_reading=StatsRecorder(store))
    store.close()

    reopened = Store(path)
    state = reopened.load("2408000123456")
    reopened.close()

    assert len(state["samples"]) >= 1
    assert sum(d["outNoChargeWh"] for d in state["days"].values()) >= 0
    assert any(d["socMin"] == 66 for d in state["days"].values())


# ---------- one-time import of browser statistics ----------

IMPORT_DAY = {
    "outNoChargeWh": 120.5,
    "outChargeWh": 30.0,
    "inWh": 200.0,
    "secCharging": 900.0,
    "secIdle": 1800.0,
    "socMin": 20,
    "socMax": None,
}
IMPORT_SAMPLE = {"t": 1_700_000_000_000, "soc": 55, "acIn": 0, "acOut": 100, "dcOut": None}


def _count(store, table):
    return store._db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_import_writes_days_and_samples_into_an_empty_station(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")

    imported = store.import_station("SER1", {"2025-11-18": IMPORT_DAY}, [IMPORT_SAMPLE])
    state = store.load("SER1")
    store.close()

    assert imported is True
    assert state["days"] == {"2025-11-18": IMPORT_DAY}
    assert state["samples"] == [{"t": 1_700_000_000_000, "soc": 55, "acIn": 0, "acOut": 100, "dcOut": None}]


def test_import_is_refused_once_the_station_has_days(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.import_station("SER1", {"2025-11-18": IMPORT_DAY}, [IMPORT_SAMPLE])

    second = store.import_station("SER1", {"2024-01-01": IMPORT_DAY}, [])
    state = store.load("SER1")
    store.close()

    assert second is False
    assert list(state["days"]) == ["2025-11-18"]
    assert len(state["samples"]) == 1


def test_import_is_refused_when_recorder_already_stored_days(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.record("SER1", reading(0, ac_out=100), now_ms=0)
    store.flush()

    imported = store.import_station("SER1", {"2025-11-18": IMPORT_DAY}, [])
    store.close()

    assert imported is False


def test_import_does_not_touch_other_stations(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.import_station("SER1", {"2025-11-18": IMPORT_DAY}, [])

    imported = store.import_station("SER2", {"2025-11-18": IMPORT_DAY}, [])
    store.close()

    assert imported is True


def test_import_of_empty_data_marks_nothing_but_returns_true(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")

    assert store.import_station("SER1", {}, []) is True
    assert _count(store, "days") == 0
    store.close()


def test_import_of_empty_days_with_samples_is_an_import(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")

    store.import_station("SER1", {}, [IMPORT_SAMPLE])
    state = store.load("SER1")
    store.close()

    assert len(state["samples"]) == 1


BAD_DAYS = [
    "not a dict",
    {"2025-11-18": "text"},
    {"2025-11-18": {**IMPORT_DAY, "inWh": "12"}},
    {"2025-11-18": {**IMPORT_DAY, "inWh": True}},
    {"2025-11-18": {**IMPORT_DAY, "inWh": float("nan")}},
    {"2025-11-18": {k: v for k, v in IMPORT_DAY.items() if k != "inWh"}},
    {"2025-11-18": {**IMPORT_DAY, "extra": 1}},
    {"not-a-day": IMPORT_DAY},
]
BAD_SAMPLES = [
    "not a list",
    [IMPORT_SAMPLE, "x"],
    [{**IMPORT_SAMPLE, "t": 1.5}],
    [{**IMPORT_SAMPLE, "t": "1700000000000"}],
    [{**IMPORT_SAMPLE, "t": True}],
    [{**IMPORT_SAMPLE, "soc": "55"}],
    [{**IMPORT_SAMPLE, "acOut": False}],
    [{k: v for k, v in IMPORT_SAMPLE.items() if k != "acIn"}],
]


def test_import_rejects_invalid_days_and_writes_nothing(tmp_path):
    import pytest

    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    for bad in BAD_DAYS:
        with pytest.raises(ValueError):
            store.import_station("SER1", bad, [IMPORT_SAMPLE])
    assert _count(store, "days") == 0
    assert _count(store, "samples") == 0
    store.close()


def test_import_rejects_invalid_samples_and_writes_nothing(tmp_path):
    import pytest

    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    for bad in BAD_SAMPLES:
        with pytest.raises(ValueError):
            store.import_station("SER1", {"2025-11-18": IMPORT_DAY}, bad)
    assert _count(store, "days") == 0
    assert _count(store, "samples") == 0
    store.close()


def test_import_rejects_blank_station_id(tmp_path):
    import pytest

    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    with pytest.raises(ValueError):
        store.import_station("", {}, [])
    store.close()


def test_unflushed_recorder_days_block_the_import_and_survive_it(tmp_path):
    store = Store(tmp_path / "bluetti-monitor.sqlite3")
    store.record("SER1", reading(0, ac_out=100), now_ms=0)  # still pending, not flushed

    imported = store.import_station("SER1", {"2025-11-18": IMPORT_DAY}, [])
    store.flush()
    state = store.load("SER1")
    store.close()

    assert imported is False
    assert IMPORT_DAY not in state["days"].values()
    assert sum(d["outNoChargeWh"] for d in state["days"].values()) == 0  # the recorder's own day is kept
