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
CONFIG_PATH = (
    Path(__file__).resolve().parents[1]
    / "firmware"
    / "esp32_s3_mindmitra"
    / "config.h"
)

# ── Python mirror of max30102_fifo.h ─────────────────────────────────

POINTER_MASK = 0x1F
DEPTH = 32
SAMPLE_MASK = 0x3FFFF
BYTES_PER_SAMPLE = 6
IR_BYTE_OFFSET = 3
MAX_BURST_BYTES = 120
MAX_BURST_SAMPLES = MAX_BURST_BYTES // BYTES_PER_SAMPLE
SENSOR_H_PATH = HEADER_PATH.with_name("max30102_sensor.h")
SENSOR_CPP_PATH = HEADER_PATH.with_name("max30102_sensor.cpp")
SKETCH_PATH = HEADER_PATH.with_name("esp32_s3_mindmitra.ino")
WIRE_RX_BUFFER_BYTES = 128  # ESP32 Arduino Wire default (I2C_BUFFER_LENGTH)
READ_ERROR_LIMIT = 5  # config.h: MAX30102_READ_ERROR_LIMIT
STALL_LIMIT = 25  # config.h: MAX30102_STALL_LIMIT (== SAMPLE_RATE_HZ)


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


def complete_samples(num_bytes: int) -> int:
    return num_bytes // BYTES_PER_SAMPLE if num_bytes > 0 else 0


def burst_bytes(remaining_samples: int) -> int:
    if remaining_samples <= 0:
        return 0
    return min(remaining_samples, MAX_BURST_SAMPLES) * BYTES_PER_SAMPLE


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


class BurstFifoModel:
    """Sensor FIFO + I2C transport model for the burst read path.

    ``burst_read(want)`` clocks out up to ``want`` bytes as whole samples and
    advances the read pointer once per whole sample (matching the MAX30102,
    whose read pointer advances as each sample is fully clocked out).  Tests
    can force short bursts (``byte_cap``), transient failures
    (``fail_next``) or a dead bus (``fail_forever``).
    """

    def __init__(self) -> None:
        self._slots = {}
        self.write = 0
        self.read = 0
        self.fail_next = 0
        self.fail_forever = False
        self.byte_cap = None
        self.wants = []  # byte lengths requested, per transaction

    def push(self, red: int, ir: int) -> None:
        self._slots[pointer(self.write)] = FifoModel._encode(red) + FifoModel._encode(ir)
        self.write = pointer(self.write + 1)

    def available(self) -> int:
        return sample_count(self.write, self.read)

    def read_burst(self, want: int):
        self.wants.append(want)
        if self.fail_forever or self.fail_next > 0:
            if self.fail_next > 0:
                self.fail_next -= 1
            return b"", True

        take = min(want, self.available() * BYTES_PER_SAMPLE)
        if self.byte_cap is not None:
            take = min(take, self.byte_cap)
        whole = take // BYTES_PER_SAMPLE
        out = bytearray()
        for _ in range(whole):
            out += self._slots[pointer(self.read)]
            self.read = pointer(self.read + 1)
        # A trailing partial sample (<6 bytes) is clocked out but does not
        # advance the read pointer, so it is re-read on the next transaction.
        out += b"\x00" * (take % BYTES_PER_SAMPLE)
        return bytes(out), False


