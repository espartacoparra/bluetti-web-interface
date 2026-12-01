"""Bluetooth LE layer: discovery, model recognition and a persistent session (spec S4, S5).

The stations accept only one BLE connection at a time. Close the official phone
app while this process reads a station.

Any model supported by bluetti-bt-lib can be read:
- scan() keeps every advertised name that the library recognizes as a BLUETTI model;
- StationSession recognizes the model on first use (recognize_device reports its
  type, protocol version and whether the link is encrypted) and then uses that
  model's device class and registers.

bluetti-bt-lib's DeviceReader.read() connects and disconnects on every call, which
costs several seconds per poll. StationSession keeps one connection and one
encryption handshake open and reuses them for every poll. It calls the library's
per-command internals, so a library upgrade may need a check of this module.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

from bleak import BleakClient, BleakScanner
from bluetti_bt_lib import DeviceReader, DeviceReaderConfig, recognize_device
from bluetti_bt_lib.const import NOTIFY_UUID
from bluetti_bt_lib.devices import DEVICE_NAME_RE, DEVICES

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 20.0
HANDSHAKE_TIMEOUT = 30.0

Recognizer = Callable[[str], Awaitable[object]]


class BleReadError(RuntimeError):
    """The station could not be read; the message is shown in the UI."""


def is_bluetti_name(name: str | None) -> bool:
    """True when the advertised name is a BLUETTI model the library supports."""
    return bool(name) and DEVICE_NAME_RE.match(name) is not None


async def scan(timeout: float = 8.0) -> list[dict]:
    """Return nearby supported BLUETTI stations as {name, address} dicts."""
    devices = await BleakScanner.discover(timeout=timeout)
    return [
        {"name": d.name, "address": d.address}
        for d in devices
        if is_bluetti_name(d.name)
    ]


async def _default_recognize(address: str):
    return await recognize_device(address, asyncio.Future)


class StationSession:
    """One open connection to one station, reused across polls."""

    def __init__(self, address: str, *, recognize: Recognizer = _default_recognize):
        self.address = address
        self._recognize = recognize
        self.model: str | None = None
        self.encrypted = True
        self._device = None
        self._client: BleakClient | None = None
        self._reader: DeviceReader | None = None

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    async def _identify(self) -> None:
        """Find out which model and protocol this station uses (once per session)."""
        if self._device is not None:
            return
        result = await self._recognize(self.address)
        if result is None:
            raise BleReadError("no pude identificar el modelo de la estación")
        device_class = DEVICES.get(result.name)
        if device_class is None:
            raise BleReadError(f"modelo no soportado: {result.name}")
        self.model = result.name
        self.encrypted = bool(result.encrypted)
        self._device = device_class()
        log.info("station %s is %s (encrypted=%s)", self.address, self.model, self.encrypted)

    async def _connect(self) -> None:
        client = BleakClient(self.address, timeout=CONNECT_TIMEOUT)
        await client.connect()
        reader = DeviceReader(
            self.address,
            self._device,
            asyncio.Future,
            DeviceReaderConfig(timeout=int(HANDSHAKE_TIMEOUT), use_encryption=self.encrypted),
            lock=asyncio.Lock(),
            ble_client=client,
        )
        reader.client = client  # the library's notification handler writes replies through it
        reader.device = None
        await client.start_notify(NOTIFY_UUID, reader._notification_handler)
        reader.has_notifier = True
        self._client, self._reader = client, reader

        if self.encrypted:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + HANDSHAKE_TIMEOUT
            while not reader.encryption.is_ready_for_commands:
                if loop.time() > deadline:
                    raise BleReadError("el handshake cifrado con la estación no terminó")
                await asyncio.sleep(0.05)
        log.debug("session to %s ready", self.address)

    async def read(self) -> dict:
        """Read the model's polling registers over the open session, connecting if needed."""
        try:
            await self._identify()
            if not self.connected:
                await self.close()
                await self._connect()
            assert self._reader is not None
            parsed: dict = {}
            for register in self._device.get_polling_registers():
                raw = await self._reader._async_send_command(register)
                if not raw:
                    raise BleReadError("respuesta vacía de la estación")
                parsed.update(
                    self._device.parse(register.starting_address, register.parse_response(raw))
                )
            if not parsed:
                raise BleReadError("la estación no devolvió datos")
            return parsed
        except BleReadError:
            await self.close()
            raise
        except Exception as exc:  # Bluetooth, recognition or protocol failure: report, never crash
            await self.close()
            raise BleReadError(f"fallo de Bluetooth: {exc or type(exc).__name__}") from exc

    async def close(self) -> None:
        client, reader = self._client, self._reader
        self._client = self._reader = None
        if client is None:
            return
        if reader is not None and reader.has_notifier:
            with contextlib.suppress(Exception):
                await client.stop_notify(NOTIFY_UUID)
        with contextlib.suppress(Exception):
            await client.disconnect()
        log.debug("session to %s closed", self.address)


async def read_station(address: str) -> dict:
    """One-shot read: open a session, read once, close. Used by the CLI."""
    session = StationSession(address)
    try:
        return await session.read()
    finally:
        await session.close()
