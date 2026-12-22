"""A per-student report of past feelings, activities, and reading changes."""

from app.dashboard.service import DashboardService
from app.database import Database
from app.response import SubjectiveFeedback


def _finish(service, *, student_id, need, feeling=None, helped=True):
    started = service.start_session(
        student_id=student_id,
        need=need,
        available_time_seconds=180,
        context={"feeling": feeling} if feeling else None,
        pre_scenario="elevated",
        seed=7,
    )
    service.finish_session(
        started,
        post_scenario="relaxation",
        feedback=SubjectiveFeedback(helped=helped, rating=0.8),
        completed=True,
        seed=11,
    )
    return started


def test_a_students_report_shows_that_feeling_activity_and_reading_change(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    service = DashboardService(db)
    started = _finish(
        service, student_id="mira", need="relaxation", feeling="stressed", helped=True
    )
    _finish(service, student_id="anu", need="focus", feeling="unfocused", helped=False)

    report = service.student_report("mira")

    assert len(report) == 1
    item = report[0]
    assert item.feeling_label == "Stressed or tense"
    assert item.activity_name == started.activity.name
    assert item.helped_sentence.startswith("You said this helped.")
    assert "Heart rate" in item.helped_sentence
    assert "Skin response" in item.helped_sentence
    assert "not proof" not in item.helped_sentence.lower()
    assert "did not move the same way" not in item.helped_sentence.lower()
    db.close()


def test_a_session_without_a_saved_feeling_uses_the_need(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    service = DashboardService(db)
    _finish(service, student_id="mira", need="focus", helped=False)

    report = service.student_report("mira")

    assert report[0].feeling_label == "Improve focus"
    assert report[0].helped_sentence.startswith("You said this did not help.")
    db.close()


def test_each_past_session_is_a_card_with_separate_readings():
    from app.dashboard.history_report import build_student_report, history_screen_html

    report = build_student_report(
        [
            {
                "activity_id": "seated_stretch",
                "need": "restless",
                "feeling": "restless",
                "subjective_helped": 1,
                "started_at": "2026-11-22T13:10:00+00:00",
                "heart_before": 75,
                "heart_after": 58.2,
                "gsr_before": 218,
                "gsr_after": 265,
            }
        ],
        activity_names={"seated_stretch": "Seated stretch"},
    )
    item = report[0]
    assert item.helped is True
    assert item.heart_before == 75
    assert item.heart_after == 58.2
    assert item.heart_shift == "lower"
    assert item.gsr_shift == "higher"
    assert item.when_label == "22 Nov 2026 · 13:10"

    html = history_screen_html("mira", report)
    assert "mm-card" in html
    assert ".mm-history .mm-card" in html
    assert "Seated stretch" in html
    assert "Restless or fidgety" in html
    assert "75" in html and "58.2" in html
    assert "218" in html and "265" in html
    assert "Helped" in html
    assert "You said this helped. Heart rate was lower" not in html
