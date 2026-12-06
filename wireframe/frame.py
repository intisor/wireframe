"""A fixed 48-byte telemetry frame: struct layout, pack, unpack, validate.

Why a fixed layout instead of JSON over BLE?
    A 48-byte frame fits one notification and is decodable by a 200-byte C struct on
    the device and by this dataclass on the host. JSON would need a parser, would vary
    in size, and would cost more power per reading than the sensor that produced it.

The CRC covers the first 46 bytes and is stored little-endian in the last two.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, fields
from typing import Any, Dict

from .crc import crc16_ccitt

MAGIC = 0x5053
VERSION = 0x01

#: Little-endian, no padding, exactly 48 bytes.
FRAME_FMT = "<HBBIHHHHHHHHhhhHHHHIIH"
FRAME_SIZE = struct.calcsize(FRAME_FMT)
PAYLOAD_SIZE = FRAME_SIZE - 2

if FRAME_SIZE != 48:  # pragma: no cover - guards a platform with odd alignment
    raise AssertionError(f"frame layout is {FRAME_SIZE} bytes, expected 48")

#: Signed 16-bit "sensor absent" marker, distinct from a genuine 0.
TEMP_NA = -32768

FLAG_SIM = 1 << 0
FLAG_MODBUS_ERROR = 1 << 1
FLAG_THERMAL_ERROR = 1 << 2
FLAG_RELAY_TRIP = 1 << 3
FLAG_RTC_VALID = 1 << 4

FLAG_NAMES = {
    FLAG_SIM: "sim",
    FLAG_MODBUS_ERROR: "modbus_error",
    FLAG_THERMAL_ERROR: "thermal_error",
    FLAG_RELAY_TRIP: "relay_trip",
    FLAG_RTC_VALID: "rtc_valid",
}


class FrameError(ValueError):
    """Raised when bytes cannot be a valid frame."""


@dataclass
class TelemetryFrame:
    """Decoded frame. Unspecified fields take the documented defaults.

    Fixed-point scales (the units are part of the protocol):

    ============== ======= ===========================================
    field          scale   unit
    ============== ======= ===========================================
    phase_voltage  /10     V
    current        /100    A
    frequency      /100    Hz
    power_factor   /1000   ratio
    *_temp         /100    °C
    fuel_level     /10     %
    ============== ======= ===========================================
    """

    magic: int = MAGIC
    version: int = VERSION
    flags: int = 0
    epoch_utc_sec: int = 1763650000
    seq: int = 0
    phase_voltage_l1_dv: int = 2285
    phase_voltage_l2_dv: int = 2291
    phase_voltage_l3_dv: int = 2278
    current_l1_ca: int = 1640
    current_l2_ca: int = 1620
    current_l3_ca: int = 1590
    frequency_chz: int = 4998
    power_factor_milli: int = 880
    contact_temp_cc: int = 4650
    ir_spot_temp_cc: int = 5100
    oil_pressure_kpa: int = 380
    coolant_temp_cc: int = 8200
    fuel_level_dpct: int = 780
    engine_rpm: int = 1500
    active_power_w: int = 9600
    reserved: int = 0
    crc16: int = 0

    # -- flags -------------------------------------------------------------

    def has(self, flag: int) -> bool:
        return bool(self.flags & flag)

    def set_flag(self, flag: int, value: bool = True) -> "TelemetryFrame":
        self.flags = (self.flags | flag) if value else (self.flags & ~flag)
        return self

    def flag_names(self) -> list:
        return [name for bit, name in FLAG_NAMES.items() if self.flags & bit]

    # -- codec -------------------------------------------------------------

    def pack(self) -> bytes:
        """Serialise to exactly 48 bytes, computing the CRC as a side effect."""
        body = struct.pack(
            FRAME_FMT[:-1],
            MAGIC,
            VERSION,
            self.flags & 0xFF,
            self.epoch_utc_sec & 0xFFFFFFFF,
            self.seq & 0xFFFF,
            self.phase_voltage_l1_dv & 0xFFFF,
            self.phase_voltage_l2_dv & 0xFFFF,
            self.phase_voltage_l3_dv & 0xFFFF,
            self.current_l1_ca & 0xFFFF,
            self.current_l2_ca & 0xFFFF,
            self.current_l3_ca & 0xFFFF,
            self.frequency_chz & 0xFFFF,
            _signed16(self.power_factor_milli),
            _signed16(self.contact_temp_cc),
            _signed16(self.ir_spot_temp_cc),
            self.oil_pressure_kpa & 0xFFFF,
            self.coolant_temp_cc & 0xFFFF,
            self.fuel_level_dpct & 0xFFFF,
            self.engine_rpm & 0xFFFF,
            self.active_power_w & 0xFFFFFFFF,
            0,
        )
        self.crc16 = crc16_ccitt(body)
        return body + struct.pack("<H", self.crc16)

    @staticmethod
    def unpack(raw: bytes) -> "TelemetryFrame":
        """Parse and validate. Raises :class:`FrameError` on any defect."""
        if len(raw) != FRAME_SIZE:
            raise FrameError(f"expected {FRAME_SIZE} bytes, got {len(raw)}")

        values = struct.unpack(FRAME_FMT, raw)
        magic, version = values[0], values[1]
        if magic != MAGIC:
            raise FrameError(f"bad magic 0x{magic:04X}, expected 0x{MAGIC:04X}")
        if version != VERSION:
            raise FrameError(f"unsupported version 0x{version:02X}")

        expected = crc16_ccitt(raw[:PAYLOAD_SIZE])
        if values[-1] != expected:
            raise FrameError(f"crc mismatch: frame 0x{values[-1]:04X}, computed 0x{expected:04X}")

        names = [field.name for field in fields(TelemetryFrame)]
        return TelemetryFrame(**dict(zip(names, values)))

    # -- views -------------------------------------------------------------

    def readings(self) -> Dict[str, Any]:
        """Engineering units, with None where a sensor reported TEMP_NA."""
        return {
            "phaseVoltageL1V": self.phase_voltage_l1_dv / 10.0,
            "phaseVoltageL2V": self.phase_voltage_l2_dv / 10.0,
            "phaseVoltageL3V": self.phase_voltage_l3_dv / 10.0,
            "currentL1A": self.current_l1_ca / 100.0,
            "currentL2A": self.current_l2_ca / 100.0,
            "currentL3A": self.current_l3_ca / 100.0,
            "frequencyHz": self.frequency_chz / 100.0,
            "powerFactor": self.power_factor_milli / 1000.0,
            "contactTempC": None if self.contact_temp_cc == TEMP_NA else self.contact_temp_cc / 100.0,
            "irSpotTempC": None if self.ir_spot_temp_cc == TEMP_NA else self.ir_spot_temp_cc / 100.0,
            "oilPressureKpa": float(self.oil_pressure_kpa) if self.oil_pressure_kpa else None,
            "coolantTempC": self.coolant_temp_cc / 100.0 if self.coolant_temp_cc else None,
            "fuelLevelPct": self.fuel_level_dpct / 10.0 if self.fuel_level_dpct else None,
            "engineRpm": self.engine_rpm,
            "activePowerW": self.active_power_w,
            "relayTripped": self.has(FLAG_RELAY_TRIP),
            "flags": self.flag_names(),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "magic": f"0x{MAGIC:04X}",
            "version": VERSION,
            "flags": self.flags,
            "epochUtcSec": self.epoch_utc_sec,
            "seq": self.seq,
            "crc16": f"0x{self.crc16:04X}",
            "readings": self.readings(),
        }


def _signed16(value: int) -> int:
    """Clamp into the signed 16-bit range so a stray value raises instead of wrapping silently."""
    if not -32768 <= value <= 32767:
        raise FrameError(f"value {value} does not fit a signed 16-bit field")
    return value


def validate_bytes(raw: bytes) -> bool:
    """Cheap boolean form of :meth:`TelemetryFrame.unpack`."""
    try:
        TelemetryFrame.unpack(raw)
        return True
    except FrameError:
        return False
