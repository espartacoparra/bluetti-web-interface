"""Tests for multi-model support (spec S4): names, recognition, device classes."""

import pytest
from bluetti_bt_lib.devices import DEVICES

from bluetti_monitor import ble
from bluetti_monitor.ble import BleReadError, StationSession, is_bluetti_name


class Result:
    def __init__(self, name, encrypted, iot_version=2):
        self.name = name
        self.encrypted = encrypted
        self.iot_version = iot_version


@pytest.mark.parametrize(
    "name", ["AC50B2437001329221", "EP6001234", "AC300123", "Handsfree 112345", "PR100V2123"]
)
def test_supported_advertised_names_are_accepted(name):
    assert is_bluetti_name(name)


@pytest.mark.parametrize("name", [None, "", "Foo123", "AC50B", "iPhone", "AC50BX"])
def test_other_devices_are_ignored(name):
    assert not is_bluetti_name(name)


@pytest.mark.parametrize("model", sorted(DEVICES))
def test_every_supported_model_builds_and_has_polling_registers(model):
    device = DEVICES[model]()
    registers = device.get_polling_registers()

    assert registers, f"{model} has no polling registers"


async def test_identify_uses_recognized_model_and_protocol():
    async def recognize(address):
        return Result("EP600", encrypted=False, iot_version=1)

    session = StationSession("AA:BB:CC:DD:EE:01", recognize=recognize)
    await session._identify()

    assert session.model == "EP600"
    assert session.encrypted is False
    assert type(session._device) is DEVICES["EP600"]


async def test_unrecognized_station_is_reported():
    async def recognize(address):
        return None

    session = StationSession("AA:BB:CC:DD:EE:01", recognize=recognize)
    with pytest.raises(BleReadError, match="no pude identificar"):
        await session._identify()


async def test_unsupported_model_name_is_reported():
    async def recognize(address):
        return Result("NOPE", encrypted=True)

    session = StationSession("AA:BB:CC:DD:EE:01", recognize=recognize)
    with pytest.raises(BleReadError, match="no soportado"):
        await session._identify()


async def test_identification_is_cached_per_session():
    calls = []

    async def recognize(address):
        calls.append(address)
        return Result("AC50B", encrypted=True)

    session = StationSession("AA:BB:CC:DD:EE:01", recognize=recognize)
    await session._identify()
    await session._identify()

    assert calls == ["AA:BB:CC:DD:EE:01"]


def test_scan_filter_matches_library_regex_not_only_ac50b():
    assert ble.is_bluetti_name("EP2000123") is True
    assert ble.is_bluetti_name("AC50B2437001329221") is True
