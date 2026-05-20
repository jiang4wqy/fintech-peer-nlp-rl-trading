"""Pipeline orchestration extracted from main.py.

Contains `run_pipeline_for_symbol` and `run_peer_cross_analysis`. These are
imported by `src/dashboard/peer_nlp_dashboard.py` and `src/evaluation/feasibility_audit.py`.
"""

from __future__ import annotations

import inspect
import logging
from pathlib import Path
from typing import Callable

import pandas as pd

from src.cli.helpers import (
    company_from_config,
    normalize_symbol,
    persist_market_impact_outputs_to_sqlite,
    persist_peer_outputs_to_sqlite,
)
from src.config.paths import database_path, ensure_stock_dirs, stock_reports_dir, stock_results_dir
from src.data_ingestion.cache import resolve_cached_csv
from src.data_ingestion.ingestion import IngestionConfig, default_output_csv, run_ingestion
from src.evaluation.ablation import run_ablation_study, run_coverage_controlled_ablation_study
from src.evaluation.cross_stock import build_cross_stock_summary
from src.evaluation.diagnostics import build_run_diagnostics
from src.evaluation.information_density import generate_information_density_outputs
from src.evaluation.market_impact_ablation import (
    build_market_impact_cross_stock_summary,
    run_market_impact_official_experiment,
)
from src.evaluation.peer_nlp_ablation import (
    build_peer_nlp_cross_stock_summary,
    run_peer_nlp_official_experiment,
    write_peer_nlp_integrity_report,
)
from src.evaluation.sector_peer_bootstrap import ensure_sector_peer_data
from src.evaluation.signals import signal_diagnostics
from src.evaluation.walk_forward import walk_forward_summary
from src.features.money_flow import compute_daily_net_flow
from src.features.technical_indicators import add_trading_features
from src.nlp.aggregate_sentiment import run_nlp_pipeline
from src.reporting.artifacts import generate_report_artifacts
from src.storage.database import initialize_database, save_sentiment_data, save_trading_logs

LOGGER = logging.getLogger(__name__)


def run_peer_cross_analysis(
    *,
    symbols: list[str],
    start_date: str,
    end_date: str,
    sources: str = "tencent",
    news_count: int = 5000,
    episodes: int = 200,
    initial_cash: float = 1000000.0,
    run_ingestion_flag: bool = True,
    reuse_existing_csv: bool = True,
    require_news: bool = False,
    use_sqlite: bool = False,
    supplement_sector_peers: bool = False,
    allow_fetch_missing_sector_peers: bool = False,
    status_callback: Callable[[str, str], None] | None = None,
) -> dict[str, object]:
    """Run the official held-out peer NLP workflow as a cross-stock experiment."""

    targets = [normalize_symbol(symbol) for symbol in symbols if str(symbol).strip()]
    if supplement_sector_peers:
        ensure_sector_peer_data(
            target_symbols=targets,
            start_date=start_date,
            end_date=end_date,
            sources=sources,
            news_count=news_count,
            allow_fetch=True,
            status_callback=status_callback,
        )

    completed: list[str] = []
    failures: list[dict[str, str]] = []
    for symbol in targets:
        try:
            company = company_from_config(symbol)
            run_pipeline_for_symbol(
                symbol=symbol,
                company_name=company,
                start_date=start_date,
                end_date=end_date,
                sources=sources,
                news_count=news_count,
                run_ingestion_flag=run_ingestion_flag,
                run_nlp_flag=True,
                run_rl_flag=True,
                run_ablation_flag=True,
                episodes=episodes,
                initial_cash=initial_cash,
                use_sqlite=use_sqlite,
                reuse_existing_csv=reuse_existing_csv,
                require_news=require_news,
                build_cross_stock_outputs=False,
                status_callback=status_callback,
                run_high_density_ablation=False,
                run_peer_nlp_experiment=True,
                run_legacy_stock_level_nlp=False,
                allow_fetch_missing_sector_peers=allow_fetch_missing_sector_peers,
            )
            completed.append(symbol)
        except Exception as exc:
            failures.append({"symbol": symbol, "error": str(exc)})
            LOGGER.exception("Peer cross target failed: %s", symbol)

    cross = build_peer_nlp_cross_stock_summary(selected_symbols=completed)
    integrity = write_peer_nlp_integrity_report(selected_symbols=completed)
    return {"completed_symbols": completed, "failures": failures, "cross": cross, "integrity": integrity}


