"""CRC16 implementations used by the frame and by Modbus RTU.

Both are table-free on purpose: a 256-entry table is faster, but these run once per
frame on a microcontroller and the loop is easier to audit against a datasheet.
"""

from __future__ import annotations


def crc16_ccitt(data: bytes, initial: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final xor."""
    crc = initial
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def crc16_xmodem(data: bytes, initial: int = 0x0000) -> int:
    """CRC-16/XMODEM: same polynomial, init 0x0000."""
    return crc16_ccitt(data, initial)


def modbus_crc16(data: bytes) -> int:
    """CRC-16/MODBUS as on the wire: reflected, poly 0xA001, transmitted low byte first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 0x0001 else crc >> 1
    return crc & 0xFFFF


def modbus_append_crc(frame: bytes) -> bytes:
    """Append the RTU checksum in the order the slave expects it."""
    return frame + modbus_crc16(frame).to_bytes(2, "little")


def modbus_check_crc(frame: bytes) -> bool:
    """True when the last two bytes are the correct little-endian CRC of the rest."""
    if len(frame) < 3:
        return False
    return modbus_crc16(frame[:-2]) == int.from_bytes(frame[-2:], "little")
