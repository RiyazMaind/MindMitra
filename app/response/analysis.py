"""Pre/post activity response analysis.

Compares a pre-activity and a post-activity feature window and reports two
*separate* outcomes:

    - **Subjective** feedback from the student (did it help? rating?).
    - **Physiological** features (signed changes) and, only when both
      windows pass quality checks, a heuristic response score.

A physiological change is recorded as an *observation*, never as proof
that the activity caused the student to feel better.  Correlation in a
short window can be explained by movement, time of day, caffeine, or
many other factors (docs/SAFETY_PRIVACY.md, docs/SENSOR_PROCESSING.md).

See docs/RECOMMENDATION_ENGINE.md for how these outcomes feed Phase B.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

from app.config import RESPONSE
from app.processing.features import WindowFeatures

# Caveat / status flags recorded with every analysis.
FLAG_PRE_QUALITY = "pre_window_quality_insufficient"
FLAG_POST_QUALITY = "post_window_quality_insufficient"
FLAG_MOVEMENT = "movement_contaminated"
FLAG_NOT_COMPARABLE = "windows_not_comparable"
FLAG_HEURISTIC_DIRECTION = "heuristic_direction_lower_is_positive"
FLAG_NO_PHYSIOLOGICAL = "no_reliable_physiological_response"

# Scales used to normalise signed changes into a comparable range.  These
# are engineering defaults, not validated physiological thresholds.
_HR_SCALE_BPM = 10.0
_GSR_SCALE_RELATIVE = 0.2
_ACCEL_SCALE = 2.0


@dataclass(frozen=True)
class SubjectiveFeedback:
    """The student's own report.  Kept separate from sensor measurements."""

    helped: Optional[bool] = None
    rating: Optional[float] = None  # normalised 0..1, or None
    notes: str = ""

    def score(self) -> Optional[float]:
        """Return a 0..1 subjective score, or None if no feedback was given."""
        parts = []
        if self.helped is not None:
            parts.append(1.0 if self.helped else 0.0)
        if self.rating is not None:
            parts.append(_clip(float(self.rating)))
        if not parts:
            return None
        return sum(parts) / len(parts)


@dataclass(frozen=True)
class PhysiologicalResponse:
    """Signed, descriptive sensor changes between the two windows."""

    hr_median_delta: Optional[float] = None
    gsr_relative_change_delta: Optional[float] = None
    gsr_median_delta_adc: Optional[float] = None
    accel_magnitude_mean_delta: Optional[float] = None
    reliable: bool = False
    score: Optional[float] = None
    flags: Tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "hr_median_delta": self.hr_median_delta,
            "gsr_relative_change_delta": self.gsr_relative_change_delta,
            "gsr_median_delta_adc": self.gsr_median_delta_adc,
            "accel_magnitude_mean_delta": self.accel_magnitude_mean_delta,
            "physiological_reliable": self.reliable,
            "physiological_score": self.score,
            "flags": list(self.flags),
        }


@dataclass(frozen=True)
class ResponseAnalysis:
    """The full, versioned response record for one activity session."""

    activity_id: str
    need: str
    completed: bool
    duration_seconds: Optional[int]
    subjective: SubjectiveFeedback
    physiological: PhysiologicalResponse
    method: str = RESPONSE["analysis_version"]
    flags: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def subjective_score(self) -> Optional[float]:
        return self.subjective.score()

    @property
    def physiological_score(self) -> Optional[float]:
        return self.physiological.score

    def to_dict(self) -> dict:
        return {
            "activity_id": self.activity_id,
            "need": self.need,
            "completed": self.completed,
            "duration_seconds": self.duration_seconds,
            "subjective": {
                "helped": self.subjective.helped,
                "rating": self.subjective.rating,
                "notes": self.subjective.notes,
                "subjective_score": self.subjective_score,
            },
            **self.physiological.to_dict(),
            "method": self.method,
            "flags": list(self.flags),
        }


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _delta(post, pre) -> Optional[float]:
    if post is None or pre is None:
        return None
    return float(post) - float(pre)


def _window_usable(window: Optional[WindowFeatures], min_samples: int) -> bool:
    if window is None:
        return False
    return window.meta.n_total >= min_samples


