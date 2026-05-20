"""Backward-compatible Streamlit entry point.

Use ``streamlit run src/dashboard/main.py`` for the new multipage dashboard.
This module remains so older commands that reference ``src/dashboard/app.py``
still launch the classic dashboard view.
"""

from src.dashboard.classic_view import *  # noqa: F401,F403
