"""Tests for the study-session timer (app/dashboard/study_session.py).

Pure timer semantics - movement states are simulated via the ``tracking``
flag and ``credit_until`` evidence timestamps the same way
:class:`app.dashboard.activity_tracker.ActivityTracker` drives it.
"""

from __future__ import annotations

import logging

import pytest

from app.dashboard.study_session import StudySession

BREAK = 6.0  # seconds; tiny threshold so tests stay fast


def _session() -> StudySession:
    return StudySession(config={"break_reminder_seconds": BREAK})


def test_timer_is_unknown_until_first_tracking_tick():
    session = _session()
    assert session.seconds(now=1_000.0) is None
    session.advance(1_000.0, tracking=False, credit_until=999.0)
    assert session.seconds(now=1_000.0) is None  # never started


def test_accumulates_while_tracking():
    session = _session()
    session.advance(1_000.0, tracking=True)
    assert session.seconds(1_002.5) == pytest.approx(2.5)
    session.advance(1_004.0, tracking=True)
    assert session.seconds(1_010.0) == pytest.approx(10.0)


def test_credit_until_holds_outage_out_of_the_session():
    session = _session()
    session.advance(1_000.0, tracking=True)
    session.advance(1_005.0, tracking=True)
    # Sensor silent from t=5; the next tick is at t=50 with last evidence
    # at t=6 - the outage must be held, not counted.
    session.advance(1_050.0, tracking=False, credit_until=1_006.0)
    assert session.seconds(1_050.0) == pytest.approx(6.0)
    # Subsequent non-tracking ticks hold the same value.
    session.advance(1_060.0, tracking=False, credit_until=1_006.0)
    assert session.seconds(1_060.0) == pytest.approx(6.0)
    # Tracking resumes without a reset.
    session.advance(1_061.0, tracking=True)
    assert session.seconds(1_063.0) == pytest.approx(8.0)


def test_credit_until_beyond_now_is_clamped():
    session = _session()
    session.advance(1_000.0, tracking=True)
    session.advance(1_010.0, tracking=False, credit_until=1_999.0)
    assert session.seconds(1_010.0) == pytest.approx(10.0)


def test_non_tracking_tick_without_evidence_credits_to_now():
    # Documented fallback: a caller that cannot name an evidence point
    # (data was fine, state just unclassified) credits up to ``now``.
    session = _session()
    session.advance(1_000.0, tracking=True)
    session.advance(1_010.0, tracking=False)
    assert session.seconds(1_010.0) == pytest.approx(10.0)


def test_default_reminder_fires_after_two_minutes_of_sitting():
    session = StudySession()
    session.advance(1_000.0, tracking=True)
    session.advance(1_119.0, tracking=True)
    assert session.reminder_fired is False
    session.advance(1_120.0, tracking=True)
    assert session.reminder_fired is True


def test_reminder_fires_once_per_interval():
    session = _session()
    session.advance(1_000.0, tracking=True)
    session.advance(1_005.0, tracking=True)
    assert session.reminder_fired is False
    session.advance(1_006.0, tracking=True)  # seconds == 6.0 == threshold
    assert session.reminder_fired is True
    assert session.reminder_count == 1
    session.advance(1_010.0, tracking=True)
    session.advance(1_020.0, tracking=True)
    assert session.reminder_count == 1  # still once, no re-fire mid-interval


def test_new_interval_resets_and_rearms_reminder():
    session = _session()
    session.advance(1_000.0, tracking=True)
    session.advance(1_007.0, tracking=True)
    assert session.reminder_count == 1
    session.new_interval(1_007.0)
    assert session.interval_id == 1
    assert session.reminder_fired is False
    assert session.seconds(1_007.0) == pytest.approx(0.0)
    session.advance(1_007.0, tracking=True)
    session.advance(1_013.0, tracking=True)  # 6 s into the new interval
    assert session.reminder_count == 2
    assert session.interval_id == 1


def test_posture_is_never_confirmed():
    session = _session()
    assert session.posture_confirmed is False
    session.advance(1_000.0, tracking=True)
    session.new_interval(1_001.0)
    assert session.posture_confirmed is False


def test_reset_clears_everything():
    session = _session()
    session.advance(1_000.0, tracking=True)
    session.advance(1_007.0, tracking=True)
    session.new_interval(1_008.0)
    session.reset()
    assert session.seconds(1_010.0) is None
    assert session.reminder_fired is False
    assert session.reminder_count == 0
    assert session.interval_id == 0


def test_reminder_log_states_posture_is_unconfirmed(caplog):
    session = _session()
    with caplog.at_level(logging.INFO, logger="app.dashboard.study_session"):
        session.advance(1_000.0, tracking=True)
        session.advance(1_006.0, tracking=True)
        session.new_interval(1_007.0)
    messages = [r.getMessage() for r in caplog.records]
    reminder = [m for m in messages if "Break reminder" in m]
    assert len(reminder) == 1
    assert "posture unconfirmed" in reminder[0]
    interval = [m for m in messages if "interval" in m and "Sustained" in m]
    assert len(interval) == 1
    assert "posture unconfirmed" in interval[0]
