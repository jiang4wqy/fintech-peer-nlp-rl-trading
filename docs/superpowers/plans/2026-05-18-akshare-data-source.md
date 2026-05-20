# AKShare Data Source Integration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `akshare` as a peer source to the existing `tencent`/`eastmoney`/`yahoo` fallback chain in `program/finance_scraper/runner.py`, plus a sibling macro-news pool, without touching downstream NLP/RL/dashboard.

**Architecture:** New `program/finance_scraper/akshare_source.py` is a thin CLI sibling of `finance_text_scraper.py` (same CLI surface so `runner.run_source` only needs a tiny branch). Macro news lives in its own decoupled pool (`outputs/system/macro_news/`) refreshed opportunistically with 24h mtime TTL. OHLCV-summary event generation is extracted from `program/finance_scraper/scraper.py:build_daily_market_context_events` into a shared `program/finance_scraper/ohlcv_summary.py` so both sources produce schema-identical events.

**Tech Stack:** Python 3.10+, akshare>=1.12.0, pandas, pytest, monkeypatch for network mocking.

**Source spec:** `docs/superpowers/specs/2026-05-17-akshare-data-source-integration-design.md`

**Invariants (do not violate):**
1. CSV schema unchanged. Only `data_source` column gains a new value `"akshare"`.
2. `runner.py` "first successful source wins" semantics unchanged.
3. Cache key remains `(symbol, start_date, end_date)` — no source.
4. macro_news failure must NEVER fail OHLCV write.
5. Baseline 123 tests must remain green.

---

## File Structure

**Create:**
- `program/finance_scraper/ohlcv_summary.py` — Pure function `generate_ohlcv_summary_events(price_rows, company_name, symbol, missing_dates) -> list[dict]`. Lifted verbatim from `scraper.py:1677-1729`.
- `program/finance_scraper/akshare_source.py` — CLI script: `python akshare_source.py SYMBOL -o OUT.csv --start-date YYYY-MM-DD --end-date YYYY-MM-DD [--news-count N --company-name STR --require-news --pause SEC]`. Exit codes: `0` success, `1` empty/invalid data, `2` import/usage error.
- `src/data_ingestion/macro_news_pool.py` — Two public functions: `refresh_macro_news_pool(start_date: str, end_date: str, *, force: bool = False, root: Path | None = None) -> None` and `load_macro_news(start_date: str, end_date: str, *, root: Path | None = None) -> pd.DataFrame`. Schema: `date, source, title, content, url`. Internal try/except swallows all errors.
- `tests/test_ohlcv_summary.py` — 3 tests.
- `tests/test_akshare_source.py` — 7 tests, monkeypatching akshare imports and subprocess.
- `tests/test_macro_news_pool.py` — 5 tests, monkeypatching akshare.

