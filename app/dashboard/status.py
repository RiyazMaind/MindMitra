"""Plain connection messages for the student dashboard."""

from __future__ import annotations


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