class SensorModel:
    """Python mirror of max30102_sensor.cpp::readIr (burst drain + errors).

    Records every decoded IR value (in order) in ``self.drained`` so tests can
    prove no buffered sample is silently dropped, and models the
    consecutive-failure policy that keeps a transient glitch from disabling
    the sensor.
    """

    def __init__(self, transport: BurstFifoModel) -> None:
        self.fifo = transport
        self.ok = True
        self.error_streak = 0
        self.drained = []
        self.stall_ticks = 0
        self.i2c_errors = 0

    def read_ir(self):
        self.drained = []
        if not self.ok:
            return None

        remaining = self.fifo.available()
        got_any = False
        io_error = False

        while remaining > 0:
            want = burst_bytes(remaining)
            data, err = self.fifo.read_burst(want)
            if err or len(data) == 0:
                # Nothing came back though data was pending: a bus failure.
                if not got_any:
                    io_error = True
                    self.i2c_errors += 1
                break
            decoded = complete_samples(len(data))
            if decoded <= 0:
                # Partial (<6 bytes): sample stays in the FIFO, retried next
                # call.  Not a bus failure.
                break
            for k in range(decoded):
                chunk = data[k * BYTES_PER_SAMPLE : (k + 1) * BYTES_PER_SAMPLE]
                self.drained.append(decode_ir(chunk))
            got_any = True
            remaining -= decoded
            if decoded < want // BYTES_PER_SAMPLE:
                break  # short burst: rest is retried next call

        if not got_any:
            # A wholly-failed burst is a bus failure: count a short run of
            # these and drop out fast so a dead bus is re-initialised.
            if io_error:
                self.error_streak += 1
                if self.error_streak >= READ_ERROR_LIMIT:
                    self.error_streak = 0
                    self.ok = False
            else:
                self.error_streak = 0
            # Independently, EVERY poll that yields no sample counts toward the
            # silent-stall timeout.  This catches a sensor that answers I2C but
            # stops sampling (lost config / LED dark) and a persistent
            # sub-sample short read - neither of which is a bus error, yet both
            # previously left ok_ True and streaming stuck with no rows.
            self.stall_ticks += 1
            if self.stall_ticks >= STALL_LIMIT:
                self.stall_ticks = 0
                self.ok = False
            return None

        self.error_streak = 0
        self.stall_ticks = 0
        return self.drained[-1]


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


# ── Burst sizing / buffer limit ──────────────────────────────────────


def test_burst_bytes_rounds_to_whole_samples_and_caps():
    assert burst_bytes(0) == 0
    assert burst_bytes(-3) == 0
    assert burst_bytes(1) == 6
    assert burst_bytes(4) == 24
    assert burst_bytes(MAX_BURST_SAMPLES) == MAX_BURST_BYTES
    assert burst_bytes(31) == MAX_BURST_BYTES  # capped, not 186
    assert burst_bytes(MAX_BURST_SAMPLES + 1) == MAX_BURST_BYTES


def test_complete_samples_ignores_trailing_partial():
    assert complete_samples(0) == 0
    assert complete_samples(-1) == 0
    assert complete_samples(5) == 0  # fewer than one whole sample
    assert complete_samples(6) == 1
    assert complete_samples(11) == 1  # one whole + 5 leftover bytes
    assert complete_samples(12) == 2
    assert complete_samples(MAX_BURST_BYTES) == MAX_BURST_SAMPLES


def test_burst_bounds_respect_wire_rx_buffer():
    assert MAX_BURST_BYTES <= WIRE_RX_BUFFER_BYTES
    assert MAX_BURST_BYTES % BYTES_PER_SAMPLE == 0
    # Worst case is a full 32-sample ring; it must never need more than the
    # pointer depth allows and every burst must stay within the buffer.
    assert burst_bytes(DEPTH) <= MAX_BURST_BYTES
    assert burst_bytes(DEPTH) <= WIRE_RX_BUFFER_BYTES


def test_header_declares_burst_bounds_and_helpers():
    text = HEADER_PATH.read_text(encoding="utf-8")
    assert "kMaxBurstBytes = 120" in text
    assert "kMaxBurstBytes <= 128" in text
    assert "constexpr int completeSamples" in text
    assert "constexpr int burstBytes" in text


# ── Single-burst decoding ────────────────────────────────────────────


