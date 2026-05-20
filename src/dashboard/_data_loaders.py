"""Read-only loaders for dashboard pages. All outputs are produced elsewhere;
this module only consumes them with mtime-based caching."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src.config.settings import PROJECT_ROOT

LOGGER = logging.getLogger(__name__)

OUTPUTS_ROOT: Path = PROJECT_ROOT / "outputs"

# In-memory cache for the (relatively expensive) outputs-tree scan.
# Keyed by (limit, outputs_root_path, stocks_dir_mtime) so each tmp_path in
# tests gets its own entry and stale results auto-invalidate when files change.
_RECENT_RUNS_CACHE: dict[tuple, list[dict]] = {}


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


def _coerce_int(value: Any) -> Optional[int]:
    n = _coerce_numeric(value)
    return int(n) if n is not None else None


def load_effect_summary(symbol: str) -> Optional[dict]:
    """Load the peer-NLP effect summary row for `symbol`. Returns dict or None.

    Returns a flat dict with keys:
      target_symbol, target_company_name,
      sector_effect_label, marketwide_effect_label,
      sector_equity_effect, marketwide_equity_effect,   (cumulative_return, fraction)
      sector_sharpe_effect, marketwide_sharpe_effect,
      sector_mdd_effect, marketwide_mdd_effect,
      sentiment_coverage,
      sector_peer_count, marketwide_peer_count,
      sector_news_count, marketwide_news_count,
      reliability_status
    """
    path = _stock_dir(symbol) / "results" / "peer_nlp_effect_summary.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, dtype=str)
    except Exception as exc:
        LOGGER.warning("Failed to read effect summary for %s: %s", symbol, exc)
        return None
    if df.empty:
        return None
    row = df.iloc[0].to_dict()

    def _str(key: str) -> Optional[str]:
        v = row.get(key)
        if v is None or (isinstance(v, float) and pd.isna(v)) or v == "nan":
            return None
        return str(v).strip()

    def _num(key: str) -> Optional[float]:
        return _coerce_numeric(row.get(key))

    def _int(key: str) -> Optional[int]:
        return _coerce_int(row.get(key))

    return {
        "target_symbol": _str("target_symbol"),
        "target_company_name": _str("target_company_name"),
        "sector_effect_label": _str("sector_effect_label"),
        "marketwide_effect_label": _str("marketwide_effect_label"),
        "sector_equity_effect": _num("sector_cumulative_return_effect"),
        "marketwide_equity_effect": _num("marketwide_cumulative_return_effect"),
        "sector_sharpe_effect": _num("sector_sharpe_effect"),
        "marketwide_sharpe_effect": _num("marketwide_sharpe_effect"),
        "sector_mdd_effect": _num("sector_mdd_effect"),
        "marketwide_mdd_effect": _num("marketwide_mdd_effect"),
        "sentiment_coverage": _num("target_sentiment_coverage"),
        "sector_peer_count": _int("sector_peer_stock_count"),
        "marketwide_peer_count": _int("marketwide_peer_stock_count"),
        "sector_news_count": _int("sector_training_news_count"),
        "marketwide_news_count": _int("marketwide_training_news_count"),
        "reliability_status": _str("reliability_status"),
    }


def load_audit(symbol: str) -> Optional[dict]:
    """Load peer-NLP integrity check CSV for `symbol`.

    Returns:
      {
        "checks_total": int,
        "checks_passed": int,
        "status": str,
        "items": [{"name": str, "passed": bool, "detail": str}, ...]
      }
    """
    path = _stock_dir(symbol) / "reports" / "peer_nlp_integrity_check.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, dtype=str)
    except Exception as exc:
        LOGGER.warning("Failed to read audit for %s: %s", symbol, exc)
        return None
    if df.empty:
        return None

    items = []
    for _, r in df.iterrows():
        passed_raw = str(r.get("passed", "False")).strip()
        passed_bool = passed_raw.lower() == "true"
        items.append({
            "name": str(r.get("check", "")).strip(),
            "passed": passed_bool,
            "detail": str(r.get("evidence", "")).strip(),
        })

    checks_passed = sum(1 for it in items if it["passed"])
    # final_status is same across all rows; take from first row
    status = str(df.iloc[0].get("final_status", "")).strip() if not df.empty else ""

    return {
        "checks_total": len(items),
        "checks_passed": checks_passed,
        "status": status,
        "items": items,
    }


def load_portfolio_curves(symbol: str) -> Optional[pd.DataFrame]:
    """Load portfolio curves in long format and pivot to wide.

    Returns DataFrame with columns: date, buy_and_hold, dqn_without_nlp,
    dqn_with_sector_peer_nlp, dqn_with_marketwide_peer_nlp.
    Values = mean(portfolio_value) across seeds for each (date, experiment).
    Sorted by date.
    """
    path = _stock_dir(symbol) / "results" / "peer_nlp_portfolio_curves.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        LOGGER.warning("Failed to read portfolio curves for %s: %s", symbol, exc)
        return None
    if df.empty:
        return None

    required = {"date", "portfolio_value", "experiment"}
    if not required.issubset(df.columns):
        LOGGER.warning("portfolio_curves for %s missing required columns", symbol)
        return None

    df["portfolio_value"] = pd.to_numeric(df["portfolio_value"], errors="coerce")
    pivot = (
        df.groupby(["date", "experiment"])["portfolio_value"]
        .mean()
        .reset_index()
        .pivot(index="date", columns="experiment", values="portfolio_value")
        .reset_index()
    )
    pivot.columns.name = None
    pivot = pivot.sort_values("date").reset_index(drop=True)
    return pivot


def load_trading_log(symbol: str, variant: str = "sector") -> Optional[pd.DataFrame]:
    """Load trading log CSV and filter to one canonical (seed, episode) trace.

    variant:
      "sector"    -> dqn_with_sector_peer_nlp_trading_log.csv
      "marketwide"-> dqn_with_marketwide_peer_nlp_trading_log.csv
      "baseline"  -> dqn_without_nlp_trading_log.csv
      "with_nlp"  -> alias for "sector" (back-compat)

    Canonical trace: smallest seed, highest episode number for that seed.
    Returns DataFrame sorted by date, or None if file missing/empty.
    """
    _variant_map = {
        "sector": "dqn_with_sector_peer_nlp_trading_log.csv",
        "with_nlp": "dqn_with_sector_peer_nlp_trading_log.csv",  # back-compat
        "marketwide": "dqn_with_marketwide_peer_nlp_trading_log.csv",
        "baseline": "dqn_without_nlp_trading_log.csv",
    }
    filename = _variant_map.get(variant)
    if filename is None:
        LOGGER.warning("Unknown trading log variant: %s", variant)
        return None

    path = _stock_dir(symbol) / "results" / filename
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        LOGGER.warning("Failed to read trading log for %s/%s: %s", symbol, variant, exc)
        return None
    if df.empty:
        return None

    # Filter to canonical trace: smallest seed, highest episode for that seed
    if "seed" in df.columns and "episode" in df.columns:
        df["seed"] = pd.to_numeric(df["seed"], errors="coerce")
        df["episode"] = pd.to_numeric(df["episode"], errors="coerce")
        df = df.dropna(subset=["seed", "episode"])
        if not df.empty:
            min_seed = df["seed"].min()
            seed_rows = df[df["seed"] == min_seed]
            max_ep = seed_rows["episode"].max()
            df = seed_rows[seed_rows["episode"] == max_ep].copy()

    if "date" in df.columns:
        df = df.sort_values("date").reset_index(drop=True)

    return df if not df.empty else None


def load_cross_stock_summary() -> pd.DataFrame:
    """Load cross-stock peer NLP summary. Returns empty DF if missing."""
    path = OUTPUTS_ROOT / "system" / "peer_nlp_cross_stock_summary.csv"
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype={"symbol": str})
    except Exception as exc:
        LOGGER.warning("Failed to read cross-stock summary: %s", exc)
        return pd.DataFrame()


def discover_recent_runs(limit: int = 10) -> list[dict]:
    """Scan outputs/stocks/*/data/*_diagnostic*.json, return newest-first list.

    Each item: {symbol, mtime, successful_source, final_equity, checks_passed,
                checks_total, status}.

    Memoized in-process by (limit, OUTPUTS_ROOT, stocks_dir_mtime) — fresh
    invocations after a new ingest run automatically miss the cache because
    creating files in stocks/<sym>/data/ bumps the parent dir mtime.
    """
    root = OUTPUTS_ROOT / "stocks"
    cache_key = (limit, str(OUTPUTS_ROOT), path_mtime(root))
    if cache_key in _RECENT_RUNS_CACHE:
        return _RECENT_RUNS_CACHE[cache_key]

    if not root.exists():
        _RECENT_RUNS_CACHE[cache_key] = []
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
            "final_equity": summary.get("sector_equity_effect"),
            "checks_passed": audit.get("checks_passed"),
            "checks_total": audit.get("checks_total"),
            "status": audit.get("status"),
        })

    _RECENT_RUNS_CACHE[cache_key] = results
    return results
