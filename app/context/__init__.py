"""MindMitra - Context module (planned).

Non-sensor context for a session: how much time the student has, their
selected need, accessibility/preference inputs, and other factors that
shape a recommendation.  Context is supplied by the student or the app,
not inferred from sensors.

The recommendation engine already accepts context, preferences, and
available time directly (``app.recommendation.RecommendationRequest``).
This package is a placeholder for richer context features (e.g. sitting
duration, time of day) in a later phase.  See docs/RECOMMENDATION_ENGINE.md.
"""

__all__ = []
