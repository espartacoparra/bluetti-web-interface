"""Tests for decoding AC50B registers into dashboard values (spec S4)."""

import asyncio
from decimal import Decimal

import pytest
from bluetti_bt_lib import DeviceReader, DeviceReaderConfig
from bluetti_bt_lib.devices import AC50B
from bluetti_bt_lib.utils.bleak_client_mock import ClientMockNoEncryption

from bluetti_monitor.reading import decode_reading


AC50B_MAC = "AA:BB:CC:DD:EE:FF"
AC50B_SERIAL = 2408000123456


def build_mock(soc=78, time_remaining=630, dc_out=22, ac_out=0, ac_in=0):
    mock = ClientMockNoEncryption()
    mock.add_r_sstr(110, "AC50B", 6)
    mock.add_r_sn(116, AC50B_SERIAL)
    mock.add_r_int(102, soc)
    mock.add_r_int(104, time_remaining)
    mock.add_r_int(140, dc_out)
    mock.add_r_int(142, ac_out)
    mock.add_r_int(146, ac_in)
    return mock


async def read_with(mock):
    reader = DeviceReader(
        AC50B_MAC,
        AC50B(),
        asyncio.Future,
        DeviceReaderConfig(timeout=10),
        ble_client=mock,
    )
    return await reader.read()


async def test_decode_reading_from_real_register_layout():
    parsed = await read_with(build_mock(soc=78, time_remaining=630, dc_out=22, ac_out=120, ac_in=0))

    reading = decode_reading(parsed)

    assert reading["battery_soc"] == 78
    assert reading["time_remaining_hours"] == 63.0
    assert reading["dc_output_power"] == 22
    assert reading["ac_output_power"] == 120
    assert reading["ac_input_power"] == 0
    assert reading["device_name"] == "AC50B"
    assert reading["device_serial"] == str(AC50B_SERIAL)


async def test_decode_reading_accepts_decimal_and_int_shapes():
    reading = decode_reading(
        {
            "total_battery_percent": 55,
            "time_remaining": Decimal("12.5"),
            "ac_input_power": Decimal("300"),
            "ac_output_power": 0,
            "dc_output_power": 11,
            "device_type": "AC50B",
            "device_sn": AC50B_SERIAL,
        }
    )

    assert reading["battery_soc"] == 55
    assert reading["time_remaining_hours"] == 12.5
    assert reading["ac_input_power"] == 300
    assert reading["dc_output_power"] == 11
    assert isinstance(reading["ac_input_power"], int)


def test_decode_reading_returns_none_for_missing_fields():
    reading = decode_reading({})

    assert reading == {
        "battery_soc": None,
        "time_remaining_hours": None,
        "ac_input_power": None,
        "ac_output_power": None,
        "dc_output_power": None,
        "device_name": None,
        "device_serial": None,
    }


@pytest.mark.parametrize("bad_soc", [1234, -1, "unknown"])
def test_decode_reading_rejects_out_of_range_soc(bad_soc):
    reading = decode_reading({"total_battery_percent": bad_soc})

    assert reading["battery_soc"] is None


def test_decode_reading_rejects_negative_power():
    reading = decode_reading({"ac_output_power": -5, "dc_output_power": -2})

    assert reading["ac_output_power"] is None
    assert reading["dc_output_power"] is None
