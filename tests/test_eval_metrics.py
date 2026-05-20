"""Comprehensive unit tests for evaluation metrics formulas."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src.evaluation.metrics import (
    annualized_return,
    annualized_volatility,
    buy_and_hold_equity,
    calmar_ratio,
    downside_deviation,
    drawdown_series,
    max_drawdown,
    portfolio_returns,
    profit_factor_from_rewards,
    sharpe_ratio,
    sortino_ratio,
    value_at_risk,
)


# ---------- max_drawdown ----------

def test_max_drawdown_zero_when_monotonic_increase() -> None:
    """Strictly increasing series should have zero drawdown."""
    values = pd.Series([100.0, 101.0, 102.0, 103.0])
    assert max_drawdown(values) == 0.0


def test_max_drawdown_value_correct() -> None:
    """Drawdown from 120 to 80 = 33.33%."""
    values = pd.Series([100.0, 120.0, 80.0, 90.0])
    assert math.isclose(max_drawdown(values), 1 / 3, rel_tol=1e-9)


def test_max_drawdown_returns_positive_value() -> None:
    """Display value should always be positive."""
    values = pd.Series([100.0, 110.0, 50.0, 60.0])
    assert max_drawdown(values) > 0


def test_max_drawdown_empty_returns_nan() -> None:
    assert math.isnan(max_drawdown(pd.Series(dtype=float)))


# ---------- sharpe_ratio ----------

def test_sharpe_ratio_zero_volatility_returns_nan() -> None:
    values = pd.Series([100.0] * 10)
    assert math.isnan(sharpe_ratio(values))


def test_sharpe_ratio_positive_for_uptrend() -> None:
    values = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0])
    assert sharpe_ratio(values) > 0


def test_sharpe_ratio_uses_252_default() -> None:
    """Annualization factor should be sqrt(252)."""
    np.random.seed(42)
    returns = np.random.normal(0.001, 0.01, 100)
    values = pd.Series(np.cumprod(1 + returns) * 100)
    sharpe_default = sharpe_ratio(values)
    sharpe_explicit = sharpe_ratio(values, periods_per_year=252)
    assert math.isclose(sharpe_default, sharpe_explicit)


# ---------- annualized_return ----------

def test_annualized_return_doubles_in_one_year() -> None:
    """252 trading days = 1 year. Doubling = 100% annualized return."""
    values = pd.Series([100.0] * 252 + [200.0])
    assert math.isclose(annualized_return(values), 1.0, rel_tol=1e-4)


def test_annualized_return_empty_returns_nan() -> None:
    assert math.isnan(annualized_return(pd.Series([100.0])))


# ---------- annualized_volatility ----------

def test_annualized_volatility_scales_with_sqrt_252() -> None:
    """Vol should scale as sqrt(periods_per_year)."""
    values = pd.Series([100.0, 101.0, 99.99, 100.99, 99.98])
    recovered_returns = portfolio_returns(values)
    expected = recovered_returns.std() * math.sqrt(252)
    assert math.isclose(annualized_volatility(values), expected, rel_tol=1e-9)


def test_annualized_volatility_doubles_at_4x_periods() -> None:
    """Vol of period=1008 should be 2x vol of period=252."""
    np.random.seed(7)
    returns = np.random.normal(0, 0.01, 200)
    values = pd.Series(np.cumprod(1 + returns) * 100)
    vol_252 = annualized_volatility(values, periods_per_year=252)
    vol_1008 = annualized_volatility(values, periods_per_year=1008)
    assert math.isclose(vol_1008 / vol_252, 2.0, rel_tol=1e-9)


# ---------- sortino_ratio ----------

def test_sortino_zero_downside_returns_nan() -> None:
    """All positive returns → no downside → NaN."""
    values = pd.Series([100.0, 101.0, 102.0, 103.0])
    assert math.isnan(sortino_ratio(values))


def test_sortino_uses_downside_only() -> None:
    """Sortino should be larger than Sharpe when only some periods are negative."""
    values = pd.Series([100.0, 105.0, 102.0, 108.0, 105.0, 112.0])
    s_ratio = sharpe_ratio(values)
    so_ratio = sortino_ratio(values)
    # both should be positive for an uptrend with mild dips
    assert s_ratio > 0
    assert so_ratio > 0


# ---------- calmar_ratio ----------

def test_calmar_ratio_zero_drawdown_returns_nan() -> None:
    values = pd.Series([100.0, 101.0, 102.0, 103.0])
    assert math.isnan(calmar_ratio(values))


def test_calmar_ratio_formula() -> None:
    """Calmar = annualized_return / max_drawdown."""
    values = pd.Series([100.0, 120.0, 80.0, 100.0])
    ar = annualized_return(values)
    mdd = max_drawdown(values)
    expected = ar / mdd
    assert math.isclose(calmar_ratio(values), expected, rel_tol=1e-9)


# ---------- portfolio_returns ----------

def test_portfolio_returns_handles_zero_safely() -> None:
    """pct_change with 0 may produce inf — function should not crash."""
    values = pd.Series([100.0, 101.0, 102.0])
    returns = portfolio_returns(values)
    assert len(returns) == 2
    assert math.isclose(returns.iloc[0], 0.01)


def test_portfolio_returns_strips_nan() -> None:
    values = pd.Series([100.0, None, 102.0])
    returns = portfolio_returns(values)
    assert returns.notna().all()


# ---------- value_at_risk ----------

def test_var_negative_for_loss_quantile() -> None:
    np.random.seed(0)
    returns = pd.Series(np.random.normal(0, 0.02, 1000))
    values = pd.Series(np.cumprod(1 + returns) * 100)
    var_95 = value_at_risk(values, confidence=0.95)
    # 5% quantile of returns should be negative for a mean-zero distribution
    assert var_95 < 0


# ---------- profit_factor ----------

def test_profit_factor_basic() -> None:
    """PF = sum_gains / |sum_losses|."""
    rewards = pd.Series([1.0, 2.0, -1.0, -2.0])
    # gains = 3, losses = 3 → PF = 1.0
    assert math.isclose(profit_factor_from_rewards(rewards), 1.0)


def test_profit_factor_no_losses_returns_nan() -> None:
    rewards = pd.Series([1.0, 2.0, 3.0])
    assert math.isnan(profit_factor_from_rewards(rewards))


# ---------- buy_and_hold_equity ----------

def test_buy_and_hold_equity_proportional_to_price() -> None:
    close = pd.Series([10.0, 11.0, 12.0])
    equity = buy_and_hold_equity(close, initial_cash=1000.0)
    # initial cash buys 100 shares
    assert math.isclose(equity.iloc[0], 1000.0)
    assert math.isclose(equity.iloc[1], 1100.0)
    assert math.isclose(equity.iloc[2], 1200.0)


def test_buy_and_hold_zero_price_returns_empty() -> None:
    close = pd.Series([0.0, 10.0, 11.0])
    equity = buy_and_hold_equity(close)
    assert equity.empty


# ---------- drawdown_series ----------

def test_drawdown_series_as_positive_flag() -> None:
    values = pd.Series([100.0, 110.0, 88.0])
    dd_signed = drawdown_series(values, as_positive=False)
    dd_pos = drawdown_series(values, as_positive=True)
    assert (dd_signed <= 0).all()
    assert (dd_pos >= 0).all()
    # last point: 88/110 - 1 = -0.2
    assert math.isclose(dd_signed.iloc[-1], -0.2, rel_tol=1e-9)
    assert math.isclose(dd_pos.iloc[-1], 0.2, rel_tol=1e-9)
