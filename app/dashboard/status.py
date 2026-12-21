"""Plain connection messages for the student dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional

_STALE_SECONDS = 10.0
BREAK_REMINDER_TEXT = "Sitting for a long time"


@dataclass(frozen=True)
class ConnectionView:
    """One student-facing connection readout."""

    label: str
    detail: str
    tone: str


def friendly_link_error(raw: str | None) -> str | None:
    """Turn a transport exception into one sentence a student can act on."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    lower = text.lower()
    if (
        "powered_off" in lower
        or "not powered on" in lower
        or "radio is not powered" in lower
        or "bluetooth radio" in lower
    ):
        return "Turn on Bluetooth on this laptop, then keep the wearable nearby."
    if "not found" in lower or "was not found" in lower:
        return "The wearable was not found. Power it on and keep it near the laptop."
    if "closed" in lower or "disconnect" in lower:
        return "The wearable connection closed. MindMitra will try again."
    return "The wearable is not connected yet."


def connection_status(
    snapshot: Mapping,
    *,
    source_kind: str = "ble",
    stale_after: float = _STALE_SECONDS,
) -> ConnectionView:
    """Describe whether the live wearable link is up, waiting, or lost."""
    error = snapshot.get("error")
    age = snapshot.get("last_line_ago")
    status = str(snapshot.get("status") or "").strip()
    link = {
        "ble": "Bluetooth",
        "serial": "USB",
        "simulated": "the simulator",
    }.get(source_kind, "the wearable")

    if age is not None and float(age) <= float(stale_after) and not error:
        detail = status or f"Live from {link}."
        return ConnectionView("Connected", detail, "live")
    if age is not None and float(age) > float(stale_after):
        return ConnectionView(
            "Connection lost",
            f"No data from {link}. MindMitra will try again.",
            "lost",
        )
    if error:
        return ConnectionView(
            "Not connected",
            friendly_link_error(str(error)) or "The wearable is not connected yet.",
            "lost",
        )
    detail = status or f"Connecting over {link}..."
    return ConnectionView("Connecting", detail, "wait")


def render_connection_status(view: ConnectionView) -> str:
    """Small HTML pill for the live connection state."""
    tone = view.tone if view.tone in {"live", "wait", "lost"} else "wait"
    return (
        f'<div class="mm-link mm-link-{tone}">'
        f'<span class="mm-link-label">{view.label}</span>'
        f'<span class="mm-link-detail">{view.detail}</span>'
        "</div>"
    )


def break_reminder_text(*, reminder_fired: bool) -> Optional[str]:
    """Student-facing break reminder, or None until it fires."""
    if reminder_fired:
        return BREAK_REMINDER_TEXT
    return None
