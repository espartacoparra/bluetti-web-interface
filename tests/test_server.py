"""Tests for the HTTP routes, traversal guard and SSE stream (spec S3, S4)."""

import asyncio
import json

from aiohttp.test_utils import TestClient, TestServer

from ac50b.poller import StateHub
from ac50b.server import create_app
from ac50b.state import DeviceInfo, Snapshot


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
