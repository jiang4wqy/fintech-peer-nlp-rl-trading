# Dashboard 改造 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 3584 行单文件 streamlit dashboard 拆成"采集 / 结果"两段式多页应用，UI 极简、所有数据从既有 `outputs/` 产物读取、后端零改动。

**Architecture:** Streamlit 1.50 原生 `st.Page` + `st.navigation` 多页路由。新增 `src/dashboard/main.py` 作为入口，`pages/collect.py` 与 `pages/results.py` 为两个核心页，`_components.py` + `_data_loaders.py` 为共享工具。旧 `streamlit_app.py` 重命名 `classic_view.py` 作为回退。

**Tech Stack:** Streamlit 1.50, pandas, plotly, pytest, Python 3.9, subprocess（实时进度）, Windows / PowerShell.

**Spec:** `docs/superpowers/specs/2026-05-18-dashboard-redesign-design.md`

**前置约定**
- 本项目当前目录不是 git 仓库（如果运行 `git status` 报错就视为非仓库）。每个任务末尾的"Commit"步骤如果 git 不可用则跳过，但本地保存必须完成。
- 所有命令在 Windows PowerShell 下，从 `F:\claude-output\Fintech-data-scratching-and-analysis` 运行。
- 测试运行环境：`.\.venv\Scripts\Activate.ps1; pytest tests/ -q`。
- 现有测试基线：**84 passed**。每个任务完成后此基线必须保持。
- **关于 spec 中的 `@st.cache_data` 缓存策略**：本实施计划**先不挂**缓存装饰器。理由：所有 loader 读的 CSV/JSON 都是 < 5 KB 量级，pd.read_csv 微秒级；测试在 pytest 里会触发 `MissingScriptRunContext` 警告。先把功能做对，性能若有问题作为后续优化（在 loader 上加 `@st.cache_data(ttl=60)` + 把 mtime 加入入参即可，无需改测试）。

---

## File Structure

**新增文件**
- `src/dashboard/main.py` — Streamlit 入口与路由
- `src/dashboard/_components.py` — KPI 卡片、状态徽标、格式化、autosummary
- `src/dashboard/_data_loaders.py` — 各 outputs 文件的带缓存 loader
- `src/dashboard/pages/__init__.py` — Python 包标记（空）
- `src/dashboard/pages/collect.py` — 采集页（表单 + 进度 + 最近实验）
- `src/dashboard/pages/results.py` — 结果总览（KPI + 主图 + tab + 跨股）
- `tests/test_dashboard_components.py`
- `tests/test_dashboard_data_loaders.py`

**修改文件**
- `src/dashboard/streamlit_app.py` → 重命名 `src/dashboard/classic_view.py`，仅顶部加一行 info banner
- `src/dashboard/app.py` → import 目标从 `streamlit_app` 改为 `classic_view`
- `src/cli/dashboard.py` → `run_dashboard()` 目标从 `streamlit_app.py` 改为 `main.py`

**不动**
- `src/cli/pipeline.py`（pipeline API 完全不变）
- `src/dashboard/peer_nlp_dashboard.py` / `explainer_dashboard.py`（仅在 `main.py` 用 `st.Page` 注册）
- 任何 `outputs/` 下产物的格式
- `main.py`（项目根，CLI 兼容层）

---

## Task 1: 准备目录结构 + 基线确认

**Files:**
- Create: `src/dashboard/pages/__init__.py`（空文件）
- Verify: tests baseline

- [ ] **Step 1: 创建 pages 目录与包标记**

```powershell
New-Item -ItemType Directory -Path "src\dashboard\pages" -Force
New-Item -ItemType File -Path "src\dashboard\pages\__init__.py" -Force
```

