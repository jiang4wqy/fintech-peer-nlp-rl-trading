"""Tests for dashboard helper components (pure formatters)."""

from __future__ import annotations

import math

import pytest

from src.dashboard import _components as cmp


class TestFormatters:
    def test_fmt_pct_positive(self):
        assert cmp.fmt_pct(0.0375) == "+3.75%"

    def test_fmt_pct_negative(self):
        assert cmp.fmt_pct(-0.1040) == "-10.40%"

    def test_fmt_pct_zero(self):
        assert cmp.fmt_pct(0.0) == "+0.00%"

    def test_fmt_pct_none(self):
        assert cmp.fmt_pct(None) == "—"

    def test_fmt_pct_nan(self):
        assert cmp.fmt_pct(float("nan")) == "—"

    def test_fmt_pp_signed(self):
        assert cmp.fmt_pp(0.0935) == "+9.35pp"
        assert cmp.fmt_pp(-0.0935) == "-9.35pp"

    def test_fmt_int(self):
        assert cmp.fmt_int(76) == "76"
        assert cmp.fmt_int(None) == "—"

    def test_fmt_signed_float(self):
        assert cmp.fmt_signed(0.213) == "+0.213"
        assert cmp.fmt_signed(-0.05) == "-0.050"

    def test_fmt_money_thousands(self):
        assert cmp.fmt_money(12345.67) == "12,346"


class TestStatusBadge:
    def test_all_passed_is_green(self):
        assert cmp.status_badge_emoji(12, 12) == "🟢"

    def test_partial_is_yellow(self):
        assert cmp.status_badge_emoji(10, 12) == "🟡"

    def test_too_few_is_red(self):
        assert cmp.status_badge_emoji(5, 12) == "🔴"

    def test_zero_is_red(self):
        assert cmp.status_badge_emoji(0, 12) == "🔴"

    def test_threshold_at_eleven_of_twelve_is_yellow(self):
        # 11/12 ≥ 80% but < 100% -> yellow
        assert cmp.status_badge_emoji(11, 12) == "🟡"


class TestAutoSummary:
    def _base(self):
        return {
            "tag": "improves",
            "equity_diff": 0.0375,
            "sharpe_diff": 0.213,
            "max_drawdown_diff": 0.0935,
            "buy_hold_equity": 0.0327,
            "with_nlp_equity": 0.0375,
        }

    def test_improves_includes_tag_and_metrics(self):
        text = cmp.autosummary(self._base(), symbol="002475")
        assert "002475" in text
        assert "improves" in text
        assert "+3.75%" in text
        assert "+0.213" in text
        assert "+9.35pp" in text

    def test_neutral_no_buyhold_clause_when_with_nlp_wins(self):
        data = self._base()
        data["tag"] = "neutral"
        data["buy_hold_equity"] = 0.01
        data["with_nlp_equity"] = 0.05
        text = cmp.autosummary(data, symbol="600519")
        assert "Buy & Hold" not in text or "略胜" not in text

    def test_buyhold_clause_when_buyhold_wins(self):
        data = self._base()
        data["buy_hold_equity"] = 0.10
        data["with_nlp_equity"] = 0.05
        text = cmp.autosummary(data, symbol="002475")
        assert "Buy & Hold" in text

    def test_missing_field_does_not_raise(self):
        cmp.autosummary({"tag": "neutral"}, symbol="002475")


class TestKpiCardSmoke:
    """kpi_card calls st.metric internally; we just smoke-test API surface."""

    def test_kpi_card_signature_accepts_all_kwargs(self, monkeypatch):
        called = {}

        def fake_metric(label, value, delta=None, **kwargs):
            called["label"] = label
            called["value"] = value
            called["delta"] = delta

        import streamlit as st
        monkeypatch.setattr(st, "metric", fake_metric)
        cmp.kpi_card(label="最终净值", value="+3.75%", delta="↑ vs no-NLP", hint="效应改善")
        assert called["label"] == "最终净值"
        assert called["value"] == "+3.75%"

    def test_kpi_card_handles_none_value(self, monkeypatch):
        import streamlit as st
        monkeypatch.setattr(st, "metric", lambda *a, **k: None)
        # Must not raise:
        cmp.kpi_card(label="测试", value=None, delta=None, hint=None)
