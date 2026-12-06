# wireframe-codec

<p>
  <a href="https://github.com/intisor/wireframe/actions/workflows/test.yml"><img alt="tests" src="https://github.com/intisor/wireframe/actions/workflows/test.yml/badge.svg"></a>
  <img alt="python" src="https://img.shields.io/badge/python-3.9%2B-3776ab?style=flat-square&labelColor=111">
  <img alt="dependencies" src="https://img.shields.io/badge/stdlib_only-0_deps-2ea44f?style=flat-square">
  <img alt="tests" src="https://img.shields.io/badge/tests-33_passing-2ea44f?style=flat-square">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square">
</p>

**Fixed 48-byte telemetry frames with CRC16.** A struct, a ring buffer, Modbus register
decoders, and a CLI that simulates the device so you can test firmware without hardware.

> Agents and editors: [`llms.txt`](llms.txt) is the machine-readable spec — the full byte
> map, both CRC check values, and the invariants that must not move.

```bash
pip install wireframe-codec
wireframe verify
```

```
[PASS] frame is 48 bytes
[PASS] reference vector is stable - 53500111D0291F69
[PASS] round trip preserves fields
[PASS] all 384 single-bit flips rejected - 384/384
[PASS] crc16-ccitt check value - 0x29B1
[PASS] modbus crc check value - 0x4B37
[PASS] genset voltage - 229.4
[PASS] thermal trip raises the flag
[PASS] ring keeps the newest window - 1000 frames
...
all 24 checks passed
```

## Why a fixed frame instead of JSON

A 48-byte frame fits exactly one BLE notification and decodes with a 200-byte C struct on
the device. JSON needs a parser on both ends, changes size per reading, and costs more power
per sample than the thermistor that produced it. The trade-off is that the layout is frozen:
byte 3 is flags, byte 46 is the CRC, forever. So the layout gets a golden vector and a test
that fails if it moves.

| Bytes | Type | Field |
| ---: | :--- | :--- |
| 0–1 | `uint16` | magic `0x5053` |
| 2 | `uint8` | version `0x01` |
| 3 | `uint8` | flags |
| 4–7 | `uint32` | epoch UTC seconds |
| 8–9 | `uint16` | sequence |
| 10–15 | `uint16 ×3` | phase voltage, 0.1 V |
| 16–21 | `uint16 ×3` | current, 0.01 A |
| 22–23 | `uint16` | frequency, 0.01 Hz |
| 24–25 | `int16` | power factor, 0.001 |
| 26–27 | `int16` | contact temperature, 0.01 °C |
| 28–29 | `int16` | IR spot temperature, 0.01 °C |
| 30–31 | `uint16` | oil pressure, kPa |
| 32–33 | `uint16` | coolant temperature, 0.01 °C |
| 34–35 | `uint16` | fuel level, 0.1 % |
| 36–37 | `uint16` | engine rpm |
| 38–41 | `uint32` | active power, W |
| 42–45 | `uint32` | reserved, zero |
| 46–47 | `uint16` | CRC-16/CCITT over bytes 0–45 |

Flags: `SIM`, `MODBUS_ERROR`, `THERMAL_ERROR`, `RELAY_TRIP`, `RTC_VALID`.

`TEMP_NA = -32768` marks an absent sensor. It is signed on purpose, so it can never be
confused with a genuine 0 °C reading — the bug that makes a freezer look like it is at room
temperature.

## Use

```python
from wireframe import TelemetryFrame, RingBuffer, crc16_ccitt

frame = TelemetryFrame(seq=42, contact_temp_cc=5120).pack()   # 48 bytes

decoded = TelemetryFrame.unpack(frame)                       # raises FrameError on any defect
print(decoded.readings()["contactTempC"])                    # 51.2
print(decoded.flag_names())                                  # ['sim', 'rtc_valid']

ring = RingBuffer(10_000)                                    # same semantics as on-device
ring.push(frame)
next_frame = ring.pop()
```

Decoded `readings()` are engineering units with `None` wherever the sentinel appeared, so
`if readings["contactTempC"] is not None` is the only check a consumer needs.

## CLI

```bash
wireframe verify                                    # 24 self-checks
wireframe frame --scenario 2 --tick 40              # hex + decoded JSON
wireframe frame --scenario 1 --json                 # machine-readable
wireframe push --url http://localhost:8000/telemetry --scenario 2 --count 5
```

`push` POSTs one packet per frame with a fresh UUIDv7 as `packetId`, so the receiving API can
deduplicate on it. `--token` adds a bearer header. The endpoint shape is a plain JSON body —
adapt `cli.push` if yours differs; it is 20 lines.

Scenarios: `0` healthy, `1` voltage sag, `2` thermal runaway (relay trips at the limit),
`3` low fuel and oil pressure. All deterministic: the same `(scenario, tick, seq)` always
produces the same bytes, which is what makes the golden vector meaningful.

## Register decoders

`decode_genset_page4(regs)`, `decode_energy_meter(regs)` and `decode_float32_abcd(hi, lo)`
cover the three word-ordering traps that eat a day each: 32-bit values split **high word
first** on one device and **low word first** on the next, and Schneider-style Float32 pairs.
`read_holding_request(slave, start, count)` builds a function-03 request with the RTU CRC.

## Test

```bash
python -m unittest discover -s tests -t .   # 33 tests, no pytest needed
```

The suite walks every one of the 384 single-bit flips and asserts each is rejected, pins the
48-byte golden vector, checks both CRC check values (`0x29B1`, `0x4B37`), and covers ring
wrap-around and the `TEMP_NA` sentinel.

## License

MIT © 2026 Abdulawwal Intisor

---

<sub>Built by **[INTItech.dev](https://intitech.dev)** — Intisor Abdulawwal</sub>
