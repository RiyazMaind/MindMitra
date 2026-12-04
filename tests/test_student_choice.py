"""Choosing a saved anonymous id, or typing a new one."""

from app.activities import build_guided_plan, default_catalog
from app.dashboard.guided_ui import _player_html, chosen_student_id, guided_start_mode
from app.database import Database


def test_lists_saved_anonymous_ids_in_order(tmp_path):
    db = Database(str(tmp_path / "mm.db"))
    db.upsert_student("mira")
    db.upsert_student("anu")
    assert db.list_student_ids() == ["anu", "mira"]


def test_selecting_a_saved_id_uses_that_id():
    assert chosen_student_id(choice="existing", selected="anu", new_id="kiran") == "anu"


def test_adding_a_new_student_uses_the_typed_id():
    assert chosen_student_id(choice="new", selected="anu", new_id="  kiran  ") == "kiran"


def test_a_blank_new_student_stays_blank():
    assert chosen_student_id(choice="new", selected="anu", new_id="   ") == ""


def test_simulator_practice_stays_a_demo_even_when_the_pilot_box_is_checked():
    assert guided_start_mode(uses_device=False, agreed=True) == "demo"
    assert guided_start_mode(uses_device=False, agreed=False) == "demo"


def test_a_wrist_device_still_records_a_pilot_only_when_consent_is_checked():
    assert guided_start_mode(uses_device=True, agreed=True) == "pilot"
    assert guided_start_mode(uses_device=True, agreed=False) == "device"


def test_the_picture_changes_when_the_instruction_changes():
    import base64
    from pathlib import Path

    pictures = Path(__file__).resolve().parents[1] / "app" / "dashboard" / "guide_images"
    activity = default_catalog().get("five_finger_breathing")
    plan = build_guided_plan(activity, duration_seconds=60)
    encoded = []
    for step in plan.steps:
        path = pictures / f"{step.figure.replace(':', '_')}.jpg"
        assert path.is_file(), step.figure
        encoded.append(base64.b64encode(path.read_bytes()).decode("ascii"))
    assert len(set(encoded)) == len(encoded)
    html = _player_html(plan, 3)
    for blob in encoded:
        assert blob in html
    breathing = build_guided_plan(default_catalog().get("box_breathing"), duration_seconds=16)
    breath_files = {
        step.figure: (pictures / f"{step.figure}.jpg").read_bytes()
        for step in breathing.steps
    }
    assert set(breath_files) == {"inhale", "hold", "exhale"}
    assert len(set(breath_files.values())) == 3
