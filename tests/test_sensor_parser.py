"""
Tests for MindMitra ESP32 CSV parser
=====================================
Validates the versioned ESP32 data contract and the line parser.

These tests use the documented 11-field CSV format from docs/DATA_CONTRACT.md.
No hardware is required: rows are plain strings.
"""

from datetime import datetime, timezone

import pytest

from app.sensors.contract import CONTRACT_VERSION, FIELDS
from app.sensors.parser import ParseStatus, describe_line, parse_line


VALID_ROW = "32640,118213,69.4,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
HEADER_ROW = (
    "time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude"
)


# ── Contract tests ───────────────────────────────────────────────────


class TestContract:
    """The contract must match the documented ESP32 CSV format."""

    def test_contract_has_eleven_fields(self):
        assert len(FIELDS) == 11

    def test_contract_field_order(self):
        assert FIELDS == (
            "time_ms",
            "ir",
            "bpm",
            "gsr_adc",
            "ax",
            "ay",
            "az",
            "gx",
            "gy",
            "gz",
            "accel_magnitude",
        )

    def test_contract_is_versioned(self):
        assert CONTRACT_VERSION == "esp32-11field-v1"


# ── Valid row tests ──────────────────────────────────────────────────


class TestParseValidRow:
    """A well-formed data row must parse into a RawReading."""

    def test_valid_row_is_ok(self):
        outcome = parse_line(VALID_ROW)
        assert outcome.status == ParseStatus.OK
        assert outcome.reading is not None
        assert outcome.error is None

    def test_valid_row_values(self):
        r = parse_line(VALID_ROW).reading
        assert r.time_ms == 32640
        assert r.ir == 118213
        assert r.bpm == pytest.approx(69.4)
        assert r.gsr_adc == 501
        assert r.ax == pytest.approx(-0.40)
        assert r.ay == pytest.approx(-4.11)
        assert r.az == pytest.approx(9.24)
        assert r.gx == pytest.approx(0.071)
        assert r.gy == pytest.approx(0.143)
        assert r.gz == pytest.approx(-0.044)
        assert r.accel_magnitude == pytest.approx(10.13)

    def test_integer_fields_are_ints(self):
        r = parse_line(VALID_ROW).reading
        assert isinstance(r.time_ms, int)
        assert isinstance(r.ir, int)
        assert isinstance(r.gsr_adc, int)

    def test_contract_version_recorded(self):
        r = parse_line(VALID_ROW).reading
        assert r.contract_version == CONTRACT_VERSION

    def test_raw_line_preserved(self):
        outcome = parse_line(VALID_ROW)
        assert outcome.raw_line == VALID_ROW
        assert outcome.reading.raw_line == VALID_ROW

    def test_trailing_newline_is_stripped(self):
        outcome = parse_line(VALID_ROW + "\r\n")
        assert outcome.status == ParseStatus.OK
        assert outcome.reading.time_ms == 32640
        assert outcome.raw_line == VALID_ROW


# ── Timestamp tests ──────────────────────────────────────────────────


class TestHostTimestamp:
    """The host must add an explicit UTC receive timestamp."""

    def test_received_at_defaults_to_utc_now(self):
        before = datetime.now(timezone.utc)
        r = parse_line(VALID_ROW).reading
        after = datetime.now(timezone.utc)
        assert r.received_at_utc.tzinfo is not None
        assert before <= r.received_at_utc <= after

    def test_received_at_override_is_preserved(self):
        ts = datetime(2026, 5, 1, 8, 30, tzinfo=timezone.utc)
        r = parse_line(VALID_ROW, received_at_utc=ts).reading
        assert r.received_at_utc == ts

    def test_naive_timestamp_is_rejected(self):
        with pytest.raises(ValueError):
            parse_line(VALID_ROW, received_at_utc=datetime(2026, 5, 1, 8, 30))


# ── Metadata tests ───────────────────────────────────────────────────