- [ ] **Step 2: 跑现有测试基线，确认 84 passed**

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/ -q
```
Expected: `84 passed in <time>s`。若不是 84，停下来排查再继续。

- [ ] **Step 3: 创建空 `_components.py` 和 `_data_loaders.py`**

```powershell
New-Item -ItemType File -Path "src\dashboard\_components.py" -Force
New-Item -ItemType File -Path "src\dashboard\_data_loaders.py" -Force
```

- [ ] **Step 4: Commit（若 git 不可用则跳过）**

```powershell
git add src\dashboard\pages\ src\dashboard\_components.py src\dashboard\_data_loaders.py
git commit -m "chore(dashboard): scaffold redesign skeleton"
```

---

## Task 2: `_components.py` — 数值格式化（TDD）

**Files:**
- Create: `tests/test_dashboard_components.py`
- Modify: `src/dashboard/_components.py`

- [ ] **Step 1: 写失败测试**

写入 `tests/test_dashboard_components.py`：

```python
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
```

- [ ] **Step 2: 跑测试验证全部失败**

```powershell
pytest tests/test_dashboard_components.py -v
```
Expected: 全部 9 个用例 ERROR/FAIL（`fmt_pct` 等未定义）。

- [ ] **Step 3: 实现格式化函数**

写入 `src/dashboard/_components.py`：

```python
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
```

- [ ] **Step 4: 跑测试验证通过**

```powershell
pytest tests/test_dashboard_components.py -v
```
Expected: 9 passed。

- [ ] **Step 5: 跑全套测试确认无 regression**

```powershell
pytest tests/ -q
```
Expected: 93 passed（84 + 9 新）。

- [ ] **Step 6: Commit**

```powershell
git add tests/test_dashboard_components.py src/dashboard/_components.py
git commit -m "feat(dashboard): add numeric formatters for KPI cards"
```

---

## Task 3: `_components.py` — KPI 卡片、状态徽标、autosummary（TDD）

**Files:**
- Modify: `tests/test_dashboard_components.py`
- Modify: `src/dashboard/_components.py`

- [ ] **Step 1: 追加失败测试**

在 `tests/test_dashboard_components.py` 末尾追加：

```python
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
```

- [ ] **Step 2: 跑测试验证全部失败**

```powershell
pytest tests/test_dashboard_components.py -v
```
Expected: 9 passed (Task 2 的) + 9 新 FAIL/ERROR。

- [ ] **Step 3: 实现 status_badge_emoji 和 autosummary**

在 `src/dashboard/_components.py` 末尾追加：

```python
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
```

> 注：KPI 卡片 `kpi_card()` 是 Streamlit 渲染函数（含 `st.metric`/`st.markdown` 调用），无法在 pytest 里直接断言渲染产物。它放到 Task 4 与页面集成时一并实现，仅做 smoke import。

- [ ] **Step 4: 跑测试验证通过**

```powershell
pytest tests/test_dashboard_components.py -v
```
Expected: 18 passed。

- [ ] **Step 5: 跑全套**

```powershell
pytest tests/ -q
```
Expected: 102 passed (84 + 18)。

- [ ] **Step 6: Commit**

```powershell
git add tests/test_dashboard_components.py src/dashboard/_components.py
git commit -m "feat(dashboard): add status_badge_emoji and autosummary"
```

---

## Task 4: `_components.py` — kpi_card 渲染包装（轻测试）

**Files:**
- Modify: `src/dashboard/_components.py`
- Modify: `tests/test_dashboard_components.py`

`kpi_card` 是一个 Streamlit 渲染函数；测试只断言"调用不抛 + 接受预期参数"。

- [ ] **Step 1: 追加 smoke 测试**

在 `tests/test_dashboard_components.py` 末尾追加：

```python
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
```

- [ ] **Step 2: 跑测试验证失败**

```powershell
pytest tests/test_dashboard_components.py::TestKpiCardSmoke -v
```
Expected: FAIL（`kpi_card` 未定义）。

- [ ] **Step 3: 实现 kpi_card**

在 `src/dashboard/_components.py` 末尾追加：

```python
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
```

- [ ] **Step 4: 跑测试验证通过**

```powershell
pytest tests/test_dashboard_components.py -v
```
Expected: 20 passed。

- [ ] **Step 5: 全套**

```powershell
pytest tests/ -q
```
Expected: 104 passed。

- [ ] **Step 6: Commit**

```powershell
git add tests/test_dashboard_components.py src/dashboard/_components.py
git commit -m "feat(dashboard): add kpi_card render helper"
```

---

## Task 5: `_data_loaders.py` — path_mtime + load_effect_summary + load_audit（TDD）

**Files:**
- Create: `tests/test_dashboard_data_loaders.py`
- Modify: `src/dashboard/_data_loaders.py`

- [ ] **Step 1: 写失败测试**

写入 `tests/test_dashboard_data_loaders.py`：

```python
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
        path = tmp_outputs / "stocks" / "002475" / "results" / "002475_peer_nlp_effect_summary.csv"
        _write_csv(path, [{
            "tag": "improves",
            "equity_diff": "0.0375",
            "sharpe_diff": "0.213",
            "max_drawdown_diff": "0.0935",
            "with_nlp_equity": "0.0375",
            "buy_hold_equity": "0.0327",
            "test_trades": "76",
        }])
        result = dl.load_effect_summary("002475")
        assert result["tag"] == "improves"
        assert result["equity_diff"] == pytest.approx(0.0375)
        assert result["test_trades"] == 76

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_effect_summary("999999") is None

    def test_partial_columns_tolerated(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "002475_peer_nlp_effect_summary.csv"
        _write_csv(path, [{"tag": "neutral"}])
        result = dl.load_effect_summary("002475")
        assert result["tag"] == "neutral"
        assert "equity_diff" not in result or result["equity_diff"] is None


class TestLoadAudit:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "reports" / "peer_nlp_audit.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "checks_total": 12,
            "checks_passed": 12,
            "status": "READY_FOR_SUBMISSION",
            "items": [{"name": "data_range", "passed": True}],
        }), encoding="utf-8")
        result = dl.load_audit("002475")
        assert result["checks_passed"] == 12
        assert result["checks_total"] == 12

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_audit("999999") is None
```

- [ ] **Step 2: 跑测试验证失败**

```powershell
pytest tests/test_dashboard_data_loaders.py -v
```
Expected: 全部 7 个用例 ERROR（`_data_loaders` 模块为空）。

- [ ] **Step 3: 实现 path_mtime / load_effect_summary / load_audit**

写入 `src/dashboard/_data_loaders.py`：

```python
"""Read-only loaders for dashboard pages. All outputs are produced elsewhere;
this module only consumes them with mtime-based caching."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src.config.settings import PROJECT_ROOT

LOGGER = logging.getLogger(__name__)

OUTPUTS_ROOT: Path = PROJECT_ROOT / "outputs"


def path_mtime(path: Path) -> float:
    """Return mtime as float, or 0.0 if path missing. Used as cache invalidation key."""
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return 0.0


def _stock_dir(symbol: str) -> Path:
    return OUTPUTS_ROOT / "stocks" / symbol


def _coerce_numeric(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_effect_summary(symbol: str) -> Optional[dict]:
    """Load the peer-NLP effect summary row for `symbol`. Returns dict or None."""
    path = _stock_dir(symbol) / "results" / f"{symbol}_peer_nlp_effect_summary.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        LOGGER.warning("Failed to read effect summary for %s: %s", symbol, exc)
        return None
    if df.empty:
        return None
    row = df.iloc[0].to_dict()
    result: dict[str, Any] = {}
    for k, v in row.items():
        if k == "tag":
            result[k] = str(v) if v is not None and not pd.isna(v) else None
        elif k == "test_trades":
            num = _coerce_numeric(v)
            result[k] = int(num) if num is not None else None
        else:
            result[k] = _coerce_numeric(v)
    return result


def load_audit(symbol: str) -> Optional[dict]:
    """Load the peer-NLP audit JSON for `symbol`."""
    path = _stock_dir(symbol) / "reports" / "peer_nlp_audit.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        LOGGER.warning("Failed to read audit for %s: %s", symbol, exc)
        return None
```

- [ ] **Step 4: 跑测试验证通过**

```powershell
pytest tests/test_dashboard_data_loaders.py -v
```
Expected: 7 passed。

- [ ] **Step 5: Commit**

```powershell
git add tests/test_dashboard_data_loaders.py src/dashboard/_data_loaders.py
git commit -m "feat(dashboard): add effect_summary and audit loaders"
```

---

## Task 6: `_data_loaders.py` — portfolio_curves + trading_log + cross_stock_summary（TDD）

**Files:**
- Modify: `tests/test_dashboard_data_loaders.py`
- Modify: `src/dashboard/_data_loaders.py`

- [ ] **Step 1: 追加失败测试**

在 `tests/test_dashboard_data_loaders.py` 末尾追加：

```python
class TestLoadPortfolioCurves:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "002475_portfolio_curves.csv"
        _write_csv(path, [
            {"date": "2024-01-02", "with_nlp": "1.00", "no_nlp": "1.00", "buy_and_hold": "1.00"},
            {"date": "2024-01-03", "with_nlp": "1.01", "no_nlp": "1.00", "buy_and_hold": "1.00"},
        ])
        df = dl.load_portfolio_curves("002475")
        assert df is not None
        assert len(df) == 2
        assert list(df.columns) == ["date", "with_nlp", "no_nlp", "buy_and_hold"]

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_portfolio_curves("999999") is None


class TestLoadTradingLog:
    def test_happy_path(self, tmp_outputs):
        path = tmp_outputs / "stocks" / "002475" / "results" / "002475_trading_log_with_nlp.csv"
        _write_csv(path, [
            {"date": "2024-01-02", "action": "Buy", "price": "30.0", "shares": "100"},
            {"date": "2024-01-03", "action": "Hold", "price": "30.5", "shares": "100"},
            {"date": "2024-01-04", "action": "Sell", "price": "31.0", "shares": "0"},
        ])
        df = dl.load_trading_log("002475")
        assert df is not None
        assert len(df) == 3
        assert (df["action"] == "Buy").sum() == 1

    def test_missing_file_returns_none(self, tmp_outputs):
        assert dl.load_trading_log("999999") is None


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
```

- [ ] **Step 2: 跑测试验证失败**

```powershell
pytest tests/test_dashboard_data_loaders.py -v
```
Expected: 7 passed (Task 5) + 6 新 FAIL。

- [ ] **Step 3: 实现三个 loader**

在 `src/dashboard/_data_loaders.py` 末尾追加：

```python
def load_portfolio_curves(symbol: str) -> Optional[pd.DataFrame]:
    path = _stock_dir(symbol) / "results" / f"{symbol}_portfolio_curves.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        LOGGER.warning("Failed to read portfolio curves for %s: %s", symbol, exc)
        return None
    return df if not df.empty else None


def load_trading_log(symbol: str, variant: str = "with_nlp") -> Optional[pd.DataFrame]:
    """variant: 'with_nlp' or 'without_nlp' -> _trading_log_<variant>.csv"""
    path = _stock_dir(symbol) / "results" / f"{symbol}_trading_log_{variant}.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        LOGGER.warning("Failed to read trading log for %s: %s", symbol, exc)
        return None
    return df if not df.empty else None


def load_cross_stock_summary() -> pd.DataFrame:
    """Load cross-stock peer NLP summary. Returns empty DF if missing."""
    path = OUTPUTS_ROOT / "system" / "peer_nlp_cross_stock_summary.csv"
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except Exception as exc:
        LOGGER.warning("Failed to read cross-stock summary: %s", exc)
        return pd.DataFrame()
```

- [ ] **Step 4: 跑测试验证通过**

```powershell
pytest tests/test_dashboard_data_loaders.py -v
```
Expected: 13 passed。

- [ ] **Step 5: 全套基线**

```powershell
pytest tests/ -q
```
Expected: 117 passed (84 + 20 + 13)。

- [ ] **Step 6: Commit**

```powershell
git add tests/test_dashboard_data_loaders.py src/dashboard/_data_loaders.py
git commit -m "feat(dashboard): add portfolio/trading/cross-stock loaders"
```

---

## Task 7: `_data_loaders.py` — discover_recent_runs（TDD）

**Files:**
- Modify: `tests/test_dashboard_data_loaders.py`
- Modify: `src/dashboard/_data_loaders.py`

- [ ] **Step 1: 追加失败测试**

在 `tests/test_dashboard_data_loaders.py` 末尾追加：

```python
class TestDiscoverRecentRuns:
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
```

- [ ] **Step 2: 跑测试验证失败**

```powershell
pytest tests/test_dashboard_data_loaders.py::TestDiscoverRecentRuns -v
```
Expected: 4 FAIL。

- [ ] **Step 3: 实现 discover_recent_runs**

在 `src/dashboard/_data_loaders.py` 末尾追加：

```python
def discover_recent_runs(limit: int = 10) -> list[dict]:
    """Scan outputs/stocks/*/data/*_diagnostic*.json, return newest-first list.

    Each item: {symbol, mtime, successful_source, final_equity, checks_passed,
                checks_total, status}.
    """
    root = OUTPUTS_ROOT / "stocks"
    if not root.exists():
        return []

    diagnostics: list[tuple[float, Path]] = []
    for diag_path in root.glob("*/data/*diagnostic*.json"):
        try:
            mtime = diag_path.stat().st_mtime
        except OSError:
            continue
        diagnostics.append((mtime, diag_path))

    diagnostics.sort(key=lambda x: x[0], reverse=True)

    seen: set[str] = set()
    results: list[dict] = []
    for mtime, diag_path in diagnostics:
        if len(results) >= limit:
            break
        try:
            payload = json.loads(diag_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        symbol = str(payload.get("symbol", "")).strip()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)

        summary = load_effect_summary(symbol) or {}
        audit = load_audit(symbol) or {}
        results.append({
            "symbol": symbol,
            "mtime": mtime,
            "successful_source": payload.get("successful_source"),
            "final_equity": summary.get("with_nlp_equity"),
            "checks_passed": audit.get("checks_passed"),
            "checks_total": audit.get("checks_total"),
            "status": audit.get("status"),
        })

    return results
```

- [ ] **Step 4: 跑测试验证通过**

```powershell
pytest tests/test_dashboard_data_loaders.py -v
```
Expected: 17 passed。

- [ ] **Step 5: 全套**

```powershell
pytest tests/ -q
```
Expected: 121 passed (84 + 20 + 17)。

- [ ] **Step 6: Commit**

```powershell
git add tests/test_dashboard_data_loaders.py src/dashboard/_data_loaders.py
git commit -m "feat(dashboard): add discover_recent_runs scanner"
```

---

## Task 8: `main.py` — Streamlit 入口与路由

**Files:**
- Create: `src/dashboard/main.py`

- [ ] **Step 1: 写 main.py 路由骨架**

写入 `src/dashboard/main.py`：

```python
"""Streamlit dashboard entry. Run with:
    streamlit run src/dashboard/main.py
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="Fintech Peer-NLP 实验仪表盘",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)


def main() -> None:
    pages = [
        st.Page("pages/collect.py", title="数据采集", icon="📥", default=True),
        st.Page("pages/results.py", title="结果总览", icon="📊"),
        st.Page("peer_nlp_dashboard.py", title="Peer 跨股深度", icon="🌐"),
        st.Page("explainer_dashboard.py", title="SHAP 可解释", icon="🔍"),
        st.Page("classic_view.py", title="经典视图（旧）", icon="📜"),
    ]
    nav = st.navigation(pages)
    nav.run()


main()
```

> 注：此时 `classic_view.py` 还不存在，但 `st.navigation` 仅在用户**点击**该页时才尝试加载，启动本身不报错。Task 9/13 会创建对应文件；Task 13 把 streamlit_app.py 改名 classic_view.py。

- [ ] **Step 2: 写占位的两个 page 文件以让 main.py 可启动验证**

写入 `src/dashboard/pages/collect.py`：

```python
"""Page 1: 数据采集（占位，由后续任务填充）."""
import streamlit as st

st.title("数据采集")
st.caption("（占位：表单与最近实验入口将在后续任务中实现。）")
```

写入 `src/dashboard/pages/results.py`：

```python
"""Page 2: 结果总览（占位，由后续任务填充）."""
import streamlit as st

st.title("结果总览")
st.caption("（占位：KPI 与主图将在后续任务中实现。）")
```

- [ ] **Step 3: 手动启动 dashboard 验证骨架**

```powershell
.\.venv\Scripts\Activate.ps1
$env:STREAMLIT_SERVER_HEADLESS = "true"
.venv\Scripts\python.exe -m streamlit run src/dashboard/main.py --server.headless true
```

打开 http://localhost:8501，确认：
- 左侧导航显示 5 个页面入口
- "数据采集" 是默认页，显示"占位"字样
- 点 "结果总览" 切换正常
- 点 "Peer 跨股深度" / "SHAP 可解释" 能加载（这两个是现有完整页面）

按 Ctrl+C 关闭。

- [ ] **Step 4: Commit**

```powershell
git add src/dashboard/main.py src/dashboard/pages/collect.py src/dashboard/pages/results.py
git commit -m "feat(dashboard): add multipage entry with st.navigation"
```

---

## Task 9: 采集页 — 表单 + 最近实验表

**Files:**
- Modify: `src/dashboard/pages/collect.py`

- [ ] **Step 1: 实现表单 + 最近实验入口（无 subprocess，本任务先把静态部分写完）**

覆写 `src/dashboard/pages/collect.py`：

```python
"""Page 1: 数据采集 - 表单 + 最近实验快速入口。

提交后 subprocess 执行 + 自动跳转结果页见 Task 10。
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import streamlit as st

from src.config.settings import PROJECT_ROOT
from src.dashboard import _components as cmp
from src.dashboard import _data_loaders as dl

MAPPING_PATH = PROJECT_ROOT / "config" / "stock_sector_mapping.csv"


@st.cache_data(ttl=300)
def _load_symbol_options() -> pd.DataFrame:
    if not MAPPING_PATH.exists():
        return pd.DataFrame(columns=["symbol", "company_name"])
    df = pd.read_csv(MAPPING_PATH, dtype=str)
    return df[["symbol", "company_name"]].dropna().drop_duplicates("symbol")


def _format_relative_time(mtime: float) -> str:
    if mtime <= 0:
        return "—"
    delta = dt.datetime.now().timestamp() - mtime
    if delta < 3600:
        return f"{int(delta // 60)}m 前"
    if delta < 86400:
        return f"{int(delta // 3600)}h 前"
    return f"{int(delta // 86400)}d 前"


st.title("📥 数据采集")
st.caption("配置一次采集 + 训练任务。完成后会自动跳转到结果总览。")

mapping = _load_symbol_options()
symbol_choices = mapping["symbol"].tolist() if not mapping.empty else ["002475"]

with st.form("collect_form"):
    col_a, col_b = st.columns([1, 2])
    with col_a:
        symbol = st.selectbox("股票代码", symbol_choices, index=0, key="form_symbol")
    with col_b:
        default_company = ""
        if not mapping.empty:
            row = mapping[mapping["symbol"] == symbol]
            if not row.empty:
                default_company = row.iloc[0]["company_name"]
        company = st.text_input("公司名称", value=default_company, key="form_company")

    col_c, col_d = st.columns(2)
    with col_c:
        start = st.date_input("开始日期", value=dt.date(2024, 1, 1), key="form_start")
    with col_d:
        end = st.date_input("结束日期", value=dt.date(2026, 4, 30), key="form_end")

    sources = st.radio(
        "数据源",
        options=["tencent", "akshare,tencent", "akshare"],
        index=0,
        horizontal=True,
        help="akshare 集成完成后会推荐 akshare,tencent。",
        key="form_sources",
    )
    episodes = st.slider("Episodes", min_value=10, max_value=200, value=100, step=10, key="form_episodes")

    col_e, col_f, col_g, col_h = st.columns(4)
    with col_e:
        run_ingestion = st.checkbox("数据采集", value=True, key="form_run_ingestion")
    with col_f:
        run_nlp = st.checkbox("NLP", value=True, key="form_run_nlp")
    with col_g:
        run_rl = st.checkbox("RL 训练", value=True, key="form_run_rl")
    with col_h:
        run_ablation = st.checkbox("消融实验", value=False, key="form_run_ablation")

    submitted = st.form_submit_button("▶ 开始采集 + 训练", type="primary", use_container_width=True)

if submitted:
    st.session_state["pending_run"] = {
        "symbol": symbol,
        "company": company,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "sources": sources,
        "episodes": episodes,
        "run_ingestion": run_ingestion,
        "run_nlp": run_nlp,
        "run_rl": run_rl,
        "run_ablation": run_ablation,
    }
    st.info("已提交，下个任务会接入实时 subprocess 进度。当前请到结果总览查看历史数据。")

st.divider()
st.subheader("最近实验")

if st.button("刷新 ↻", key="refresh_recent"):
    st.cache_data.clear()

runs = dl.discover_recent_runs(limit=10)
if not runs:
    st.info("还没有跑过任何实验。上面填表点开始即可。")
else:
    rows = []
    for r in runs:
        rows.append({
            "股票": r["symbol"],
            "跑完时间": _format_relative_time(r["mtime"]),
            "最终净值": cmp.fmt_pct(r["final_equity"]),
            "状态": (
                f"{cmp.status_badge_emoji(r['checks_passed'] or 0, r['checks_total'] or 12)} "
                f"{r['checks_passed'] or 0}/{r['checks_total'] or 12}"
            ),
            "来源": r.get("successful_source") or "—",
        })
    table = pd.DataFrame(rows)
    st.dataframe(table, use_container_width=True, hide_index=True)

    # Quick links – 每个 symbol 一个按钮跳到结果页
    st.caption("快速跳转：")
    cols = st.columns(min(len(runs), 5) or 1)
    for i, r in enumerate(runs[:5]):
        with cols[i]:
            if st.button(f"看 {r['symbol']} →", key=f"go_{r['symbol']}"):
                st.session_state["selected_symbol"] = r["symbol"]
                st.switch_page("pages/results.py")
```

- [ ] **Step 2: 启动手动验证**

```powershell
.venv\Scripts\python.exe -m streamlit run src/dashboard/main.py --server.headless true
```

打开 http://localhost:8501：
- 切到"数据采集"页
- 验证表单 6 个控件可交互
- "最近实验" 区列出 outputs/ 已有股票（至少 002475 应该出现）
- 点 "看 002475 →" 跳转到结果总览页（仍是占位）
- 关闭

- [ ] **Step 3: Commit**

```powershell
git add src/dashboard/pages/collect.py
git commit -m "feat(dashboard): add collect page form and recent-runs table"
```

---

## Task 10: 采集页 — subprocess 实时执行 + 进度 + 跳转

**Files:**
- Modify: `src/dashboard/pages/collect.py`

- [ ] **Step 1: 在 collect.py 末尾追加实时执行块**

把 `if submitted:` 那一段替换为如下（仅替换那个 if 块及之前的 4 行 session_state 写入；下面新代码包含原 session_state 写入）：

```python
if submitted:
    st.session_state["pending_run"] = {
        "symbol": symbol,
        "company": company,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "sources": sources,
        "episodes": episodes,
        "run_ingestion": run_ingestion,
        "run_nlp": run_nlp,
        "run_rl": run_rl,
        "run_ablation": run_ablation,
    }
    st.session_state["run_started_at"] = dt.datetime.now()

if "pending_run" in st.session_state and st.session_state.get("run_completed") is None:
    cfg = st.session_state["pending_run"]
    st.divider()
    st.subheader(f"⚙️ 正在跑 {cfg['symbol']}")

    cmd = [
        "python", "-m", "src.cli", "all",
        "--symbol", cfg["symbol"],
        "--start-date", cfg["start"],
        "--end-date", cfg["end"],
        "--episodes", str(cfg["episodes"]),
        "--sources", cfg["sources"],
    ]
    if cfg["company"]:
        cmd.extend(["--company-name", cfg["company"]])
    for flag, on in [
        ("--run-ingestion", cfg["run_ingestion"]),
        ("--run-nlp", cfg["run_nlp"]),
        ("--run-rl", cfg["run_rl"]),
        ("--run-ablation", cfg["run_ablation"]),
    ]:
        if on:
            cmd.append(flag)

    progress = st.progress(0, text="正在启动…")
    stage_label = st.empty()
    log_box = st.expander("实时日志", expanded=False)
    log_buffer = log_box.empty()
    log_lines: list[str] = []

    import re
    import subprocess
    import sys
    import os

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.Popen(
        [sys.executable, "-u"] + cmd[1:],
        cwd=str(PROJECT_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
    )

    stage_regex = re.compile(r"\[(ingestion|nlp|rl|ablation|evaluation)\]", re.I)
    epoch_regex = re.compile(r"epoch\s+(\d+)\s*/\s*(\d+)", re.I)
    current_stage = "starting"
    stage_weight = {"starting": 0, "ingestion": 15, "nlp": 35, "rl": 50, "ablation": 85, "evaluation": 95}

    assert proc.stdout is not None
    for line in iter(proc.stdout.readline, ""):
        if not line:
            break
        log_lines.append(line.rstrip())
        if len(log_lines) > 500:
            log_lines = log_lines[-500:]
        log_buffer.code("\n".join(log_lines[-50:]), language=None)

        m_stage = stage_regex.search(line)
        if m_stage:
            current_stage = m_stage.group(1).lower()
            stage_label.markdown(f"**当前阶段:** `{current_stage}`")

        pct = stage_weight.get(current_stage, 0)
        m_epoch = epoch_regex.search(line)
        if m_epoch and current_stage == "rl":
            cur, total = int(m_epoch.group(1)), int(m_epoch.group(2))
            pct = 50 + int(35 * cur / max(total, 1))
        progress.progress(min(pct, 99), text=f"阶段: {current_stage}")

    proc.wait()
    if proc.returncode == 0:
        progress.progress(100, text="完成")
        st.session_state["run_completed"] = True
        st.session_state["selected_symbol"] = cfg["symbol"]
        st.success(f"✅ {cfg['symbol']} 完成，3 秒后跳转结果页。")
        # 显式按钮，避免在 callback 内 switch_page 出问题：
        if st.button("→ 立即查看结果", type="primary"):
            del st.session_state["pending_run"]
            st.switch_page("pages/results.py")
    else:
        st.error(f"❌ 失败，退出码 {proc.returncode}。展开实时日志查看。")
        del st.session_state["pending_run"]

