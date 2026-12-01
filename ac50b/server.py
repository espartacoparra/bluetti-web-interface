"""Local HTTP server: static UI, JSON state and SSE events (spec S3, S4).

Read-only: there are no endpoints that send commands to the station.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path

from aiohttp import web

from .manager import StationManager, UnknownDeviceError
from .paths import web_dir
from .poller import StateHub

STATIC_DIR = web_dir()
HUB_KEY = web.AppKey("hub", StateHub)
MANAGER_KEY = web.AppKey("manager", StationManager)
STATIC_KEY = web.AppKey("static_dir", Path)
SSE_KEEPALIVE = 15.0


def _safe_static_path(static_dir: Path, name: str) -> Path | None:
    """Resolve `name` under static_dir; None if it escapes the directory."""
    root = static_dir.resolve()
    candidate = (root / name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _same_origin(request: web.Request) -> bool:
    """Reject cross-site POSTs; non-browser clients (no Origin header) are allowed."""
    origin = request.headers.get("Origin")
    return origin is None or origin == f"{request.scheme}://{request.host}"


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _loopback_host(request: web.Request) -> bool:
    """True when the Host header names this machine (guards against DNS rebinding)."""
    return request.url.host in LOOPBACK_HOSTS


def create_app(
    hub: StateHub,
    manager: StationManager | None = None,
    static_dir: Path = STATIC_DIR,
    on_shutdown_request: Callable[[], None] | None = None,
    stats_loader: Callable[[str], dict] | None = None,
    importer: Callable[[str, dict, list], bool] | None = None,
) -> web.Application:
    app = web.Application()
    app[HUB_KEY] = hub
    app[STATIC_KEY] = static_dir
    if manager is not None:
        app[MANAGER_KEY] = manager

    def require_manager() -> StationManager:
        if manager is None:
            raise web.HTTPServiceUnavailable(text="station selection is not configured")
        return manager

    async def index(request: web.Request) -> web.StreamResponse:
        path = _safe_static_path(static_dir, "index.html")
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def static(request: web.Request) -> web.StreamResponse:
        path = _safe_static_path(static_dir, request.match_info["name"])
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def state(request: web.Request) -> web.Response:
        return web.json_response(hub.snapshot.to_dict())

    async def stats(request: web.Request) -> web.Response:
        # Stored statistics of the active station (keyed by serial, like the UI).
        serial = hub.snapshot.device.serial if hub.snapshot.device else None
        if serial is None:
            return web.json_response({"station": None, "days": {}, "samples": []})
        if stats_loader is None:
            return web.json_response({"station": serial, "days": {}, "samples": []})
        data = stats_loader(serial)
        return web.json_response({"station": serial, "days": data["days"], "samples": data["samples"]})

    async def stats_import(request: web.Request) -> web.Response:
        # One-time move of browser-saved statistics; the importer refuses stations that already have data.
        if importer is None:
            raise web.HTTPNotFound()
        if not _same_origin(request):
            raise web.HTTPForbidden()
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="invalid JSON")
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="expected a JSON object")
        try:
            imported = importer(body.get("station"), body.get("days"), body.get("samples"))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        if not imported:
            return web.json_response({"imported": False, "reason": "already imported"}, status=409)
        return web.json_response({"imported": True}, status=201)

    async def events(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            }
        )
        await response.prepare(request)
        queue = hub.subscribe()
        try:
            await _send(response, hub.snapshot.to_dict())
            while True:
                try:
                    snapshot = await asyncio.wait_for(queue.get(), SSE_KEEPALIVE)
                except asyncio.TimeoutError:
                    await response.write(b": keepalive\n\n")
                    continue
                if snapshot is None:  # server is shutting down
                    break
                await _send(response, snapshot.to_dict())
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            hub.unsubscribe(queue)
        return response

    async def devices(request: web.Request) -> web.Response:
        return web.json_response(require_manager().state())

    async def devices_scan(request: web.Request) -> web.Response:
        if not _same_origin(request):
            raise web.HTTPForbidden()
        mgr = require_manager()
        await mgr.scan()
        return web.json_response(mgr.state())

    async def devices_select(request: web.Request) -> web.Response:
        if not _same_origin(request):
            raise web.HTTPForbidden()
        mgr = require_manager()
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="invalid JSON")
        address = body.get("address") if isinstance(body, dict) else None
        if not isinstance(address, str) or not address:
            raise web.HTTPBadRequest(text="address is required")
        try:
            await mgr.select(address)
        except UnknownDeviceError:
            return web.json_response({"error": "unknown device address"}, status=400)
        return web.json_response(mgr.state())

    async def shutdown(request: web.Request) -> web.Response:
        if on_shutdown_request is None:
            raise web.HTTPNotFound()
        if not _same_origin(request) or not _loopback_host(request):
            raise web.HTTPForbidden()
        on_shutdown_request()
        return web.json_response({"status": "stopping"}, status=202)

    async def close_streams(app: web.Application) -> None:
        hub.close()

    app.on_shutdown.append(close_streams)
    app.router.add_get("/", index)
    app.router.add_get("/api/devices", devices)
    app.router.add_post("/api/devices/scan", devices_scan)
    app.router.add_post("/api/devices/select", devices_select)
    app.router.add_post("/api/shutdown", shutdown)
    app.router.add_get("/api/state", state)
    app.router.add_get("/api/stats", stats)
    app.router.add_post("/api/stats/import", stats_import)
    app.router.add_get("/api/events", events)
    app.router.add_get("/static/{name:.+}", static)
    app.router.add_get("/{name:[A-Za-z0-9_-]+\\.(js|css)}", static)
    return app


async def _send(response: web.StreamResponse, payload: dict) -> None:
    data = json.dumps(payload, ensure_ascii=False)
    await response.write(f"data: {data}\n\n".encode("utf-8"))
