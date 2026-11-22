"""Configurable activity catalogue.

Activities are declared in ``app.config.ACTIVITIES`` (or supplied as plain
dicts) so the catalogue can be extended without changing recommendation
code.  This module only describes *what* activities exist and which
student needs they suit; it contains no physiology and no scoring.

See docs/RECOMMENDATION_ENGINE.md and docs/DATA_MODEL.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Sequence, Tuple

from app.config import ACTIVITIES, ACTIVITY_CATEGORIES


@dataclass(frozen=True)
class Activity:
    """One wellbeing activity the student can be guided through."""

    activity_id: str
    name: str
    category: str
    needs: Tuple[str, ...]
    default_duration_seconds: int
    min_duration_seconds: int
    max_duration_seconds: int
    instructions: str = ""
    safety_notes: str = ""
    requires_confirmation: bool = False
    accessibility: str = ""
    active: bool = True
    best_for: Tuple[str, ...] = ()
    ranked: bool = False

    def suits_need(self, need: str) -> bool:
        """Return True if the activity is suitable for a student need."""
        return need in self.needs

    def duration_fits(self, available_time_seconds: Optional[int]) -> bool:
        """Return True if the activity can be done in the available time."""
        if available_time_seconds is None:
            return True
        return self.min_duration_seconds <= available_time_seconds

    def suggested_duration(self, available_time_seconds: Optional[int]) -> int:
        """Pick a duration that respects the available time."""
        if available_time_seconds is None:
            return self.default_duration_seconds
        return max(
            self.min_duration_seconds,
            min(self.default_duration_seconds, self.max_duration_seconds,
                int(available_time_seconds)),
        )

    def to_dict(self) -> dict:
        return {
            "activity_id": self.activity_id,
            "name": self.name,
            "category": self.category,
            "needs": list(self.needs),
            "best_for": list(self.best_for),
            "default_duration_seconds": self.default_duration_seconds,
            "min_duration_seconds": self.min_duration_seconds,
            "max_duration_seconds": self.max_duration_seconds,
            "instructions": self.instructions,
            "safety_notes": self.safety_notes,
            "requires_confirmation": self.requires_confirmation,
            "accessibility": self.accessibility,
            "active": self.active,
        }


@dataclass
class ActivityCatalog:
    """An immutable-by-convention collection of :class:`Activity` objects."""

    activities: Tuple[Activity, ...] = field(default_factory=tuple)

    # ── construction ─────────────────────────────────────────────────

    @classmethod
    def from_dicts(cls, rows: Iterable[Mapping]) -> "ActivityCatalog":
        """Build a catalogue from plain dictionaries."""
        parsed = []
        seen = set()
        for row in rows:
            activity = cls._parse(row)
            if activity.activity_id in seen:
                raise ValueError(f"Duplicate activity id: {activity.activity_id!r}")
            seen.add(activity.activity_id)
            parsed.append(activity)
        return cls(tuple(parsed))

    @classmethod
    def default(cls) -> "ActivityCatalog":
        """Build the catalogue from ``app.config.ACTIVITIES``."""
        return cls.from_dicts(ACTIVITIES)

    @staticmethod
    def _parse(row: Mapping) -> Activity:
        def _int(key: str, default: Optional[int] = None) -> int:
            value = row.get(key, default)
            if value is None:
                raise ValueError(f"Activity {row.get('id')!r} is missing {key!r}")
            return int(value)

        category = str(row.get("category", "")).strip()
        if category not in ACTIVITY_CATEGORIES:
            raise ValueError(
                f"Unknown activity category {category!r}; "
                f"expected one of {ACTIVITY_CATEGORIES}"
            )
        needs = tuple(dict.fromkeys(str(n) for n in row.get("needs", ())))
        best_for = tuple(dict.fromkeys(str(n) for n in row.get("best_for", ())))
        default_duration = _int("default_duration_seconds")
        min_duration = _int("min_duration_seconds", default_duration)
        max_duration = _int("max_duration_seconds", default_duration)
        if min_duration > default_duration or default_duration > max_duration:
            raise ValueError(
                f"Activity {row.get('id')!r} has inconsistent durations: "
                f"{min_duration} <= {default_duration} <= {max_duration} required"
            )
        return Activity(
            activity_id=str(row["id"]),
            name=str(row.get("name", row["id"])),
            category=category,
            needs=needs,
            best_for=best_for,
            ranked="best_for" in row,
            default_duration_seconds=default_duration,
            min_duration_seconds=min_duration,
            max_duration_seconds=max_duration,
            instructions=str(row.get("instructions", "")),
            safety_notes=str(row.get("safety_notes", "")),
            requires_confirmation=bool(row.get("requires_confirmation", False)),
            accessibility=str(row.get("accessibility", "")),
            active=bool(row.get("active", True)),
        )

    # ── lookup ───────────────────────────────────────────────────────

    def get(self, activity_id: str) -> Optional[Activity]:
        for activity in self.activities:
            if activity.activity_id == activity_id:
                return activity
        return None

    def list(self, *, active_only: bool = True) -> Tuple[Activity, ...]:
        if active_only:
            return tuple(a for a in self.activities if a.active)
        return self.activities

    def for_need(
        self,
        need: str,
        *,
        available_time_seconds: Optional[int] = None,
        category: Optional[str] = None,
        exclude: Sequence[str] = (),
        active_only: bool = True,
    ) -> Tuple[Activity, ...]:
        """Return activities suitable for ``need`` under the given filters."""
        excluded = set(exclude)
        result = []
        for activity in self.activities:
            if active_only and not activity.active:
                continue
            if activity.activity_id in excluded:
                continue
            if not activity.suits_need(need):
                continue
            if category is not None and activity.category != category:
                continue
            if not activity.duration_fits(available_time_seconds):
                continue
            result.append(activity)
        return tuple(result)


def default_catalog() -> ActivityCatalog:
    """Return the configured default activity catalogue."""
    return ActivityCatalog.default()
