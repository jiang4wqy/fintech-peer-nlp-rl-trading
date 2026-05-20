from __future__ import annotations

from pathlib import Path

from src.evaluation.market_impact_ablation import EXPERIMENT_SIGNAL_COLUMNS


def test_market_impact_add_on_defines_five_dqn_groups_only() -> None:
    assert list(EXPERIMENT_SIGNAL_COLUMNS) == [
        "dqn_without_nlp",
        "dqn_with_sector_sentiment_nlp",
        "dqn_with_marketwide_sentiment_nlp",
        "dqn_with_sector_impact_nlp",
        "dqn_with_marketwide_impact_nlp",
    ]
    assert "buy_and_hold" not in EXPERIMENT_SIGNAL_COLUMNS


def test_dashboard_uses_market_impact_checkbox_add_on_copy() -> None:
    source = Path("src/dashboard/classic_view.py").read_text(encoding="utf-8")

    assert "run_market_impact_nlp = st.sidebar.checkbox(" in source
    assert "增加市场冲击 NLP 实验组" in source
    assert '"Experiment type"' not in source
    assert "基础三组 DQN 对比" in source
    assert "五组 DQN 对比" in source
    assert "市场冲击" in source and "五组对比" in source
    assert "CORE_EXPERIMENT_METRICS" in source
    assert "buy-and-hold 只是 benchmark" in source


def test_pipeline_summary_names_market_impact_as_add_on() -> None:
    cli_sources = "\n".join(
        Path(p).read_text(encoding="utf-8")
        for p in ("main.py", "src/cli/pipeline.py", "src/cli/app.py")
    )

    assert "peer_sentiment_plus_market_impact" in cli_sources
    assert "peer market-impact NLP" in cli_sources