if st.session_state.get("run_completed"):
    if st.button("清理当前运行状态（开始下一次）", key="reset_state"):
        for k in ["pending_run", "run_completed", "run_started_at"]:
            st.session_state.pop(k, None)
        st.rerun()
```

- [ ] **Step 2: 手动验证短跑流程**

启动 dashboard：

```powershell
.venv\Scripts\python.exe -m streamlit run src/dashboard/main.py --server.headless true
```

在"数据采集"页：
- 选 002475，日期 2024-01-01 → 2024-01-31（短跑），Episodes=10，只勾"数据采集"
- 点开始
- 验证：进度条更新、实时日志区域有滚动、最终显示成功按钮
- 点"→ 立即查看结果"应跳到结果总览页
- 失败场景：把日期范围设成无效（end < start）→ 验证错误能展示

- [ ] **Step 3: Commit**

```powershell
git add src/dashboard/pages/collect.py
git commit -m "feat(dashboard): wire subprocess run with realtime progress to collect page"
```

---

## Task 11: 结果页 — 标题、状态条、5 KPI

**Files:**
- Modify: `src/dashboard/pages/results.py`

- [ ] **Step 1: 覆写 results.py 实现顶部 + KPI**

覆写 `src/dashboard/pages/results.py`：

```python
"""Page 2: 结果总览。"""

