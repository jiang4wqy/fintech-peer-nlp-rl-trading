"""Tests for dashboard data loader helpers."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from src.dashboard import _data_loaders as dl


@pytest.fixture
def tmp_outputs(tmp_path: Path, monkeypatch) -> Path:
    """Set OUTPUTS_ROOT to a tmp dir for the duration of the test."""
    monkeypatch.setattr(dl, "OUTPUTS_ROOT", tmp_path)
    return tmp_path


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


class TestPathMtime:
    def test_returns_zero_when_missing(self, tmp_path):
        assert dl.path_mtime(tmp_path / "nope.csv") == 0.0

    def test_returns_float_when_present(self, tmp_path):
        p = tmp_path / "f.csv"
        p.write_text("ok", encoding="utf-8")
        m = dl.path_mtime(p)
        assert isinstance(m, float)
        assert m > 0


class TestLoadEffectSummary:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "peer_nlp_effect_summary.csv"
        _write_csv(path, [{
            "target_symbol": "002475",
            "target_company_name": "立讯精密",
            "sector_effect_label": "improves",
            "marketwide_effect_label": "neutral",
            "sector_cumulative_return_effect": "0.0375",
            "marketwide_cumulative_return_effect": "0.01",
            "sector_sharpe_effect": "0.213",
            "marketwide_sharpe_effect": "0.05",
            "sector_mdd_effect": "0.0935",
            "marketwide_mdd_effect": "0.01",
            "target_sentiment_coverage": "0.9967",
            "sector_peer_stock_count": "6",
            "marketwide_peer_stock_count": "6",
            "sector_training_news_count": "11523",
            "marketwide_training_news_count": "11523",
            "reliability_status": "READY_FOR_SUBMISSION",
        }])
        result = dl.load_effect_summary("002475")
        assert result is not None
        assert result["sector_effect_label"] == "improves"
        assert result["sector_equity_effect"] == pytest.approx(0.0375)
        assert result["sentiment_coverage"] == pytest.approx(0.9967)
        assert result["sector_peer_count"] == 6
        assert result["sector_news_count"] == 11523
        assert result["reliability_status"] == "READY_FOR_SUBMISSION"

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_effect_summary("999999") is None

    def test_partial_columns_tolerated(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "peer_nlp_effect_summary.csv"
        _write_csv(path, [{"target_symbol": "002475"}])
        result = dl.load_effect_summary("002475")
        assert result is not None
        assert result["target_symbol"] == "002475"
        assert result["sector_equity_effect"] is None


class TestLoadAudit:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "reports" / "peer_nlp_integrity_check.csv"
        _write_csv(path, [
            {"target_symbol": "002475", "check": "data_range", "passed": "True", "evidence": "ok", "final_status": "READY_FOR_SUBMISSION"},
            {"target_symbol": "002475", "check": "sentiment", "passed": "True", "evidence": "99%", "final_status": "READY_FOR_SUBMISSION"},
            {"target_symbol": "002475", "check": "trades", "passed": "False", "evidence": "0", "final_status": "READY_FOR_SUBMISSION"},
        ])
        result = dl.load_audit("002475")
        assert result is not None
        assert result["checks_total"] == 3
        assert result["checks_passed"] == 2
        assert result["status"] == "READY_FOR_SUBMISSION"
        assert len(result["items"]) == 3
        assert result["items"][0]["name"] == "data_range"
        assert result["items"][0]["passed"] is True
        assert result["items"][2]["passed"] is False

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_audit("999999") is None


class TestLoadPortfolioCurves:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "peer_nlp_portfolio_curves.csv"
        _write_csv(path, [
            {"date": "2024-01-02", "portfolio_value": "1000000", "experiment": "buy_and_hold", "seed": "benchmark"},
            {"date": "2024-01-03", "portfolio_value": "1010000", "experiment": "buy_and_hold", "seed": "benchmark"},
            {"date": "2024-01-02", "portfolio_value": "1000000", "experiment": "dqn_without_nlp", "seed": "1"},
            {"date": "2024-01-03", "portfolio_value": "1005000", "experiment": "dqn_without_nlp", "seed": "1"},
            {"date": "2024-01-02", "portfolio_value": "1000000", "experiment": "dqn_with_sector_peer_nlp", "seed": "1"},
            {"date": "2024-01-03", "portfolio_value": "1020000", "experiment": "dqn_with_sector_peer_nlp", "seed": "1"},
        ])
        df = dl.load_portfolio_curves("002475")
        assert df is not None
        assert "buy_and_hold" in df.columns
        assert "dqn_without_nlp" in df.columns
        assert "dqn_with_sector_peer_nlp" in df.columns
        assert len(df) == 2  # two dates

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_portfolio_curves("999999") is None


class TestLoadTradingLog:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "dqn_with_sector_peer_nlp_trading_log.csv"
        _write_csv(path, [
            {"episode": "1", "date": "2024-01-02", "action": "Buy", "price": "30.0", "seed": "100"},
            {"episode": "1", "date": "2024-01-03", "action": "Sell", "price": "31.0", "seed": "100"},
            {"episode": "2", "date": "2024-01-02", "action": "Hold", "price": "30.0", "seed": "100"},
            {"episode": "2", "date": "2024-01-03", "action": "Buy", "price": "31.0", "seed": "100"},
            {"episode": "5", "date": "2024-01-02", "action": "Hold", "price": "30.0", "seed": "200"},
        ])
        df = dl.load_trading_log("002475", variant="sector")
        # seed=100 (smallest), episode=2 (highest for that seed) -> 2 rows
        assert df is not None
        assert len(df) == 2
        assert (df["action"] == "Buy").sum() == 1
        assert (df["action"] == "Hold").sum() == 1

    def test_with_nlp_alias(self, tmp_outputs):
        """variant='with_nlp' is a back-compat alias for 'sector'."""
        path = tmp_outputs / "stocks" / "002475" / "results" / "dqn_with_sector_peer_nlp_trading_log.csv"
        _write_csv(path, [
            {"episode": "1", "date": "2024-01-02", "action": "Buy", "price": "30.0", "seed": "100"},
        ])
        df = dl.load_trading_log("002475", variant="with_nlp")
        assert df is not None
        assert len(df) == 1

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_trading_log("999999", variant="sector") is None


class TestLoadCrossStockSummary:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "system" / "peer_nlp_cross_stock_summary.csv"
        _write_csv(path, [
            {"symbol": "002475", "tag": "improves", "equity_diff": "0.0375"},
            {"symbol": "600519", "tag": "neutral", "equity_diff": "0.0050"},
        ])
        df = dl.load_cross_stock_summary()
        assert len(df) == 2
        assert set(df["symbol"]) == {"002475", "600519"}

    def test_missing_returns_empty(self, tmp_outputs):
        df = dl.load_cross_stock_summary()
        assert df.empty


class TestDiscoverRecentRuns:
    def _write_effect_summary(self, tmp_outputs, symbol):
        path = tmp_outputs / "stocks" / symbol / "results" / "peer_nlp_effect_summary.csv"
        _write_csv(path, [{
            "target_symbol": symbol,
            "target_company_name": "Test Co",
            "sector_effect_label": "improves",
            "marketwide_effect_label": "neutral",
            "sector_cumulative_return_effect": "0.0375",
            "marketwide_cumulative_return_effect": "0.01",
            "sector_sharpe_effect": "0.213",
            "marketwide_sharpe_effect": "0.05",
            "sector_mdd_effect": "0.0935",
            "marketwide_mdd_effect": "0.01",
            "target_sentiment_coverage": "0.9967",
            "sector_peer_stock_count": "6",
            "marketwide_peer_stock_count": "6",
            "sector_training_news_count": "11523",
            "marketwide_training_news_count": "11523",
            "reliability_status": "READY_FOR_SUBMISSION",
        }])

    def test_orders_by_mtime_desc(self, tmp_outputs):
        # Two stocks; 600519 written later (newer mtime)
        for sym in ["002475", "600519"]:
            d = tmp_outputs / "stocks" / sym / "data"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{sym}_diagnostic_20260101_120000.json").write_text(
                json.dumps({"symbol": sym, "success": True, "successful_source": "tencent"}),
                encoding="utf-8",
            )
        import os, time
        # Ensure 600519 has a strictly later mtime than 002475:
        early = tmp_outputs / "stocks" / "002475" / "data" / "002475_diagnostic_20260101_120000.json"
        late = tmp_outputs / "stocks" / "600519" / "data" / "600519_diagnostic_20260101_120000.json"
        os.utime(early, (time.time() - 3600, time.time() - 3600))
        os.utime(late, (time.time(), time.time()))

        runs = dl.discover_recent_runs(limit=10)
        assert len(runs) == 2
        assert runs[0]["symbol"] == "600519"
        assert runs[1]["symbol"] == "002475"

    def test_limit_caps_results(self, tmp_outputs):
        for i in range(5):
            sym = f"00000{i}"
            d = tmp_outputs / "stocks" / sym / "data"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{sym}_diagnostic.json").write_text(
                json.dumps({"symbol": sym, "success": True}),
                encoding="utf-8",
            )
        runs = dl.discover_recent_runs(limit=3)
        assert len(runs) == 3

    def test_empty_when_no_outputs(self, tmp_outputs):
        runs = dl.discover_recent_runs(limit=10)
        assert runs == []

    def test_corrupt_json_skipped(self, tmp_outputs):
        d = tmp_outputs / "stocks" / "002475" / "data"
        d.mkdir(parents=True, exist_ok=True)
        (d / "002475_diagnostic_bad.json").write_text("{not valid json", encoding="utf-8")
        runs = dl.discover_recent_runs(limit=10)
        # Corrupt entries should not appear:
        assert all(r["symbol"] != "002475" or r.get("status") for r in runs)

    def test_happy_path_with_effect_summary(self, tmp_outputs):
        """discover_recent_runs populates final_equity from effect_summary."""
        sym = "002475"
        d = tmp_outputs / "stocks" / sym / "data"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sym}_diagnostic.json").write_text(
            json.dumps({"symbol": sym, "successful_source": "tencent"}),
            encoding="utf-8",
        )
        self._write_effect_summary(tmp_outputs, sym)

        runs = dl.discover_recent_runs(limit=10)
        assert len(runs) == 1
        assert runs[0]["symbol"] == sym
        assert runs[0]["final_equity"] == pytest.approx(0.0375)
