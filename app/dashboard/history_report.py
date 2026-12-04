"""Past sessions for one student.

The feeling is the one the student picked. Their answer says whether the
activity helped. Heart rate and GSR are the before and after readings,
shown beside that answer and never treated as proof.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Optional, Sequence

from app.config import FEELINGS, NEEDS
from app.dashboard.insights import build_session_insight


@dataclass(frozen=True)
class SessionReport:
    """One logged session, ready to draw as a card."""

    when: str
    when_label: str
    feeling_label: str
    activity_name: str
    helped: Optional[bool]
    helped_sentence: str
    heart_sentence: str
    gsr_sentence: str
    heart_before: Optional[float]
    heart_after: Optional[float]
    heart_shift: Optional[str]
    gsr_before: Optional[float]
    gsr_after: Optional[float]
    gsr_shift: Optional[str]
    reading_note: str


def build_student_report(
    rows: Sequence[Mapping],
    *,
    activity_names: Mapping[str, str],
) -> tuple:
    """Newest session first. A missing feeling falls back to the need."""
    reports = []
    for row in rows:
        activity_id = row.get("activity_id") or ""
        helped = _helped(row.get("subjective_helped"))
        heart_before = _number(row.get("heart_before"))
        heart_after = _number(row.get("heart_after"))
        gsr_before = _number(row.get("gsr_before"))
        gsr_after = _number(row.get("gsr_after"))
        insight = build_session_insight(
            activity_name=activity_names.get(activity_id, activity_id),
            activity_id=activity_id,
            helped=helped,
            heart_before=heart_before,
            heart_after=heart_after,
            gsr_before=gsr_before,
            gsr_after=gsr_after,
            comparison_steady=True,
            history=[],
            activity_names={},
        )
        heart_shift = _shift(heart_before, heart_after)
        when = str(row.get("started_at") or row.get("created_at") or "")
        reports.append(
            SessionReport(
                when=when,
                when_label=_when_label(when),
                feeling_label=_feeling_label(row.get("feeling"), row.get("need")),
                activity_name=activity_names.get(activity_id, activity_id or "Activity"),
                helped=helped,
                helped_sentence=insight.helped_sentence,
                heart_sentence=insight.heart_sentence,
                gsr_sentence=insight.gsr_sentence,
                heart_before=heart_before,
                heart_after=heart_after,
                heart_shift=heart_shift,
                gsr_before=gsr_before,
                gsr_after=gsr_after,
                gsr_shift=_shift(gsr_before, gsr_after),
                reading_note=_reading_note(helped, heart_shift),
            )
        )
    return tuple(reports)


def history_screen_html(student_id: str, reports: Sequence[SessionReport]) -> str:
    """A card layout for one student's past sessions."""
    helped = sum(1 for item in reports if item.helped is True)
    little = sum(1 for item in reports if item.helped is None)
    not_helped = sum(1 for item in reports if item.helped is False)
    cards = "".join(_card_html(item) for item in reports) or _empty_html()
    name = html.escape(student_id or "This student")
    return f"""
<div class="mm-history">
  <style>
    .mm-history {{ font-family: "Segoe UI", sans-serif; color: #243044; background:#f6f1e8; border-radius:22px; padding:22px 22px 10px; }}
    .mm-history .mm-history-head {{ margin-bottom:16px; }}
    .mm-history h2 {{ margin:0; font-size:28px; letter-spacing:-0.03em; color:#243044; }}
    .mm-history .mm-history-who {{ margin:4px 0 0; color:#6d543c; font-weight:600; }}
    .mm-history .mm-history-note {{ margin:8px 0 0; max-width:640px; color:#6d543c; font-size:14px; line-height:1.45; }}
    .mm-history .mm-stats {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:10px; margin-bottom:16px; }}
    .mm-history .mm-stat {{ background:#fff; border:1px solid #e6ebf2; border-radius:14px; padding:12px 14px; }}
    .mm-history .mm-stat b {{ display:block; font-size:26px; line-height:1; }}
    .mm-history .mm-stat span {{ color:#667085; font-size:12px; }}
    .mm-history .mm-card {{ background:#fffdf8; border:1px solid #eadfce; border-radius:18px; padding:16px 18px; margin:0 0 12px; box-shadow:0 8px 24px rgba(70, 48, 20, 0.05); }}
    .mm-history .mm-card-top {{ display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }}
    .mm-history .mm-when {{ color:#8a7560; font-size:12px; letter-spacing:0.02em; }}
    .mm-history .mm-card h3 {{ margin:4px 0 6px; font-size:20px; color:#243044; }}
    .mm-history .mm-feeling {{ display:inline-block; background:#f3ebe1; color:#6d543c; border-radius:999px; padding:3px 10px; font-size:12px; }}
    .mm-history .mm-badge {{ border-radius:999px; padding:6px 10px; font-size:12px; font-weight:700; white-space:nowrap; }}
    .mm-history .mm-yes {{ background:#e5f6ea; color:#1f7a3a; }}
    .mm-history .mm-mid {{ background:#fff4d8; color:#8a5a00; }}
    .mm-history .mm-no {{ background:#f8e8e4; color:#8d3b32; }}
    .mm-history .mm-readings {{ display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:14px; }}
    .mm-history .mm-read {{ background:#fff; border-radius:14px; padding:12px; border:1px solid #f0e7db; }}
    .mm-history .mm-read-label {{ display:block; color:#8a7560; font-size:12px; margin-bottom:6px; }}
    .mm-history .mm-values {{ font-size:22px; font-weight:700; letter-spacing:-0.03em; color:#243044; }}
    .mm-history .mm-values small {{ font-size:12px; font-weight:600; color:#8a7560; margin-left:4px; }}
    .mm-history .mm-arrow {{ color:#c4b4a2; margin:0 6px; font-weight:500; }}
    .mm-history .mm-shift {{ display:inline-block; margin-top:6px; font-size:12px; font-weight:700; }}
    .mm-history .mm-lower {{ color:#1f7a3a; }}
    .mm-history .mm-higher {{ color:#2f5f9e; }}
    .mm-history .mm-same {{ color:#667085; }}
    .mm-history .mm-missing {{ color:#98a2b3; }}
    .mm-history .mm-aside {{ margin:12px 0 0; color:#6d543c; font-size:13px; }}
    .mm-history .mm-empty {{ background:#fffdf8; border:1px dashed #eadfce; border-radius:18px; padding:28px; text-align:center; color:#8a7560; }}
    @media (max-width: 720px) {{
      .mm-history .mm-stats, .mm-history .mm-readings {{ grid-template-columns:1fr 1fr; }}
    }}
  </style>
  <div class="mm-history-head">
    <div>
      <h2>Past sessions</h2>
      <p class="mm-history-who">{name}</p>
    </div>
    <p class="mm-history-note">Your answer says whether it helped. Heart rate and GSR show how the readings changed. A change is not proof the activity caused it.</p>
  </div>
  <div class="mm-stats">
    {_stat(len(reports), "Sessions")}
    {_stat(helped, "Helped")}
    {_stat(little, "A little")}
    {_stat(not_helped, "Did not help")}
  </div>
  {cards}
</div>
"""


