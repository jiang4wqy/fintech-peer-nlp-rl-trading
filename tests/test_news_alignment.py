"""Test the news-to-trading-date alignment logic.

Per README §5: align_news_to_trading_dates must follow these rules:
- no intraday timestamp -> next trading day
- pre-market timestamp (<= 9:30) -> same trading day
- after-market timestamp (> 15:00) -> next trading day
- mid-day timestamp -> next trading day (conservative)

Bug in this function would cause same-day data leakage in DQN training.
"""

from __future__ import annotations

import pandas as pd
import pytest

from src.nlp.aggregate_sentiment import align_news_to_trading_dates


@pytest.fixture
def trading_dates() -> pd.Series:
    """A clean trading calendar covering January 2024 (skip weekends)."""
    return pd.Series(pd.bdate_range("2024-01-02", "2024-01-31"))


def test_date_without_time_goes_to_next_day(trading_dates: pd.Series) -> None:
    """News dated Mon (no time) should land on Tue trading day."""
    news = pd.Series([pd.Timestamp("2024-01-15")])  # Monday, no time
    result = align_news_to_trading_dates(news, trading_dates)
    assert result.iloc[0] == pd.Timestamp("2024-01-16")  # Tuesday


def test_premarket_news_lands_same_day(trading_dates: pd.Series) -> None:
    """News at 09:00 (before market open) -> same trading day."""
    news = pd.Series([pd.Timestamp("2024-01-15 09:00:00")])
    result = align_news_to_trading_dates(news, trading_dates)
    assert result.iloc[0] == pd.Timestamp("2024-01-15")


def test_afterhours_news_lands_next_day(trading_dates: pd.Series) -> None:
    """News at 16:00 (after market close) -> next trading day."""
    news = pd.Series([pd.Timestamp("2024-01-15 16:00:00")])
    result = align_news_to_trading_dates(news, trading_dates)
    assert result.iloc[0] == pd.Timestamp("2024-01-16")


def test_midday_news_lands_next_day(trading_dates: pd.Series) -> None:
    """Conservative: mid-session news (12:00) -> next trading day."""
    news = pd.Series([pd.Timestamp("2024-01-15 12:00:00")])
    result = align_news_to_trading_dates(news, trading_dates)
    assert result.iloc[0] == pd.Timestamp("2024-01-16")


def test_friday_news_skips_weekend(trading_dates: pd.Series) -> None:
    """News on Friday (no time) should jump to Monday, skipping weekend."""
    news = pd.Series([pd.Timestamp("2024-01-12")])  # Friday
    result = align_news_to_trading_dates(news, trading_dates)
    # 2024-01-13 = Saturday, 2024-01-14 = Sunday, 2024-01-15 = Monday
    assert result.iloc[0] == pd.Timestamp("2024-01-15")


def test_nat_input_stays_nat(trading_dates: pd.Series) -> None:
    """Invalid date should remain NaT, not crash or fabricate."""
    news = pd.Series([pd.NaT])
    result = align_news_to_trading_dates(news, trading_dates)
    assert pd.isna(result.iloc[0])


def test_date_beyond_calendar_clamps_to_last(trading_dates: pd.Series) -> None:
    """News after the last trading day should clamp (not error)."""
    news = pd.Series([pd.Timestamp("2030-12-31")])
    result = align_news_to_trading_dates(news, trading_dates)
    assert result.iloc[0] == trading_dates.iloc[-1]


def test_batch_preserves_input_order(trading_dates: pd.Series) -> None:
    """Output should keep 1:1 positional correspondence with input."""
    news = pd.Series(
        [
            pd.Timestamp("2024-01-15"),
            pd.Timestamp("2024-01-16 09:00:00"),
            pd.Timestamp("2024-01-17 16:00:00"),
        ]
    )
    result = align_news_to_trading_dates(news, trading_dates)
    assert len(result) == 3
    assert result.iloc[0] == pd.Timestamp("2024-01-16")  # no time → next
    assert result.iloc[1] == pd.Timestamp("2024-01-16")  # pre-market → same
    assert result.iloc[2] == pd.Timestamp("2024-01-18")  # after-hours → next
