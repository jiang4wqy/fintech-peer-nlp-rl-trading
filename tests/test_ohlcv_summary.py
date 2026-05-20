"""Tests for extracted OHLCV-summary event generator."""

from __future__ import annotations

from program.finance_scraper.ohlcv_summary import (
    DAILY_CONTEXT_PUBLISHER,
    generate_ohlcv_summary_events,
)


def _row(date: str, open_: float, close: float, high: float = None, low: float = None, vol: int = 1000) -> dict:
    return {
        "date": date,
        "symbol": "002475",
        "open": open_,
        "close": close,
        "high": high if high is not None else max(open_, close),
        "low": low if low is not None else min(open_, close),
        "volume": vol,
    }


def test_template_format_stable():
    rows = [_row("2024-01-02", 10.0, 10.5)]
    events = generate_ohlcv_summary_events(rows, "立讯精密", "002475", ["2024-01-02"])
    assert len(events) == 1
    ev = events[0]
    assert ev["date"] == "2024-01-02"
    assert "立讯精密" in ev["title"]
    assert "2024-01-02" in ev["title"]
    assert ev["source_type"] == "generated_ohlcv_summary"
    assert ev["publisher"] == DAILY_CONTEXT_PUBLISHER
    assert "开盘价10" in ev["summary"]
    assert "收盘价10.5" in ev["summary"]


def test_direction_branches():
    rows = [
        _row("2024-01-02", 10.0, 10.5),  # up
        _row("2024-01-03", 10.5, 10.0),  # down
        _row("2024-01-04", 10.0, 10.0),  # flat
    ]
    events = generate_ohlcv_summary_events(
        rows, "立讯精密", "002475", ["2024-01-02", "2024-01-03", "2024-01-04"]
    )
    summaries = [ev["summary"] for ev in events]
    assert any("上涨" in s for s in summaries)
    assert any("下跌" in s for s in summaries)
    assert any("平收" in s for s in summaries)


def test_unknown_dates_skipped():
    rows = [_row("2024-01-02", 10.0, 10.5)]
    events = generate_ohlcv_summary_events(rows, "立讯精密", "002475", ["2024-01-02", "2024-01-03"])
    assert len(events) == 1
    assert events[0]["date"] == "2024-01-02"
