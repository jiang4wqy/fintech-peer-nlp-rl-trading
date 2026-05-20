"""Dashboard launchers (extracted from main.py)."""

from __future__ import annotations

import subprocess
import sys

from src.config.settings import PROJECT_ROOT


def run_dashboard() -> int:
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", "src/dashboard/main.py"],
        cwd=str(PROJECT_ROOT),
        check=True,
    )
    return 0


def run_peer_dashboard() -> int:
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", "src/dashboard/peer_nlp_dashboard.py"],
        cwd=str(PROJECT_ROOT),
        check=True,
    )
    return 0


def run_explainer_dashboard() -> int:
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", "src/dashboard/explainer_dashboard.py"],
        cwd=str(PROJECT_ROOT),
        check=True,
    )
    return 0
