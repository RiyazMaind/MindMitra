"""Tests for the MAX30102 FIFO read path (firmware/max30102_fifo.h).

The firmware decodes the sensor FIFO with pure integer math in
``max30102_fifo.h``.  That header cannot be executed from pytest (there is
no host C++ toolchain here), so these tests exercise a byte-for-byte Python
mirror of its arithmetic and, separately, assert that the header still
contains the same constants and compile-time guards.  Together they pin the
pointer wraparound, 18-bit decoding, empty-FIFO and overflow behaviour the
driver relies on.

Regression target: the SparkFun 1.1.2 library reports ``(head - tail) % 4``
from its 4-deep ring, which returns 0 when exactly 4 samples are read at
once - the situation created by polling a 100 Hz FIFO at 25 Hz.  The direct
read path must report 4 (and deliver 4), not 0.
"""

from pathlib import Path

HEADER_PATH = (
    Path(__file__).resolve().parents[1]
    / "firmware"
    / "esp32_s3_mindmitra"
    / "max30102_fifo.h"
)

# ── Python mirror of max30102_fifo.h ─────────────────────────────────

POINTER_MASK = 0x1F
DEPTH = 32
SAMPLE_MASK = 0x3FFFF
BYTES_PER_SAMPLE = 6
IR_BYTE_OFFSET = 3


def pointer(raw: int) -> int:
    return raw & POINTER_MASK


def sample_count(write_raw: int, read_raw: int) -> int:
    return (pointer(write_raw) - pointer(read_raw)) & POINTER_MASK


def decode18(high: int, mid: int, low: int) -> int:
    return ((high << 16) | (mid << 8) | low) & SAMPLE_MASK


def decode_ir(sample: bytes) -> int:
    return decode18(
        sample[IR_BYTE_OFFSET],
        sample[IR_BYTE_OFFSET + 1],
        sample[IR_BYTE_OFFSET + 2],
    )


def accumulate_overflow(total: int, overflow_raw: int) -> int:
    return total + pointer(overflow_raw)


