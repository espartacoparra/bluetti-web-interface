"""Command line: `bluetti-monitor scan`, `bluetti-monitor serve` (with `--demo` for hardware-free runs)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import math
import os
import signal
import sys
import time
import webbrowser

from aiohttp import web

from . import ble
from .manager import StationManager
from .paths import default_db_path
from .poller import StateHub
from .server import create_app
from .state import Snapshot
from .store import StatsRecorder, Store

DEFAULT_PORT = 8765


DEMO_DEVICES = [
    {"name": "AC50B2408000123456", "address": "DEMO-1", "serial": 2408000123456},
    {"name": "AC50B2408000654321", "address": "DEMO-2", "serial": 2408000654321},
]


async def demo_scan() -> list[dict]:
    return [{"name": d["name"], "address": d["address"]} for d in DEMO_DEVICES]


class DemoReader:
    """Synthetic, slowly changing registers so the UI can run without hardware."""

    def __init__(self, address: str):
        self._start = time.monotonic()
        self._serial = next((d["serial"] for d in DEMO_DEVICES if d["address"] == address), 0)
        self._offset = 0 if address == DEMO_DEVICES[0]["address"] else 25

    async def read(self) -> dict:
        t = time.monotonic() - self._start
        soc = max(5, 78 - self._offset - int(t / 60))
        ac_out = int(120 + 40 * math.sin(t / 7))
        return {
            "total_battery_percent": soc,
            "time_remaining": round(soc * 0.8, 1),
            "ac_input_power": 0,
            "ac_output_power": max(0, ac_out),
            "dc_output_power": 22,
            "device_type": "AC50B",
            "device_sn": self._serial,
        }

    async def close(self) -> None:
        return None


def demo_reader(address: str) -> DemoReader:
    return DemoReader(address)


def ble_reader(address: str) -> ble.StationSession:
    """Persistent session: one connection kept open across polls."""
    return ble.StationSession(address)


async def _cmd_scan(timeout: float) -> int:
    stations = await ble.scan(timeout=timeout)
    if not stations:
        print("No se encontraron estaciones BLUETTI cercanas.")
        return 1
    for station in stations:
        print(f"{station['address']}  {station['name']}")
    return 0


async def _serve(args: argparse.Namespace) -> int:
    if args.demo:
        source, scan, make_reader = "demo", demo_scan, demo_reader
    else:
        source = "ble"
        scan = lambda: ble.scan(timeout=8.0)  # noqa: E731
        make_reader = ble_reader

    hub = StateHub(
        Snapshot(connected=False, source=source, device=None, poll_interval=args.interval)
    )
    # Real runs keep statistics in SQLite; --demo must not mix simulated data into it.
    store = None
    on_reading = None
    if not args.demo:
        store = Store(default_db_path())
        on_reading = StatsRecorder(store)

    manager = StationManager(
        hub,
        source=source,
        scan=scan,
        make_reader=make_reader,
        interval=args.interval,
        on_reading=on_reading,
    )

    if args.address:
        await manager.select(args.address)
    else:
        found = await manager.scan()
        if len(found) == 1 or (args.demo and found):
            await manager.select(found[0]["address"])
        elif len(found) > 1:
            print("Hay varias estaciones: elige una en el panel web o usa --address.")
        else:
            print("No encontré estaciones todavía: pulsa «Buscar» en el panel web.")

    # Created before the app so the UI's «Cerrar aplicación» button can request a stop.
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    app = create_app(
        hub,
        manager,
        on_shutdown_request=lambda: loop.call_soon_threadsafe(stop.set),
        stats_loader=store.load if store is not None else None,
        importer=store.import_station if store is not None else None,
    )
    runner = web.AppRunner(app, shutdown_timeout=2.0)
    await runner.setup()
    site = web.TCPSite(runner, args.host, args.port)
    await site.start()

    url = f"http://{args.host}:{args.port}/"
    print(f"Dashboard en {url} (Ctrl+C para salir)")
    if not args.no_browser:
        webbrowser.open(url)

    # SIGTERM (kill) must close the BLE link too, or the station stays "connected".
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    try:
        await stop.wait()
    finally:
        # Bounded cleanup: a hung Bluetooth disconnect must not keep the terminal busy.
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, ValueError):
                loop.remove_signal_handler(sig)  # a second Ctrl+C now exits immediately
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(manager.stop(), timeout=5.0)
        if store is not None:
            with contextlib.suppress(Exception):
                store.close()  # writes the last pending samples and days
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(runner.cleanup(), timeout=5.0)
        # Exit the process now. Library tasks may ignore cancellation and would keep
        # asyncio.run() waiting; the Bluetooth link was already closed above.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bluetti-monitor", description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug output")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_p = sub.add_parser("scan", help="buscar estaciones BLUETTI cercanas")
    scan_p.add_argument("--timeout", type=float, default=8.0)

    serve_p = sub.add_parser("serve", help="iniciar el dashboard web local")
    serve_p.add_argument("--address", help="MAC de la estación a usar (si no, se elige desde el panel)")
    serve_p.add_argument("--host", default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve_p.add_argument("--interval", type=float, default=0.3, help="segundos entre lecturas (por defecto 0.3)")
    serve_p.add_argument("--demo", action="store_true", help="datos simulados, sin Bluetooth")
    serve_p.add_argument("--no-browser", action="store_true", help="no abrir el navegador")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        if args.command == "scan":
            return asyncio.run(_cmd_scan(args.timeout))
        return asyncio.run(_serve(args))
    except ble.BleReadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
