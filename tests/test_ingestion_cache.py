"""Tests for the data ingestion cache logic.

Per README §"Data Cache Logic":
    if master covers requested date range:
        slice master and analyze
    else:
        fetch missing interval, merge, deduplicate

A bug here could cause stale data to silently flow into peer NLP training.
"""

from __future__ import annotations

import pandas as pd
import pytest

from src.data_ingestion.cache import (
    BOUNDARY_TOLERANCE_DAYS,
    _covers,
    _merge_frames,
    _same_symbol_frame,
    _slice_range,
    build_master_csv,
    default_range_csv,
    plain_symbol,
    resolve_cached_csv,
    safe_symbol,
)


# ---------- plain_symbol ----------

def test_plain_symbol_extracts_6_digit_core() -> None:
    assert plain_symbol("002475.SZ") == "002475"
    assert plain_symbol("002475") == "002475"
    assert plain_symbol("sh600519") == "600519"


def test_plain_symbol_falls_back_when_no_digits() -> None:
    """Non-numeric symbols (eg US tickers) should not crash."""
    assert plain_symbol("AAPL") == "AAPL"


def test_plain_symbol_strips_whitespace_and_uppercases() -> None:
    assert plain_symbol("  002475.sz  ") == "002475"


def test_safe_symbol_replaces_dots() -> None:
    """safe_symbol used for filesystem-safe names."""
    assert "." not in safe_symbol("002475.SZ")


# ---------- _covers ----------

def test_covers_empty_frame_returns_false() -> None:
    assert not _covers(pd.DataFrame(), pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"))


def test_covers_full_range_within_data() -> None:
    """Data fully covering requested range should return True."""
    frame = pd.DataFrame({"date": pd.date_range("2023-01-01", "2025-01-01", freq="D")})
    assert _covers(frame, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"))


def test_covers_returns_false_when_range_disjoint() -> None:
    """Data ending well before requested range start → not covered."""
    frame = pd.DataFrame({"date": pd.date_range("2020-01-01", "2020-12-31", freq="D")})
    assert not _covers(frame, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"))


def test_covers_tolerates_small_boundary_gap() -> None:
    """Small gap within BOUNDARY_TOLERANCE_DAYS should still count as covered."""
    # data starts a few days late but within tolerance
    frame = pd.DataFrame(
        {"date": pd.date_range("2024-01-05", "2024-12-31", freq="D")}
    )
    assert BOUNDARY_TOLERANCE_DAYS >= 5
    assert _covers(frame, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"))


def test_covers_rejects_large_boundary_gap() -> None:
    """A gap > tolerance should NOT count as covered (would silently miss data)."""
    big_gap = BOUNDARY_TOLERANCE_DAYS + 30
    frame = pd.DataFrame(
        {"date": pd.date_range(f"2024-{big_gap // 30 + 2:02d}-01", "2024-12-31", freq="D")}
    )
    assert not _covers(frame, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-12-31"))


# ---------- _slice_range ----------

def test_slice_range_keeps_only_requested_window() -> None:
    frame = pd.DataFrame({"date": pd.date_range("2023-01-01", "2025-01-01", freq="D")})
    sliced = _slice_range(frame, pd.Timestamp("2024-06-01"), pd.Timestamp("2024-06-30"))
    assert sliced["date"].min() == pd.Timestamp("2024-06-01")
    assert sliced["date"].max() == pd.Timestamp("2024-06-30")
    assert len(sliced) == 30


def test_slice_range_preserves_other_columns() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=10, freq="D"),
            "close": range(10),
            "symbol": ["002475"] * 10,
        }
    )
    sliced = _slice_range(frame, pd.Timestamp("2024-01-03"), pd.Timestamp("2024-01-07"))
    assert {"close", "symbol"}.issubset(sliced.columns)
    assert len(sliced) == 5


def test_slice_range_sorted_by_date() -> None:
    frame = pd.DataFrame(
        {"date": pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-02"])}
    )
    sliced = _slice_range(frame, pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-03"))
    assert sliced["date"].is_monotonic_increasing


# ---------- _same_symbol_frame ----------

def test_same_symbol_frame_matches_canonical_form() -> None:
    frame = pd.DataFrame({"symbol": ["002475", "002475"], "date": ["2024-01-01", "2024-01-02"]})
    assert _same_symbol_frame(frame, "002475")
    assert _same_symbol_frame(frame, "002475.SZ")
    assert not _same_symbol_frame(frame, "000725")


def test_same_symbol_frame_no_symbol_col_returns_true() -> None:
    """Frames without symbol col should be trusted (legacy CSVs)."""
    frame = pd.DataFrame({"date": ["2024-01-01"]})
    assert _same_symbol_frame(frame, "002475")


# ---------- _merge_frames (deduplication contract) ----------

def test_merge_frames_dedups_on_date_keeping_higher_quality() -> None:
    """Master timeline must not contain duplicate dates after merge."""
    frame_old = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "symbol": ["002475", "002475"],
            "close": [10.0, 11.0],
            "_quality_score": [0.5, 0.5],
        }
    )
    frame_new = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-03"]),  # overlap on 01-02
            "symbol": ["002475", "002475"],
            "close": [11.5, 12.0],  # newer close for 01-02
            "_quality_score": [0.9, 0.9],
        }
    )
    merged = _merge_frames([frame_old, frame_new])
    # No duplicate dates
    assert merged["date"].duplicated().sum() == 0
    # 3 unique dates
    assert len(merged) == 3
    # 01-02 should keep the HIGHER quality (last after sort by quality)
    jan2 = merged[merged["date"] == pd.Timestamp("2024-01-02")].iloc[0]
    assert jan2["close"] == 11.5


