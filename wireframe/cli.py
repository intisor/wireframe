"""Command line: verify the codec, print a frame, or stream frames at an endpoint.

    wireframe verify
    wireframe frame --scenario 2 --tick 40
    wireframe push --url http://localhost:8000/api/telemetry --scenario 1 --count 3

Standard library only; no server, no SDK.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

from .crc import crc16_ccitt, modbus_check_crc, modbus_crc16, modbus_append_crc
from .frame import FLAG_RELAY_TRIP, FLAG_THERMAL_ERROR, FRAME_SIZE, TEMP_NA, TelemetryFrame, validate_bytes
from .meters import decode_energy_meter, decode_float32_abcd, decode_genset_page4, read_holding_request
from .ring import RingBuffer
from .sim import SCENARIOS, simulate_frame, uuid7

REFERENCE = TelemetryFrame(
    flags=0b10001,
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


def verify(verbose: bool = True) -> int:
    """Self-check every invariant. Returns a process exit code."""
    checks = []

    def check(name, condition, detail=""):
        checks.append((name, bool(condition), detail))
        if verbose:
            print(f"[{'PASS' if condition else 'FAIL'}] {name}{(' - ' + detail) if detail else ''}")

    raw = REFERENCE.pack()
    check("frame is 48 bytes", len(raw) == FRAME_SIZE, f"{len(raw)} bytes")
    check("reference vector is stable", raw.hex().upper().startswith("53500111D0291F69"), raw.hex().upper()[:16])

    decoded = TelemetryFrame.unpack(raw)
    check("round trip preserves fields", decoded == REFERENCE)

    # Every single-bit error in all 48 bytes must be rejected.
    rejected = 0
    for byte_index in range(FRAME_SIZE):
        for bit_index in range(8):
            corrupted = bytearray(raw)
            corrupted[byte_index] ^= 1 << bit_index
            if not validate_bytes(bytes(corrupted)):
                rejected += 1
    total_bits = FRAME_SIZE * 8
    check(f"all {total_bits} single-bit flips rejected", rejected == total_bits, f"{rejected}/{total_bits}")

    check("wrong length rejected", not validate_bytes(raw[:-1]))
    check("bad magic rejected", not validate_bytes(b"\x00\x00" + raw[2:]))
    bad_crc = bytearray(raw)
    bad_crc[-1] ^= 0xFF
    check("bad crc rejected", not validate_bytes(bytes(bad_crc)))

    payload = b"123456789"
    check("crc16-ccitt check value", crc16_ccitt(payload) == 0x29B1, f"0x{crc16_ccitt(payload):04X}")
    check("modbus crc check value", modbus_crc16(payload) == 0x4B37, f"0x{modbus_crc16(payload):04X}")
    check("modbus crc round trip", modbus_check_crc(modbus_append_crc(payload + b"x" * 4)))
    check("modbus request length", len(read_holding_request(10, 0, 26)) == 8)

    genset = decode_genset_page4(
        [350, 88, 0, 72, 0, 0, 1500, 500, 0, 2294, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 425, 0, 0, 0, 0]
    )
    check("genset voltage", genset["voltageL1V"] == 229.4, str(genset["voltageL1V"]))
    check("genset current", genset["currentL1A"] == 4.25, str(genset["currentL1A"]))

    meter = decode_energy_meter([2234, 16400, 0, 32500, 0, 0, 0, 499, 88])
    check("meter voltage", meter["voltageV"] == 223.4, str(meter["voltageV"]))
    check("meter current", meter["currentA"] == 16.4, str(meter["currentA"]))
    check("float32 abcd", abs(decode_float32_abcd(0x4367, 0x6666) - 231.4) < 0.01)

    sag = simulate_frame(1, 0, 1)
    trip = simulate_frame(2, 40, 4, relay_limit_c=75)
    fuel = simulate_frame(3, 0, 5)
    check("sag is detected", sag.phase_voltage_l1_dv < 1950, str(sag.phase_voltage_l1_dv))
    check("thermal trip raises the flag", trip.has(FLAG_RELAY_TRIP))
    check("thermal trip temperature", trip.contact_temp_cc >= 7500, str(trip.contact_temp_cc))
    check("low fuel scenario", fuel.fuel_level_dpct == 125 and fuel.oil_pressure_kpa == 110)

    na = TelemetryFrame(contact_temp_cc=TEMP_NA).set_flag(FLAG_THERMAL_ERROR)
    check("TEMP_NA survives the round trip", TelemetryFrame.unpack(na.pack()).contact_temp_cc == TEMP_NA)
    check("TEMP_NA decodes to None", TelemetryFrame.unpack(na.pack()).readings()["contactTempC"] is None)

    ring = RingBuffer(1000)
    for seq in range(1050):
        ring.push(simulate_frame(0, seq, seq).pack())
    drained = [frame.seq for frame in ring.drain()]
    check("ring keeps the newest window", drained == list(range(50, 1050)), f"{len(drained)} frames")
    check("ring counts drops", ring.dropped == 50, str(ring.dropped))

    failures = [name for name, ok, _ in checks if not ok]
    if verbose:
        print()
        if failures:
            print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
        else:
            print(f"all {len(checks)} checks passed")
    return 1 if failures else 0


def push(url: str, count: int, scenario: int, asset: str, token: str | None, delay: float) -> int:
    """POST frames as JSON. One idempotency key per frame."""
    for index in range(count):
        frame = simulate_frame(scenario, tick=40 if scenario == 2 else index, seq=index)
        payload = {
            "deviceId": "wireframe-cli",
            "assetId": asset,
            "packets": [
                {
                    "packetId": uuid7(),
                    "clientTimestampUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(frame.epoch_utc_sec)),
                    "sequence": frame.seq,
                    "readings": frame.readings(),
                    "frameHex": frame.pack().hex(),
                }
            ],
        }
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                print(f"[{index + 1}/{count}] {response.status} seq={frame.seq} flags={frame.flag_names()}")
        except urllib.error.HTTPError as error:
            print(f"[{index + 1}/{count}] HTTP {error.code}: {error.read()[:200]!r}", file=sys.stderr)
            return 1
        except urllib.error.URLError as error:
            print(f"[{index + 1}/{count}] cannot reach {url}: {error.reason}", file=sys.stderr)
            return 1
        if index + 1 < count:
            time.sleep(delay)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wireframe", description="Fixed 48-byte telemetry frames with CRC16.")
    parser.add_argument("--version", action="version", version="wireframe-codec 0.1.0")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("verify", help="run every codec self-check")

    frame_cmd = sub.add_parser("frame", help="print one frame as hex and JSON")
    frame_cmd.add_argument("--scenario", type=int, default=0, choices=sorted(SCENARIOS))
    frame_cmd.add_argument("--tick", type=int, default=0)
    frame_cmd.add_argument("--seq", type=int, default=0)
    frame_cmd.add_argument("--relay-limit-c", type=int, default=75, dest="relay_limit_c")
    frame_cmd.add_argument("--json", action="store_true", help="JSON only")

    push_cmd = sub.add_parser("push", help="POST simulated frames at an endpoint")
    push_cmd.add_argument("--url", required=True)
    push_cmd.add_argument("--count", type=int, default=3)
    push_cmd.add_argument("--scenario", type=int, default=0, choices=sorted(SCENARIOS))
    push_cmd.add_argument("--asset", default="ASSET-001")
    push_cmd.add_argument("--token", default=None)
    push_cmd.add_argument("--delay", type=float, default=0.5)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "verify":
        return verify()
    if args.command == "frame":
        frame = simulate_frame(args.scenario, args.tick, args.seq, relay_limit_c=args.relay_limit_c)
        raw = frame.pack()
        if args.json:
            print(json.dumps({"hex": raw.hex(), **frame.to_dict()}, indent=2))
        else:
            print(f"scenario : {SCENARIOS[args.scenario]}")
            print(f"hex      : {raw.hex()}")
            print(f"crc      : 0x{frame.crc16:04X}")
            print(f"flags    : {', '.join(frame.flag_names()) or 'none'}")
            print(json.dumps(frame.readings(), indent=2))
        return 0
    return push(args.url, args.count, args.scenario, args.asset, args.token, args.delay)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
