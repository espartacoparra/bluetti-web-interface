"""Tests for the poller, state hub and backoff (spec S3, S5)."""

import pytest

from bluetti_monitor.poller import StateHub, backoff_delay, poll_once
from bluetti_monitor.state import Snapshot


def empty_snapshot():
    return Snapshot(connected=False, source="ble", device=None, poll_interval=20.0)


GOOD_READING = {
    "total_battery_percent": 78,
    "time_remaining": 63,
    "ac_input_power": 0,
    "ac_output_power": 120,
    "dc_output_power": 22,
    "device_type": "AC50B",
    "device_sn": 2408000123456,
}


async def test_successful_poll_publishes_connected_snapshot():
    hub = StateHub(empty_snapshot())

    async def read_once():
        return GOOD_READING

    ok = await poll_once(hub, read_once, address="AA:BB", source="ble", interval=20.0)

    assert ok is True
    assert hub.snapshot.connected is True
    assert hub.snapshot.battery_soc == 78
    assert hub.snapshot.device.serial == "2408000123456"
    assert hub.snapshot.device.address == "AA:BB"
    assert hub.snapshot.error is None


async def test_failed_poll_keeps_last_good_values():
    hub = StateHub(empty_snapshot())

    async def good():
        return GOOD_READING

    async def none():
        return None

    await poll_once(hub, good, address="AA:BB", source="ble", interval=20.0)
    ok = await poll_once(hub, none, address="AA:BB", source="ble", interval=20.0)

    assert ok is False
    assert hub.snapshot.connected is False
    assert hub.snapshot.battery_soc == 78
    assert hub.snapshot.error == "sin datos de la estación"


async def test_exception_is_reported_not_raised():
    hub = StateHub(empty_snapshot())

    async def boom():
        raise OSError("adapter down")

    ok = await poll_once(hub, boom, address=None, source="ble", interval=20.0)

    assert ok is False
    assert hub.snapshot.error == "OSError: adapter down"


async def test_hub_fans_out_to_subscribers_and_unsubscribes():
    hub = StateHub(empty_snapshot())
    queue = hub.subscribe()
    hub.publish(empty_snapshot().as_disconnected("x", "2025-11-18T11:20:03.512Z"))

    assert queue.get_nowait().error == "x"

    hub.unsubscribe(queue)
    hub.publish(empty_snapshot())
    assert queue.empty()


async def test_slow_subscriber_drops_oldest_update():
    hub = StateHub(empty_snapshot(), queue_size=2)
    queue = hub.subscribe()
    for i in range(3):
        hub.publish(empty_snapshot().as_disconnected(f"e{i}", "t"))

    assert queue.get_nowait().error == "e1"
    assert queue.get_nowait().error == "e2"


@pytest.mark.parametrize(
    "failures, expected",
    [(0, 20.0), (1, 20.0), (2, 40.0), (3, 80.0), (10, 300.0)],
)
def test_backoff_doubles_until_cap(failures, expected):
    assert backoff_delay(failures, base=20.0, cap=300.0) == expected