def test_single_burst_drains_all_and_keeps_newest_ir():
    fifo = BurstFifoModel()
    values = [50000, 50001, 50002, 50003]
    for ir in values:
        fifo.push(red=ir // 2, ir=ir)
    sensor = SensorModel(fifo)

    newest = sensor.read_ir()
    assert newest == values[-1]
    assert sensor.drained == values  # every sample decoded, none dropped
    assert fifo.available() == 0
    assert fifo.wants == [burst_bytes(4)]  # exactly one burst
    assert fifo.wants[0] <= WIRE_RX_BUFFER_BYTES


def test_single_burst_request_is_whole_samples_only():
    fifo = BurstFifoModel()
    for i in range(5):
        fifo.push(red=0, ir=70000 + i)
    sensor = SensorModel(fifo)

    sensor.read_ir()
    assert fifo.wants == [30]  # 5 samples * 6 bytes
    assert all(w % BYTES_PER_SAMPLE == 0 for w in fifo.wants)


# ── Deep backlog + rollover ──────────────────────────────────────────


def test_deep_backlog_is_chunked_within_buffer_without_loss():
    """A full ring (31 pending) must be drained without exceeding the buffer."""
    fifo = BurstFifoModel()
    values = [10000 + i for i in range(31)]
    # Park both pointers near the top so write wraps past 31 mid-backlog.
    fifo.write = pointer(30)
    fifo.read = pointer(30)
    for ir in values:
        fifo.push(red=0, ir=ir)

    assert fifo.available() == 31
    sensor = SensorModel(fifo)
    newest = sensor.read_ir()

    assert newest == values[-1]
    assert sensor.drained == values  # order preserved across the wrap
    assert fifo.available() == 0
    assert all(w <= WIRE_RX_BUFFER_BYTES for w in fifo.wants)
    # 31 samples cannot fit in one 120-byte burst, so at least two were used.
    assert len(fifo.wants) >= 2


def test_backlog_order_preserved_when_pointers_wrap_exactly():
    fifo = BurstFifoModel()
    values = [9000, 9001, 9002, 9003, 9004]
    fifo.write = pointer(31)
    fifo.read = pointer(31)
    for ir in values:
        fifo.push(red=0, ir=ir)
    sensor = SensorModel(fifo)

    assert sensor.read_ir() == 9004
    assert sensor.drained == values


# ── Partial / short reads ────────────────────────────────────────────


def test_short_burst_keeps_read_samples_and_retries_remainder():
    """A burst cut short mid-backlog must not lose the undrained samples."""
    fifo = BurstFifoModel()
    values = [4000, 4001, 4002, 4003]
    for ir in values:
        fifo.push(red=0, ir=ir)
    fifo.byte_cap = 12  # transport only clocks out two samples per burst

    sensor = SensorModel(fifo)
    first = sensor.read_ir()
    assert first == 4001
    assert sensor.drained == [4000, 4001]
    assert fifo.available() == 2  # the remainder is still buffered

    fifo.byte_cap = None
    second = sensor.read_ir()
    assert second == 4003
    assert sensor.drained == [4002, 4003]  # nothing lost, order preserved
    assert fifo.available() == 0


def test_partial_sample_below_six_bytes_is_not_decoded():
    """A sub-sample short read yields no row, but is not a hard error."""
    fifo = BurstFifoModel()
    for i in range(3):
        fifo.push(red=0, ir=30000 + i)
    fifo.byte_cap = 4  # fewer than one whole sample: nothing complete

    sensor = SensorModel(fifo)
    assert sensor.read_ir() is None
    assert sensor.ok is True  # not treated as a device failure
    assert sensor.error_streak == 0
    assert fifo.available() == 3  # FIFO untouched


# ── Transient vs persistent read failures ────────────────────────────


def test_transient_failure_skips_one_tick_but_keeps_sensor_enabled():
    fifo = BurstFifoModel()
    fifo.push(red=0, ir=12345)
    fifo.fail_next = 1  # a single bus glitch

    sensor = SensorModel(fifo)
    assert sensor.read_ir() is None
    assert sensor.ok is True  # a transient error must NOT disable the sensor
    assert sensor.error_streak == 1

    # The next poll succeeds and clears the streak.
    assert sensor.read_ir() == 12345
    assert sensor.ok is True
    assert sensor.error_streak == 0


def test_persistent_failure_disables_only_after_limit():
    fifo = BurstFifoModel()
    fifo.push(red=0, ir=999)
    fifo.fail_forever = True

    sensor = SensorModel(fifo)
    for _ in range(READ_ERROR_LIMIT - 1):
        assert sensor.read_ir() is None
        assert sensor.ok is True  # still not disabled before the limit
    assert sensor.read_ir() is None
    assert sensor.ok is False  # dead bus: retry logic re-inits from here


def test_failed_read_never_consumes_fifo_samples():
    fifo = BurstFifoModel()
    values = [111, 222, 333]
    for ir in values:
        fifo.push(red=0, ir=ir)
    fifo.fail_forever = True

    sensor = SensorModel(fifo)
    sensor.read_ir()
    assert fifo.available() == len(values)  # nothing was silently discarded

    fifo.fail_forever = False
    sensor.ok = True  # pretend the retry re-initialised it
    assert sensor.read_ir() == values[-1]
    assert sensor.drained == values


# ── Silent stall (sensor present but no longer sampling) ─────────────


def test_empty_fifo_stall_disables_only_after_limit():
    """A sensor that keeps answering I2C but stops filling the FIFO must be
    re-initialised, not left streaming forever with no rows."""
    fifo = BurstFifoModel()
    sensor = SensorModel(fifo)

    for _ in range(STALL_LIMIT - 1):
        assert sensor.read_ir() is None
        assert sensor.ok is True  # not disabled before the limit

    assert sensor.read_ir() is None
    assert sensor.ok is False  # stalled: retry logic re-inits from here
    assert sensor.stall_ticks == 0


def test_fresh_sample_resets_stall_counter():
    fifo = BurstFifoModel()
    sensor = SensorModel(fifo)

    for _ in range(STALL_LIMIT - 1):
        sensor.read_ir()
    assert sensor.ok is True
    assert sensor.stall_ticks == STALL_LIMIT - 1

    fifo.push(red=0, ir=555)
    assert sensor.read_ir() == 555  # a real sample clears the streak
    assert sensor.ok is True
    assert sensor.stall_ticks == 0


def test_stall_state_cleared_by_reinit():
    fifo = BurstFifoModel()
    sensor = SensorModel(fifo)
    for _ in range(STALL_LIMIT):
        sensor.read_ir()
    assert sensor.ok is False

    # The retry logic calls begin(): clear the flag and the counter.
    sensor.ok = True
    sensor.stall_ticks = 0
    fifo.push(red=0, ir=4242)
    assert sensor.read_ir() == 4242


def test_pending_but_undecodable_reads_trip_stall_after_limit():
    """A pending sample with a sub-sample short read decodes nothing.  That is
    not a bus error, but a *persistent* run of them means no row is produced,
    so it must trip the stall timeout exactly like an empty FIFO - otherwise
    ok_ stays True and streaming stays on with no data (the original bug)."""
    fifo = BurstFifoModel()
    for i in range(3):
        fifo.push(red=0, ir=20000 + i)
    fifo.byte_cap = 4  # < one whole sample: nothing decodes

    sensor = SensorModel(fifo)
    for _ in range(STALL_LIMIT - 1):
        assert sensor.read_ir() is None
        assert sensor.ok is True  # not disabled before the limit

    assert sensor.read_ir() is None
    assert sensor.ok is False  # persistent no-progress run re-inits the sensor
    assert sensor.stall_ticks == 0
    assert sensor.i2c_errors == 0  # a short read is not a bus error


def test_short_read_stall_clears_when_a_sample_decodes():
    """A pending sub-sample read that finally yields a whole sample clears the
    no-progress counter, so a slow (not dead) transport is never disabled."""
    fifo = BurstFifoModel()
    fifo.push(red=0, ir=30000)
    fifo.byte_cap = 4  # < one whole sample: nothing decodes yet

    sensor = SensorModel(fifo)
    for _ in range(STALL_LIMIT - 1):
        assert sensor.read_ir() is None
    assert sensor.ok is True
    assert sensor.stall_ticks == STALL_LIMIT - 1

    fifo.byte_cap = None  # the rest of the sample arrives
    assert sensor.read_ir() == 30000
    assert sensor.ok is True
    assert sensor.stall_ticks == 0


def test_i2c_errors_count_failed_transactions_not_pending_samples():
    """Only transactions that fail to clock data out count as I2C errors."""
    fifo = BurstFifoModel()
    fifo.push(red=0, ir=1000)
    fifo.fail_forever = True
    sensor = SensorModel(fifo)

    for _ in range(3):
        sensor.read_ir()
    assert sensor.i2c_errors == 3

    fifo.fail_forever = False
    sensor.ok = True  # retry re-initialised
    fifo.push(red=0, ir=2000)
    assert sensor.read_ir() == 2000
    assert sensor.i2c_errors == 3  # a successful read does not change it


# ── config.h drift guard ─────────────────────────────────────────────


def test_config_i2c_clock_is_100khz():
    cfg = CONFIG_PATH.read_text(encoding="utf-8")
    assert "I2C_CLOCK_HZ 100000UL" in cfg


def test_config_declares_read_error_limit():
    cfg = CONFIG_PATH.read_text(encoding="utf-8")
    assert f"MAX30102_READ_ERROR_LIMIT {READ_ERROR_LIMIT}" in cfg


def test_config_declares_stall_limit():
    cfg = CONFIG_PATH.read_text(encoding="utf-8")
    assert "MAX30102_STALL_LIMIT SAMPLE_RATE_HZ" in cfg


# ── Silent-stall + register-diagnostic drift guard ───────────────────


def test_sensor_cpp_detects_silent_stall():
    text = SENSOR_CPP_PATH.read_text(encoding="utf-8")
    assert "MAX30102_STALL_LIMIT" in text
    assert "stall_ticks_" in text


def test_sensor_header_exposes_register_diagnostics():
    text = SENSOR_H_PATH.read_text(encoding="utf-8")
    assert "struct Max30102Registers" in text
    assert "void readRegisters(Max30102Registers& out)" in text


def test_sensor_header_exposes_pwr_rdy_and_i2c_counter():
    text = SENSOR_H_PATH.read_text(encoding="utf-8")
    assert "int_status1" in text
    assert "int_status2" in text
    assert "uint32_t i2cErrors() const" in text
    assert "bool readReg(uint8_t reg, uint8_t& out)" in text


def test_sensor_cpp_uses_counted_register_reads():
    text = SENSOR_CPP_PATH.read_text(encoding="utf-8")
    assert "REG_INT_STATUS_1" in text
    assert "REG_INT_STATUS_2" in text
    assert "i2c_errors_" in text
    assert "bool Max30102Sensor::readReg" in text
    # readRegisters must still populate the two interrupt status bytes.
    assert "int_status1" in text
    assert "int_status2" in text


def test_sketch_register_dump_reports_i2c_and_power_state():
    text = SKETCH_PATH.read_text(encoding="utf-8")
    assert "void emit_ppg_registers()" in text
    assert "int1=0x%02X int2=0x%02X i2c_err=%lu lost=%lu" in text
    assert "g_ppg.i2cErrors()" in text
    assert "g_ppg_reinits" in text


def test_sketch_dumps_registers_periodically_while_stalled():
    """A stall must be visible without waiting for the 5 s retry: the loop
    dumps the registers once a second while the PPG reads empty."""
    text = SKETCH_PATH.read_text(encoding="utf-8")
    assert "g_next_reg_dump_ms" in text
    assert "g_ppg.available() == 0" in text
    assert "emit_ppg_registers();" in text
