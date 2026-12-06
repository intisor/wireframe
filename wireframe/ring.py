"""A fixed-capacity ring of raw frames, for the gap between sensor and radio.

On a device this is a LittleFS file of 10 000 slots; here it is a list, but the
semantics are the ones that matter: newest data wins, the oldest frame is dropped
when full, and draining is FIFO.
"""

from __future__ import annotations

from typing import List, Optional

from .frame import FRAME_SIZE, TelemetryFrame


class RingBuffer:
    """Bounded FIFO of packed frames with explicit drop accounting."""

    def __init__(self, capacity: int = 1000):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self.capacity = capacity
        self._slots: List[Optional[bytes]] = [None] * capacity
        self._write = 0
        self._read = 0
        self._count = 0
        self.dropped = 0

    def __len__(self) -> int:
        return self._count

    @property
    def full(self) -> bool:
        return self._count == self.capacity

    def push(self, raw: bytes) -> None:
        """Store a packed frame. Pushing a full buffer drops the oldest entry."""
        if len(raw) != FRAME_SIZE:
            raise ValueError(f"frame must be {FRAME_SIZE} bytes, got {len(raw)}")
        self._slots[self._write] = raw
        self._write = (self._write + 1) % self.capacity
        if self._count == self.capacity:
            self._read = (self._read + 1) % self.capacity
            self.dropped += 1
        else:
            self._count += 1

    def push_frame(self, frame: TelemetryFrame) -> None:
        self.push(frame.pack())

    def pop(self) -> Optional[TelemetryFrame]:
        """Oldest frame first, decoded. ``None`` when empty."""
        if self._count == 0:
            return None
        raw = self._slots[self._read]
        self._slots[self._read] = None
        self._read = (self._read + 1) % self.capacity
        self._count -= 1
        assert raw is not None
        return TelemetryFrame.unpack(raw)

    def drain(self, limit: Optional[int] = None) -> List[TelemetryFrame]:
        """Pop up to ``limit`` frames (all when omitted)."""
        out: List[TelemetryFrame] = []
        while self._count and (limit is None or len(out) < limit):
            frame = self.pop()
            if frame is None:
                break
            out.append(frame)
        return out

    def clear(self) -> None:
        self._slots = [None] * self.capacity
        self._write = self._read = self._count = 0
