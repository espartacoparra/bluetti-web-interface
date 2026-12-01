"""Tests for station selection (spec S3, S4): scan, switch, validate addresses."""

import asyncio

import pytest
from aiohttp.test_utils import TestClient, TestServer

from bluetti_monitor.manager import StationManager, UnknownDeviceError
from bluetti_monitor.poller import StateHub
from bluetti_monitor.server import create_app
from bluetti_monitor.state import Snapshot

A = "AA:BB:CC:DD:EE:01"
B = "AA:BB:CC:DD:EE:02"
FOUND = [{"name": "AC50B2408000000001", "address": A}, {"name": "AC50B2408000000002", "address": B}]


def make_manager(readers):
    """readers: address -> async read function. Unknown addresses block forever."""

    async def scan():
        return list(FOUND)

    async def block():
        await asyncio.Event().wait()

    class FakeReader:
        def __init__(self, read_fn):
            self.read = read_fn
            self.closed = False

        async def close(self):
            self.closed = True

    def make_reader(address):
        return FakeReader(readers.get(address, block))

    hub = StateHub(Snapshot(connected=False, source="ble", device=None))
    return StationManager(hub, source="ble", scan=scan, make_reader=make_reader, interval=0.01)


def good(serial):
    return {
        "total_battery_percent": 60,
        "time_remaining": 10,
        "ac_input_power": 0,
        "ac_output_power": 50,
        "dc_output_power": 0,
        "device_type": "AC50B",
        "device_sn": serial,
    }


async def wait_for(predicate, timeout=2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


async def test_scan_stores_devices_and_timestamp():
    mgr = make_manager({})
    await mgr.scan()

    assert [d["address"] for d in mgr.devices] == [A, B]
    assert mgr.scanned_at is not None


async def test_select_publishes_new_device_and_reads_it():
    async def read_a():
        return good(2408000000001)

    mgr = make_manager({A: read_a})
    await mgr.scan()
    try:
        await mgr.select(A)
        await wait_for(lambda: mgr.hub.snapshot.connected)

        assert mgr.active == A
        assert mgr.hub.snapshot.device.address == A
        assert mgr.hub.snapshot.device.serial == "2408000000001"
    finally:
        await mgr.stop()


async def test_switching_cancels_previous_poller_and_clears_old_values():
    async def read_a():
        return good(1)

    async def read_b():
        await asyncio.sleep(10)  # slow read: must be cancelled by the switch
        return good(2)

    mgr = make_manager({A: read_a, B: read_b})
    await mgr.scan()
    try:
        await mgr.select(A)
        await wait_for(lambda: mgr.hub.snapshot.connected)
        old_task = mgr._task

        await mgr.select(B)

        assert old_task.done()
        assert mgr.active == B
        assert mgr.hub.snapshot.connected is False
        assert mgr.hub.snapshot.battery_soc is None
        assert mgr.hub.snapshot.device.address == B
    finally:
        await mgr.stop()


async def test_selecting_the_active_device_is_a_no_op():
    mgr = make_manager({})
    await mgr.scan()
    try:
        await mgr.select(A)
        first = mgr._task
        await mgr.select(A)
        assert mgr._task is first
    finally:
        await mgr.stop()


async def test_unknown_non_mac_address_is_rejected():
    mgr = make_manager({})
    with pytest.raises(UnknownDeviceError):
        await mgr.select("not-a-device")


async def test_mac_address_not_in_scan_is_accepted_for_manual_use():
    mgr = make_manager({})
    try:
        await mgr.select("CC:DD:EE:FF:00:11")
        assert mgr.active == "CC:DD:EE:FF:00:11"
    finally:
        await mgr.stop()


async def test_devices_endpoints_list_scan_and_select():
    mgr = make_manager({})
    hub = mgr.hub
    async with TestClient(TestServer(create_app(hub, mgr))) as client:
        try:
            resp = await client.post("/api/devices/scan")
            assert resp.status == 200
            body = await resp.json()
            assert [d["address"] for d in body["devices"]] == [A, B]

            resp = await client.post("/api/devices/select", json={"address": B})
            assert resp.status == 200
            assert (await resp.json())["active"] == B

            resp = await client.post("/api/devices/select", json={"address": "bogus"})
            assert resp.status == 400

            resp = await client.post("/api/devices/select", json={})
            assert resp.status == 400

            resp = await client.get("/api/devices")
            assert (await resp.json())["active"] == B
        finally:
            await mgr.stop()


async def test_switching_closes_the_previous_session():
    async def read_a():
        return good(1)

    mgr = make_manager({A: read_a})
    await mgr.scan()
    try:
        await mgr.select(A)
        await wait_for(lambda: mgr.hub.snapshot.connected)
        first_reader = mgr._reader

        await mgr.select(B)

        assert first_reader.closed is True
    finally:
        await mgr.stop()


async def test_cross_origin_post_is_forbidden():
    mgr = make_manager({})
    async with TestClient(TestServer(create_app(mgr.hub, mgr))) as client:
        resp = await client.post(
            "/api/devices/scan", headers={"Origin": "https://evil.example"}
        )
        assert resp.status == 403