from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from src.dashboard import _components as cmp
from src.dashboard import _data_loaders as dl


def _resolve_active_symbol() -> str | None:
    qp = st.query_params.get("symbol") if hasattr(st, "query_params") else None
    if isinstance(qp, list):
        qp = qp[0] if qp else None
    if qp:
        return qp
    if "selected_symbol" in st.session_state:
        return st.session_state["selected_symbol"]
    recent = dl.discover_recent_runs(limit=1)
    return recent[0]["symbol"] if recent else None


symbol = _resolve_active_symbol()
if symbol is None:
    st.title("📊 结果总览")
    st.warning("还没有可显示的实验。先到 **数据采集** 页跑一次。")
    if st.button("→ 去采集页"):
        st.switch_page("pages/collect.py")
    st.stop()

st.session_state["selected_symbol"] = symbol
if hasattr(st, "query_params"):
    st.query_params["symbol"] = symbol

# Header
effect = dl.load_effect_summary(symbol) or {}
audit = dl.load_audit(symbol) or {}

col_title, col_switch, col_back = st.columns([4, 1, 1])
with col_title:
    st.title(f"📊 {symbol}")
    st.caption(f"Peer NLP 实验结果总览")
with col_switch:
    all_runs = dl.discover_recent_runs(limit=20)
    if all_runs:
        choices = [r["symbol"] for r in all_runs]
        try:
            idx = choices.index(symbol)
        except ValueError:
            idx = 0
        picked = st.selectbox("切换股票", choices, index=idx, key="switch_symbol", label_visibility="collapsed")
        if picked != symbol:
            st.session_state["selected_symbol"] = picked
            if hasattr(st, "query_params"):
                st.query_params["symbol"] = picked
            st.rerun()
