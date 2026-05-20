"""Tests for the akshare_source CLI script."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from program.finance_scraper import akshare_source as src
from program.finance_scraper.ohlcv_summary import DAILY_CONTEXT_PUBLISHER


def test_symbol_normalization():
    assert src.normalize_symbol("002475") == "002475"
    assert src.normalize_symbol("002475.SZ") == "002475"
    assert src.normalize_symbol("SZ002475") == "002475"
    assert src.normalize_symbol("sz002475") == "002475"
    assert src.normalize_symbol("  002475 ") == "002475"


def _fake_hist_df() -> pd.DataFrame:
    # AKShare returns Chinese column names
    return pd.DataFrame(
        {
            "日期": ["2024-01-02", "2024-01-03"],
            "股票代码": ["002475", "002475"],
            "开盘": [30.0, 30.2],
            "收盘": [30.5, 30.1],
            "最高": [30.7, 30.4],
            "最低": [29.9, 29.8],
            "成交量": [10000, 12000],  # 单位: 手
            "成交额": [3e7, 3.6e7],
            "振幅": [2.5, 2.0],
            "涨跌幅": [1.0, -1.3],
            "涨跌额": [0.3, -0.4],
            "换手率": [0.5, 0.6],
        }
    )


def test_ohlcv_field_mapping(monkeypatch):
    monkeypatch.setattr(src, "_call_stock_zh_a_hist", lambda *a, **k: _fake_hist_df())
    df = src.fetch_ohlcv("002475", "2024-01-01", "2024-01-31")
    assert list(df.columns)[:7] == ["date", "symbol", "open", "high", "low", "close", "volume"]
    assert df["symbol"].iloc[0] == "002475"
    assert df["open"].iloc[0] == 30.0


def test_volume_unit_conversion(monkeypatch):
    monkeypatch.setattr(src, "_call_stock_zh_a_hist", lambda *a, **k: _fake_hist_df())
    df = src.fetch_ohlcv("002475", "2024-01-01", "2024-01-31")
    # 手 -> 股 multiplied by 100
    assert df["volume"].iloc[0] == 10000 * 100


def test_empty_dataframe_triggers_exit_1(monkeypatch, tmp_path):
    monkeypatch.setattr(src, "_call_stock_zh_a_hist", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(src, "_refresh_macro_news_pool_safe", lambda *a, **k: None)
    out = tmp_path / "out.csv"
    rc = src.run_cli([
        "002475", "-o", str(out), "--source", "akshare",
        "--start-date", "2024-01-02", "--end-date", "2024-01-31",
    ])
    assert rc == 1
    assert not out.exists()


def test_akshare_import_failure_exits_2(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise ImportError("akshare not installed")
    monkeypatch.setattr(src, "_call_stock_zh_a_hist", boom)
    monkeypatch.setattr(src, "_refresh_macro_news_pool_safe", lambda *a, **k: None)
    out = tmp_path / "out.csv"
    rc = src.run_cli([
        "002475", "-o", str(out), "--source", "akshare",
        "--start-date", "2024-01-02", "--end-date", "2024-01-31",
    ])
    assert rc == 2


def test_generated_ohlcv_summary_reused(monkeypatch, tmp_path):
    monkeypatch.setattr(src, "_call_stock_zh_a_hist", lambda *a, **k: _fake_hist_df())
    monkeypatch.setattr(src, "_refresh_macro_news_pool_safe", lambda *a, **k: None)
    out = tmp_path / "out.csv"
    rc = src.run_cli([
        "002475", "-o", str(out), "--source", "akshare",
        "--start-date", "2024-01-02", "--end-date", "2024-01-31",
        "--company-name", "立讯精密",
    ])
    assert rc == 0
    df = pd.read_csv(out)
    # event_titles for each row should match the OHLCV-summary template
    assert df["event_titles"].iloc[0].startswith("立讯精密")
    assert "日行情文本摘要" in df["event_titles"].iloc[0]
    assert df["event_publishers"].iloc[0] == DAILY_CONTEXT_PUBLISHER
    assert (df["data_source"] == "akshare").all()


def test_csv_schema_matches_tencent_baseline(monkeypatch, tmp_path):
    expected_columns = [
        "date", "symbol", "open", "high", "low", "close", "volume",
        "event_titles", "event_summaries", "event_publishers",
        "event_links", "event_count", "data_source", "company_name",
    ]
    monkeypatch.setattr(src, "_call_stock_zh_a_hist", lambda *a, **k: _fake_hist_df())
    monkeypatch.setattr(src, "_refresh_macro_news_pool_safe", lambda *a, **k: None)
    out = tmp_path / "out.csv"
    rc = src.run_cli([
        "002475", "-o", str(out), "--source", "akshare",
        "--start-date", "2024-01-02", "--end-date", "2024-01-31",
    ])
    assert rc == 0
    df = pd.read_csv(out)
    assert list(df.columns) == expected_columns


# --- runner integration ---

import argparse as _argparse

from program.finance_scraper import runner as _runner


def test_runner_allows_akshare_source():
    reason = _runner.unsupported_source_reason("002475", "akshare")
    assert reason == ""


def test_runner_dispatches_to_akshare_script(monkeypatch, tmp_path):
    captured: dict = {}

    class FakeCompleted:
        def __init__(self):
            self.returncode = 0
            self.stdout = ""
            self.stderr = ""

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        Path(captured_output_path).write_text("date,symbol\n", encoding="utf-8")
        return FakeCompleted()

    captured_output_path = str(tmp_path / "out.csv")
    monkeypatch.setattr(_runner.subprocess, "run", fake_run)

    args = _argparse.Namespace(
        symbol="002475", years=2.0, start_date="2024-01-01", end_date="2024-01-31",
        news_count=5000, company_name="立讯精密", require_news=False,
        retries=2, pause=0.0,
    )
    report = _runner.run_source(args, "akshare", Path(captured_output_path))
    assert report["returncode"] == 0
    cmd = captured["cmd"]
    # First arg after python is the akshare_source.py path
    assert any("akshare_source.py" in str(part) for part in cmd), cmd
