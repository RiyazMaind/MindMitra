"""Closed-loop session orchestration for the local dashboard.

This module ties together existing pieces — sensor capture (simulator or
real ESP32 serial), windowed feature extraction, rule-based
recommendation, pre/post response analysis, and SQLite logging — without
re-implementing any of their logic.  It is deliberately free of any
UI/Streamlit import so it can be unit-tested and reused from the command
line.

A session runs in two steps so the UI can run the guided activity in
between:

    service = DashboardService(db)
    started = service.start_session(student_id="s-1", need="relaxation")
    ... run the guided activity ...
    completed = service.finish_session(started, feedback=...)

Capture defaults to the simulator; pass a ``CaptureSource`` (e.g.
``SerialCapture``) to read real hardware.  Either way the readings conform
to the same versioned contract before any processing.

Student needs are always supplied by the student; physiology is only ever
*described* before and after the activity (docs/SAFETY_PRIVACY.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence

from app.activities import Activity, ActivityCatalog, default_catalog
from app.database import Database
from app.processing.features import (
    WindowFeatures,
    compute_gsr_baseline,
    compute_window_features,
)
from app.recommendation import (
    Recommendation,
    RecommendationEngine,
    RecommendationRequest,
)
from app.response import ResponseAnalysis, SubjectiveFeedback, analyze_response
from app.sensors.capture import (
    CaptureError,
    CaptureResult,
    CaptureSource,
    SimulatorCapture,
)
from app.sensors.collector import new_session_id

DEFAULT_WINDOW_SECONDS = 8.0
DEFAULT_SAMPLING_RATE_HZ = 25
DEFAULT_DEVICE = "Simulator"


def _quality_status(window: WindowFeatures) -> str:
    """Summarise a window's usability as good/poor from existing flags."""
    if window.quality.movement_contaminated:
        return "poor"
    usable = (
        window.heart_rate.median_bpm.available
        or window.gsr.median_adc.available
    )
    return "good" if usable else "poor"


@dataclass
class StartedSession:
    """State captured before the guided activity (pre window + choice)."""

    session_id: str
    student_id: str
    need: str
    available_time_seconds: Optional[int]
    pre_scenario: str
    pre_window: WindowFeatures
    baseline_adc: Optional[float]
    recommendation: Recommendation
    activity: Optional[Activity]
    quality_status: str
    recommendation_id: Optional[int] = None
    pre_capture: Optional[CaptureResult] = None
    source_label: str = ""

    @property
    def activity_id(self) -> str:
        return self.activity.activity_id if self.activity is not None else ""

    def suggested_duration_seconds(self) -> int:
        if self.activity is None:
            return 0
        return self.activity.suggested_duration(self.available_time_seconds)


@dataclass
class CompletedSession:
    """Full result after the guided activity (post window + analysis)."""

    started: StartedSession
    post_scenario: str
    post_window: WindowFeatures
    analysis: ResponseAnalysis
    response_id: int
    personalization_score: Optional[float] = None
    post_capture: Optional[CaptureResult] = None

    @property
    def session_id(self) -> str:
        return self.started.session_id

    @property
    def student_id(self) -> str:
        return self.started.student_id

    @property
    def activity_id(self) -> str:
        return self.started.activity_id

    @property
    def need(self) -> str:
        return self.started.need