**Modify:**
- `program/finance_scraper/scraper.py:1677-1729` — Replace inline body with `from .ohlcv_summary import generate_ohlcv_summary_events` re-export wrapper (keeps the `build_daily_market_context_events` name to avoid touching call sites at line 1801+).
- `program/finance_scraper/runner.py` — Add `"akshare"` to source whitelist in `unsupported_source_reason` (around line 42) and add a leading `if source == "akshare":` branch in `run_source` (around line 213) that swaps the SCRAPER path.
- `requirements.txt` — Append `akshare>=1.12.0`.
- `tests/test_ingestion_cache.py` — Append 2 tests (cache hit doesn't invoke runner; master CSV de-dupes when both akshare and tencent rows exist).

**Do not touch:** `src/data_ingestion/ingestion.py`, `src/data_ingestion/cache.py`, `src/data_ingestion/market_ingestor.py`, `src/data_ingestion/news_ingestor.py`, any dashboard files, any NLP / RL / evaluation code.

---

## Task 1: Add akshare dependency + smoke import

**Files:**
- Modify: `requirements.txt`
- Test: (manual; no test file)

- [ ] **Step 1.1: Append dependency**

Add line to `requirements.txt`:

```
akshare>=1.12.0
```

- [ ] **Step 1.2: Install in the active venv**

Run:

```powershell
.\.venv\Scripts\python.exe -m pip install "akshare>=1.12.0"
```

Expected: pip output ending with `Successfully installed akshare-...`. If it errors with a missing C-extension build, fall back to `--only-binary=:all:`.

- [ ] **Step 1.3: Smoke-import**

Run:

```powershell
.\.venv\Scripts\python.exe -c "import akshare as ak; print(ak.__version__)"
```

Expected: a version string `>=1.12.0`, no traceback.

- [ ] **Step 1.4: Confirm baseline tests still pass**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -q
```

Expected: `123 passed`.

- [ ] **Step 1.5: Commit**

```powershell
git add requirements.txt
git commit -m "deps: add akshare>=1.12.0 for new data source"
```

---

## Task 2: Extract `ohlcv_summary` module (refactor, no behavior change)

**Files:**
- Create: `program/finance_scraper/ohlcv_summary.py`
- Modify: `program/finance_scraper/scraper.py:1677-1729`
- Test: `tests/test_ohlcv_summary.py`

The current code at `scraper.py:1677-1729` defines `build_daily_market_context_events(price_rows, quote_meta, chart_meta, missing_dates)`. We extract a generic core `generate_ohlcv_summary_events(price_rows, company_name, symbol, missing_dates)` that accepts company_name/symbol directly (so akshare can call it without needing yahoo-shaped `quote_meta`). The old wrapper stays in `scraper.py` and just unpacks `quote_meta`/`chart_meta`.

- [ ] **Step 2.1: Write the failing test**

Create `tests/test_ohlcv_summary.py`:

```python
"""Tests for extracted OHLCV-summary event generator."""

from __future__ import annotations

from program.finance_scraper.ohlcv_summary import generate_ohlcv_summary_events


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
```

- [ ] **Step 2.2: Run test, confirm import failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ohlcv_summary.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'program.finance_scraper.ohlcv_summary'`.

- [ ] **Step 2.3: Create the extracted module**

Create `program/finance_scraper/ohlcv_summary.py`:

```python
"""Shared OHLCV-summary event generator used by yahoo/tencent/akshare scrapers."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


DAILY_CONTEXT_PUBLISHER = "Generated OHLCV Summary"


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_number(value: Any) -> str:
    f = _safe_float(value)
    if f is None:
        return "—"
    if abs(f) >= 1000:
        return f"{f:,.0f}"
    return f"{f:g}"


def _daily_return_pct(row: Dict[str, Any]) -> Optional[float]:
    o = _safe_float(row.get("open"))
    c = _safe_float(row.get("close"))
    if o in {None, 0} or c is None:
        return None
    return (c - o) / o * 100


def generate_ohlcv_summary_events(
    price_rows: List[Dict[str, Any]],
    company_name: str,
    symbol: str,
    missing_dates: List[str],
) -> List[Dict[str, Any]]:
    """Generate one synthetic 'event' row per missing_date using OHLCV from price_rows.

    The output schema matches what `scraper.build_daily_market_context_events` historically
    produced so that downstream `combine_rows` is byte-compatible.
    """
    price_by_date = {row["date"]: row for row in price_rows}
    events: List[Dict[str, Any]] = []

    for date in missing_dates:
        row = price_by_date.get(date)
        if not row:
            continue
        return_pct = _daily_return_pct(row)
        if return_pct is None:
            move_text = "当日涨跌幅无法由开盘价和收盘价计算"
        else:
            direction = "上涨" if return_pct > 0 else "下跌" if return_pct < 0 else "平收"
            move_text = f"按开盘价计算当日{direction}{abs(return_pct):.2f}%"

        title_name = company_name or symbol or row.get("symbol") or "A股标的"
        title = f"{title_name} {date} 日行情文本摘要"
        summary_parts = [
            f"{date}，{title_name}A股交易日行情记录",
            f"开盘价{_format_number(row.get('open'))}",
            f"最高价{_format_number(row.get('high'))}",
            f"最低价{_format_number(row.get('low'))}",
            f"收盘价{_format_number(row.get('close'))}",
            f"成交量{_format_number(row.get('volume'))}",
            move_text,
            "该条为程序根据当日OHLCV行情生成的文本补充，用于保证每日行情数据均有对应文本字段；不代表外部新闻报道。",
        ]
        events.append(
            {
                "date": date,
                "title": title,
                "summary": "；".join(part for part in summary_parts if part),
                "publisher": DAILY_CONTEXT_PUBLISHER,
                "link": "",
                "published_utc": date,
                "source_type": "generated_ohlcv_summary",
            }
        )

    return events
```

- [ ] **Step 2.4: Run test, confirm pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ohlcv_summary.py -v`
Expected: 3 passed.

- [ ] **Step 2.5: Wire scraper.py to use the extracted function**

Edit `program/finance_scraper/scraper.py`. Replace the body of `build_daily_market_context_events` (lines 1677-1729) so it delegates:

```python
def build_daily_market_context_events(
    price_rows: List[Dict[str, Any]],
    quote_meta: Dict[str, Any],
    chart_meta: Dict[str, Any],
    missing_dates: List[str],
) -> List[Dict[str, Any]]:
    from .ohlcv_summary import generate_ohlcv_summary_events

    company_name = (
        quote_meta.get("longName")
        or quote_meta.get("shortName")
        or chart_meta.get("longName")
        or chart_meta.get("symbol")
        or ""
    )
    symbol = chart_meta.get("symbol") or quote_meta.get("symbol") or ""
    return generate_ohlcv_summary_events(price_rows, company_name, symbol, missing_dates)
```

Leave the rest of the file untouched. The `DAILY_CONTEXT_PUBLISHER` constant in scraper.py and the new module must remain identical (`"Generated OHLCV Summary"`); if the existing constant in scraper.py differs, update `ohlcv_summary.py` to match it.

- [ ] **Step 2.6: Verify the constant matches**

Run: `Grep` for `DAILY_CONTEXT_PUBLISHER\s*=` in `program/finance_scraper/scraper.py`. Confirm the existing string matches `"Generated OHLCV Summary"`. If different, update `ohlcv_summary.py` to the existing value and re-run tests.

- [ ] **Step 2.7: Run the full test suite**

Run: `.\.venv\Scripts\python.exe -m pytest tests/ -q`
Expected: `126 passed` (123 baseline + 3 new).

- [ ] **Step 2.8: Commit**

```powershell
git add program/finance_scraper/ohlcv_summary.py program/finance_scraper/scraper.py tests/test_ohlcv_summary.py
git commit -m "refactor: extract OHLCV-summary event generator into shared module"
```

---

## Task 3: macro_news_pool module

**Files:**
- Create: `src/data_ingestion/macro_news_pool.py`
- Test: `tests/test_macro_news_pool.py`

`outputs/system/macro_news/` layout:
- `cctv_YYYYMM.csv` (one file per month — `news_cctv` is queryable by date)
- `baidu_snapshot.csv` (`news_economic_baidu` has no date param; we dedupe-append by url)
- `.last_error.json` (debug breadcrumb on failure)

Schema for both: `date, source, title, content, url`.

- [ ] **Step 3.1: Write failing tests**

Create `tests/test_macro_news_pool.py`:

```python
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
```

- [ ] **Step 3.2: Run tests, confirm failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_macro_news_pool.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.data_ingestion.macro_news_pool'`.

- [ ] **Step 3.3: Implement the module**

Create `src/data_ingestion/macro_news_pool.py`:

```python
"""Macro news pool: CCTV + Baidu economic news, decoupled from per-stock CSVs.

Files written under `outputs/system/macro_news/`:
- cctv_YYYYMM.csv — month shards, queryable by date
- baidu_snapshot.csv — dedupe-append by url (Baidu API has no date filter)
- .last_error.json — debug breadcrumb on any failure
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

import pandas as pd

from src.config.settings import PROJECT_ROOT

LOGGER = logging.getLogger(__name__)

_MACRO_NEWS_ROOT: Path = PROJECT_ROOT / "outputs" / "system" / "macro_news"
_TTL_SECONDS = 24 * 3600
_SCHEMA = ["date", "source", "title", "content", "url"]


def _ensure_root() -> Path:
    _MACRO_NEWS_ROOT.mkdir(parents=True, exist_ok=True)
    return _MACRO_NEWS_ROOT


def _shard_for(year_month: str) -> Path:
    return _MACRO_NEWS_ROOT / f"cctv_{year_month}.csv"


def _baidu_path() -> Path:
    return _MACRO_NEWS_ROOT / "baidu_snapshot.csv"


def _atomic_write_csv(df: pd.DataFrame, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(suffix=".csv", dir=str(dest.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        df.to_csv(tmp, index=False, encoding="utf-8")
        os.replace(tmp, dest)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


def _is_fresh(path: Path) -> bool:
    if not path.exists():
        return False
    age = _dt.datetime.now().timestamp() - path.stat().st_mtime
    return age < _TTL_SECONDS


def _daterange(start: str, end: str):
    s = _dt.date.fromisoformat(start)
    e = _dt.date.fromisoformat(end)
    cur = s
    while cur <= e:
        yield cur
        cur += _dt.timedelta(days=1)


def _normalize_cctv(raw: pd.DataFrame, date: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=_SCHEMA)
    out = pd.DataFrame(
        {
            "date": [date] * len(raw),
            "source": ["cctv"] * len(raw),
            "title": raw.get("title", pd.Series([""] * len(raw))).fillna("").astype(str),
            "content": raw.get("content", pd.Series([""] * len(raw))).fillna("").astype(str),
            "url": raw.get("url", pd.Series([""] * len(raw))).fillna("").astype(str),
        }
    )
    return out[_SCHEMA]


def _normalize_baidu(raw: pd.DataFrame) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=_SCHEMA)
    n = len(raw)
    today = _dt.date.today().isoformat()
    return pd.DataFrame(
        {
            "date": raw.get("date", pd.Series([today] * n)).fillna(today).astype(str),
            "source": ["baidu"] * n,
            "title": raw.get("title", pd.Series([""] * n)).fillna("").astype(str),
            "content": raw.get("content", pd.Series([""] * n)).fillna("").astype(str),
            "url": raw.get("url", pd.Series([""] * n)).fillna("").astype(str),
        }
    )[_SCHEMA]


# --- thin wrappers monkeypatched in tests ---

def _call_cctv(date_yyyymmdd: str) -> pd.DataFrame:  # pragma: no cover - network
    import akshare as ak
    return ak.news_cctv(date=date_yyyymmdd)


def _call_baidu() -> pd.DataFrame:  # pragma: no cover - network
    import akshare as ak
    return ak.news_economic_baidu()


def _record_error(payload: dict) -> None:
    err_path = _MACRO_NEWS_ROOT / ".last_error.json"
    try:
        err_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def refresh_macro_news_pool(start_date: str, end_date: str, *, force: bool = False) -> None:
    """Refresh CCTV (per-day) and Baidu (snapshot) news. Never raises."""
    _ensure_root()
    errors: dict[str, str] = {}

    # CCTV per-day
    try:
        for d in _daterange(start_date, end_date):
            ym = d.strftime("%Y%m")
            shard = _shard_for(ym)
            if not force and _is_fresh(shard):
                continue
            try:
                raw = _call_cctv(d.strftime("%Y%m%d"))
                norm = _normalize_cctv(raw, d.isoformat())
            except Exception as exc:
                errors[f"cctv_{d.isoformat()}"] = repr(exc)
                continue
            if shard.exists():
                try:
                    prior = pd.read_csv(shard)
                except Exception:
                    prior = pd.DataFrame(columns=_SCHEMA)
                merged = pd.concat([prior, norm], ignore_index=True).drop_duplicates(subset=["url", "date"])
            else:
                merged = norm
            _atomic_write_csv(merged, shard)
    except Exception as exc:
        errors["cctv"] = repr(exc)

    # Baidu snapshot
    try:
        baidu_path = _baidu_path()
        if force or not _is_fresh(baidu_path):
            raw = _call_baidu()
            norm = _normalize_baidu(raw)
            if baidu_path.exists():
                try:
                    prior = pd.read_csv(baidu_path)
                except Exception:
                    prior = pd.DataFrame(columns=_SCHEMA)
                merged = pd.concat([prior, norm], ignore_index=True).drop_duplicates(subset=["url"])
            else:
                merged = norm
            _atomic_write_csv(merged, baidu_path)
    except Exception as exc:
        errors["baidu"] = repr(exc)

    if errors:
        _record_error(errors)
        LOGGER.warning("macro_news_pool refresh had errors: %s", errors)


def load_macro_news(start_date: str, end_date: str) -> pd.DataFrame:
    _ensure_root()
    frames: list[pd.DataFrame] = []
    for path in sorted(_MACRO_NEWS_ROOT.glob("cctv_*.csv")):
        try:
            frames.append(pd.read_csv(path))
        except Exception:
            continue
    baidu_path = _baidu_path()
    if baidu_path.exists():
        try:
            frames.append(pd.read_csv(baidu_path))
        except Exception:
            pass
    if not frames:
        return pd.DataFrame(columns=_SCHEMA)
    df = pd.concat(frames, ignore_index=True)
    df["date"] = df["date"].astype(str)
    mask = (df["date"] >= start_date) & (df["date"] <= end_date)
    return df.loc[mask, _SCHEMA].reset_index(drop=True)
```

- [ ] **Step 3.4: Run tests, confirm pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_macro_news_pool.py -v`
Expected: 5 passed.

- [ ] **Step 3.5: Commit**

```powershell
git add src/data_ingestion/macro_news_pool.py tests/test_macro_news_pool.py
git commit -m "feat: add macro news pool (CCTV + Baidu) under outputs/system/macro_news/"
```

---

## Task 4: akshare_source.py CLI

**Files:**
- Create: `program/finance_scraper/akshare_source.py`
- Test: `tests/test_akshare_source.py`

CLI surface must mirror `finance_text_scraper.py` so `runner.run_source` only needs to swap the SCRAPER path:

```
python akshare_source.py SYMBOL -o OUT.csv --source akshare
        [--years N --start-date YYYY-MM-DD --end-date YYYY-MM-DD]
        [--news-count N --company-name STR --require-news --retries N --pause SEC]
```

Output CSV columns: `date, symbol, open, high, low, close, volume, event_titles, event_summaries, event_publishers, event_links, event_count, data_source, company_name`.

Exit codes:
- `0`: success (≥1 trading day written).
- `1`: empty data, akshare returned nothing usable.
- `2`: import error or argparse error.

- [ ] **Step 4.1: Write failing tests**

Create `tests/test_akshare_source.py`:

```python
"""Tests for the akshare_source CLI script."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from program.finance_scraper import akshare_source as src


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
    assert df["event_publishers"].iloc[0] == "Generated OHLCV Summary"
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
```

- [ ] **Step 4.2: Run tests, confirm failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_akshare_source.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'program.finance_scraper.akshare_source'`.

- [ ] **Step 4.3: Implement akshare_source.py**

Create `program/finance_scraper/akshare_source.py`:

```python
#!/usr/bin/env python3
"""AKShare data source: A-share daily OHLCV + macro news pool refresh.

Mirrors the CLI surface of `finance_text_scraper.py` so `runner.run_source`
only needs to swap the SCRAPER path.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path
from typing import Optional

import pandas as pd

# Allow `python program/finance_scraper/akshare_source.py ...` invocation
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from program.finance_scraper.ohlcv_summary import (  # noqa: E402
    DAILY_CONTEXT_PUBLISHER,
    generate_ohlcv_summary_events,
)

LOGGER = logging.getLogger(__name__)

OUTPUT_COLUMNS = [
    "date", "symbol", "open", "high", "low", "close", "volume",
    "event_titles", "event_summaries", "event_publishers",
    "event_links", "event_count", "data_source", "company_name",
]


def normalize_symbol(symbol: str) -> str:
    digits = re.sub(r"[^\d]", "", symbol)
    return digits[-6:].zfill(6)


def _call_stock_zh_a_hist(symbol: str, start_yyyymmdd: str, end_yyyymmdd: str) -> pd.DataFrame:  # pragma: no cover - network
    import akshare as ak
    return ak.stock_zh_a_hist(
        symbol=symbol, period="daily",
        start_date=start_yyyymmdd, end_date=end_yyyymmdd, adjust="",
    )


def _refresh_macro_news_pool_safe(start_date: str, end_date: str) -> None:
    try:
        from src.data_ingestion.macro_news_pool import refresh_macro_news_pool
        refresh_macro_news_pool(start_date, end_date)
    except Exception as exc:
        LOGGER.warning("macro_news_pool refresh skipped: %s", exc)


_AK_TO_LOCAL = {
    "日期": "date",
    "股票代码": "symbol",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
}


def fetch_ohlcv(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    sym = normalize_symbol(symbol)
    raw = _call_stock_zh_a_hist(sym, start_date.replace("-", ""), end_date.replace("-", ""))
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["date", "symbol", "open", "high", "low", "close", "volume"])
    df = raw.rename(columns=_AK_TO_LOCAL)
    for col in ("date", "symbol", "open", "high", "low", "close", "volume"):
        if col not in df.columns:
            df[col] = pd.NA
    df = df[["date", "symbol", "open", "high", "low", "close", "volume"]].copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df["symbol"] = df["symbol"].astype(str).map(normalize_symbol)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # 手 -> 股
    df["volume"] = (pd.to_numeric(df["volume"], errors="coerce") * 100).astype("Int64")
    df = df.dropna(subset=["date"]).reset_index(drop=True)
    return df


def _build_output_rows(ohlcv: pd.DataFrame, company_name: str) -> pd.DataFrame:
    if ohlcv.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    rows = ohlcv.to_dict(orient="records")
    dates = [r["date"] for r in rows]
    sym = rows[0]["symbol"]
    events = generate_ohlcv_summary_events(rows, company_name, sym, dates)
    events_by_date = {ev["date"]: ev for ev in events}
    out = ohlcv.copy()
    out["event_titles"] = out["date"].map(lambda d: events_by_date.get(d, {}).get("title", ""))
    out["event_summaries"] = out["date"].map(lambda d: events_by_date.get(d, {}).get("summary", ""))
    out["event_publishers"] = out["date"].map(
        lambda d: events_by_date.get(d, {}).get("publisher", DAILY_CONTEXT_PUBLISHER)
    )
    out["event_links"] = ""
    out["event_count"] = out["event_titles"].map(lambda t: 1 if t else 0)
    out["data_source"] = "akshare"
    out["company_name"] = company_name or ""
    return out[OUTPUT_COLUMNS]


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AKShare A-share OHLCV + macro news pool refresh.")
    parser.add_argument("symbol")
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--source", default="akshare")  # accepted but unused (CLI parity)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--years", type=float, default=2.0)  # CLI parity, unused
    parser.add_argument("--news-count", type=int, default=5000)  # CLI parity, unused
    parser.add_argument("--company-name", default="")
    parser.add_argument("--require-news", action="store_true")
    parser.add_argument("--retries", type=int, default=2)  # CLI parity, unused
    parser.add_argument("--pause", type=float, default=0.0)  # CLI parity, unused
    return parser.parse_args(argv)


