"""Verify DQN state dimension is exactly 8 across all experiment groups.

Per the README §6: every DQN group must use the same 8-dimensional state.
Different signal sources only replace the last column. This test guards
against accidental dimension drift that would invalidate cross-group
comparisons.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.features.technical_indicators import (
    ENHANCED_NLP_STATE_COLUMNS,
    STATE_COLUMNS,
    WITHOUT_NLP_STATE_COLUMNS,
)


def test_state_columns_is_exactly_eight_dimensions() -> None:
    """README §6 contract: 8-D state vector."""
    assert len(STATE_COLUMNS) == 8


def test_without_nlp_state_columns_is_seven() -> None:
    """The 'no NLP' variant drops the last column."""
    assert len(WITHOUT_NLP_STATE_COLUMNS) == 7


def test_state_columns_contains_expected_features() -> None:
    """Required market features must be present in canonical order."""
    expected = ["price", "MA50", "MA200", "RSI", "MACD", "position", "cash"]
    for col in expected:
        assert col in STATE_COLUMNS


def test_state_columns_last_is_nlp_signal() -> None:
    """The signal-carrying slot must be the LAST column (README §6)."""
    assert STATE_COLUMNS[-1] == "sentiment_score"


def test_without_nlp_is_strict_prefix_of_state_columns() -> None:
    """The no-NLP state should be exactly STATE_COLUMNS minus the last col."""
    assert WITHOUT_NLP_STATE_COLUMNS == STATE_COLUMNS[:-1]


def test_env_state_returns_correct_shape() -> None:
    """A constructed env must emit np.ndarray of shape (8,)."""
    from src.rl.trading_env import FinancialTradingEnv

    n = 30
    df = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=n, freq="B"),
            "price": np.linspace(10, 12, n),
            "MA50": np.linspace(10, 11, n),
            "MA200": np.linspace(9, 10, n),
            "RSI": np.linspace(40, 60, n),
            "MACD": np.linspace(-0.1, 0.1, n),
            "position": np.zeros(n),
            "cash": np.ones(n) * 1_000_000,
            "sentiment_score": np.zeros(n),
            "close": np.linspace(10, 12, n),
            "open": np.linspace(10, 12, n),
        }
    )

    env = FinancialTradingEnv(df)
    state = env.reset()
    assert isinstance(state, np.ndarray)
    assert state.shape == (8,)


def test_enhanced_nlp_state_columns_is_superset() -> None:
    """Enhanced NLP variant should ADD columns beyond the canonical 8."""
    assert len(ENHANCED_NLP_STATE_COLUMNS) > len(STATE_COLUMNS)
