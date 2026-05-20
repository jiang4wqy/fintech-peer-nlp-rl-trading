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
        start_date=start_yyyymmdd, end_date=end_yyyymmdd, adjust="qfq",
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