def analyze_physiological(
    pre_window: Optional[WindowFeatures],
    post_window: Optional[WindowFeatures],
    *,
    min_samples: Optional[int] = None,
) -> PhysiologicalResponse:
    """Compute signed change features and a gated heuristic score."""
    min_window_samples = (
        RESPONSE["min_window_samples"] if min_samples is None else min_samples
    )
    flags = []
    pre_ok = _window_usable(pre_window, min_window_samples)
    post_ok = _window_usable(post_window, min_window_samples)
    if not pre_ok:
        flags.append(FLAG_PRE_QUALITY)
    if not post_ok:
        flags.append(FLAG_POST_QUALITY)

    if pre_window is None or post_window is None or not (pre_ok and post_ok):
        flags.append(FLAG_NOT_COMPARABLE)
        flags.append(FLAG_NO_PHYSIOLOGICAL)
        return PhysiologicalResponse(reliable=False, flags=tuple(flags))

    movement = pre_window.quality.movement_contaminated or post_window.quality.movement_contaminated
    if movement:
        flags.append(FLAG_MOVEMENT)

    hr_delta = None
    if pre_window.heart_rate.median_bpm.available and post_window.heart_rate.median_bpm.available:
        hr_delta = _delta(
            post_window.heart_rate.median_bpm.value,
            pre_window.heart_rate.median_bpm.value,
        )

    gsr_rel_delta = None
    if pre_window.gsr.relative_change.available and post_window.gsr.relative_change.available:
        gsr_rel_delta = _delta(
            post_window.gsr.relative_change.value,
            pre_window.gsr.relative_change.value,
        )

    gsr_median_delta = None
    if pre_window.gsr.median_adc.available and post_window.gsr.median_adc.available:
        gsr_median_delta = _delta(
            post_window.gsr.median_adc.value, pre_window.gsr.median_adc.value
        )

    accel_delta = None
    if pre_window.accel.magnitude_mean.available and post_window.accel.magnitude_mean.available:
        accel_delta = _delta(
            post_window.accel.magnitude_mean.value,
            pre_window.accel.magnitude_mean.value,
        )

    components = []
    if hr_delta is not None:
        components.append(_clip(-hr_delta / _HR_SCALE_BPM, -1.0, 1.0))
    if gsr_rel_delta is not None:
        components.append(_clip(-gsr_rel_delta / _GSR_SCALE_RELATIVE, -1.0, 1.0))
    if accel_delta is not None:
        components.append(_clip(-accel_delta / _ACCEL_SCALE, -1.0, 1.0))

    # A physiological "score" is only reported when the windows are not
    # movement-contaminated and at least one comparable feature exists.
    reliable = (not movement) and bool(components)
    score = None
    if reliable:
        mean_signed = sum(components) / len(components)
        score = _clip((mean_signed + 1.0) / 2.0)
        flags.append(FLAG_HEURISTIC_DIRECTION)
    else:
        flags.append(FLAG_NO_PHYSIOLOGICAL)

    return PhysiologicalResponse(
        hr_median_delta=hr_delta,
        gsr_relative_change_delta=gsr_rel_delta,
        gsr_median_delta_adc=gsr_median_delta,
        accel_magnitude_mean_delta=accel_delta,
        reliable=reliable,
        score=score,
        flags=tuple(flags),
    )


def analyze_response(
    *,
    activity_id: str,
    need: str,
    pre_window: Optional[WindowFeatures],
    post_window: Optional[WindowFeatures],
    feedback: Optional[SubjectiveFeedback] = None,
    completed: bool = False,
    duration_seconds: Optional[int] = None,
    method: Optional[str] = None,
) -> ResponseAnalysis:
    """Build a complete, versioned response record for one activity."""
    physiological = analyze_physiological(pre_window, post_window)
    feedback = feedback or SubjectiveFeedback()
    flags = tuple(dict.fromkeys(physiological.flags))
    return ResponseAnalysis(
        activity_id=activity_id,
        need=need,
        completed=completed,
        duration_seconds=duration_seconds,
        subjective=feedback,
        physiological=physiological,
        method=method or RESPONSE["analysis_version"],
        flags=flags,
    )
