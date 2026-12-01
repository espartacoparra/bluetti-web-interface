"""Station selection: scan for BLUETTI devices and switch the active connection.

Only one station is polled at a time. Switching cancels the current poll task,
publishes a fresh empty snapshot for the new address, and starts a new poller on
the same state hub, so open browser streams keep working.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Awaitable, Callable
from typing import Protocol

from .poller import StateHub, poll_forever
from .state import DeviceInfo, Snapshot, utc_now_iso

MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", re.IGNORECASE)

ScanFn = Callable[[], Awaitable[list[dict]]]
class Reader(Protocol):
    """Anything with an async read() returning a raw register dict, and close()."""

    async def read(self) -> dict | None: ...

    async def close(self) -> None: ...


ReaderFactory = Callable[[str], Reader]


class UnknownDeviceError(ValueError):
    """The requested address is neither a MAC address nor a device from the last scan."""


class StationManager:
    def __init__(
        self,
        hub: StateHub,
        *,
        source: str,
        scan: ScanFn,
        make_reader: ReaderFactory,
        interval: float = 1.0,
        max_backoff: float = 300.0,
        on_reading: Callable[[Snapshot], None] | None = None,
    ):
        self.hub = hub
        self.source = source
        self.interval = interval
        self.max_backoff = max_backoff
        self.on_reading = on_reading
        self._scan = scan
        self._make_reader = make_reader
        self.active: str | None = None
        self.devices: list[dict] = []
        self.scanned_at: str | None = None
        self._task: asyncio.Task | None = None
        self._reader: Reader | None = None

    def state(self) -> dict:
        return {"active": self.active, "scanned_at": self.scanned_at, "devices": self.devices}

    async def scan(self) -> list[dict]:
        self.devices = await self._scan()
        self.scanned_at = utc_now_iso()
        return self.devices

    async def select(self, address: str) -> None:
        address = address.upper()
        known = {d["address"].upper() for d in self.devices}
        if address not in known and not MAC_RE.match(address):
            raise UnknownDeviceError(address)
        if self.active == address and self._task is not None and not self._task.done():
            return

        await self._stop_task()
        self.active = address
        self.hub.publish(
            Snapshot(
                connected=False,
                source=self.source,
                device=DeviceInfo(name=None, serial=None, address=address),
                poll_interval=self.interval,
            )
        )
        self._reader = self._make_reader(address)
        self._task = asyncio.create_task(
            poll_forever(
                self.hub,
                self._reader.read,
                address=address,
                source=self.source,
                interval=self.interval,
                max_backoff=self.max_backoff,
                on_reading=self.on_reading,
            )
        )

    async def stop(self) -> None:
        await self._stop_task()
        self.active = None

    async def _stop_task(self) -> None:
        if self._task is not None:
            self._task.cancel()
            # bluetti-bt-lib swallows cancellation inside its read(), so never wait forever.
            await asyncio.wait({self._task}, timeout=2.0)
            self._task = None
        if self._reader is not None:
            await self._reader.close()
            self._reader = None