class TestMetadata:
    """Session, firmware and device metadata must be attached to records."""

    def test_metadata_attached(self):
        r = parse_line(
            VALID_ROW,
            session_id="session-123",
            firmware_version="mindmitra-esp32-v0.1",
            device="ESP32-S3",
        ).reading
        assert r.session_id == "session-123"
        assert r.firmware_version == "mindmitra-esp32-v0.1"
        assert r.device == "ESP32-S3"

    def test_metadata_defaults(self):
        r = parse_line(VALID_ROW).reading
        assert r.session_id == ""
        assert r.firmware_version is None
        assert r.device is None


# ── Non-data line tests ──────────────────────────────────────────────


class TestNonDataLines:
    """Startup/debug text and headers must be skipped, not mistaken for data."""

    def test_header_line_is_header(self):
        assert parse_line(HEADER_ROW).status == ParseStatus.HEADER

    def test_empty_line_is_skipped(self):
        assert parse_line("").status == ParseStatus.SKIPPED
        assert parse_line("   \n").status == ParseStatus.SKIPPED

    def test_comment_line_is_skipped(self):
        assert parse_line("# booting...").status == ParseStatus.SKIPPED

    def test_debug_text_is_skipped(self):
        assert parse_line("MAX30102 init OK").status == ParseStatus.SKIPPED

    def test_skipped_line_has_no_reading(self):
        assert parse_line("random debug").reading is None


# ── Malformed row tests ──────────────────────────────────────────────


