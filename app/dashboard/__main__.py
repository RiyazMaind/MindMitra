"""Launch the MindMitra Streamlit dashboard: ``python -m app.dashboard``."""

from __future__ import annotations

import os
import sys


def main() -> int:
    try:
        from streamlit.web import cli as stcli
    except ImportError:
        print(
            "The dashboard requires Streamlit. Install the dependencies with:\n"
            "    pip install -r requirements.txt"
        )
        return 1

    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
    sys.argv = ["streamlit", "run", script, *sys.argv[1:]]
    return int(stcli.main())


if __name__ == "__main__":
    raise SystemExit(main())
