"""MindMitra - Response module.

Pre/post activity response analysis.  Subjective feedback and
physiological response are computed and stored as separate outcomes, and
a physiological change is never treated as proof of effectiveness.

    from app.response import SubjectiveFeedback, analyze_response

    analysis = analyze_response(
        activity_id="box_breathing", need="relaxation",
        pre_window=pre, post_window=post,
        feedback=SubjectiveFeedback(helped=True, rating=0.8),
        completed=True, duration_seconds=180,
    )
"""

from app.response.analysis import (
    ResponseAnalysis,
    SubjectiveFeedback,
    PhysiologicalResponse,
    analyze_physiological,
    analyze_response,
)

__all__ = [
    "ResponseAnalysis",
    "SubjectiveFeedback",
    "PhysiologicalResponse",
    "analyze_physiological",
    "analyze_response",
]
