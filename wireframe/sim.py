"""Deterministic scenario generator: the same (scenario, tick, seq) always yields the
same frame, so a test can assert on bytes and a demo can be replayed.

Scenarios
    0  healthy             steady load, everything in band
    1  voltage sag         one phase collapses
    2  thermal runaway     contact temperature climbs, relay trips at the limit
    3  fuel and oil        generator running with almost no fuel and low oil pressure
"""

from __future__ import annotations

import math

from .frame import (
    FLAG_RELAY_TRIP,
    FLAG_RTC_VALID,
    FLAG_SIM,
    TelemetryFrame,
)

SCENARIOS = {
    0: "healthy",
    1: "voltage_sag",
    2: "thermal_runaway",
    3: "low_fuel_low_oil",
}


def simulate_frame(
    scenario: int = 0,
    tick: int = 0,
    seq: int = 0,
    epoch_sec: int = 1_763_650_000,
    relay_limit_c: int = 75,
) -> TelemetryFrame:
    """Build one frame for a scenario at a given tick. Packs it, so the CRC is set."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario}; choose from {sorted(SCENARIOS)}")

    wave = int(math.sin(tick * 0.25) * 8.0)
    frame = TelemetryFrame(epoch_utc_sec=epoch_sec, seq=seq)
    frame.set_flag(FLAG_SIM).set_flag(FLAG_RTC_VALID)

    if scenario == 1:
        frame.phase_voltage_l1_dv, frame.phase_voltage_l2_dv, frame.phase_voltage_l3_dv = (
            1910 + wave,
            2290 + wave // 2,
            2265 - wave // 2,
        )
        frame.current_l1_ca, frame.current_l2_ca, frame.current_l3_ca = 2480 + wave * 2, 1710, 1680
        frame.frequency_chz, frame.power_factor_milli = 4915, 780
        frame.contact_temp_cc, frame.ir_spot_temp_cc = 5840, 6950
    elif scenario == 2:
        step = tick % 50
        temp_cc = 6200 + step * 45
        frame.current_l1_ca, frame.current_l2_ca, frame.current_l3_ca = (
            2150 + step * 6,
            2120 + step * 5,
            2140 + step * 5,
        )
        frame.contact_temp_cc, frame.ir_spot_temp_cc = temp_cc, temp_cc + 650
        frame.oil_pressure_kpa = frame.coolant_temp_cc = frame.fuel_level_dpct = frame.engine_rpm = 0
        frame.active_power_w = 11800
        if temp_cc >= relay_limit_c * 100 or (temp_cc + 650) >= (relay_limit_c + 10) * 100:
            frame.set_flag(FLAG_RELAY_TRIP)
    elif scenario == 3:
        frame.current_l1_ca, frame.current_l2_ca, frame.current_l3_ca = 1420, 1410, 1395
        frame.contact_temp_cc, frame.ir_spot_temp_cc = 6450, 7120
        frame.oil_pressure_kpa, frame.coolant_temp_cc = 110, 10450
        frame.fuel_level_dpct, frame.engine_rpm, frame.active_power_w = 125, 1490, 8150
    else:
        frame.phase_voltage_l1_dv = 2285 + wave
        frame.phase_voltage_l2_dv = 2291 - wave // 2
        frame.phase_voltage_l3_dv = 2278 + wave // 2
        frame.current_l1_ca, frame.current_l2_ca, frame.current_l3_ca = 1640 + wave, 1620, 1590

    frame.pack()
    return frame


def simulate_series(
    count: int,
    scenario: int = 0,
    start_tick: int = 0,
    start_seq: int = 0,
    epoch_sec: int = 1_763_650_000,
) -> list:
    """A run of frames, one per second."""
    return [
        simulate_frame(scenario, start_tick + index, start_seq + index, epoch_sec + index)
        for index in range(count)
    ]


def uuid7() -> str:
    """A time-ordered UUIDv7. Useful as an idempotency key for each pushed frame."""
    import os
    import time
    import uuid

    unix_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    random_bytes = bytearray(os.urandom(10))
    rand_a = ((random_bytes[0] & 0x0F) << 8) | random_bytes[1]
    version_bits = (0x7 << 12) | rand_a
    variant_bits = 0x8000 | (((random_bytes[2] & 0x3F) << 8) | random_bytes[3])
    node = int.from_bytes(random_bytes[4:10], "big")
    value = (unix_ms << 80) | (version_bits << 64) | (variant_bits << 48) | node
    return str(uuid.UUID(int=value))
