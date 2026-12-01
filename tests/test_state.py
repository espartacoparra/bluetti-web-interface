"""Tests for the snapshot model and its JSON contract (spec S3, S5)."""

from bluetti_monitor.state import DeviceInfo, Snapshot, utc_now_iso


SNAPSHOT_KEYS = {
    "connected",
    "source",
    "device",
    "battery_soc",
    "time_remaining_hours",
    "ac_input_power",
    "ac_output_power",
    "dc_output_power",
    "updated_at",
    "last_attempt_at",
    "error",
    "poll_interval",
}


def test_to_dict_exposes_exact_contract():
    snapshot = Snapshot(
        connected=True,
        source="ble",
        device=DeviceInfo(name="AC50B", serial="2408000123456", address="AA:BB:CC:DD:EE:FF"),
        battery_soc=78,
        time_remaining_hours=63.0,
        ac_input_power=0,
        ac_output_power=120,
        dc_output_power=22,
        updated_at="2025-11-18T11:20:03.512Z",
        last_attempt_at="2025-11-18T11:20:23.900Z",
        poll_interval=20.0,
    )

    assert snapshot.to_dict() == {
        "connected": True,
        "source": "ble",
        "device": {"name": "AC50B", "serial": "2408000123456", "address": "AA:BB:CC:DD:EE:FF"},
        "battery_soc": 78,
        "time_remaining_hours": 63.0,
        "ac_input_power": 0,
        "ac_output_power": 120,
        "dc_output_power": 22,
        "updated_at": "2025-11-18T11:20:03.512Z",
        "last_attempt_at": "2025-11-18T11:20:23.900Z",
        "error": None,
        "poll_interval": 20.0,
    }
    assert set(snapshot.to_dict()) == SNAPSHOT_KEYS


def test_failure_snapshot_keeps_last_known_values():
    last = Snapshot(
        connected=True,
        source="ble",
        device=DeviceInfo(name="AC50B", serial="2408000123456", address="AA:BB:CC:DD:EE:FF"),
        battery_soc=78,
        time_remaining_hours=63.0,
        ac_input_power=0,
        ac_output_power=0,
        dc_output_power=22,
        updated_at="2025-11-18T11:20:03.512Z",
        last_attempt_at="2025-11-18T11:20:03.512Z",
        poll_interval=20.0,
    )

    failed = last.as_disconnected("BleakError: device not found", "2025-11-18T11:20:43.000Z")

    assert failed.connected is False
    assert failed.error == "BleakError: device not found"
    assert failed.last_attempt_at == "2025-11-18T11:20:43.000Z"
    # Stale-but-useful: the last good reading is kept and its timestamp is not touched.
    assert failed.battery_soc == 78
    assert failed.dc_output_power == 22
    assert failed.updated_at == "2025-11-18T11:20:03.512Z"
    assert failed.device.serial == "2408000123456"


def test_utc_now_iso_uses_explicit_utc_zulu_suffix():
    value = utc_now_iso()

    assert value.endswith("Z")
    assert "T" in value
    assert len(value) == len("2025-11-18T11:20:03.512Z")