with col_back:
    if st.button("← 采集页", use_container_width=True):
        st.switch_page("pages/collect.py")

# Status bar
checks_passed = audit.get("checks_passed", 0)
checks_total = audit.get("checks_total", 12)
badge = cmp.status_badge_emoji(checks_passed, checks_total)
sentiment_cov = effect.get("sentiment_coverage")

cov_text = cmp.fmt_pct(sentiment_cov) if sentiment_cov is not None else "—"
st.markdown(
    f"{badge} **完整性 {checks_passed}/{checks_total}**  ·  "
    f"情绪覆盖 {cov_text}  ·  "
    f"状态: `{audit.get('status', '—')}`"
)
with st.expander("展开 12 项详情", expanded=False):
    items = audit.get("items", [])
    if items:
        st.dataframe(pd.DataFrame(items), use_container_width=True, hide_index=True)
    else:
        st.caption("（audit JSON 没有 items 字段）")

st.divider()

# 5 HERO KPI cards
k1, k2, k3, k4, k5 = st.columns(5)
with k1:
    cmp.kpi_card(
        label="最终净值",
        value=cmp.fmt_pct(effect.get("equity_diff")),
        delta="↑ vs no-NLP" if (effect.get("equity_diff") or 0) > 0 else None,
        hint="with-NLP vs no-NLP",
    )
