"""Tests for the HTTP routes, traversal guard and SSE stream (spec S3, S4)."""

import asyncio
import json

from aiohttp.test_utils import TestClient, TestServer

from bluetti_monitor.poller import StateHub
from bluetti_monitor.server import create_app
from bluetti_monitor.state import DeviceInfo, Snapshot


def make_hub():
    return StateHub(
        Snapshot(
            connected=True,
            source="demo",
            device=DeviceInfo(name="AC50B", serial="1", address=None),
            battery_soc=50,
            poll_interval=20.0,
        )
    )


async def test_api_state_returns_contract_json():
    async with TestClient(TestServer(create_app(make_hub()))) as client:
        resp = await client.get("/api/state")

        assert resp.status == 200
        body = await resp.json()
        assert body["battery_soc"] == 50
        assert body["source"] == "demo"


async def test_index_and_static_assets_are_served():
    async with TestClient(TestServer(create_app(make_hub()))) as client:
        index = await client.get("/")
        script = await client.get("/app.js")
        style = await client.get("/style.css")

        assert index.status == 200
        assert "Batería" in await index.text()
        assert script.status == 200
        assert style.status == 200


async def test_traversal_is_blocked():
    async with TestClient(TestServer(create_app(make_hub()))) as client:
        for path in ("/static/..%2F..%2Fpyproject.toml", "/static/%2e%2e/state.py"):
            resp = await client.get(path)
            assert resp.status == 404


async def test_unknown_static_name_is_404():
    async with TestClient(TestServer(create_app(make_hub()))) as client:
        resp = await client.get("/static/nope.txt")
        assert resp.status == 404


async def test_events_stream_sends_current_then_updates():
    hub = make_hub()
    async with TestClient(TestServer(create_app(hub))) as client:
        resp = await client.get("/api/events")
        assert resp.headers["Content-Type"].startswith("text/event-stream")

        first = await asyncio.wait_for(resp.content.readuntil(b"\n\n"), 2)
        assert json.loads(first.decode().removeprefix("data: "))["battery_soc"] == 50

        hub.publish(Snapshot(connected=True, source="demo", device=None, battery_soc=49))
        second = await asyncio.wait_for(resp.content.readuntil(b"\n\n"), 2)
        assert json.loads(second.decode().removeprefix("data: "))["battery_soc"] == 49

        resp.close()


async def test_module_scripts_are_served():
    async with TestClient(TestServer(create_app(make_hub()))) as client:
        for name in ("stats.js", "charts.js", "app.js"):
            resp = await client.get(f"/{name}")
            assert resp.status == 200, name


async def test_shutdown_requests_stop_from_same_origin():
    calls = []
    app = create_app(make_hub(), on_shutdown_request=lambda: calls.append(1))
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/shutdown", headers={"Origin": str(client.make_url("/"))[:-1]})

        assert resp.status == 202
        assert calls == [1]


async def test_shutdown_rejects_cross_origin_post():
    calls = []
    app = create_app(make_hub(), on_shutdown_request=lambda: calls.append(1))
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/shutdown", headers={"Origin": "http://evil.example"})

        assert resp.status == 403
        assert calls == []


async def test_shutdown_rejects_non_loopback_host():
    calls = []
    app = create_app(make_hub(), on_shutdown_request=lambda: calls.append(1))
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/shutdown", headers={"Host": "192.168.1.20:8765"})

        assert resp.status == 403
        assert calls == []


async def test_shutdown_without_callback_is_not_found():
    async with TestClient(TestServer(create_app(make_hub()))) as client:
        resp = await client.post("/api/shutdown")
        assert resp.status == 404


def make_hub_with_serial(serial):
    from bluetti_monitor.state import DeviceInfo

    return StateHub(
        Snapshot(
            connected=True,
            source="demo",
            device=DeviceInfo(name="AC50B", serial=serial, address=None),
            battery_soc=50,
        )
    )


