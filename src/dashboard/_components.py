"""Dashboard reusable components: formatters, KPI cards, status badges, autosummary."""

from __future__ import annotations

import math
from typing import Any, Optional


_DASH = "—"


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return False


def fmt_pct(value: Optional[float]) -> str:
    """Format a fraction as signed percentage. 0.0375 -> '+3.75%'."""
    if _is_missing(value):
        return _DASH
    return f"{value * 100:+.2f}%"


def fmt_pp(value: Optional[float]) -> str:
    """Format a fraction as signed percentage points. 0.0935 -> '+9.35pp'."""
    if _is_missing(value):
        return _DASH
    return f"{value * 100:+.2f}pp"


def fmt_int(value: Optional[int]) -> str:
    if _is_missing(value):
        return _DASH
    return str(int(value))


def fmt_signed(value: Optional[float]) -> str:
    """Format a number with explicit sign and 3 decimals."""
    if _is_missing(value):
        return _DASH
    return f"{value:+.3f}"


def fmt_money(value: Optional[float]) -> str:
    """Format a number with thousands separator, no decimals."""
    if _is_missing(value):
        return _DASH
    return f"{value:,.0f}"


def status_badge_emoji(passed: int, total: int) -> str:
    """Return 🟢 / 🟡 / 🔴 based on pass ratio."""
    if total <= 0:
        return "🔴"
    if passed >= total:
        return "🟢"
    if passed / total >= 0.8:
        return "🟡"
    return "🔴"


def autosummary(effect_summary: dict, symbol: str) -> str:
    """Return a one-sentence Chinese summary of peer-NLP impact.

    `effect_summary` keys (all optional): tag, equity_diff, sharpe_diff,
    max_drawdown_diff, buy_hold_equity, with_nlp_equity.
    """
    tag = effect_summary.get("tag", "neutral")
    parts: list[str] = [f"Peer NLP 在 {symbol} 上触发 '{tag}' 标签"]

    equity_diff = effect_summary.get("equity_diff")
    if not _is_missing(equity_diff):
        parts.append(f"最终净值 {fmt_pct(equity_diff)}")

    sharpe_diff = effect_summary.get("sharpe_diff")
    if not _is_missing(sharpe_diff):
        parts.append(f"Sharpe {fmt_signed(sharpe_diff)}")

    dd_diff = effect_summary.get("max_drawdown_diff")
    if not _is_missing(dd_diff):
        parts.append(f"最大回撤改善 {fmt_pp(dd_diff)}")

    summary = "，".join(parts) + "。"

    bnh = effect_summary.get("buy_hold_equity")
    wn = effect_summary.get("with_nlp_equity")
    if not _is_missing(bnh) and not _is_missing(wn) and bnh > wn:
        summary += f"Buy & Hold 仍以 {fmt_pct(bnh)} 略胜净值，但风险调整后劣于 with-NLP。"

    return summary


def kpi_card(
    label: str,
    value: Optional[str],
    delta: Optional[str] = None,
    hint: Optional[str] = None,
) -> None:
    """Render a single KPI card via st.metric. `value`=None falls back to em-dash."""
    import streamlit as st

    display_value = value if value is not None else _DASH
    st.metric(label=label, value=display_value, delta=delta if delta else None)
    if hint:
        st.caption(hint)
