"""Legacy CLI entry point.

The pipeline logic has moved to `src/cli/`. This module remains for backward
compatibility — re-exports `run_pipeline_for_symbol` and `run_peer_cross_analysis`
(imported by `src/dashboard/peer_nlp_dashboard.py` and `src/evaluation/feasibility_audit.py`),
and keeps the argparse-based `python main.py [flags]` interface working.

New code should prefer the typer subcommand CLI:
    python -m src.cli --help
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from src.cli.dashboard import run_dashboard, run_peer_dashboard
from src.cli.helpers import (
    company_from_config as _company_from_config,
    normalize_symbol as _normalize_symbol,
    parse_symbol_list as _parse_symbol_list,
    persist_market_impact_outputs_to_sqlite as _persist_market_impact_outputs_to_sqlite,
    persist_peer_outputs_to_sqlite as _persist_peer_outputs_to_sqlite,
)
from src.cli.pipeline import run_peer_cross_analysis, run_pipeline_for_symbol
from src.config.settings import settings
from src.evaluation.feasibility_audit import run_feasibility_audit
from src.evaluation.sector_peer_bootstrap import ensure_sector_peer_data

LOGGER = logging.getLogger(__name__)

__all__ = [
    "main",
    "parse_args",
    "run_pipeline_for_symbol",
    "run_peer_cross_analysis",
    "run_dashboard",
    "run_peer_dashboard",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NLP-driven reinforcement learning trading platform.")
    parser.add_argument("--mode", choices=["all", "ingest", "ablation", "dashboard"], default=None, help="Backward-compatible shortcut mode.")
    parser.add_argument("--symbol", default=settings.default_symbol)
    parser.add_argument("--company-name", default="")
    parser.add_argument("--start-date", default=settings.default_start_date)
    parser.add_argument("--end-date", default=settings.default_end_date)
    parser.add_argument("--sources", default="tencent")
    parser.add_argument("--news-count", type=int, default=5000)
    parser.add_argument("--run-ingestion", action="store_true")
    parser.add_argument("--run-nlp", action="store_true")
    parser.add_argument("--run-rl", action="store_true")
    parser.add_argument("--run-ablation", action="store_true")
    parser.add_argument("--skip-peer-nlp-experiment", action="store_true")
    parser.add_argument("--run-legacy-stock-level-nlp", action="store_true")
    parser.add_argument("--allow-fetch-missing-sector-peers", action="store_true")
    parser.add_argument("--supplement-sector-peers", action="store_true")
    parser.add_argument("--supplement-sector-peers-only", action="store_true")
    parser.add_argument("--run-peer-cross-analysis", action="store_true")
    parser.add_argument("--skip-high-density-ablation", action="store_true")
    parser.add_argument("--episodes", type=int, default=200)
    parser.add_argument("--initial-cash", type=float, default=settings.default_initial_cash)
    parser.add_argument("--use-sqlite", action="store_true")
    parser.add_argument("--reuse-existing-csv", action="store_true", default=True)
    parser.add_argument("--require-news", action="store_true")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--peer-dashboard", action="store_true")
    parser.add_argument("--run-market-impact-nlp", action="store_true")
    parser.add_argument("--market-impact-horizon-days", type=int, default=3)
    parser.add_argument("--market-impact-pos-threshold", type=float, default=0.015)
    parser.add_argument("--market-impact-neg-threshold", type=float, default=-0.015)
    parser.add_argument("--run-feasibility-audit", action="store_true")
    parser.add_argument("--audit-mode", choices=["dry_run", "full_run"], default="dry_run")
    parser.add_argument("--allow-fetch-missing-data", action="store_true")
    parser.add_argument("--audit-years", type=int, default=5)
    parser.add_argument("--symbols", default="")
    parser.add_argument("--use-typer", action="store_true", help="Dispatch to the new typer CLI (src.cli.app).")
    return parser.parse_args()


def main() -> int:
    if "--use-typer" in sys.argv or (len(sys.argv) > 1 and sys.argv[1] in _TYPER_SUBCOMMANDS):
        sys.argv = [arg for arg in sys.argv if arg != "--use-typer"]
        from src.cli.app import main as typer_main

        return typer_main()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parse_args()
    _apply_legacy_mode(args)

    if args.peer_dashboard:
        return run_peer_dashboard()
    if args.dashboard:
        return run_dashboard()

    if args.run_feasibility_audit:
        symbols = args.symbols if args.symbols else (args.symbol if "--symbol" in sys.argv else None)
        audit_start_date = args.start_date if "--start-date" in sys.argv else None
        audit_end_date = args.end_date if "--end-date" in sys.argv else None
        outputs = run_feasibility_audit(
            symbols=symbols,
            start_date=audit_start_date,
            end_date=audit_end_date,
            years=args.audit_years,
            mode=args.audit_mode,
            allow_fetch_missing_data=args.allow_fetch_missing_data,
            sources=args.sources,
            news_count=args.news_count,
            episodes=args.episodes,
        )
        summary = outputs["summary"]
        LOGGER.info("Feasibility audit status: %s", outputs["cross_stock_status"])
        if not summary.empty:
            print(summary.to_string(index=False))
        print(f"Audit outputs saved under: {Path(outputs['paths']['feasibility_audit_csv']).parent}")
        return 0

    symbol_list = _parse_symbol_list(args.symbols) or [_normalize_symbol(args.symbol)]
    if args.supplement_sector_peers_only:
        outputs = ensure_sector_peer_data(
            target_symbols=symbol_list,
            start_date=args.start_date,
            end_date=args.end_date,
            sources=args.sources,
            news_count=args.news_count,
            allow_fetch=True,
        )
        print(outputs["readiness"].to_string(index=False) if not outputs["readiness"].empty else "No sector readiness rows.")
        return 0

    if args.run_peer_cross_analysis:
        run_peer_cross_analysis(
            symbols=symbol_list,
            start_date=args.start_date,
            end_date=args.end_date,
            sources=args.sources,
            news_count=args.news_count,
            episodes=args.episodes,
            initial_cash=args.initial_cash,
            run_ingestion_flag=args.run_ingestion,
            reuse_existing_csv=args.reuse_existing_csv,
            require_news=args.require_news,
            use_sqlite=args.use_sqlite,
            supplement_sector_peers=args.supplement_sector_peers,
            allow_fetch_missing_sector_peers=args.allow_fetch_missing_sector_peers or args.supplement_sector_peers,
        )
        return 0

    if not any([args.run_ingestion, args.run_nlp, args.run_rl, args.run_ablation]):
        args.run_ingestion = True
        args.run_nlp = True
        args.run_ablation = True

    run_pipeline_for_symbol(
        symbol=args.symbol,
        company_name=args.company_name,
        start_date=args.start_date,
        end_date=args.end_date,
        sources=args.sources,
        news_count=args.news_count,
        run_ingestion_flag=args.run_ingestion,
        run_nlp_flag=args.run_nlp,
        run_rl_flag=args.run_rl,
        run_ablation_flag=args.run_ablation,
        episodes=args.episodes,
        initial_cash=args.initial_cash,
        use_sqlite=args.use_sqlite,
        reuse_existing_csv=args.reuse_existing_csv,
        require_news=args.require_news,
        build_cross_stock_outputs=True,
        run_high_density_ablation=not args.skip_high_density_ablation,
        run_peer_nlp_experiment=not args.skip_peer_nlp_experiment,
        run_legacy_stock_level_nlp=args.run_legacy_stock_level_nlp,
        allow_fetch_missing_sector_peers=args.allow_fetch_missing_sector_peers,
        run_market_impact_nlp=args.run_market_impact_nlp,
        market_impact_horizon_days=args.market_impact_horizon_days,
        market_impact_pos_threshold=args.market_impact_pos_threshold,
        market_impact_neg_threshold=args.market_impact_neg_threshold,
    )

    return 0


def _apply_legacy_mode(args: argparse.Namespace) -> None:
    if args.mode == "dashboard":
        args.dashboard = True
    elif args.mode == "ingest":
        args.run_ingestion = True
    elif args.mode == "ablation":
        args.run_nlp = True
        args.run_ablation = True
    elif args.mode == "all":
        args.run_ingestion = True
        args.run_nlp = True
        args.run_ablation = True


_TYPER_SUBCOMMANDS = {
    "all", "ingest", "train-nlp", "train-rl", "evaluate",
    "peer-cross", "supplement-peers", "feasibility-audit", "dashboard",
}


if __name__ == "__main__":
    raise SystemExit(main())
