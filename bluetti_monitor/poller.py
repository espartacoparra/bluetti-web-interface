"""Poller and in-memory state hub with reconnect backoff (spec S3, S5).

Nothing is persisted: the hub keeps only the latest snapshot and pushes it to
subscribers (the SSE endpoint).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .reading import decode_reading
from .state import DeviceInfo, Snapshot, utc_now_iso

log = logging.getLogger(__name__)

ReadOnce = Callable[[], Awaitable["dict | None"]]


class StateHub:
    """Holds the latest snapshot and fans it out to subscriber queues."""

    def __init__(self, initial: Snapshot, queue_size: int = 16):
        self._snapshot = initial
        self._queue_size = queue_size
        self._subscribers: set[asyncio.Queue] = set()

    @property
    def snapshot(self) -> Snapshot:
        return self._snapshot

    def publish(self, snapshot: Snapshot) -> None:
        self._snapshot = snapshot
        for queue in list(self._subscribers):
            if queue.full():
                queue.get_nowait()  # slow client: drop the oldest update
            queue.put_nowait(snapshot)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def close(self) -> None:
        """Tell every open stream to finish (used on server shutdown)."""
        for queue in list(self._subscribers):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(None)


def backoff_delay(failures: int, base: float, cap: float) -> float:
    """Delay after `failures` consecutive failed polls: base, then doubling up to cap."""
    if failures <= 0:
        return base
    return min(cap, base * (2 ** (failures - 1)))


async def poll_once(
    hub: StateHub,
    read_once: ReadOnce,
    *,
    address: str | None,
    source: str,
    interval: float,
    on_reading: Callable[[Snapshot], None] | None = None,
) -> bool:
    """Run one poll, publish the result, and return True on success.

    `on_reading` gets every good reading (used to persist statistics). Its errors are
    logged and never stop the poll loop.
    """
    attempt_at = utc_now_iso()
    parsed = None
    error = None
    try:
        parsed = await read_once()
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # any failure is reported, never fatal
        error = f"{type(exc).__name__}: {exc}"
        log.warning("poll failed: %s", error)

    if parsed:
        reading = decode_reading(parsed)
        device = DeviceInfo(
            name=reading["device_name"] or "AC50B",
            serial=reading["device_serial"],
            address=address,
        )
        snapshot = Snapshot(
            connected=True,
            source=source,
            device=device,
            battery_soc=reading["battery_soc"],
            time_remaining_hours=reading["time_remaining_hours"],
            ac_input_power=reading["ac_input_power"],
            ac_output_power=reading["ac_output_power"],
            dc_output_power=reading["dc_output_power"],
            updated_at=utc_now_iso(),
            last_attempt_at=attempt_at,
            poll_interval=interval,
        )
        hub.publish(snapshot)
        if on_reading is not None:
            try:
                on_reading(snapshot)
            except Exception as exc:  # storage problems must not stop polling
                log.warning("recording reading failed: %s", exc)
        return True

    hub.publish(hub.snapshot.as_disconnected(error or "sin datos de la estación", attempt_at))
    return False


async def poll_forever(
    hub: StateHub,
    read_once: ReadOnce,
    *,
    address: str | None,
    source: str,
    interval: float = 20.0,
    max_backoff: float = 300.0,
    on_reading: Callable[[Snapshot], None] | None = None,
) -> None:
    """Poll until cancelled, backing off while the station is unreachable."""
    failures = 0
    while True:
        ok = await poll_once(
            hub, read_once, address=address, source=source, interval=interval, on_reading=on_reading
        )
        failures = 0 if ok else failures + 1
        await asyncio.sleep(backoff_delay(failures, interval, max_backoff))
