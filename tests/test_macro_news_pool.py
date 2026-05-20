"""Tests for the macro news pool."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import pytest

from src.data_ingestion import macro_news_pool as mnp


@pytest.fixture
def pool_dir(tmp_path: Path) -> Path:
    d = tmp_path / "macro_news"
    d.mkdir()
    return d


def _fake_cctv_df(date: str) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": [date, date],
            "title": [f"title-{date}-a", f"title-{date}-b"],
            "content": ["body a", "body b"],
            "url": [f"https://cctv/{date}/a", f"https://cctv/{date}/b"],
        }
    )


def _fake_baidu_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2024-01-15"],
            "title": ["央行公开市场操作"],
            "content": ["MLF 续作"],
            "url": ["https://baidu/snap/1"],
        }
    )


def test_refresh_skips_when_cache_fresh(monkeypatch, pool_dir):
    # Seed a fresh shard
    shard = pool_dir / "cctv_202401.csv"
    pd.DataFrame(
        {"date": ["2024-01-02"], "source": ["cctv"], "title": ["x"], "content": ["y"], "url": ["u"]}
    ).to_csv(shard, index=False, encoding="utf-8")

    calls: list[str] = []

    def fake_cctv(date):
        calls.append(date)
        return _fake_cctv_df(date)

    monkeypatch.setattr(mnp, "_call_cctv", fake_cctv)
    monkeypatch.setattr(mnp, "_call_baidu", lambda: _fake_baidu_df())
    monkeypatch.setattr(mnp, "_MACRO_NEWS_ROOT", pool_dir)

    mnp.refresh_macro_news_pool("2024-01-02", "2024-01-02")

    assert calls == [], "fresh cache should skip cctv call"


def test_refresh_writes_monthly_shard(monkeypatch, pool_dir):
    monkeypatch.setattr(mnp, "_call_cctv", _fake_cctv_df)
    monkeypatch.setattr(mnp, "_call_baidu", lambda: _fake_baidu_df())
    monkeypatch.setattr(mnp, "_MACRO_NEWS_ROOT", pool_dir)

    mnp.refresh_macro_news_pool("2024-01-02", "2024-01-03", force=True)

    shard = pool_dir / "cctv_202401.csv"
    assert shard.exists()
    df = pd.read_csv(shard)
    assert {"date", "source", "title", "content", "url"}.issubset(df.columns)
    assert (df["source"] == "cctv").all()


def test_load_filters_by_date_range(monkeypatch, pool_dir):
    shard = pool_dir / "cctv_202401.csv"
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-15", "2024-01-25"],
            "source": ["cctv", "cctv", "cctv"],
            "title": ["a", "b", "c"],
            "content": ["", "", ""],
            "url": ["u1", "u2", "u3"],
        }
    ).to_csv(shard, index=False, encoding="utf-8")
    monkeypatch.setattr(mnp, "_MACRO_NEWS_ROOT", pool_dir)

    df = mnp.load_macro_news("2024-01-10", "2024-01-20")
    assert list(df["title"]) == ["b"]


def test_refresh_failure_does_not_raise(monkeypatch, pool_dir):
    def boom(date):
        raise RuntimeError("network down")

    monkeypatch.setattr(mnp, "_call_cctv", boom)
    monkeypatch.setattr(mnp, "_call_baidu", lambda: (_ for _ in ()).throw(RuntimeError("baidu boom")))
    monkeypatch.setattr(mnp, "_MACRO_NEWS_ROOT", pool_dir)

    mnp.refresh_macro_news_pool("2024-01-02", "2024-01-02", force=True)  # must not raise

    err = pool_dir / ".last_error.json"
    assert err.exists()
    payload = json.loads(err.read_text(encoding="utf-8"))
    assert "network down" in payload.get("cctv", "") or "baidu boom" in payload.get("baidu", "")


def test_atomic_write(monkeypatch, pool_dir):
    monkeypatch.setattr(mnp, "_call_cctv", _fake_cctv_df)
    monkeypatch.setattr(mnp, "_call_baidu", lambda: _fake_baidu_df())
    monkeypatch.setattr(mnp, "_MACRO_NEWS_ROOT", pool_dir)

    mnp.refresh_macro_news_pool("2024-01-02", "2024-01-02", force=True)
    shard = pool_dir / "cctv_202401.csv"
    # File exists and is fully readable (no half-written state)
    df = pd.read_csv(shard)
    assert len(df) >= 1
