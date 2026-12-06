"""Register decoders for three Modbus meters, plus a Float32 pair helper.

Register maps are public and datasheet-derived; the offsets are the part people get
wrong, so they are named here rather than inlined at a call site.
"""

from __future__ import annotations

import struct
from typing import List, Tuple

from .crc import modbus_crc16


def read_holding_request(slave: int, start: int, count: int) -> bytes:
    """Build a function-03 request with the RTU checksum appended."""
    if not 0 <= slave <= 247:
        raise ValueError("slave address must be 0..247")
    if not 1 <= count <= 125:
        raise ValueError("count must be 1..125")
    body = bytes([slave, 0x03, (start >> 8) & 0xFF, start & 0xFF, (count >> 8) & 0xFF, count & 0xFF])
    return body + modbus_crc16(body).to_bytes(2, "little")


def decode_genset_page4(regs: List[int]) -> dict:
    """Generator controller page-4 block: 26 words starting at register 1024.

    Voltages and currents are 32-bit values split high-word-first; temperatures and
    percentages are scaled integers.
    """
    if len(regs) < 26:
        raise ValueError(f"need 26 registers, got {len(regs)}")

    def word32(high: int, low: int) -> int:
        return (high << 16) | low

    return {
        "oilPressureKpa": regs[0],
        "coolantTempC": _signed(regs[1]) / 1.0,
        "fuelLevelPct": regs[3] / 1.0,
        "engineRpm": regs[6],
        "frequencyHz": regs[7] / 10.0,
        "voltageL1V": word32(regs[8], regs[9]) / 10.0,
        "voltageL2V": word32(regs[10], regs[11]) / 10.0,
        "voltageL3V": word32(regs[12], regs[13]) / 10.0,
        "currentL1A": word32(regs[20], regs[21]) / 100.0,
        "currentL2A": word32(regs[22], regs[23]) / 100.0,
        "currentL3A": word32(regs[24], regs[25]) / 100.0,
        "batteryVoltageV": regs[2] / 10.0,
    }


def decode_energy_meter(regs: List[int]) -> dict:
    """Single-phase energy meter input registers 0x0000..0x0008.

    Thirty-two bit values are **low word first** here, unlike the genset controller.
    """
    if len(regs) < 9:
        raise ValueError(f"need 9 registers, got {len(regs)}")

    def word32(low: int, high: int) -> int:
        return (high << 16) | low

    return {
        "voltageV": regs[0] / 10.0,
        "currentA": word32(regs[1], regs[2]) / 1000.0,
        "powerW": word32(regs[3], regs[4]) / 10.0,
        "frequencyHz": regs[7] / 10.0,
        "powerFactor": regs[8] / 100.0,
    }


def decode_float32_abcd(high_word: int, low_word: int) -> float:
    """Schneider-style big-endian Float32 stored as two big-endian words."""
    return struct.unpack(">f", struct.pack(">HH", high_word, low_word))[0]


def _signed(word: int) -> int:
    return struct.unpack("<h", struct.pack("<H", word))[0]
