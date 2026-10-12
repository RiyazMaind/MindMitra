"""MindMitra - Dashboard module.

A lightweight local Streamlit UI for the closed-loop workflow, backed by
the UI-independent orchestration in :mod:`app.dashboard.service` and the
records produced by :mod:`app.database`.

Run it from the repository root::

    streamlit run app/dashboard/app.py
    # or
    python -m app.dashboard

Importing this package does not import Streamlit; only the runnable entry
points do.
"""

from app.dashboard.service import CompletedSession, DashboardService, StartedSession

__all__ = ["DashboardService", "StartedSession", "CompletedSession"]
