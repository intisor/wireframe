import unittest

from wireframe import (
    FLAG_RELAY_TRIP,
    FLAG_RTC_VALID,
    FLAG_SIM,
    FLAG_THERMAL_ERROR,
    FRAME_SIZE,
    TEMP_NA,
    FrameError,
    RingBuffer,
    TelemetryFrame,
    crc16_ccitt,
    decode_energy_meter,
    decode_float32_abcd,
    decode_genset_page4,
    modbus_append_crc,
    modbus_check_crc,
    modbus_crc16,
    read_holding_request,
    simulate_frame,
    simulate_series,
    uuid7,
    validate_bytes,
)

def reference() -> TelemetryFrame:
    return TelemetryFrame(
        flags=FLAG_SIM | FLAG_RTC_VALID,
        epoch_utc_sec=1763650000,
        seq=42,
        phase_voltage_l1_dv=2234,
        phase_voltage_l2_dv=2210,
        phase_voltage_l3_dv=2198,
        current_l1_ca=1640,
        current_l2_ca=1620,
        current_l3_ca=1590,
        frequency_chz=4995,
        power_factor_milli=880,
        contact_temp_cc=5120,
        ir_spot_temp_cc=5400,
        oil_pressure_kpa=380,
        coolant_temp_cc=8200,
        fuel_level_dpct=785,
        engine_rpm=1500,
        active_power_w=9600,
    )


class FrameLayoutTests(unittest.TestCase):
    #: Golden vector. If this changes, the wire format changed and every device in the
    #: field needs reflashing — so the test fails loudly instead of drifting.
    REFERENCE_HEX = (
        "53500111d0291f692a00ba08a208960868065406360683137003001418157c0108201103dc0580250000000000000be8"
    )

    def test_frame_is_48_bytes(self):
        self.assertEqual(len(reference().pack()), FRAME_SIZE)

    def test_header_bytes(self):
        raw = reference().pack()
        self.assertEqual(raw[:2], b"SP")  # magic 0x5053 little-endian
        self.assertEqual(raw[2], 0x01)  # version
        self.assertEqual(raw[3], 0b10001)  # flags

    def test_round_trip(self):
        frame = reference()
        self.assertEqual(TelemetryFrame.unpack(frame.pack()), frame)

    def test_reference_hex_is_stable(self):
        self.assertEqual(reference().pack().hex(), self.REFERENCE_HEX)
        self.assertEqual(len(self.REFERENCE_HEX), FRAME_SIZE * 2)

    def test_every_single_bit_flip_is_rejected(self):
        raw = reference().pack()
        rejected = 0
        for byte_index in range(FRAME_SIZE):
            for bit_index in range(8):
                corrupted = bytearray(raw)
                corrupted[byte_index] ^= 1 << bit_index
                if not validate_bytes(bytes(corrupted)):
                    rejected += 1
        self.assertEqual(rejected, FRAME_SIZE * 8)

    def test_length_magic_and_version_are_checked(self):
        raw = reference().pack()
        for bad in (raw[:-1], raw + b"\x00", b"\x00\x00" + raw[2:], raw[:2] + b"\x09" + raw[3:]):
            with self.assertRaises(FrameError):
                TelemetryFrame.unpack(bad)

    def test_crc_is_checked(self):
        raw = bytearray(reference().pack())
        raw[-1] ^= 0xFF
        with self.assertRaisesRegex(FrameError, "crc mismatch"):
            TelemetryFrame.unpack(bytes(raw))

    def test_signed_field_overflows_loudly(self):
        with self.assertRaisesRegex(FrameError, "does not fit a signed 16-bit field"):
            TelemetryFrame(contact_temp_cc=40000).pack()

    def test_sentinel_is_not_zero(self):
        frame = TelemetryFrame(contact_temp_cc=TEMP_NA).set_flag(FLAG_THERMAL_ERROR)
        decoded = TelemetryFrame.unpack(frame.pack())
        self.assertEqual(decoded.contact_temp_cc, TEMP_NA)
        self.assertIsNone(decoded.readings()["contactTempC"])

    def test_flags_helpers(self):
        frame = TelemetryFrame().set_flag(FLAG_SIM)
        self.assertTrue(frame.has(FLAG_SIM))
        self.assertEqual(frame.flag_names(), ["sim"])
        frame.set_flag(FLAG_SIM, False)
        self.assertFalse(frame.has(FLAG_SIM))

    def test_readings_scaling(self):
        readings = reference().readings()
        self.assertAlmostEqual(readings["phaseVoltageL1V"], 223.4)
        self.assertAlmostEqual(readings["currentL1A"], 16.4)
        self.assertAlmostEqual(readings["frequencyHz"], 49.95)
        self.assertAlmostEqual(readings["powerFactor"], 0.88)