def run_pipeline_for_symbol(
    symbol: str,
    company_name: str,
    start_date: str,
    end_date: str,
    sources: str = "tencent",
    news_count: int = 5000,
    run_ingestion_flag: bool = True,
    run_nlp_flag: bool = True,
    run_rl_flag: bool = False,
    run_ablation_flag: bool = True,
    episodes: int = 200,
    initial_cash: float = 1000000.0,
    use_sqlite: bool = False,
    reuse_existing_csv: bool = True,
    require_news: bool = False,
    build_cross_stock_outputs: bool = False,
    status_callback: Callable[[str, str], None] | None = None,
    run_high_density_ablation: bool = True,
    run_peer_nlp_experiment: bool = True,
    run_legacy_stock_level_nlp: bool = False,
    allow_fetch_missing_sector_peers: bool = False,
    include_marketwide_peer: bool = True,
    run_market_impact_nlp: bool = False,
    market_impact_horizon_days: int = 3,
    market_impact_pos_threshold: float = 0.015,
    market_impact_neg_threshold: float = -0.015,
) -> dict[str, object]:
    """Run the end-to-end workflow for one symbol and return output metadata."""

    def emit(stage: str, message: str) -> None:
        LOGGER.info("[%s] %s", stage, message)
        if status_callback is not None:
            status_callback(stage, message)

    ensure_stock_dirs(symbol)
    input_csv = default_output_csv(symbol, start_date, end_date)
    sqlite_path = database_path()

    if run_ingestion_flag:
        emit(
            "ingestion",
            f"Preparing held-out target market/news data for {symbol} from {start_date} to {end_date}; target news remains excluded from peer NLP training.",
        )
        input_csv = run_ingestion(
            IngestionConfig(
                symbol=symbol,
                company_name=company_name,
                start_date=start_date,
                end_date=end_date,
                sources=sources,
                news_count=news_count,
                reuse_existing_csv=reuse_existing_csv,
                require_news=require_news,
                use_sqlite=use_sqlite,
                sqlite_path=sqlite_path,
            )
        )
    elif not input_csv.exists():
        emit("cache", f"Trying to resolve {symbol} from local cache only.")
        cached = resolve_cached_csv(symbol, start_date, end_date, output_csv=input_csv)
        if cached is None:
            raise FileNotFoundError(
                f"Input CSV does not exist and no cached master covers the range: {input_csv}. "
                "Run with --run-ingestion or choose a date range already present in the stock output cache."
            )
        input_csv = cached.path
        LOGGER.info("Resolved requested range from cached data via %s: %s", cached.source, input_csv)
        emit("cache", f"Resolved {symbol} from cached data via {cached.source}.")

    reports_dir = stock_reports_dir(symbol)
    results_dir = stock_results_dir(symbol)
    reports_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    nlp_outputs = None
    peer_outputs: dict[str, object] | None = None
    market_impact_outputs: dict[str, object] | None = None
    raw_data = pd.read_csv(input_csv)
    raw_data["date"] = pd.to_datetime(raw_data["date"])
    daily_net_flow = pd.DataFrame()
    signal_diag = pd.DataFrame()
    ablation_outputs: dict[str, object] | None = None
    diagnostics = pd.DataFrame()
    walk_forward = pd.DataFrame()
    if run_nlp_flag or run_rl_flag or run_ablation_flag:
        if run_peer_nlp_experiment:
            emit("peer_nlp", f"Running official peer-sector NLP transfer experiment for {symbol}.")
            peer_kwargs = {
                "input_csv": input_csv,
                "symbol": symbol,
                "company_name": company_name,
                "start_date": start_date,
                "end_date": end_date,
                "sources": sources,
                "news_count": max(news_count, 100000),
                "episodes": episodes,
                "initial_cash": initial_cash,
                "allow_fetch_missing_sector_peers": allow_fetch_missing_sector_peers,
                "include_marketwide_peer": include_marketwide_peer,
            }
            if "status_callback" in inspect.signature(run_peer_nlp_official_experiment).parameters:
                peer_kwargs["status_callback"] = status_callback
            peer_outputs = run_peer_nlp_official_experiment(**peer_kwargs)
            peer_daily = peer_outputs.get("daily_sentiment", pd.DataFrame())
            if isinstance(peer_daily, pd.DataFrame) and not peer_daily.empty:
                official_signal = peer_daily.copy()
                official_signal["sentiment_score"] = pd.to_numeric(
                    official_signal.get("marketwide_sentiment_score", official_signal.get("sector_sentiment_score", 0)),
                    errors="coerce",
                ).fillna(0.0)
                official_signal["news_count"] = pd.to_numeric(
                    official_signal.get("target_news_count", 0), errors="coerce"
                ).fillna(0).astype(int)
                official_signal["sentiment_method"] = official_signal.get(
                    "marketwide_sentiment_method",
                    pd.Series(["peer_nlp_transfer"] * len(official_signal), index=official_signal.index),
                )
                official_signal["alignment_rule"] = official_signal.get(
                    "alignment_rule",
                    pd.Series(
                        ["target_news_to_next_trading_day_no_intraday_timestamp"] * len(official_signal),
                        index=official_signal.index,
                    ),
                )
                nlp_outputs = {
                    "daily_sentiment": official_signal,
                    "daily_sentiment_csv": peer_outputs.get("peer_nlp_daily_sentiment_csv"),
                    "nlp_evaluation": pd.DataFrame(
                        [
                            {
                                "method": "peer_nlp_transfer",
                                "status": "official_current_experiment",
                                "sector_method": peer_daily.get("sector_sentiment_method", pd.Series([""])).iloc[0],
                                "marketwide_method": peer_daily.get("marketwide_sentiment_method", pd.Series([""])).iloc[0],
                            }
                        ]
                    ),
                }
            emit("peer_nlp", f"Saved official peer NLP outputs for {symbol}.")
            if use_sqlite:
                persist_peer_outputs_to_sqlite(symbol, peer_outputs, sqlite_path)
        if run_market_impact_nlp:
            emit("market_impact_nlp", f"Running peer market-impact NLP add-on groups for {symbol}.")
            market_impact_outputs = run_market_impact_official_experiment(
                input_csv=input_csv,
                symbol=symbol,
                company_name=company_name,
                start_date=start_date,
                end_date=end_date,
                sources=sources,
                news_count=max(news_count, 100000),
                episodes=episodes,
                initial_cash=initial_cash,
                allow_fetch_missing_sector_peers=allow_fetch_missing_sector_peers,
                include_marketwide_peer=include_marketwide_peer,
                horizon_days=market_impact_horizon_days,
                positive_threshold=market_impact_pos_threshold,
                negative_threshold=market_impact_neg_threshold,
                status_callback=status_callback,
            )
            emit("market_impact_nlp", f"Saved market-impact NLP outputs for {symbol}.")
            if use_sqlite:
                persist_market_impact_outputs_to_sqlite(symbol, market_impact_outputs, sqlite_path)
        if run_legacy_stock_level_nlp or not run_peer_nlp_experiment:
            emit("legacy_nlp", f"Running deprecated stock-level NLP pipeline for {symbol} as legacy robustness output.")
            nlp_outputs = run_nlp_pipeline(
                input_csv=input_csv,
                reports_dir=reports_dir,
                symbol=symbol,
                company_name=company_name,
                start_date=start_date,
                end_date=end_date,
                sources=sources,
                news_count=news_count,
            )
            if use_sqlite:
                initialize_database(sqlite_path)
                save_sentiment_data(nlp_outputs["daily_sentiment"], sqlite_path)
        daily_net_flow = compute_daily_net_flow(raw_data)
        daily_net_flow.to_csv(reports_dir / f"{input_csv.stem}_daily_net_flow.csv", index=False, encoding="utf-8-sig")
        signal_frame = nlp_outputs["daily_sentiment"] if nlp_outputs else pd.DataFrame()
        signal_diag = signal_diagnostics(raw_data, signal_frame, daily_net_flow)
        signal_diag.to_csv(reports_dir / f"{input_csv.stem}_signal_diagnostics.csv", index=False, encoding="utf-8-sig")
        emit("signals", f"Saved signal diagnostics and daily net-flow series for {symbol}.")

    if (run_rl_flag or run_ablation_flag) and (run_legacy_stock_level_nlp or not run_peer_nlp_experiment):
        emit("rl", f"Running RL training/evaluation and ablation for {symbol}.")
        if nlp_outputs is None:
            sentiment_csv = reports_dir / f"{input_csv.stem}_daily_sentiment.csv"
            if not sentiment_csv.exists():
                raise FileNotFoundError(f"Sentiment CSV not found: {sentiment_csv}. Run with --run-nlp first.")
        else:
            sentiment_csv = Path(nlp_outputs["daily_sentiment_csv"])

        ablation_outputs = run_ablation_study(
            input_csv=input_csv,
            sentiment_csv=sentiment_csv,
            output_dir=results_dir,
            reports_dir=reports_dir,
            episodes=episodes,
            initial_cash=initial_cash,
        )
        high_density_outputs: dict[str, object] | None = None
        if run_high_density_ablation:
            emit("high_density", f"Running coverage-controlled high-density NLP evaluation for {symbol}.")
            high_density_outputs = run_coverage_controlled_ablation_study(
                input_csv=input_csv,
                sentiment_csv=sentiment_csv,
                output_dir=results_dir,
                reports_dir=reports_dir,
                episodes=episodes,
                initial_cash=initial_cash,
            )
            emit("high_density", f"Saved high-density ablation outputs for {symbol}.")
        if use_sqlite:
            save_trading_logs(ablation_outputs["trading_logs"], sqlite_path)
        features = add_trading_features(raw_data, nlp_outputs["daily_sentiment"] if nlp_outputs else pd.DataFrame())
        walk_forward = walk_forward_summary(features, start_date, end_date)
        walk_forward.to_csv(reports_dir / f"{input_csv.stem}_walk_forward_splits.csv", index=False, encoding="utf-8-sig")
        diagnostics = build_run_diagnostics(
            raw_market=raw_data,
            feature_frame=features,
            daily_sentiment=nlp_outputs["daily_sentiment"] if nlp_outputs else pd.DataFrame(),
            signal_diagnostics_table=signal_diag,
            walk_forward_table=walk_forward,
            ablation_metrics=ablation_outputs["metrics"],
            seed_metrics=ablation_outputs["metrics_by_seed"],
            split_info=ablation_outputs["split_info"],
            leakage_diagnostics=ablation_outputs["leakage_diagnostics"],
            trading_logs=ablation_outputs["trading_logs"],
        )
        diagnostics.to_csv(reports_dir / f"{input_csv.stem}_diagnostics.csv", index=False, encoding="utf-8-sig")
        generate_report_artifacts(
            reports_dir=reports_dir,
            input_csv=input_csv,
            market_data=raw_data,
            daily_sentiment=nlp_outputs["daily_sentiment"] if nlp_outputs else pd.DataFrame(),
            nlp_evaluation=nlp_outputs["nlp_evaluation"] if nlp_outputs else pd.DataFrame(),
            state_compliance=ablation_outputs["state_compliance"],
            ablation_metrics=ablation_outputs["metrics"],
            ablation_seed_metrics=ablation_outputs["metrics_by_seed"],
            portfolio_curves=ablation_outputs["portfolio_curves"],
            trading_logs=ablation_outputs["trading_logs"],
            walk_forward_table=walk_forward,
            daily_net_flow=daily_net_flow,
            drawdown_curves=ablation_outputs["drawdown_curves"],
            signal_diagnostics_table=signal_diag,
            diagnostics_table=diagnostics,
            leakage_table=ablation_outputs["leakage_diagnostics"],
        )
        emit("report", f"Generated report artifacts for {symbol}.")
        if build_cross_stock_outputs:
            emit("cross_stock", "Refreshing cross-stock summary outputs.")
            build_cross_stock_summary()
            if run_high_density_ablation:
                generate_information_density_outputs(selected_symbols=[symbol])
    elif build_cross_stock_outputs and peer_outputs is not None:
        emit("cross_stock", "Refreshing peer NLP cross-stock summary outputs.")
        build_peer_nlp_cross_stock_summary(selected_symbols=[symbol])
        if market_impact_outputs is not None:
            build_market_impact_cross_stock_summary(selected_symbols=[symbol])
        write_peer_nlp_integrity_report(selected_symbols=[symbol])

    summary: dict[str, object] = {
        "symbol": symbol,
        "company_name": company_name,
        "input_csv": str(input_csv),
        "reports_dir": str(reports_dir),
        "results_dir": str(results_dir),
        "daily_sentiment_csv": str(reports_dir / f"{input_csv.stem}_daily_sentiment.csv"),
        "diagnostics_csv": str(reports_dir / f"{input_csv.stem}_diagnostics.csv"),
        "signal_diagnostics_csv": str(reports_dir / f"{input_csv.stem}_signal_diagnostics.csv"),
        "walk_forward_csv": str(reports_dir / f"{input_csv.stem}_walk_forward_splits.csv"),
        "report_draft_markdown": str(reports_dir / f"{input_csv.stem}_report_draft.md"),
        "ablation_metrics_csv": str(results_dir / "ablation_metrics.csv"),
        "portfolio_curves_csv": str(results_dir / "portfolio_curves.csv"),
        "high_density_ablation_metrics_csv": str(results_dir / "high_density_ablation_metrics.csv"),
        "high_density_portfolio_curves_csv": str(results_dir / "high_density_portfolio_curves.csv"),
        "official_current_experiment": (
            "peer_sentiment_plus_market_impact"
            if run_market_impact_nlp
            else "peer_sector_nlp_transfer"
            if run_peer_nlp_experiment
            else "legacy_stock_level_nlp"
        ),
        "market_impact_add_on": bool(run_market_impact_nlp),
        "dqn_group_count": 5 if run_market_impact_nlp else 3 if run_peer_nlp_experiment else 2,
        "peer_nlp_daily_sentiment_csv": str(results_dir / "peer_nlp_daily_sentiment.csv"),
        "peer_nlp_ablation_metrics_csv": str(results_dir / "peer_nlp_ablation_metrics.csv"),
        "peer_nlp_portfolio_curves_csv": str(results_dir / "peer_nlp_portfolio_curves.csv"),
        "peer_nlp_trading_logs_csv": str(results_dir / "peer_nlp_trading_logs.csv"),
        "peer_nlp_effect_summary_csv": str(results_dir / "peer_nlp_effect_summary.csv"),
        "market_impact_daily_signal_csv": str(results_dir / "peer_market_impact_daily_signal.csv"),
        "market_impact_ablation_metrics_csv": str(results_dir / "market_impact_ablation_metrics.csv"),
        "market_impact_portfolio_curves_csv": str(results_dir / "market_impact_portfolio_curves.csv"),
        "market_impact_trading_logs_csv": str(results_dir / "market_impact_trading_logs.csv"),
        "market_impact_effect_summary_csv": str(results_dir / "market_impact_effect_summary.csv"),
        "drawdown_curves_csv": str(results_dir / "drawdown_curves.csv"),
        "trading_logs_csv": str(results_dir / "trading_logs.csv"),
        "rows": int(len(raw_data)),
        "has_nlp": bool(nlp_outputs is not None),
        "has_ablation": bool(ablation_outputs is not None or peer_outputs is not None or market_impact_outputs is not None),
    }
    LOGGER.info("Pipeline completed for %s. Reports: %s Results: %s", symbol, reports_dir, results_dir)
    emit("done", f"Completed workflow for {symbol}.")
    return summary
