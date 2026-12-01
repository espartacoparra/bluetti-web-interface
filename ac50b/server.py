"""Local HTTP server: static UI, JSON state and SSE events (spec S3, S4).

Read-only: there are no endpoints that send commands to the station.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from aiohttp import web

from .manager import StationManager, UnknownDeviceError
from .poller import StateHub

STATIC_DIR = Path(__file__).parent / "web"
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


def create_app(
    hub: StateHub,
    manager: StationManager | None = None,
    static_dir: Path = STATIC_DIR,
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

    async def close_streams(app: web.Application) -> None:
        hub.close()

    app.on_shutdown.append(close_streams)
    app.router.add_get("/", index)
    app.router.add_get("/api/devices", devices)
    app.router.add_post("/api/devices/scan", devices_scan)
    app.router.add_post("/api/devices/select", devices_select)
    app.router.add_get("/api/state", state)
    app.router.add_get("/api/events", events)
    app.router.add_get("/static/{name:.+}", static)
    app.router.add_get("/{name:[A-Za-z0-9_-]+\\.(js|css)}", static)
    return app


async def _send(response: web.StreamResponse, payload: dict) -> None:
    data = json.dumps(payload, ensure_ascii=False)
    await response.write(f"data: {data}\n\n".encode("utf-8"))
