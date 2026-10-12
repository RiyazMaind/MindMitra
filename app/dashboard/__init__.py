"""MindMitra - Dashboard module.

The runnable Streamlit entry point (``app/dashboard/app.py``) is a live
readout of the raw ESP32-S3 serial stream.  This package also keeps the
UI-independent session orchestration in :mod:`app.dashboard.service`, backed
by the records produced by :mod:`app.database`.

Run it from the repository root::

    streamlit run app/dashboard/app.py
    # or
    python -m app.dashboard

Importing this package does not import Streamlit; only the runnable entry
points do.
"""

from app.dashboard.service import CompletedSession, DashboardService, StartedSession

__all__ = ["DashboardService", "StartedSession", "CompletedSession"]