def run_cli(argv: list[str]) -> int:
    try:
        args = _parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        ohlcv = fetch_ohlcv(args.symbol, args.start_date, args.end_date)
    except ImportError as exc:
        print(f"akshare import failed: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"akshare fetch failed: {exc}", file=sys.stderr)
        return 1

    if ohlcv.empty:
        print("No rows to write", file=sys.stderr)
        return 1

    _refresh_macro_news_pool_safe(args.start_date, args.end_date)

    out_df = _build_output_rows(ohlcv, args.company_name)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(out_path, index=False, encoding="utf-8")
    return 0


def main() -> int:  # pragma: no cover
    return run_cli(sys.argv[1:])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
```

- [ ] **Step 4.4: Run tests, confirm pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_akshare_source.py -v`
Expected: 7 passed.

- [ ] **Step 4.5: Commit**

```powershell
git add program/finance_scraper/akshare_source.py tests/test_akshare_source.py
git commit -m "feat: add akshare_source CLI for A-share OHLCV via akshare"
```

---

## Task 5: Wire `runner.py` to dispatch to akshare_source

**Files:**
- Modify: `program/finance_scraper/runner.py` (around lines 35-50 + lines 213-237)
- Test: `tests/test_akshare_source.py` (add 2 integration tests)

- [ ] **Step 5.1: Add failing runner integration tests**

Append to `tests/test_akshare_source.py`:

```python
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
```

- [ ] **Step 5.2: Run tests, confirm failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_akshare_source.py::test_runner_allows_akshare_source tests/test_akshare_source.py::test_runner_dispatches_to_akshare_script -v`
Expected: FAIL — first because the whitelist doesn't include akshare; second because the script path isn't swapped.

- [ ] **Step 5.3: Patch `unsupported_source_reason`**

In `program/finance_scraper/runner.py`, change the existing `unsupported_source_reason` block. Find:

```python
    if source in {"eastmoney", "tencent"} and not is_china_a_share_symbol(normalized):
```

Replace with:

```python
    if source in {"eastmoney", "tencent", "akshare"} and not is_china_a_share_symbol(normalized):
```

- [ ] **Step 5.4: Add akshare script path constant**

In `program/finance_scraper/runner.py` near `SCRAPER = PROGRAM_DIR / "finance_text_scraper.py"` (around line 27), add immediately after it:

```python
AKSHARE_SCRAPER = PROGRAM_DIR / "finance_scraper" / "akshare_source.py"
```

- [ ] **Step 5.5: Branch in `run_source`**

In `run_source`, replace the line:

```python
    cmd = [
        sys.executable,
        str(SCRAPER),
        args.symbol,
```

with:

```python
    scraper_path = AKSHARE_SCRAPER if source == "akshare" else SCRAPER
    cmd = [
        sys.executable,
        str(scraper_path),
        args.symbol,
```

Leave the rest of the command (including `--source`, `--years`, `--news-count`, etc.) untouched — `akshare_source.py` accepts them all for CLI parity.

- [ ] **Step 5.6: Re-run runner tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_akshare_source.py -v`
Expected: 9 passed.

- [ ] **Step 5.7: Run the entire suite**

Run: `.\.venv\Scripts\python.exe -m pytest tests/ -q`
Expected: `139 passed` (123 baseline + 3 ohlcv_summary + 5 macro_news + 7+2 akshare_source).

- [ ] **Step 5.8: Commit**

```powershell
git add program/finance_scraper/runner.py tests/test_akshare_source.py
git commit -m "feat: wire runner.run_source to dispatch akshare to akshare_source.py"
```

---

## Task 6: Cache + master-CSV regression tests

**Files:**
- Modify: `tests/test_ingestion_cache.py` (append)

Verify cache key is source-agnostic and master CSV dedupes across sources.

- [ ] **Step 6.1: Read existing test_ingestion_cache.py**

Read `tests/test_ingestion_cache.py` end-to-end so the new tests follow the same fixture style (this is essential — do not paste blindly).

- [ ] **Step 6.2: Append failing tests**

Append two tests using the file's existing fixture conventions. Conceptually:

```python
def test_cache_hit_skips_runner_regardless_of_sources(monkeypatch, tmp_path):
    # Seed a cache CSV for (002475, 2024-01-01, 2024-01-31) with data_source=tencent.
    # Call the cache lookup; assert runner.run_source is NOT invoked.
    ...


def test_master_csv_dedupes_across_sources(tmp_path):
    # Two raw CSVs for the same symbol+date range, one data_source=tencent and one =akshare.
    # Call build_master_csv (from src.data_ingestion.cache).
    # Assert: only one row per (symbol, date); warning lists the dropped source.
    ...
```

Substitute the actual fixture/import patterns from the file you read in Step 6.1. If `build_master_csv` already handles dedupe naturally, the second test only needs to verify behavior — no new implementation required. If it does NOT dedupe across sources, document the gap as a follow-up (do NOT modify cache.py in this plan).

- [ ] **Step 6.3: Run cache tests**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ingestion_cache.py -v`
Expected: all pass. If the dedupe test reveals a gap, leave it `@pytest.mark.xfail(reason="cache.py dedupe across sources — follow-up")` and continue.

- [ ] **Step 6.4: Run the entire suite**

Run: `.\.venv\Scripts\python.exe -m pytest tests/ -q`
Expected: `141 passed` (or 140 passed + 1 xfailed if the dedupe gap exists).

- [ ] **Step 6.5: Commit**

```powershell
git add tests/test_ingestion_cache.py
git commit -m "test: cache key is source-agnostic; master CSV dedupes across sources"
```

---

## Task 7: Manual smoke test + handoff update

**Files:**
- Manual command + `outputs/system/akshare_vs_tencent_002475_q1_2024.csv`
- Update: `handoff.md`

This is **not** automated. Run it once, eyeball the diff, then document.

- [ ] **Step 7.1: Run akshare ingest end-to-end**

```powershell
.\.venv\Scripts\python.exe -m src.cli ingest --symbol 002475 --sources akshare --start 2024-01-01 --end 2024-03-31
```

Expected: a fresh CSV appears under `outputs/stocks/002475/data/` with `data_source=akshare`. If the ingest reuses cache (it will if a tencent CSV is already present), force a refetch by deleting/renaming the existing tencent CSV first, OR add `--no-reuse-cache` if the CLI exposes it.

- [ ] **Step 7.2: Diff close/volume against the existing tencent baseline**

Create a quick comparison script (one-off; not committed) that loads both CSVs and reports:
- Days where `|akshare.close - tencent.close| / tencent.close > 0.5%`
- Days where `|akshare.volume - tencent.volume| / tencent.volume > 5%`

Write the comparison to `outputs/system/akshare_vs_tencent_002475_q1_2024.csv`.

**Acceptance:**
- close discrepancy on > 0.5% bar appears on < 2% of trading days.
- volume discrepancy on > 5% bar appears on < 5% of trading days.

If volume diff is much larger than 5%, the `×100` units conversion is wrong — revisit `akshare_source.fetch_ohlcv` and the spec's §risk #2.

- [ ] **Step 7.3: Verify macro_news_pool produced shards**

Check: `outputs/system/macro_news/` contains at least one `cctv_YYYYMM.csv` and `baidu_snapshot.csv`. Run a sanity load:

```powershell
.\.venv\Scripts\python.exe -c "from src.data_ingestion.macro_news_pool import load_macro_news; print(load_macro_news('2024-01-01','2024-03-31').head())"
```

Expected: a non-empty DataFrame with `date, source, title, content, url` columns.

- [ ] **Step 7.4: Verify runner diagnostic includes akshare**

Check the most recent diagnostic JSON under `outputs/stocks/002475/reports/` (filename pattern `*_scraper_diagnostics.json`). It should list `"akshare"` as an attempted source.

- [ ] **Step 7.5: Update handoff.md**

In `handoff.md`, move the AKShare line from "下次会话主任务" to a "本次会话完成" entry. Note that the v1 macro-news pool is built but **not yet wired into peer NLP** (that is the next session's scope).

- [ ] **Step 7.6: Commit**

```powershell
git add handoff.md outputs/system/akshare_vs_tencent_002475_q1_2024.csv
git commit -m "docs: update handoff for AKShare v1 landing + manual smoke results"
```

---

## Self-review notes

- **Spec coverage:** Task 1 = `requirements.txt`. Task 2 = `ohlcv_summary` extraction (spec §"新增文件" item 3 + §risk #3). Task 3 = `macro_news_pool.py` + tests (spec §"新增文件" item 2 + §"宏观新闻" + §"异常路径"). Task 4 = `akshare_source.py` + tests (spec §"新增文件" item 1 + §"AKShare API 契约" + §"异常路径"). Task 5 = `runner.py` wiring (spec §"修改文件" item 1). Task 6 = `test_ingestion_cache.py` (spec §"改动的现有测试"). Task 7 = manual verification (spec §"手动验证" + §"验收").
- **Placeholders:** none — every step has either runnable code, a runnable command, or an explicit "read the file then mirror its style" instruction with concrete acceptance.
- **Type/name consistency:** `generate_ohlcv_summary_events` and `DAILY_CONTEXT_PUBLISHER` are defined in Task 2 and used in Task 4. `_call_stock_zh_a_hist`, `_refresh_macro_news_pool_safe`, `normalize_symbol`, `fetch_ohlcv`, `run_cli` are defined and used consistently across Task 4 tests + implementation. `AKSHARE_SCRAPER` constant added in Task 5.4 is used in Task 5.5.
- **Open question carried from spec:** volume unit conversion (×100). Confirmed during Task 7.2; the plan tolerates this by surfacing it as an acceptance gate rather than blocking on it during TDD.
