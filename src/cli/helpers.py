"""Helpers shared by CLI subcommands and the legacy main.py."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.config.settings import PROJECT_ROOT
from src.storage.database import (
    initialize_database,
    save_experiment_metrics,
    save_nlp_signals,
    save_trading_logs,
)


def parse_symbol_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [normalize_symbol(part) for part in str(value).replace("\n", ",").split(",") if part.strip()]


def normalize_symbol(symbol: str) -> str:
    extracted = pd.Series([str(symbol)]).str.extract(r"(\d{6})", expand=False).iloc[0]
    return str(extracted) if pd.notna(extracted) else str(symbol).strip()


def company_from_config(symbol: str) -> str:
    mapping_path = PROJECT_ROOT / "config" / "stock_sector_mapping.csv"
    if mapping_path.exists():
        try:
            mapping = pd.read_csv(mapping_path, dtype=str)
            row = mapping[mapping["symbol"].astype(str) == normalize_symbol(symbol)]
            if not row.empty:
                return str(row["company_name"].iloc[0])
        except Exception:
            pass
    alias_path = PROJECT_ROOT / "config" / "stock_aliases.json"
    if alias_path.exists():
        try:
            aliases = json.loads(alias_path.read_text(encoding="utf-8"))
            return str(aliases.get(normalize_symbol(symbol), symbol))
        except Exception:
            pass
    return normalize_symbol(symbol)


def persist_peer_outputs_to_sqlite(
    symbol: str, peer_outputs: dict[str, object] | None, sqlite_path: Path
) -> None:
    if not peer_outputs:
        return
    initialize_database(sqlite_path)
    daily = peer_outputs.get("daily_sentiment")
    if isinstance(daily, pd.DataFrame):
        save_nlp_signals(daily, sqlite_path, source="peer_nlp_daily_sentiment")
    logs = peer_outputs.get("peer_nlp_trading_logs")
    if isinstance(logs, pd.DataFrame):
        save_trading_logs(logs, sqlite_path)
    metrics = peer_outputs.get("peer_nlp_metrics")
    if isinstance(metrics, pd.DataFrame):
        save_experiment_metrics(metrics, sqlite_path, ticker=symbol, source="peer_nlp_ablation_metrics")


def persist_market_impact_outputs_to_sqlite(
    symbol: str, market_impact_outputs: dict[str, object] | None, sqlite_path: Path
) -> None:
    if not market_impact_outputs:
        return
    initialize_database(sqlite_path)
    daily = market_impact_outputs.get("daily_signal")
    if isinstance(daily, pd.DataFrame):
        save_nlp_signals(daily, sqlite_path, source="peer_market_impact_daily_signal")
    logs = market_impact_outputs.get("market_impact_trading_logs")
    if isinstance(logs, pd.DataFrame):
        save_trading_logs(logs, sqlite_path)
    metrics = market_impact_outputs.get("market_impact_metrics")
    if isinstance(metrics, pd.DataFrame):
        save_experiment_metrics(metrics, sqlite_path, ticker=symbol, source="market_impact_ablation_metrics")