# ---------- cache-hit behavior across data sources ----------

def _write_raw_csv(path, symbol: str, dates, data_source: str) -> None:
    """Write a minimal integrated-style CSV the cache layer can read."""
    frame = pd.DataFrame(
        {
            "date": list(dates),
            "symbol": [symbol] * len(dates),
            "open": [10.0] * len(dates),
            "high": [11.0] * len(dates),
            "low": [9.0] * len(dates),
            "close": [10.5] * len(dates),
            "volume": [1000] * len(dates),
            "data_source": [data_source] * len(dates),
        }
    )
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def test_cache_hit_skips_runner_regardless_of_sources(tmp_path, monkeypatch) -> None:
    """A cached CSV from any data_source should satisfy the cache lookup
    without invoking a network runner / subprocess."""
    import subprocess

    symbol = "002475"
    start_date = "2024-01-01"
    end_date = "2024-01-31"

    integrated_dir = tmp_path / "stocks" / symbol
    integrated_dir.mkdir(parents=True)

    # Pre-populate the exact-range CSV the cache resolver looks for first.
    exact_csv = default_range_csv(symbol, start_date, end_date, integrated_dir)
    dates = pd.date_range(start_date, end_date, freq="D")
    _write_raw_csv(exact_csv, symbol, dates, data_source="tencent")

    # If anything tries to spawn a subprocess, fail loudly.
    def _no_subprocess(*args, **kwargs):
        raise AssertionError("cache hit must not invoke subprocess")

    monkeypatch.setattr(subprocess, "run", _no_subprocess)

    resolution = resolve_cached_csv(
        symbol,
        start_date,
        end_date,
        integrated_dir=integrated_dir,
        build_master=False,
    )

    assert resolution is not None
    assert resolution.path == exact_csv
    assert resolution.path.exists()


def test_master_csv_dedupes_across_sources(tmp_path) -> None:
    """When two raw CSVs cover overlapping dates from different data_sources,
    the master CSV should still have exactly one row per (symbol, date)."""
    symbol = "002475"
    integrated_dir = tmp_path / "stocks" / symbol
    integrated_dir.mkdir(parents=True)

    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    _write_raw_csv(
        integrated_dir / f"{safe_symbol(symbol)}_finance_text_2024-01-01_2024-01-05.csv",
        symbol,
        dates,
        data_source="tencent",
    )
    _write_raw_csv(
        integrated_dir / f"{safe_symbol(symbol)}_finance_text_2024-01-03_2024-01-07.csv",
        symbol,
        pd.date_range("2024-01-03", periods=5, freq="D"),
        data_source="akshare",
    )

    merged = build_master_csv(symbol, integrated_dir=integrated_dir)
    assert merged is not None
    assert not merged.empty

    duplicates = merged.duplicated(subset=["symbol", "date"]).sum()
    assert duplicates == 0, f"master CSV has {duplicates} duplicate (symbol,date) rows"


def test_read_integrated_csv_preserves_prefix_zero_symbol(tmp_path) -> None:
    """Regression: pandas would otherwise coerce '002475' to int 2475 on read,
    making `_same_symbol_frame` silently reject the frame."""
    from src.data_ingestion.cache import _read_integrated_csv, _same_symbol_frame

    symbol = "002475"
    path = tmp_path / "raw.csv"
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "symbol": [symbol, symbol],
            "close": [33.0, 33.5],
        }
    ).to_csv(path, index=False)

    frame = _read_integrated_csv(path)
    assert frame["symbol"].iloc[0] == "002475"
    assert _same_symbol_frame(frame, symbol) is True
