"""wireframe-codec — fixed 48-byte telemetry frames with CRC16."""

from .crc import crc16_ccitt, crc16_xmodem, modbus_append_crc, modbus_check_crc, modbus_crc16
from .frame import (
    FLAG_MODBUS_ERROR,
    FLAG_NAMES,
    FLAG_RELAY_TRIP,
    FLAG_RTC_VALID,
    FLAG_SIM,
    FLAG_THERMAL_ERROR,
    FRAME_FMT,
    FRAME_SIZE,
    MAGIC,
    PAYLOAD_SIZE,
    TEMP_NA,
    VERSION,
    FrameError,
    TelemetryFrame,
    validate_bytes,
)
from .meters import decode_energy_meter, decode_float32_abcd, decode_genset_page4, read_holding_request
from .ring import RingBuffer
from .sim import SCENARIOS, simulate_frame, simulate_series, uuid7

__version__ = "0.1.0"

__all__ = [
    "MAGIC",
    "VERSION",
    "FRAME_FMT",
    "FRAME_SIZE",
    "PAYLOAD_SIZE",
    "TEMP_NA",
    "FLAG_SIM",
    "FLAG_MODBUS_ERROR",
    "FLAG_THERMAL_ERROR",
    "FLAG_RELAY_TRIP",
    "FLAG_RTC_VALID",
    "FLAG_NAMES",
    "FrameError",
    "TelemetryFrame",
    "validate_bytes",
    "crc16_ccitt",
    "crc16_xmodem",
    "modbus_crc16",
    "modbus_append_crc",
    "modbus_check_crc",
    "decode_genset_page4",
    "decode_energy_meter",
    "decode_float32_abcd",
    "read_holding_request",
    "RingBuffer",
    "SCENARIOS",
    "simulate_frame",
    "simulate_series",
    "uuid7",
]