async def test_stats_endpoint_returns_stored_stats_for_active_station():
    calls = []

    def load(serial):
        calls.append(serial)
        return {"days": {"2025-01-01": {"outNoChargeWh": 12.5}}, "samples": [{"t": 1, "soc": 50}]}

    async with TestClient(TestServer(create_app(make_hub_with_serial("2408000123456"), stats_loader=load))) as client:
        resp = await client.get("/api/stats")

        assert resp.status == 200
        body = await resp.json()
        assert body["station"] == "2408000123456"
        assert body["days"]["2025-01-01"]["outNoChargeWh"] == 12.5
        assert body["samples"] == [{"t": 1, "soc": 50}]
    assert calls == ["2408000123456"]


async def test_stats_endpoint_is_empty_without_a_station():
    no_device = StateHub(Snapshot(connected=False, source="demo", device=None))
    loader = lambda s: {"days": {"x": {}}, "samples": []}  # noqa: E731
    async with TestClient(TestServer(create_app(no_device, stats_loader=loader))) as client:
        body = await (await client.get("/api/stats")).json()

        assert body == {"station": None, "days": {}, "samples": []}


async def test_stats_endpoint_without_store_is_empty():
    async with TestClient(TestServer(create_app(make_hub_with_serial("2408000123456")))) as client:
        body = await (await client.get("/api/stats")).json()

        assert body == {"station": "2408000123456", "days": {}, "samples": []}


# ---------- POST /api/stats/import ----------

IMPORT_BODY = {
    "station": "2408000123456",
    "days": {"2025-11-18": {"outNoChargeWh": 1.0, "outChargeWh": 0, "inWh": 0, "secCharging": 0,
                            "secIdle": 60, "socMin": 40, "socMax": 60}},
    "samples": [{"t": 1700000000000, "soc": 50, "acIn": 0, "acOut": 10, "dcOut": 0}],
}


def _importer(result=True):
    calls = []

    def importer(station, days, samples):
        calls.append((station, days, samples))
        return result

    return importer, calls


async def test_import_route_passes_data_to_importer_and_answers_201():
    importer, calls = _importer(True)
    app = create_app(make_hub_with_serial("2408000123456"), importer=importer)
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/stats/import", json=IMPORT_BODY)

        assert resp.status == 201
        assert await resp.json() == {"imported": True}
    assert calls == [("2408000123456", IMPORT_BODY["days"], IMPORT_BODY["samples"])]


async def test_import_route_answers_409_when_station_already_has_data():
    importer, _ = _importer(False)
    app = create_app(make_hub_with_serial("2408000123456"), importer=importer)
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/api/stats/import", json=IMPORT_BODY)

        assert resp.status == 409
        assert await resp.json() == {"imported": False, "reason": "already imported"}


async def test_import_route_answers_400_on_invalid_input():
    def importer(station, days, samples):
        raise ValueError("bad")

    app = create_app(make_hub_with_serial("2408000123456"), importer=importer)
    async with TestClient(TestServer(app)) as client:
        assert (await client.post("/api/stats/import", json=IMPORT_BODY)).status == 400
        assert (await client.post("/api/stats/import", data="{not json")).status == 400
        assert (await client.post("/api/stats/import", json=[1, 2])).status == 400
        assert (await client.post("/api/stats/import", json={"days": {}, "samples": []})).status == 400
        assert (await client.post("/api/stats/import", json={"station": "", "days": {}, "samples": []})).status == 400


async def test_import_route_without_store_is_not_found():
    async with TestClient(TestServer(create_app(make_hub_with_serial("2408000123456")))) as client:
        resp = await client.post("/api/stats/import", json=IMPORT_BODY)
        assert resp.status == 404


async def test_import_route_rejects_cross_origin_post():
    importer, calls = _importer(True)
    app = create_app(make_hub_with_serial("2408000123456"), importer=importer)
    async with TestClient(TestServer(app)) as client:
        resp = await client.post(
            "/api/stats/import", json=IMPORT_BODY, headers={"Origin": "http://evil.example"}
        )

        assert resp.status == 403
    assert calls == []