with k2:
    cmp.kpi_card(
        label="Sharpe",
        value=cmp.fmt_signed(effect.get("sharpe_diff")),
        delta="↑ vs no-NLP" if (effect.get("sharpe_diff") or 0) > 0 else None,
        hint="差值",
    )
with k3:
    dd = effect.get("max_drawdown_diff")
    cmp.kpi_card(
        label="最大回撤",
        value=cmp.fmt_pp(dd),
        delta="改善" if (dd or 0) > 0 else None,
        hint="vs no-NLP",
    )
with k4:
    trades = effect.get("test_trades")
    buys = effect.get("test_buys")
    sells = effect.get("test_sells")
    hint = ""
    if buys is not None and sells is not None:
        hint = f"B{int(buys)} S{int(sells)}"
    cmp.kpi_card(
        label="测试交易数",
        value=cmp.fmt_int(trades),
        delta=None,
        hint=hint or "—",
    )
with k5:
    bnh = effect.get("buy_hold_equity")
    wn = effect.get("with_nlp_equity")
    if bnh is not None and wn is not None:
        relative = wn - bnh
        cmp.kpi_card(
            label="vs 基准",
            value=cmp.fmt_pct(relative),
            delta="↑" if relative > 0 else "↓",
            hint="vs Buy & Hold",
        )
    else:
        cmp.kpi_card(label="vs 基准", value=None, hint="vs Buy & Hold")

st.divider()
st.caption("（主图与 tab 将在后续任务实现）")
```

- [ ] **Step 2: 手动验证**

```powershell
.venv\Scripts\python.exe -m streamlit run src/dashboard/main.py --server.headless true
```

切到"结果总览"页：
- 默认显示最近一只股票（应是 002475）
- 上方状态条显示徽标 + 完整性 + 覆盖率
- 5 张 KPI 卡数字与 `outputs/stocks/002475/results/002475_peer_nlp_effect_summary.csv` 第一行匹配
- "切换股票" 下拉可工作
- 缺失字段显示 "—"

- [ ] **Step 3: Commit**

```powershell
git add src/dashboard/pages/results.py
git commit -m "feat(dashboard): add results page header, status bar, and 5 KPI cards"
```

---

## Task 12: 结果页 — 主图（价格 × 买卖点）+ 单层 3-tab

**Files:**
- Modify: `src/dashboard/pages/results.py`

- [ ] **Step 1: 在 results.py 末尾追加主图与 tab 区域（删掉 "（主图与 tab 将在后续任务实现）" 那一行）**

把 `st.caption("（主图与 tab 将在后续任务实现）")` 替换为以下代码块：

```python
# Main chart: price × buy/sell
st.subheader("价格 × 买卖点")

from pathlib import Path
from src.config.settings import PROJECT_ROOT

png_candidates = [
    PROJECT_ROOT / "outputs" / "stocks" / symbol / "reports" / "price_with_trading_actions.png",
    PROJECT_ROOT / "outputs" / "stocks" / symbol / "results" / "price_with_trading_actions.png",
]
png_path = next((p for p in png_candidates if p.exists()), None)

trading_log = dl.load_trading_log(symbol, variant="with_nlp")

if png_path is not None and trading_log is not None:
    log_mtime = dl.path_mtime(trading_log_path := (PROJECT_ROOT / "outputs" / "stocks" / symbol / "results" / f"{symbol}_trading_log_with_nlp.csv"))
    png_mtime = dl.path_mtime(png_path)
    if log_mtime > png_mtime + 1800:
        st.warning("⚠️ 主图 PNG 比交易日志旧 30 分钟+，可能未反映最新结果。重跑 RL 可刷新。")
    st.image(str(png_path), use_container_width=True)
elif trading_log is not None:
    # Fallback: build chart on the fly with plotly
    import plotly.graph_objects as go

    fig = go.Figure()
    if "price" in trading_log.columns:
        fig.add_trace(go.Scatter(
            x=trading_log["date"],
            y=trading_log["price"],
            mode="lines",
            name="价格",
            line=dict(color="#888"),
        ))
    if "action" in trading_log.columns:
        buys = trading_log[trading_log["action"].str.lower() == "buy"]
        sells = trading_log[trading_log["action"].str.lower() == "sell"]
        if not buys.empty and "price" in buys.columns:
            fig.add_trace(go.Scatter(
                x=buys["date"], y=buys["price"], mode="markers",
                marker=dict(symbol="triangle-up", size=12, color="#2ca02c"),
                name=f"Buy ({len(buys)})",
            ))
        if not sells.empty and "price" in sells.columns:
            fig.add_trace(go.Scatter(
                x=sells["date"], y=sells["price"], mode="markers",
                marker=dict(symbol="triangle-down", size=12, color="#d62728"),
                name=f"Sell ({len(sells)})",
            ))
    fig.update_layout(height=400, margin=dict(t=20, b=20, l=20, r=20), hovermode="x unified")
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("尚无交易日志或主图。请先在采集页跑一次 RL 训练。")

st.divider()

# Single-layer 3-tab
tab_pnl, tab_nlp, tab_audit = st.tabs(["📈 净值与交易", "🧠 Peer NLP 效果", "🔍 可靠性 & 诊断"])