class FifoModel:
    """Byte-level model of the MAX30102 Red+IR FIFO with 5-bit pointers.

    Only used for the (bounded, non-overflowing) delivery cases below, so
    the pointer rollover and sample ordering are what get exercised.
    """

    def __init__(self) -> None:
        self._slots = {}
        self.write = 0
        self.read = 0

    @staticmethod
    def _encode(value: int) -> bytes:
        value &= SAMPLE_MASK
        return bytes(((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF))

    def push(self, red: int, ir: int) -> None:
        self._slots[pointer(self.write)] = self._encode(red) + self._encode(ir)
        self.write = pointer(self.write + 1)

    def drain(self) -> list:
        values = []
        for _ in range(sample_count(self.write, self.read)):
            values.append(decode_ir(self._slots[pointer(self.read)]))
            self.read = pointer(self.read + 1)
        return values


# ── Pointer / count arithmetic ───────────────────────────────────────


def test_pointer_masks_to_five_bits():
    assert pointer(0x00) == 0
    assert pointer(0x1F) == 31
    assert pointer(0xE4) == 4
    assert pointer(0xFF) == 31


def test_sample_count_normal():
    assert sample_count(0x04, 0x00) == 4
    assert sample_count(0x0A, 0x07) == 3
    assert sample_count(0x00, 0x00) == 0


def test_sample_count_wraparound():
    # write wrapped past 31 while read trails near the top.
    assert sample_count(0x02, 0x1E) == 4
    assert sample_count(0x00, 0x1F) == 1
    assert sample_count(0x00, 0x01) == 31


def test_sample_count_empty():
    assert sample_count(0x00, 0x00) == 0
    assert sample_count(0x1F, 0x1F) == 0
    # raw upper bits must be ignored (only the low 5 bits are the pointer).
    assert sample_count(0xE0, 0xC0) == 0


def test_multiple_of_four_is_not_reported_empty():
    """Regression: 4 fresh samples must count as 4, not 0 (library alias)."""
    assert sample_count(0x04, 0x00) == 4
    assert sample_count(0x08, 0x04) == 4
    assert sample_count(0x00, 0xFC) == 4  # read pointer wrapped back


# ── 18-bit sample decoding ───────────────────────────────────────────


def test_decode18_big_endian_and_masks_msb():
    assert decode18(0x00, 0x00, 0x00) == 0
    assert decode18(0x00, 0x01, 0x00) == 0x100
    assert decode18(0x03, 0xFF, 0xFF) == 0x3FFFF
    # bits above bit 17 are not part of the sample and must be masked.
    assert decode18(0xFC, 0x00, 0x00) == 0
    assert decode18(0xFF, 0xFF, 0xFF) == 0x3FFFF


def test_decode_ir_uses_second_channel():
    red = bytes((0x01, 0x02, 0x03))
    ir = bytes((0x03, 0xFF, 0xFF))
    sample = red + ir
    assert len(sample) == BYTES_PER_SAMPLE
    assert decode_ir(sample) == 0x3FFFF


def test_decode_ir_ignores_red_channel():
    a = decode_ir(bytes((0xAA, 0xBB, 0xCC, 0x00, 0x10, 0x00)))
    b = decode_ir(bytes((0x00, 0x00, 0x00, 0x00, 0x10, 0x00)))
    assert a == b == 0x1000


# ── Overflow counter ─────────────────────────────────────────────────


def test_overflow_accumulates_and_masks():
    total = 0
    total = accumulate_overflow(total, 3)
    total = accumulate_overflow(total, 0)
    total = accumulate_overflow(total, 0xE1)  # upper bits ignored -> 1
    assert total == 4


# ── Sample delivery (deterministic) ──────────────────────────────────


def test_delivery_returns_all_four_samples_between_polls():
    """The exact 25 Hz-poll / 100 Hz-FIFO case: 4 samples, none dropped."""
    fifo = FifoModel()
    for ir in (111000, 112000, 113000, 114000):
        fifo.push(red=ir // 2, ir=ir)
    assert sample_count(fifo.write, fifo.read) == 4
    assert fifo.drain() == [111000, 112000, 113000, 114000]
    assert fifo.drain() == []  # fully drained


def test_delivery_preserves_order_across_pointer_wrap():
    fifo = FifoModel()
    values = [1000, 1001, 1002, 1003, 1004]
    # Start both pointers near the top so the write pointer wraps mid-run.
    fifo.write = pointer(30)
    fifo.read = pointer(30)
    for value in values:
        fifo.push(red=0, ir=value)
    assert fifo.write == pointer(3)  # 30,31,0,1,2 -> wraps
    assert fifo.drain() == values


def test_delivery_does_not_drop_when_polled_every_fourth_sample():
    fifo = FifoModel()
    delivered = []
    for index, value in enumerate(range(2000, 2020)):
        fifo.push(red=0, ir=value)
        if index % 4 == 3:  # poll at 25 Hz against a 100 Hz FIFO
            delivered.extend(fifo.drain())
    assert delivered == list(range(2000, 2020))


# ── Header drift guard ───────────────────────────────────────────────


def test_header_still_defines_the_mirrored_constants():
    text = HEADER_PATH.read_text(encoding="utf-8")
    assert "kPointerMask = 0x1F" in text
    assert "kDepth = 32" in text
    assert "kSampleMask = 0x3FFFF" in text
    assert "kBytesPerSample = 6" in text
    assert "kIrByteOffset = 3" in text
    assert "constexpr int sampleCount" in text
    assert "constexpr uint32_t decode18" in text
    assert "constexpr uint32_t decodeIr" in text
    assert "constexpr uint32_t accumulateOverflow" in text


def test_header_contains_compile_time_guards():
    text = HEADER_PATH.read_text(encoding="utf-8")
    assert "sampleCount(0x04, 0x00) == 4" in text
    assert "sampleCount(0x00, 0x00) == 0" in text
    assert "decode18" in text and "0x3FFFF" in text
