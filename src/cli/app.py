"""Typer-based subcommand CLI for the NLP-driven RL trading platform.

Usage:
    python -m src.cli            # show help
    python -m src.cli ingest --symbol 002475 --start 2024-01-01 --end 2026-04-30
    python -m src.cli train-nlp --symbol 002475 --start 2024-01-01 --end 2026-04-30
    python -m src.cli train-rl --symbol 002475 --start 2024-01-01 --end 2026-04-30 --episodes 50
    python -m src.cli evaluate --symbol 002475 --start 2024-01-01 --end 2026-04-30
    python -m src.cli peer-cross --symbols 002475,300750 --start 2024-01-01 --end 2026-04-30
    python -m src.cli dashboard            # main streamlit
    python -m src.cli dashboard --peer     # peer NLP dashboard
    python -m src.cli feasibility-audit --mode dry_run --years 5

Backward compatibility: `python main.py [legacy flags]` still works.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import typer

from src.cli.dashboard import run_dashboard, run_explainer_dashboard, run_peer_dashboard
from src.cli.helpers import normalize_symbol, parse_symbol_list
from src.cli.pipeline import run_peer_cross_analysis, run_pipeline_for_symbol
from src.config.settings import settings
from src.evaluation.feasibility_audit import run_feasibility_audit
from src.evaluation.sector_peer_bootstrap import ensure_sector_peer_data

LOGGER = logging.getLogger(__name__)
app = typer.Typer(
    name="fintech-rl",
    help="NLP-driven reinforcement-learning trading platform CLI.",
    no_args_is_help=True,
    add_completion=False,
)


def _setup_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@app.command(help="Run the full pipeline (ingest + peer NLP + RL ablation) for one symbol.")
def all(
    symbol: str = typer.Option(settings.default_symbol, help="A-share 6-digit symbol."),
    company_name: str = typer.Option("", help="Company name for news scraping."),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date", help="YYYY-MM-DD"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date", help="YYYY-MM-DD"),
    sources: str = typer.Option("tencent", help="News sources (comma-separated)."),
    news_count: int = typer.Option(5000, help="News scrape budget."),
    episodes: int = typer.Option(200, help="DQN training episodes."),
    initial_cash: float = typer.Option(settings.default_initial_cash, help="Starting cash."),
    skip_peer_nlp: bool = typer.Option(False, "--skip-peer-nlp", help="Skip official peer NLP transfer."),
    skip_high_density: bool = typer.Option(False, "--skip-high-density", help="Skip high-density ablation."),
    legacy_stock_nlp: bool = typer.Option(False, "--legacy-stock-nlp", help="Also run deprecated stock-level NLP."),
    use_sqlite: bool = typer.Option(False, "--use-sqlite", help="Persist outputs to SQLite."),
    require_news: bool = typer.Option(False, "--require-news"),
    market_impact: bool = typer.Option(False, "--market-impact", help="Run peer market-impact NLP add-on."),
) -> None:
    _setup_logging()
    run_pipeline_for_symbol(
        symbol=symbol,
        company_name=company_name,
        start_date=start,
        end_date=end,
        sources=sources,
        news_count=news_count,
        run_ingestion_flag=True,
        run_nlp_flag=True,
        run_rl_flag=True,
        run_ablation_flag=True,
        episodes=episodes,
        initial_cash=initial_cash,
        use_sqlite=use_sqlite,
        require_news=require_news,
        build_cross_stock_outputs=True,
        run_high_density_ablation=not skip_high_density,
        run_peer_nlp_experiment=not skip_peer_nlp,
        run_legacy_stock_level_nlp=legacy_stock_nlp,
        run_market_impact_nlp=market_impact,
    )


@app.command(help="Only run data ingestion (market + news).")
def ingest(
    symbol: str = typer.Option(settings.default_symbol),
    company_name: str = typer.Option(""),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date"),
    sources: str = typer.Option("tencent"),
    news_count: int = typer.Option(5000),
    use_sqlite: bool = typer.Option(False, "--use-sqlite"),
    require_news: bool = typer.Option(False, "--require-news"),
) -> None:
    _setup_logging()
    run_pipeline_for_symbol(
        symbol=symbol,
        company_name=company_name,
        start_date=start,
        end_date=end,
        sources=sources,
        news_count=news_count,
        run_ingestion_flag=True,
        run_nlp_flag=False,
        run_rl_flag=False,
        run_ablation_flag=False,
        use_sqlite=use_sqlite,
        require_news=require_news,
        run_high_density_ablation=False,
        run_peer_nlp_experiment=False,
    )


@app.command("train-nlp", help="Run NLP / peer-sector sentiment generation only.")
def train_nlp(
    symbol: str = typer.Option(settings.default_symbol),
    company_name: str = typer.Option(""),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date"),
    sources: str = typer.Option("tencent"),
    news_count: int = typer.Option(5000),
    legacy: bool = typer.Option(False, "--legacy", help="Run deprecated stock-level NLP instead of peer NLP."),
) -> None:
    _setup_logging()
    run_pipeline_for_symbol(
        symbol=symbol,
        company_name=company_name,
        start_date=start,
        end_date=end,
        sources=sources,
        news_count=news_count,
        run_ingestion_flag=False,
        run_nlp_flag=True,
        run_rl_flag=False,
        run_ablation_flag=False,
        run_peer_nlp_experiment=not legacy,
        run_legacy_stock_level_nlp=legacy,
        run_high_density_ablation=False,
    )


@app.command("train-rl", help="Run RL training + ablation (assumes ingestion + NLP done).")
def train_rl(
    symbol: str = typer.Option(settings.default_symbol),
    company_name: str = typer.Option(""),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date"),
    episodes: int = typer.Option(200),
    initial_cash: float = typer.Option(settings.default_initial_cash),
    skip_high_density: bool = typer.Option(False, "--skip-high-density"),
    legacy: bool = typer.Option(False, "--legacy"),
) -> None:
    _setup_logging()
    run_pipeline_for_symbol(
        symbol=symbol,
        company_name=company_name,
        start_date=start,
        end_date=end,
        run_ingestion_flag=False,
        run_nlp_flag=False,
        run_rl_flag=True,
        run_ablation_flag=True,
        episodes=episodes,
        initial_cash=initial_cash,
        run_high_density_ablation=not skip_high_density,
        run_peer_nlp_experiment=not legacy,
        run_legacy_stock_level_nlp=legacy,
    )


@app.command(help="Run ablation evaluation (peer NLP cross-stock summary).")
def evaluate(
    symbol: str = typer.Option(settings.default_symbol),
    company_name: str = typer.Option(""),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date"),
    episodes: int = typer.Option(200),
    initial_cash: float = typer.Option(settings.default_initial_cash),
) -> None:
    _setup_logging()
    run_pipeline_for_symbol(
        symbol=symbol,
        company_name=company_name,
        start_date=start,
        end_date=end,
        run_ingestion_flag=False,
        run_nlp_flag=True,
        run_rl_flag=False,
        run_ablation_flag=True,
        episodes=episodes,
        initial_cash=initial_cash,
        build_cross_stock_outputs=True,
        run_peer_nlp_experiment=True,
        run_high_density_ablation=False,
    )


@app.command("peer-cross", help="Run held-out peer NLP across multiple symbols.")
def peer_cross(
    symbols: str = typer.Option(..., help="Comma-separated 6-digit symbols."),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date"),
    sources: str = typer.Option("tencent"),
    news_count: int = typer.Option(5000),
    episodes: int = typer.Option(200),
    initial_cash: float = typer.Option(settings.default_initial_cash),
    skip_ingestion: bool = typer.Option(False, "--skip-ingestion"),
    supplement_peers: bool = typer.Option(False, "--supplement-peers"),
    allow_fetch_peers: bool = typer.Option(False, "--allow-fetch-peers"),
    use_sqlite: bool = typer.Option(False, "--use-sqlite"),
) -> None:
    _setup_logging()
    symbol_list = parse_symbol_list(symbols)
    if not symbol_list:
        typer.echo("No valid symbols parsed from --symbols.", err=True)
        raise typer.Exit(code=2)
    run_peer_cross_analysis(
        symbols=symbol_list,
        start_date=start,
        end_date=end,
        sources=sources,
        news_count=news_count,
        episodes=episodes,
        initial_cash=initial_cash,
        run_ingestion_flag=not skip_ingestion,
        supplement_sector_peers=supplement_peers,
        allow_fetch_missing_sector_peers=allow_fetch_peers or supplement_peers,
        use_sqlite=use_sqlite,
    )


@app.command("supplement-peers", help="Fetch missing sector-peer data only and exit.")
def supplement_peers(
    symbols: str = typer.Option(..., help="Comma-separated 6-digit symbols."),
    start: str = typer.Option(settings.default_start_date, "--start", "--start-date"),
    end: str = typer.Option(settings.default_end_date, "--end", "--end-date"),
    sources: str = typer.Option("tencent"),
    news_count: int = typer.Option(5000),
) -> None:
    _setup_logging()
    symbol_list = parse_symbol_list(symbols)
    outputs = ensure_sector_peer_data(
        target_symbols=symbol_list,
        start_date=start,
        end_date=end,
        sources=sources,
        news_count=news_count,
        allow_fetch=True,
    )
    readiness = outputs["readiness"]
    typer.echo(readiness.to_string(index=False) if not readiness.empty else "No sector readiness rows.")


@app.command("feasibility-audit", help="Run the multi-stock feasibility audit.")
def feasibility_audit(
    symbols: str = typer.Option("", help="Comma-separated symbols; empty = config default."),
    start: str = typer.Option("", "--start", "--start-date"),
    end: str = typer.Option("", "--end", "--end-date"),
    years: int = typer.Option(5),
    mode: str = typer.Option("dry_run", help="dry_run | full_run"),
    allow_fetch_missing: bool = typer.Option(False, "--allow-fetch-missing"),
    sources: str = typer.Option("tencent"),
    news_count: int = typer.Option(5000),
    episodes: int = typer.Option(200),
) -> None:
    _setup_logging()
    outputs = run_feasibility_audit(
        symbols=symbols or None,
        start_date=start or None,
        end_date=end or None,
        years=years,
        mode=mode,
        allow_fetch_missing_data=allow_fetch_missing,
        sources=sources,
        news_count=news_count,
        episodes=episodes,
    )
    summary = outputs["summary"]
    typer.echo(f"Feasibility audit status: {outputs['cross_stock_status']}")
    if not summary.empty:
        typer.echo(summary.to_string(index=False))
    typer.echo(f"Audit outputs saved under: {Path(outputs['paths']['feasibility_audit_csv']).parent}")


@app.command(help="Launch a Streamlit dashboard.")
def dashboard(
    peer: bool = typer.Option(False, "--peer", help="Launch the peer NLP dashboard."),
    explain: bool = typer.Option(False, "--explain", help="Launch the SHAP DQN explainer dashboard."),
) -> None:
    _setup_logging()
    if explain:
        raise typer.Exit(code=run_explainer_dashboard())
    if peer:
        raise typer.Exit(code=run_peer_dashboard())
    raise typer.Exit(code=run_dashboard())


def main() -> int:
    try:
        app()
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