def _stat(count: int, label: str) -> str:
    return (
        f'<div class="mm-stat"><b>{int(count)}</b><span>{html.escape(label)}</span></div>'
    )


def _empty_html() -> str:
    return (
        '<div class="mm-empty">No logged sessions for this id yet. '
        "Finish an activity and it will show up here.</div>"
    )


def _card_html(item: SessionReport) -> str:
    if item.helped is True:
        badge = '<span class="mm-badge mm-yes">Helped</span>'
    elif item.helped is False:
        badge = '<span class="mm-badge mm-no">Did not help</span>'
    else:
        badge = '<span class="mm-badge mm-mid">A little</span>'
    note = (
        f'<p class="mm-aside">{html.escape(item.reading_note)}</p>'
        if item.reading_note
        else ""
    )
    return f"""
<article class="mm-card">
  <div class="mm-card-top">
    <div>
      <div class="mm-when">{html.escape(item.when_label)}</div>
      <h3>{html.escape(item.activity_name)}</h3>
      <span class="mm-feeling">{html.escape(item.feeling_label)}</span>
    </div>
    {badge}
  </div>
  <div class="mm-readings">
    {_reading("Heart rate", item.heart_before, item.heart_after, "bpm", item.heart_shift)}
    {_reading("GSR", item.gsr_before, item.gsr_after, "", item.gsr_shift)}
  </div>
  {note}
</article>
"""


def _reading(label, before, after, unit, shift) -> str:
    if before is None or after is None:
        values = '<span class="mm-missing">No reading</span>'
        shift_html = ""
    else:
        unit_html = f"<small>{html.escape(unit)}</small>" if unit else ""
        values = (
            f'<span class="mm-values">{_fmt(before)}'
            f'<span class="mm-arrow">→</span>{_fmt(after)}{unit_html}</span>'
        )
        shift_html = (
            f'<span class="mm-shift mm-{html.escape(shift or "missing")}">'
            f"{html.escape(_shift_label(shift))}</span>"
        )
    return (
        f'<div class="mm-read"><span class="mm-read-label">{html.escape(label)}</span>'
        f"{values}{shift_html}</div>"
    )


def _shift_label(shift: Optional[str]) -> str:
    return {"lower": "Lower", "higher": "Higher", "same": "About the same"}.get(
        shift or "", "No reading"
    )


def _reading_note(helped: Optional[bool], heart_shift: Optional[str]) -> str:
    if heart_shift == "higher" and helped is True:
        return "Heart rate was higher, which did not move the same way as your answer."
    if heart_shift == "lower" and helped is False:
        return "Heart rate was lower, which did not move the same way as your answer."
    return ""


def _when_label(raw: str) -> str:
    text = (raw or "").strip().replace("Z", "+00:00")
    if not text:
        return "Time not recorded"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text.replace("T", " ")[:16]
    return parsed.strftime("%d %b %Y · %H:%M")


def _feeling_label(feeling, need) -> str:
    if isinstance(feeling, str) and feeling in FEELINGS:
        return FEELINGS[feeling]["label"]
    if isinstance(need, str) and need in NEEDS:
        return NEEDS[need]["label"]
    if isinstance(feeling, str) and feeling.strip():
        return feeling.strip()
    if isinstance(need, str) and need.strip():
        return need.strip()
    return "Feeling not recorded"


def _helped(value) -> Optional[bool]:
    if value is None:
        return None
    if value is True or value == 1:
        return True
    if value is False or value == 0:
        return False
    return None


def _number(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _shift(before: Optional[float], after: Optional[float]) -> Optional[str]:
    if before is None or after is None:
        return None
    delta = float(after) - float(before)
    if delta <= -1:
        return "lower"
    if delta >= 1:
        return "higher"
    return "same"


def _fmt(value: float) -> str:
    rounded = round(float(value), 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"
