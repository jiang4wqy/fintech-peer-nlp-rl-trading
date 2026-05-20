"""Page 2: 结果总览 - HERO KPI + 主图 + 3 tab + 跨股对比 + 底部跳转。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from src.config.settings import PROJECT_ROOT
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

# ===== Header =====
effect = dl.load_effect_summary(symbol) or {}
audit = dl.load_audit(symbol) or {}

col_title, col_switch, col_back = st.columns([4, 1, 1])
with col_title:
    st.title(f"📊 {symbol}")
    st.caption("Peer NLP 实验结果总览")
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

# ===== Status bar =====
checks_passed = audit.get("checks_passed", 0) or 0
checks_total = audit.get("checks_total", 12) or 12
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

# ===== 5 HERO KPI cards =====
k1, k2, k3, k4, k5 = st.columns(5)
with k1:
    eq = effect.get("sector_equity_effect")
    cmp.kpi_card(
        label="最终净值",
        value=cmp.fmt_pct(eq),
        delta="↑ vs no-NLP" if (eq or 0) > 0 else None,
        hint="sector peer NLP vs no-NLP",
    )
with k2:
    sh = effect.get("sector_sharpe_effect")
    cmp.kpi_card(
        label="Sharpe",
        value=cmp.fmt_signed(sh),
        delta="↑ vs no-NLP" if (sh or 0) > 0 else None,
        hint="差值",
    )
with k3:
    dd = effect.get("sector_mdd_effect")
    cmp.kpi_card(
        label="最大回撤",
        value=cmp.fmt_pp(dd),
        delta="改善" if (dd or 0) > 0 else None,
        hint="vs no-NLP",
    )
with k4:
    # Parse test_trades count from audit items: check == "dqn_test_trades_positive"
    import re as _re
    trades = None
    for it in audit.get("items", []):
        if it.get("name") == "dqn_test_trades_positive":
            m = _re.search(r"test_trades=(\d+)", it.get("detail", ""))
            if m:
                trades = int(m.group(1))
            break
    cmp.kpi_card(
        label="测试交易数",
        value=cmp.fmt_int(trades),
        delta=None,
        hint="—",
    )
with k5:
    curves_k5 = dl.load_portfolio_curves(symbol)
    relative = None
    if curves_k5 is not None and "dqn_with_sector_peer_nlp" in curves_k5.columns and "buy_and_hold" in curves_k5.columns:
        col_nlp = curves_k5["dqn_with_sector_peer_nlp"].dropna()
        col_bnh = curves_k5["buy_and_hold"].dropna()
        if len(col_nlp) >= 2 and len(col_bnh) >= 2:
            nlp_ret = col_nlp.iloc[-1] / col_nlp.iloc[0] - 1
            bnh_ret = col_bnh.iloc[-1] / col_bnh.iloc[0] - 1
            relative = nlp_ret - bnh_ret
    if relative is not None:
        cmp.kpi_card(
            label="vs 基准",
            value=cmp.fmt_pct(relative),
            delta="↑" if relative > 0 else "↓",
            hint="vs Buy & Hold",
        )
    else:
        cmp.kpi_card(label="vs 基准", value=None, hint="vs Buy & Hold")

st.divider()

# ===== Main chart: price × buy/sell =====
st.subheader("价格 × 买卖点")

png_candidates = [
    PROJECT_ROOT / "outputs" / "stocks" / symbol / "reports" / "price_with_trading_actions.png",
    PROJECT_ROOT / "outputs" / "stocks" / symbol / "results" / "price_with_trading_actions.png",
]
png_path = next((p for p in png_candidates if p.exists()), None)

trading_log = dl.load_trading_log(symbol, variant="sector")
trading_log_path = PROJECT_ROOT / "outputs" / "stocks" / symbol / "results" / "dqn_with_sector_peer_nlp_trading_log.csv"

if png_path is not None:
    log_mtime = dl.path_mtime(trading_log_path)
    png_mtime = dl.path_mtime(png_path)
    if log_mtime > png_mtime + 1800:
        st.warning("⚠️ 主图 PNG 比交易日志旧 30 分钟+，可能未反映最新结果。重跑 RL 可刷新。")
    st.image(str(png_path), use_container_width=True)
elif trading_log is not None:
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

# ===== Single-layer 3-tab =====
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
        if curves is not None and "dqn_with_sector_peer_nlp" in curves.columns:
            import plotly.graph_objects as go
            running_max = curves["dqn_with_sector_peer_nlp"].cummax()
            dd_series = (curves["dqn_with_sector_peer_nlp"] - running_max) / running_max
            fig_dd = go.Figure(go.Scatter(
                x=curves["date"], y=dd_series, fill="tozeroy",
                line=dict(color="#d62728"), name="回撤"
            ))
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
        adapted_for_summary = {
            "tag": effect.get("sector_effect_label"),
            "equity_diff": effect.get("sector_equity_effect"),
            "sharpe_diff": effect.get("sector_sharpe_effect"),
            "max_drawdown_diff": effect.get("sector_mdd_effect"),
        }
        st.markdown(cmp.autosummary(adapted_for_summary, symbol=symbol))
        import plotly.graph_objects as go
        metrics: list[float] = []
        labels: list[str] = []
        for key, label in [
            ("sector_equity_effect", "最终净值差"),
            ("sector_sharpe_effect", "Sharpe 差"),
            ("sector_mdd_effect", "回撤改善"),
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
        st.markdown(
            f"**状态:** `{audit.get('status', '—')}`  ·  "
            f"**通过:** {audit.get('checks_passed', 0)}/{audit.get('checks_total', 12)}"
        )
        items = audit.get("items", [])
        if items:
            for it in items:
                emoji = "✅" if it.get("passed") else "❌"
                st.markdown(f"- {emoji} **{it.get('name', '?')}** — {it.get('detail', '')}")
        with st.expander("原始 JSON", expanded=False):
            st.json(audit)
    else:
        st.info("无 audit JSON。")

st.divider()

# ===== 跨股对比 =====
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

# ===== 底部跳转条 =====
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
