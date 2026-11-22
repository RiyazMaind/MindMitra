"""Choosing a saved anonymous id, or typing a new one."""

from app.dashboard.guided_ui import chosen_student_id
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