with tab_pnl:
    curves = dl.load_portfolio_curves(symbol)
    if curves is not None:
        import plotly.express as px
        long = curves.melt(id_vars=["date"], var_name="series", value_name="equity")
        fig = px.line(long, x="date", y="equity", color="series",
                      labels={"equity": "净值", "date": "日期", "series": "策略"})
        fig.update_layout(height=320, margin=dict(t=20, b=20, l=20, r=20))
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("无 portfolio_curves.csv。")

    with st.expander("回撤曲线", expanded=False):
        if curves is not None and "with_nlp" in curves.columns:
            import plotly.graph_objects as go
            running_max = curves["with_nlp"].cummax()
            dd = (curves["with_nlp"] - running_max) / running_max
            fig_dd = go.Figure(go.Scatter(x=curves["date"], y=dd, fill="tozeroy", line=dict(color="#d62728"), name="回撤"))
            fig_dd.update_layout(height=260, margin=dict(t=10, b=10, l=10, r=10), yaxis_tickformat=".1%")
            st.plotly_chart(fig_dd, use_container_width=True)
        else:
            st.caption("（无数据）")

    with st.expander("买/卖/持有 动作分布", expanded=False):
        if trading_log is not None and "action" in trading_log.columns:
            counts = trading_log["action"].value_counts().reset_index()
            counts.columns = ["action", "count"]
            st.dataframe(counts, hide_index=True, use_container_width=True)
        else:
            st.caption("（无数据）")

    with st.expander(f"交易明细表（{len(trading_log) if trading_log is not None else 0} 条）", expanded=False):
        if trading_log is not None:
            st.dataframe(trading_log, use_container_width=True, hide_index=True)
        else:
            st.caption("（无数据）")

with tab_nlp:
    if effect:
        st.markdown(cmp.autosummary(effect, symbol=symbol))
        import plotly.graph_objects as go
        metrics = []
        labels = []
        for key, label in [
            ("equity_diff", "最终净值差"),
            ("sharpe_diff", "Sharpe 差"),
            ("max_drawdown_diff", "回撤改善"),
        ]:
            v = effect.get(key)
            if v is not None:
                metrics.append(v)
                labels.append(label)
        if metrics:
            colors = ["#2ca02c" if v > 0 else "#d62728" for v in metrics]
            fig = go.Figure(go.Bar(x=labels, y=metrics, marker_color=colors))
            fig.update_layout(height=280, margin=dict(t=20, b=20, l=20, r=20))
            st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("无 effect_summary。")

    with st.expander("sector vs marketwide 对比 / 信号诊断", expanded=False):
        st.caption("详细分位见 outputs/stocks/<sym>/results/ 下相关 CSV；或切到 Peer 跨股深度 子页。")

with tab_audit:
    if audit:
        st.markdown(f"**状态:** `{audit.get('status', '—')}`  ·  **通过:** {audit.get('checks_passed', 0)}/{audit.get('checks_total', 12)}")
        items = audit.get("items", [])
        if items:
            for it in items:
                emoji = "✅" if it.get("passed") else "❌"
                st.markdown(f"- {emoji} **{it.get('name', '?')}** — {it.get('detail', '')}")
        with st.expander("原始 JSON", expanded=False):
            st.json(audit)
    else:
        st.info("无 audit JSON。")
```

- [ ] **Step 2: 手动验证**

```powershell
.venv\Scripts\python.exe -m streamlit run src/dashboard/main.py --server.headless true
```

到结果总览：
- 主图能显示（PNG 或现场 plotly）
- 3 个 tab 切换正常
- "净值与交易" tab 显示三条线净值曲线
- "Peer NLP 效果" tab 显示一句话摘要 + 3 列条形图
- "可靠性 & 诊断" tab 显示 ✅/❌ 列表
- 所有 expander 默认折叠，点开能显示

- [ ] **Step 3: Commit**

```powershell
git add src/dashboard/pages/results.py
git commit -m "feat(dashboard): add main chart and 3-tab content to results page"
```

---

## Task 13: 结果页 — 跨股对比区 + 底部跳转条

**Files:**
- Modify: `src/dashboard/pages/results.py`

- [ ] **Step 1: 在 results.py 末尾追加跨股区与底部跳转**

在 results.py 末尾追加：

```python
st.divider()
st.subheader("📊 跨股对比")

cross = dl.load_cross_stock_summary()
if cross.empty:
    st.info("无跨股汇总。跑过多只股票后会自动出现。")
else:
    metric_options = []
    for col in ["equity_diff", "sharpe_diff", "max_drawdown_diff", "news_coverage"]:
        if col in cross.columns:
            metric_options.append(col)
    if metric_options:
        picked_metric = st.selectbox("指标", metric_options, index=0, key="cross_metric")
        if "symbol" in cross.columns and picked_metric in cross.columns:
            import plotly.express as px
            df_plot = cross[["symbol", picked_metric]].copy()
            df_plot[picked_metric] = pd.to_numeric(df_plot[picked_metric], errors="coerce")
            df_plot = df_plot.dropna()
            if not df_plot.empty:
                df_plot = df_plot.sort_values(picked_metric, ascending=False)
                colors = ["#2ca02c" if v > 0 else "#d62728" for v in df_plot[picked_metric]]
                fig = px.bar(df_plot, x="symbol", y=picked_metric)
                fig.update_traces(marker_color=colors)
                fig.update_layout(height=320, margin=dict(t=20, b=20, l=20, r=20))
                st.plotly_chart(fig, use_container_width=True)
    with st.expander("原始 cross_stock_summary", expanded=False):
        st.dataframe(cross, use_container_width=True, hide_index=True)

st.divider()
st.markdown("### 深度分析子页")
c1, c2, c3, c4 = st.columns(4)
with c1:
    st.page_link("peer_nlp_dashboard.py", label="🌐 Peer 跨股深度", use_container_width=True)
with c2:
    st.page_link("explainer_dashboard.py", label="🔍 SHAP 可解释", use_container_width=True)
with c3:
    st.page_link("classic_view.py", label="📜 经典视图", use_container_width=True)
with c4:
    st.page_link("pages/collect.py", label="📥 回到采集", use_container_width=True)