class DashboardService:
    """Orchestrates one closed-loop wellbeing session against a database."""

    def __init__(
        self,
        db: Database,
        *,
        catalog: Optional[ActivityCatalog] = None,
        engine_config: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.db = db
        self.catalog = catalog if catalog is not None else default_catalog()
        self.engine_config = dict(engine_config) if engine_config else None

    # ── read helpers ─────────────────────────────────────────────────

    def activities_for(
        self,
        need: str,
        *,
        available_time_seconds: Optional[int] = None,
    ) -> Sequence[Activity]:
        return self.catalog.for_need(
            need, available_time_seconds=available_time_seconds
        )

    def history(self, student_id: str, *, limit: int = 20) -> List[Any]:
        return self.db.recent_responses(student_id, limit=limit)

    def profile_score(self, student_id: str, activity_id: str, need: str):
        profile = self.db.load_profile(student_id)
        return profile.personalized_score(activity_id, need)

    # ── session lifecycle ────────────────────────────────────────────

    def start_session(
        self,
        *,
        student_id: str,
        need: str,
        available_time_seconds: Optional[int] = None,
        preferences: Sequence[str] = (),
        context: Optional[Mapping[str, Any]] = None,
        source: Optional[CaptureSource] = None,
        pre_scenario: str = "normal",
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        sampling_rate_hz: int = DEFAULT_SAMPLING_RATE_HZ,
        seed: Optional[int] = None,
    ) -> StartedSession:
        """Capture a pre-activity window and make a recommendation.

        ``source`` selects where readings come from; when omitted a
        simulator capture is built from ``pre_scenario``/``seed``.
        """
        self.db.seed_activities(self.catalog)
        session_id = new_session_id("session")
        ctx = dict(context or {})

        capture_source = source or SimulatorCapture(
            pre_scenario, sampling_rate_hz=sampling_rate_hz, seed=seed
        )
        pre_window, baseline_adc, pre_capture = self._capture(
            capture_source,
            session_id=session_id,
            window_seconds=window_seconds,
        )
        quality_status = _quality_status(pre_window)

        profile = self.db.load_profile(student_id)
        engine = RecommendationEngine(
            self.catalog, config=self.engine_config, profile=profile
        )
        recommendation = engine.recommend(
            RecommendationRequest(
                student_id=student_id,
                need=need,
                available_time_seconds=available_time_seconds,
                context=ctx,
                preferences=tuple(preferences),
                quality_status=quality_status,
            )
        )

        self.db.create_session(
            session_id,
            student_id=student_id,
            need=need,
            available_time_seconds=available_time_seconds,
            context=ctx,
            quality_status=quality_status,
            recommendation_method=recommendation.method,
            device=pre_capture.device or DEFAULT_DEVICE,
        )
        recommendation_id = self._log_recommendation(
            session_id=session_id,
            student_id=student_id,
            need=need,
            available_time_seconds=available_time_seconds,
            quality_status=quality_status,
            recommendation=recommendation,
        )

        activity = (
            self.catalog.get(recommendation.recommended.activity_id)
            if recommendation.recommended
            else None
        )
        return StartedSession(
            session_id=session_id,
            student_id=student_id,
            need=need,
            available_time_seconds=available_time_seconds,
            pre_scenario=pre_scenario,
            pre_window=pre_window,
            baseline_adc=baseline_adc,
            recommendation=recommendation,
            activity=activity,
            quality_status=quality_status,
            recommendation_id=recommendation_id,
            pre_capture=pre_capture,
            source_label=capture_source.label,
        )

    def finish_session(
        self,
        started: StartedSession,
        *,
        source: Optional[CaptureSource] = None,
        post_scenario: str = "relaxation",
        feedback: Optional[SubjectiveFeedback] = None,
        completed: bool = True,
        duration_seconds: Optional[int] = None,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        sampling_rate_hz: int = DEFAULT_SAMPLING_RATE_HZ,
        seed: Optional[int] = None,
    ) -> CompletedSession:
        """Capture the post window, analyze it, and persist the session."""
        capture_source = source or SimulatorCapture(
            post_scenario, sampling_rate_hz=sampling_rate_hz, seed=seed
        )
        post_window, _, post_capture = self._capture(
            capture_source,
            session_id=started.session_id,
            window_seconds=window_seconds,
            baseline_adc=started.baseline_adc,
        )

        self.db.log_feature_window(
            session_id=started.session_id, phase="pre",
            window_features=started.pre_window,
        )
        self.db.log_feature_window(
            session_id=started.session_id, phase="post",
            window_features=post_window,
        )

        if duration_seconds is None:
            duration_seconds = started.suggested_duration_seconds()

        activity_id = started.activity_id or "none"
        analysis = analyze_response(
            activity_id=activity_id,
            need=started.need,
            pre_window=started.pre_window,
            post_window=post_window,
            feedback=feedback or SubjectiveFeedback(),
            completed=completed,
            duration_seconds=duration_seconds,
        )
        response_id = self.db.log_response(
            analysis,
            session_id=started.session_id,
            recommendation_id=started.recommendation_id,
            student_id=started.student_id,
        )
        self.db.end_session(started.session_id)

        score = None
        if started.activity is not None:
            score = self.profile_score(
                started.student_id, started.activity.activity_id, started.need
            )

        return CompletedSession(
            started=started,
            post_scenario=post_scenario,
            post_window=post_window,
            analysis=analysis,
            response_id=response_id,
            personalization_score=score,
            post_capture=post_capture,
        )

    # ── internal ─────────────────────────────────────────────────────

    def _capture(
        self,
        source: CaptureSource,
        *,
        session_id: str,
        window_seconds: float,
        baseline_adc: Optional[float] = None,
    ):
        result = source.capture(session_id=session_id, window_seconds=window_seconds)
        if not result.readings:
            raise CaptureError(result)
        readings = result.readings
        if baseline_adc is None:
            baseline = compute_gsr_baseline(readings)
            baseline_adc = baseline.value if baseline.available else None
        window = compute_window_features(
            readings, window_index=0, baseline_adc=baseline_adc
        )
        return window, baseline_adc, result

    def _log_recommendation(
        self,
        *,
        session_id: str,
        student_id: str,
        need: str,
        available_time_seconds: Optional[int],
        quality_status: str,
        recommendation: Recommendation,
    ) -> Optional[int]:
        main_id: Optional[int] = None
        if recommendation.recommended is not None:
            item = recommendation.recommended
            main_id = self.db.log_recommendation(
                session_id=session_id,
                student_id=student_id,
                need=need,
                available_time_seconds=available_time_seconds,
                activity_id=item.activity_id,
                score=item.score,
                rank=1,
                reason=item.reason,
                method=recommendation.method,
                quality_status=quality_status,
                accepted=True,
            )
        for offset, alt in enumerate(recommendation.alternatives, start=2):
            self.db.log_recommendation(
                session_id=session_id,
                student_id=student_id,
                need=need,
                available_time_seconds=available_time_seconds,
                activity_id=alt.activity_id,
                score=alt.score,
                rank=offset,
                reason=alt.reason,
                method=recommendation.method,
                quality_status=quality_status,
                accepted=False,
            )
        return main_id