class TestMalformedRows:
    """Malformed rows must be rejected with a diagnostic, never silently fixed."""

    def test_wrong_field_count(self):
        outcome = parse_line("1,2,3,4")
        assert outcome.status == ParseStatus.WRONG_FIELD_COUNT
        assert outcome.reading is None
        assert outcome.error is not None

    def test_too_many_fields(self):
        outcome = parse_line(VALID_ROW + ",extra")
        assert outcome.status == ParseStatus.WRONG_FIELD_COUNT

    def test_non_numeric_integer_field_is_malformed(self):
        outcome = parse_line(
            "abc,118213,69.4,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.MALFORMED
        assert outcome.error is not None

    def test_non_numeric_float_field_is_malformed(self):
        outcome = parse_line(
            "32640,118213,not-a-number,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.MALFORMED


# ── Non-finite value tests ───────────────────────────────────────────


class TestNonFiniteValues:
    """Non-finite numbers are stored as null with an explicit quality flag."""

    def test_nan_float_flagged_as_null(self):
        outcome = parse_line(
            "32640,118213,nan,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.OK
        r = outcome.reading
        assert r.bpm is None
        assert "non_finite:bpm" in r.quality_flags

    def test_inf_float_flagged_as_null(self):
        outcome = parse_line(
            "32640,118213,69.4,501,inf,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.OK
        r = outcome.reading
        assert r.ax is None
        assert "non_finite:ax" in r.quality_flags

    def test_zero_bpm_is_accepted_not_null(self):
        outcome = parse_line(
            "32640,118213,0,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.OK
        assert outcome.reading.bpm == 0.0
        assert outcome.reading.quality_flags == ()

    def test_finite_row_has_no_quality_flags(self):
        r = parse_line(VALID_ROW).reading
        assert r.quality_flags == ()


# ── Serial-format compatibility tests ────────────────────────────────


class TestSerialFormatCompatibility:
    """The parser accepts the real bench format, including minor spacing."""

    SPACED_HEADER = (
        "time_ms, ir, bpm, gsr_adc, ax, ay, az, gx, gy, gz, accel_magnitude"
    )
    SPACED_ROW = (
        "32640, 118213, 69.4, 501, -0.40, -4.11, 9.24, 0.071, 0.143, -0.044, 10.13"
    )

    def test_spaced_header_is_recognised_as_header(self):
        outcome = parse_line(self.SPACED_HEADER)
        assert outcome.status == ParseStatus.HEADER

    def test_header_with_trailing_whitespace_is_header(self):
        assert parse_line("  " + self.SPACED_HEADER + "  \r\n").status == (
            ParseStatus.HEADER
        )

    def test_spaced_data_row_parses_ok(self):
        outcome = parse_line(self.SPACED_ROW)
        assert outcome.status == ParseStatus.OK
        r = outcome.reading
        assert r.time_ms == 32640
        assert r.ir == 118213
        assert r.bpm == pytest.approx(69.4)
        assert r.gsr_adc == 501
        assert r.accel_magnitude == pytest.approx(10.13)

    def test_empty_float_field_is_missing_not_zero(self):
        outcome = parse_line(
            "32640,118213,,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.OK
        r = outcome.reading
        assert r.bpm is None
        assert "missing:bpm" in r.quality_flags
        assert r.ir == 118213  # other fields unaffected

    def test_empty_integer_field_is_malformed(self):
        # Integer fields (time_ms/ir/gsr_adc) have no null representation.
        outcome = parse_line(
            "32640,,69.4,501,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.MALFORMED

    def test_nan_row_never_becomes_zeros(self):
        outcome = parse_line(
            "160,118900,0,510,nan,nan,nan,nan,nan,nan,nan"
        )
        r = outcome.reading
        assert r.ax is None
        assert r.gy is None
        assert r.accel_magnitude is None
        assert r.ax != 0

    # The original collector parsed every field with float(), so integer
    # fields could arrive as decimals (e.g. "40.0").  Those rows must stay
    # replayable.

    OLD_STYLE_ROW = (
        "40.0,118213.0,68.5,501.0,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
    )

    def test_old_script_float_integer_fields_are_accepted(self):
        outcome = parse_line(self.OLD_STYLE_ROW)
        assert outcome.status == ParseStatus.OK
        r = outcome.reading
        assert r.time_ms == 40
        assert r.ir == 118213
        assert r.gsr_adc == 501
        assert isinstance(r.time_ms, int)
        assert r.bpm == pytest.approx(68.5)

    def test_non_integral_integer_field_is_malformed(self):
        outcome = parse_line(
            "40.5,118213.0,68.5,501.0,-0.40,-4.11,9.24,0.071,0.143,-0.044,10.13"
        )
        assert outcome.status == ParseStatus.MALFORMED

    def test_old_script_header_matches_contract_header(self):
        # The header the old collector wrote must equal the contract header.
        old_header = (
            "time_ms,ir,bpm,gsr_adc,ax,ay,az,gx,gy,gz,accel_magnitude"
        )
        assert parse_line(old_header).status == ParseStatus.HEADER
        assert old_header == HEADER_ROW


# ── Raw-line diagnostic tests ────────────────────────────────────────


class TestDescribeLine:
    """``describe_line`` shows the raw line and the detected field count."""

    def test_valid_row_reports_eleven_fields(self):
        message = describe_line(VALID_ROW)
        assert message.startswith("ok (detected 11 fields)")
        assert VALID_ROW in message

    def test_hash_diagnostic_line_is_reported_as_skipped(self):
        heartbeat = (
            "# hb loops/s=25 rows/s=25 avail=4 amp=1.0 beats=2 streaming=1"
        )
        message = describe_line(heartbeat)
        assert message.startswith("skipped")
        assert heartbeat in message

    def test_twelve_field_line_reports_detected_count(self):
        row = VALID_ROW + ",0"
        message = describe_line(row)
        assert "wrong_field_count" in message
        assert "detected 12 fields" in message
        assert row in message

    def test_ten_field_line_reports_detected_count(self):
        row = ",".join(VALID_ROW.split(",")[:-1])
        message = describe_line(row)
        assert "wrong_field_count" in message
        assert "detected 10 fields" in message
        assert row in message

    def test_trailing_carriage_return_is_not_part_of_the_row(self):
        assert "\r" not in describe_line(VALID_ROW + "\r\n")