class CrcTests(unittest.TestCase):
    def test_ccitt_check_value(self):
        # The canonical "123456789" vector for CRC-16/CCITT-FALSE.
        self.assertEqual(crc16_ccitt(b"123456789"), 0x29B1)

    def test_modbus_check_value(self):
        self.assertEqual(modbus_crc16(b"123456789"), 0x4B37)

    def test_modbus_round_trip(self):
        frame = modbus_append_crc(b"\x0a\x03\x00\x00\x00\x1a")
        self.assertTrue(modbus_check_crc(frame))
        broken = bytearray(frame)
        broken[2] ^= 1
        self.assertFalse(modbus_check_crc(bytes(broken)))

    def test_short_frame_is_not_valid(self):
        self.assertFalse(modbus_check_crc(b"\x00"))

    def test_requests(self):
        self.assertEqual(read_holding_request(10, 0, 26)[:6], b"\x0a\x03\x00\x00\x00\x1a")
        with self.assertRaises(ValueError):
            read_holding_request(300, 0, 26)
        with self.assertRaises(ValueError):
            read_holding_request(1, 0, 0)


class MeterTests(unittest.TestCase):
    def test_genset_page4(self):
        registers = [0] * 26
        registers[0], registers[1], registers[3], registers[6], registers[7] = 350, 88, 72, 1500, 500
        registers[8], registers[9] = 0, 2294
        registers[20], registers[21] = 0, 425
        decoded = decode_genset_page4(registers)
        self.assertEqual(decoded["oilPressureKpa"], 350)
        self.assertEqual(decoded["coolantTempC"], 88)
        self.assertEqual(decoded["fuelLevelPct"], 72)
        self.assertEqual(decoded["engineRpm"], 1500)
        self.assertEqual(decoded["frequencyHz"], 50.0)
        self.assertEqual(decoded["voltageL1V"], 229.4)
        self.assertEqual(decoded["currentL1A"], 4.25)

    def test_genset_rejects_short_block(self):
        with self.assertRaises(ValueError):
            decode_genset_page4([0] * 25)

    def test_energy_meter_low_word_first(self):
        decoded = decode_energy_meter([2234, 16400, 0, 32500, 0, 0, 0, 499, 88])
        self.assertEqual(decoded["voltageV"], 223.4)
        self.assertEqual(decoded["currentA"], 16.4)
        self.assertEqual(decoded["powerW"], 3250.0)
        self.assertEqual(decoded["frequencyHz"], 49.9)
        self.assertEqual(decoded["powerFactor"], 0.88)

    def test_float32(self):
        self.assertAlmostEqual(decode_float32_abcd(0x4367, 0x6666), 231.4, places=2)


class ScenarioTests(unittest.TestCase):
    def test_healthy(self):
        frame = simulate_frame(0, 0, 0)
        self.assertTrue(frame.has(FLAG_SIM))
        self.assertFalse(frame.has(FLAG_RELAY_TRIP))
        self.assertEqual(len(frame.pack()), FRAME_SIZE)

    def test_sag_drops_one_phase(self):
        self.assertLess(simulate_frame(1, 0, 0).phase_voltage_l1_dv, 1950)

    def test_thermal_runaway_trips_the_relay(self):
        early = simulate_frame(2, 5, 0, relay_limit_c=75)
        late = simulate_frame(2, 40, 0, relay_limit_c=75)
        self.assertFalse(early.has(FLAG_RELAY_TRIP))
        self.assertTrue(late.has(FLAG_RELAY_TRIP))
        self.assertGreaterEqual(late.contact_temp_cc, 7500)

    def test_low_fuel_scenario(self):
        frame = simulate_frame(3, 0, 0)
        self.assertEqual(frame.oil_pressure_kpa, 110)
        self.assertEqual(frame.fuel_level_dpct, 125)

    def test_deterministic(self):
        self.assertEqual(simulate_frame(2, 17, 3).pack(), simulate_frame(2, 17, 3).pack())

    def test_unknown_scenario(self):
        with self.assertRaises(ValueError):
            simulate_frame(9)

    def test_series(self):
        series = simulate_series(5, scenario=0, epoch_sec=1000)
        self.assertEqual([f.seq for f in series], [0, 1, 2, 3, 4])
        self.assertEqual([f.epoch_utc_sec for f in series], [1000, 1001, 1002, 1003, 1004])


class RingBufferTests(unittest.TestCase):
    def test_fifo_drain(self):
        ring = RingBuffer(5)
        for seq in range(3):
            ring.push(simulate_frame(0, seq, seq).pack())
        self.assertEqual([f.seq for f in ring.drain()], [0, 1, 2])
        self.assertEqual(len(ring), 0)
        self.assertIsNone(ring.pop())

    def test_wrap_drops_the_oldest(self):
        ring = RingBuffer(10)
        for seq in range(15):
            ring.push(simulate_frame(0, seq, seq).pack())
        self.assertEqual(ring.dropped, 5)
        self.assertEqual([f.seq for f in ring.drain()], list(range(5, 15)))

    def test_rejects_wrong_frame_size(self):
        with self.assertRaises(ValueError):
            RingBuffer(2).push(b"short")

    def test_drain_limit_and_clear(self):
        ring = RingBuffer(10)
        for seq in range(5):
            ring.push(simulate_frame(0, seq, seq).pack())
        self.assertEqual(len(ring.drain(limit=2)), 2)
        ring.clear()
        self.assertEqual(len(ring), 0)

    def test_capacity_must_be_positive(self):
        with self.assertRaises(ValueError):
            RingBuffer(0)


class UuidTests(unittest.TestCase):
    def test_uuid7_shape(self):
        value = uuid7()
        self.assertEqual(len(value), 36)
        self.assertEqual(value[14], "7")
        self.assertIn(value[19], "89ab")


if __name__ == "__main__":
    unittest.main()