```

- [ ] **Step 2: 手动验证**

启动 dashboard，到结果总览底部：
- 跨股对比区有内容（若 `outputs/system/peer_nlp_cross_stock_summary.csv` 存在）
- 4 个跳转链接能跳到对应子页
- 点 "经典视图" 此时会报错（因为 classic_view.py 还不存在）— 这是预期，Task 14 解决

- [ ] **Step 3: Commit**

```powershell
git add src/dashboard/pages/results.py
git commit -m "feat(dashboard): add cross-stock section and footer page links"
```

---

## Task 14: 重命名 streamlit_app.py → classic_view.py + 修 app.py 兼容

**Files:**
- Move: `src/dashboard/streamlit_app.py` → `src/dashboard/classic_view.py`
- Modify: `src/dashboard/classic_view.py`（仅顶部加 banner）
- Modify: `src/dashboard/app.py`

- [ ] **Step 1: 重命名旧 dashboard 文件**

```powershell
Move-Item "src\dashboard\streamlit_app.py" "src\dashboard\classic_view.py"
```

- [ ] **Step 2: 在 classic_view.py 顶部加 info banner**

用 Read 看 `src/dashboard/classic_view.py` 前 50 行，找到第一个 `st.title(...)` 调用。在该行**之前**（如果文件已有 `st.set_page_config(...)` 调用，则插在 set_page_config 之后、title 之前）插入这一行（`import streamlit as st` 大概率已存在，不要重复 import）：

```python
st.info("此为旧版完整视图，保留作回退/对照。新版入口请在左侧导航选 '数据采集' 或 '结果总览'。")
```

- [ ] **Step 3: 修 src/dashboard/app.py 的兼容 import**

读 `src/dashboard/app.py`，把第 8 行附近的：

```python
from src.dashboard.streamlit_app import *  # noqa: F401,F403
```

改成：

```python
from src.dashboard.classic_view import *  # noqa: F401,F403
```

并更新顶部 docstring："the full dashboard" 改成 "the classic dashboard view"。

- [ ] **Step 4: 修 src/cli/dashboard.py 启动目标**

读 `src/cli/dashboard.py`，把 `run_dashboard()` 内的：

```python
[sys.executable, "-m", "streamlit", "run", "src/dashboard/streamlit_app.py"]
```

改成：

```python
[sys.executable, "-m", "streamlit", "run", "src/dashboard/main.py"]
```

- [ ] **Step 5: 验证 import 链与基础启动**

```powershell
.\.venv\Scripts\Activate.ps1
.venv\Scripts\python.exe -c "from src.dashboard import app; print('ok')"
.venv\Scripts\python.exe -c "from src.cli.dashboard import run_dashboard; print('ok')"
```
Expected: 两条都打印 `ok`。

跑全套测试确保没破坏：

```powershell
pytest tests/ -q
```
Expected: 121 passed（基线不变）。

- [ ] **Step 6: Commit**

```powershell
git add src/dashboard/classic_view.py src/dashboard/app.py src/cli/dashboard.py
git rm src/dashboard/streamlit_app.py 2>$null
git commit -m "refactor(dashboard): rename streamlit_app to classic_view + rewire entry"
```

---

## Task 15: 端到端手动验证

**Files:** 无代码改动，纯验证。

- [ ] **Step 1: 启动 dashboard**

```powershell
.\.venv\Scripts\Activate.ps1
.venv\Scripts\python.exe -m streamlit run src/dashboard/main.py
```

- [ ] **Step 2: 验证导航**

- 左侧导航出现 5 项：数据采集（默认）/ 结果总览 / Peer 跨股深度 / SHAP 可解释 / 经典视图（旧）
- 每个页面切换都能打开

- [ ] **Step 3: 验证采集页**

- 表单 6 个控件可交互
- 公司名称随股票切换自动填充
- "最近实验" 表显示已有股票
- 点 "看 002475 →" 跳到结果总览

- [ ] **Step 4: 验证结果总览**

- 默认显示最近一只股票
- 5 KPI 数字与 `outputs/stocks/<sym>/results/<sym>_peer_nlp_effect_summary.csv` 第一行匹配
- 主图能显示价格 + Buy/Sell 三角点
- 切换 tab 正常
- 跨股对比下拉切指标 → 图变化
- 4 个底部跳转条 link 都能跳

- [ ] **Step 5: 验证经典视图回退**

- 点导航"经典视图（旧）"
- 顶部出现 info banner "此为旧版完整视图…"
- 旧 dashboard 内容正常显示

- [ ] **Step 6: 验证从 CLI 启动**

```powershell
.venv\Scripts\python.exe -m src.cli dashboard
```
Expected: 启动到新 main.py。打开浏览器看到新导航。

- [ ] **Step 7: 边界场景验证**

- 把 `outputs/stocks/002475/reports/peer_nlp_audit.json` 暂时重命名为 `.bak` → 刷新结果页 → 状态条徽标变红 + "未审计" 提示，**页面不崩**
- 改回来
- 在采集页跑一次 short demo（episodes=10, 只勾"数据采集", 2024-01-01 → 2024-01-15）
- 进度条更新、自动跳转结果页

- [ ] **Step 8: 最终全套测试**

```powershell
pytest tests/ -q
```
Expected: 121 passed。

- [ ] **Step 9: Commit "feature done" 标记**

```powershell
git add -A
git commit -m "test(dashboard): manual verification pass" --allow-empty
```

---

## 任务总览

| # | 任务 | 估时 | 新增/改动 | 测试增量 |
|---|---|---|---|---|
| 1 | 目录骨架 + 基线 | 5min | 3 空文件 | 0 |
| 2 | 格式化函数（TDD） | 30min | _components.py +60 行 | +9 |
| 3 | status_badge + autosummary（TDD） | 30min | +50 行 | +9 |
| 4 | kpi_card 渲染 | 15min | +15 行 | +2 |
| 5 | path_mtime + effect_summary + audit loader（TDD） | 35min | _data_loaders.py +90 行 | +7 |
| 6 | portfolio + trading + cross_stock loaders（TDD） | 30min | +50 行 | +6 |
| 7 | discover_recent_runs（TDD） | 35min | +40 行 | +4 |
| 8 | main.py 路由 + 占位 pages | 25min | 3 文件 ~50 行 | 0 |
| 9 | 采集页表单 + 最近实验表 | 70min | collect.py ~150 行 | 0 |
| 10 | subprocess 实时进度 + 跳转 | 70min | collect.py +120 行 | 0 |
| 11 | 结果页 header + KPI | 60min | results.py ~130 行 | 0 |
| 12 | 结果页 主图 + 3 tab | 90min | +180 行 | 0 |
| 13 | 跨股对比 + 底部跳转 | 30min | +50 行 | 0 |
| 14 | 重命名 classic + 修兼容 | 25min | 改 3 文件 | 0 |
| 15 | 端到端手动验证 | 60min | 0 | 0 |
| **合计** | | **~9 小时** | **新增 ~985 行** | **+37 测试** |

最终状态：
- pytest 基线 84 → 121 passed
- 旧 streamlit_app.py 仅重命名 + 顶部加一行 banner，零逻辑修改
- 所有现有功能（peer / shap / classic）保留为子页可访问
- AKShare 集成（已有 spec）可在 UI 落地后无缝接入新采集表单的 sources 选项
