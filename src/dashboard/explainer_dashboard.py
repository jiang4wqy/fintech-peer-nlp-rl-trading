"""'Why This Trade' — SHAP-powered DQN explainer dashboard.

Run with:
    streamlit run src/dashboard/explainer_dashboard.py

Loads any saved DQN checkpoint under `outputs/stocks/<symbol>/models/`,
reconstructs the state matrix from the matching trading log + feature
frame, computes SHAP attributions on every decision, and shows:

1. Global feature importance (mean |SHAP| per feature)
2. Per-trade waterfall: which features pushed the chosen action?
3. Q-value comparison: chosen action vs. alternatives
4. Cumulative attribution: which features drove portfolio P&L?
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config.paths import STOCK_OUTPUT_ROOT, stock_data_dir, stock_results_dir
from src.config.settings import settings
from src.evaluation.interpretability import (
    attach_dates,
    build_state_matrix,
    compute_shap_attributions,
    global_feature_importance,
    infer_state_dim_from_checkpoint,
    list_available_models,
    load_qnetwork,
    per_trade_attribution,
    render_waterfall,
)
from src.features.technical_indicators import (
    STATE_COLUMNS,
    WITHOUT_NLP_STATE_COLUMNS,
    add_trading_features,
)

LOGGER = logging.getLogger(__name__)
os.environ.setdefault("MPLCONFIGDIR", str(PROJECT_ROOT / ".matplotlib_cache"))

PALETTE_BUY = "#3a9b58"
PALETTE_SELL = "#c0395a"
PALETTE_HOLD = "#888"


def list_available_symbols() -> list[str]:
    root = Path(STOCK_OUTPUT_ROOT)
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and (p / "models").exists())


def find_matching_trading_log(symbol: str, experiment: str) -> Path | None:
    """Try a few naming conventions to locate the trading log for an experiment."""

    results_dir = stock_results_dir(symbol)
    candidates = [
        results_dir / f"{experiment}_trading_log.csv",
        results_dir / "trading_logs.csv",
        results_dir / "peer_nlp_trading_logs.csv",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def find_market_csv(symbol: str) -> Path | None:
    data_dir = stock_data_dir(symbol)
    if not data_dir.exists():
        return None
    matches = sorted(data_dir.glob(f"{symbol}_finance_text_*.csv"))
    return matches[0] if matches else None


@st.cache_data(show_spinner=False)
def load_feature_frame(symbol: str, has_nlp: bool) -> pd.DataFrame:
    """Reconstruct the feature frame the DQN was trained on."""

    csv_path = find_market_csv(symbol)
    if csv_path is None:
        raise FileNotFoundError(f"No market CSV found under outputs/stocks/{symbol}/data/")
    market = pd.read_csv(csv_path)
    market["date"] = pd.to_datetime(market["date"], errors="coerce")
    market = market.dropna(subset=["date"]).reset_index(drop=True)
    sentiment = None
    if has_nlp:
        sent_path = stock_results_dir(symbol) / "peer_nlp_daily_sentiment.csv"
        if sent_path.exists():
            sentiment = pd.read_csv(sent_path)
    features = add_trading_features(market, sentiment, initial_cash=settings.default_initial_cash)
    return features


@st.cache_data(show_spinner=False)
def load_trading_log(path_str: str, experiment: str | None = None) -> pd.DataFrame:
    log = pd.read_csv(path_str)
    if experiment and "experiment" in log.columns:
        match = log["experiment"] == experiment
        if match.any():
            log = log[match].copy()
    if "episode" in log.columns:
        last_episode = log["episode"].max()
        log = log[log["episode"] == last_episode].copy()
    return log.reset_index(drop=True)


@st.cache_resource(show_spinner=False)
def run_shap_pipeline(
    symbol: str,
    model_path_str: str,
    experiment: str,
    state_columns: tuple[str, ...],
    background_size: int,
):
    """End-to-end: load model + features + log, compute SHAP."""

    has_nlp = "sentiment_score" in state_columns
    features = load_feature_frame(symbol, has_nlp=has_nlp)
    log_path = find_matching_trading_log(symbol, experiment)
    if log_path is None:
        raise FileNotFoundError(f"No trading log found for {symbol} / {experiment}")
    log = load_trading_log(str(log_path), experiment=experiment)

    state_dim = infer_state_dim_from_checkpoint(model_path_str)
    if state_dim != len(state_columns):
        # Fall back to whatever state-column set matches the checkpoint width.
        state_columns = tuple(STATE_COLUMNS if state_dim == len(STATE_COLUMNS) else WITHOUT_NLP_STATE_COLUMNS)
    model = load_qnetwork(model_path_str, state_dim=state_dim)
    matrix, _actions, dates = build_state_matrix(features, log, state_columns=list(state_columns))
    result = compute_shap_attributions(model, matrix, feature_names=list(state_columns), background_size=background_size)
    result = attach_dates(result, dates)
    return result, log


# --- UI ---------------------------------------------------------------

st.title("🔍 DQN Explainer — Why This Trade?")
st.caption(
    "Inspect any saved DQN checkpoint and see, for each decision, which state features "
    "pushed the model toward Buy / Hold / Sell. Powered by SHAP."
)

with st.sidebar:
    st.header("Pick a model")
    symbols = list_available_symbols()
    if not symbols:
        st.error("No trained DQN checkpoints found. Run the pipeline first.")
        st.code("python -m src.cli all --symbol 002475 --episodes 20")
        st.stop()

    symbol = st.selectbox("Stock symbol", symbols, index=0)
    models = list_available_models(Path(STOCK_OUTPUT_ROOT) / symbol / "models")
    if not models:
        st.error(f"No `.pt` checkpoint found for {symbol}.")
        st.stop()

    experiment = st.selectbox(
        "Experiment / variant",
        [m["experiment"] for m in models],
        format_func=lambda s: s.replace("_", " ").title(),
    )
    model_meta = next(m for m in models if m["experiment"] == experiment)
    model_path = model_meta["path"]
    state_dim = model_meta["state_dim"]

    if state_dim == len(STATE_COLUMNS):
        state_columns = tuple(STATE_COLUMNS)
    elif state_dim == len(WITHOUT_NLP_STATE_COLUMNS):
        state_columns = tuple(WITHOUT_NLP_STATE_COLUMNS)
    else:
        st.warning(f"Unknown state_dim={state_dim}; defaulting to standard 8-feature layout.")
        state_columns = tuple(STATE_COLUMNS)

    st.markdown("**Detected state vector:**")
    st.code("\n".join(state_columns), language="text")

    background_size = st.slider(
        "SHAP background sample size",
        min_value=20, max_value=200, value=100, step=10,
        help="Number of state rows used as the SHAP baseline distribution. "
             "Higher = more accurate, but slower.",
    )
    run_button = st.button("Compute attributions", type="primary")

if not run_button:
    st.info(
        "👈 Pick a stock, an experiment variant, and click **Compute attributions**. "
        "SHAP attribution typically takes 5-30 seconds for a 200-day log."
    )
    with st.expander("How this works"):
        st.markdown(
            """
            For each state vector $s$ in the trading log, we run **SHAP `DeepExplainer`**
            on the trained Q-network $Q_\\theta(s, a)$. The output is a per-feature
            contribution:

            $$Q_\\theta(s, a) \\;\\approx\\; E[Q_\\theta(\\cdot, a)] + \\sum_i \\phi_i(s, a)$$

            where $\\phi_i$ is the SHAP value for feature $i$ — its marginal effect on
            the Q-value for action $a$. Positive values push the agent **toward** that
            action; negative values push it **away**. The chosen action is
            $\\arg\\max_a Q_\\theta(s, a)$.
            """
        )
    st.stop()

with st.spinner("Loading model and running SHAP attribution..."):
    try:
        result, trading_log = run_shap_pipeline(
            symbol=symbol,
            model_path_str=str(model_path),
            experiment=experiment,
            state_columns=state_columns,
            background_size=background_size,
        )
    except Exception as exc:
        st.error(f"SHAP pipeline failed: {exc}")
        st.exception(exc)
        st.stop()

st.success(
    f"Attributed {len(result.dates)} decisions using **{result.explainer.upper()}** explainer "
    f"(background size = {result.background_size})."
)

# Summary metrics row.
col1, col2, col3, col4 = st.columns(4)
n_buy = int((result.chosen_actions == 1).sum())
n_sell = int((result.chosen_actions == 2).sum())
n_hold = int((result.chosen_actions == 0).sum())
col1.metric("Decisions analysed", len(result.dates))
col2.metric("Buy actions", n_buy)
col3.metric("Sell actions", n_sell)
col4.metric("Hold actions", n_hold)

st.markdown("---")

# --- Section 1: Global feature importance ----------------------------
st.subheader("📊 1. Global feature importance")
st.caption(
    "Mean absolute SHAP value per feature across all decisions. "
    "Bigger = the model's Q-values swing more when this feature changes."
)
gfi = global_feature_importance(result)
fig_imp = px.bar(
    gfi,
    x="mean_abs_shap_overall",
    y="feature",
    orientation="h",
    color="mean_abs_shap_overall",
    color_continuous_scale="Plasma",
    labels={"mean_abs_shap_overall": "Mean |SHAP|", "feature": "Feature"},
)
fig_imp.update_layout(yaxis={"categoryorder": "total ascending"}, height=400, showlegend=False)
st.plotly_chart(fig_imp, use_container_width=True)
with st.expander("Per-action breakdown"):
    st.dataframe(gfi, use_container_width=True)

st.markdown("---")

# --- Section 2: Per-trade waterfall ----------------------------------
st.subheader("🌊 2. Why this specific trade?")

action_filter = st.radio(
    "Filter dates by chosen action",
    options=["All", "Buy only", "Sell only", "Hold only"],
    horizontal=True,
)
mask = np.ones(len(result.dates), dtype=bool)
if action_filter == "Buy only":
    mask = result.chosen_actions == 1
elif action_filter == "Sell only":
    mask = result.chosen_actions == 2
elif action_filter == "Hold only":
    mask = result.chosen_actions == 0
filtered_dates = result.dates[mask]
if len(filtered_dates) == 0:
    st.warning("No decisions match the selected filter.")
    st.stop()

picked_date = st.select_slider(
    "Pick a trading day",
    options=[d.strftime("%Y-%m-%d") for d in filtered_dates],
    value=filtered_dates[len(filtered_dates) // 2].strftime("%Y-%m-%d"),
)
picked_ts = pd.Timestamp(picked_date)

table = per_trade_attribution(result, picked_ts)
chosen_action = table.attrs["chosen_action"]
q_vals = table.attrs["q_values"]
base_vals = table.attrs["base_values"]

action_color = {"Buy": PALETTE_BUY, "Sell": PALETTE_SELL, "Hold": PALETTE_HOLD}[chosen_action]
st.markdown(
    f"### Decision on **{picked_date}** → "
    f"<span style='color:{action_color};font-weight:700'>{chosen_action}</span>",
    unsafe_allow_html=True,
)

c1, c2, c3 = st.columns(3)
c1.metric("Q(Hold)", f"{q_vals['Hold']:+.4f}")
c2.metric("Q(Buy)", f"{q_vals['Buy']:+.4f}")
c3.metric("Q(Sell)", f"{q_vals['Sell']:+.4f}")

# Two columns: waterfall on left, raw state on right.
left, right = st.columns([3, 2])
with left:
    fig_w = render_waterfall(result, picked_ts, action=chosen_action)
    st.pyplot(fig_w, use_container_width=True)
    plt.close(fig_w)
with right:
    st.markdown("**Raw state values**")
    st.dataframe(
        table[["feature", "feature_value"]].assign(
            shap_chosen=table[f"shap_{chosen_action}"]
        ),
        use_container_width=True,
        hide_index=True,
    )
    st.caption(f"Base value E[Q({chosen_action})] = {base_vals[chosen_action]:+.4f}")

st.markdown("---")

# --- Section 3: Per-action contribution stripe ----------------------
st.subheader("🎯 3. Action comparison: which features pushed toward each action?")
st.caption(
    f"On {picked_date}, side-by-side breakdown of feature contributions to each Q-value. "
    "Positive bars push toward that action; negative push away."
)
comp = table.melt(
    id_vars=["feature", "feature_value"],
    value_vars=["shap_Hold", "shap_Buy", "shap_Sell"],
    var_name="action",
    value_name="shap",
)
comp["action"] = comp["action"].str.replace("shap_", "", regex=False)
fig_cmp = px.bar(
    comp,
    x="shap",
    y="feature",
    color="action",
    barmode="group",
    orientation="h",
    color_discrete_map={"Hold": PALETTE_HOLD, "Buy": PALETTE_BUY, "Sell": PALETTE_SELL},
    labels={"shap": "SHAP value", "feature": "Feature"},
)
fig_cmp.update_layout(height=420, yaxis={"categoryorder": "total ascending"})
st.plotly_chart(fig_cmp, use_container_width=True)

st.markdown("---")

# --- Section 4: Time-series of attribution --------------------------
st.subheader("📈 4. Attribution over time — what drove the agent each day?")
st.caption(
    f"Stacked area: each feature's SHAP contribution to Q({chosen_action}) on every day. "
    "Use this to spot regime shifts: which feature took over as 'reason to act'?"
)
chosen_idx = result.action_names.index(chosen_action)
shap_per_day = result.shap_values[:, :, chosen_idx]  # (n_dates, n_features)
ts_frame = pd.DataFrame(shap_per_day, columns=result.feature_names)
ts_frame.insert(0, "date", result.dates)
ts_long = ts_frame.melt(id_vars="date", var_name="feature", value_name="shap")
fig_ts = px.area(
    ts_long,
    x="date",
    y="shap",
    color="feature",
    labels={"shap": f"SHAP contribution to Q({chosen_action})", "date": "Date"},
)
fig_ts.update_layout(height=420, legend={"title": "Feature"})
st.plotly_chart(fig_ts, use_container_width=True)

# Download.
st.markdown("---")
csv_bytes = result.as_long_frame().to_csv(index=False).encode("utf-8")
st.download_button(
    "💾 Download full attribution table (CSV)",
    data=csv_bytes,
    file_name=f"{symbol}_{experiment}_shap_attributions.csv",
    mime="text/csv",
)
