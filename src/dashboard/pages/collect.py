"""Page 1: 数据采集 - 表单 + 最近实验快速入口 + 实时 subprocess 进度。

提交后 subprocess 执行 + 完成时按钮跳转到结果页。
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

from src.config.settings import PROJECT_ROOT
from src.dashboard import _components as cmp
from src.dashboard import _data_loaders as dl

MAPPING_PATH = PROJECT_ROOT / "config" / "stock_sector_mapping.csv"


@st.cache_data(ttl=300)
def _load_symbol_options() -> pd.DataFrame:
    if not MAPPING_PATH.exists():
        return pd.DataFrame(columns=["symbol", "company_name"])
    df = pd.read_csv(MAPPING_PATH, dtype=str)
    return df[["symbol", "company_name"]].dropna().drop_duplicates("symbol")


def _format_relative_time(mtime: float) -> str:
    if mtime <= 0:
        return "—"
    delta = dt.datetime.now().timestamp() - mtime
    if delta < 3600:
        return f"{int(delta // 60)}m 前"
    if delta < 86400:
        return f"{int(delta // 3600)}h 前"
    return f"{int(delta // 86400)}d 前"


st.title("📥 数据采集")
st.caption("配置一次采集 + 训练任务。完成后会自动跳转到结果总览。")

mapping = _load_symbol_options()
symbol_choices = mapping["symbol"].tolist() if not mapping.empty else ["002475"]

with st.form("collect_form"):
    col_a, col_b = st.columns([1, 2])
    with col_a:
        symbol = st.selectbox("股票代码", symbol_choices, index=0, key="form_symbol")
    with col_b:
        default_company = ""
        if not mapping.empty:
            row = mapping[mapping["symbol"] == symbol]
            if not row.empty:
                default_company = row.iloc[0]["company_name"]
        company = st.text_input("公司名称", value=default_company, key="form_company")

    col_c, col_d = st.columns(2)
    with col_c:
        start = st.date_input("开始日期", value=dt.date(2024, 1, 1), key="form_start")
    with col_d:
        end = st.date_input("结束日期", value=dt.date(2026, 4, 30), key="form_end")

    sources = st.radio(
        "数据源",
        options=["tencent", "akshare,tencent", "akshare"],
        index=0,
        horizontal=True,
        help="akshare 集成完成后会推荐 akshare,tencent。",
        key="form_sources",
    )
    episodes = st.slider("Episodes", min_value=10, max_value=200, value=100, step=10, key="form_episodes")

    st.caption("默认跑：数据采集 + Peer NLP + RL 训练 + 消融实验。下面是可选开关：")
    col_e, col_f, col_g, col_h = st.columns(4)
    with col_e:
        run_peer_nlp = st.checkbox("Peer NLP", value=True, key="form_run_peer_nlp",
                                    help="不勾则传 --skip-peer-nlp")
    with col_f:
        run_ablation = st.checkbox("消融实验", value=True, key="form_run_ablation",
                                    help="不勾则传 --skip-high-density")
    with col_g:
        run_market_impact = st.checkbox("市场冲击 add-on", value=False, key="form_run_market_impact",
                                         help="勾则传 --market-impact")
    with col_h:
        run_legacy = st.checkbox("Legacy stock NLP", value=False, key="form_run_legacy",
                                  help="勾则传 --legacy-stock-nlp")

    submitted = st.form_submit_button("▶ 开始采集 + 训练", type="primary", use_container_width=True)

if submitted:
    st.session_state["pending_run"] = {
        "symbol": symbol,
        "company": company,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "sources": sources,
        "episodes": episodes,
        "run_peer_nlp": run_peer_nlp,
        "run_ablation": run_ablation,
        "run_market_impact": run_market_impact,
        "run_legacy": run_legacy,
    }
    st.session_state["run_started_at"] = dt.datetime.now()
    st.session_state.pop("run_completed", None)

if "pending_run" in st.session_state and not st.session_state.get("run_completed"):
    cfg = st.session_state["pending_run"]
    st.divider()
    st.subheader(f"⚙️ 正在跑 {cfg['symbol']}")

    cmd = [
        sys.executable, "-u", "-m", "src.cli", "all",
        "--symbol", cfg["symbol"],
        "--start-date", cfg["start"],
        "--end-date", cfg["end"],
        "--episodes", str(cfg["episodes"]),
        "--sources", cfg["sources"],
    ]
    if cfg["company"]:
        cmd.extend(["--company-name", cfg["company"]])
    # CLI uses inverted skip-flags + add-on flags:
    if not cfg["run_peer_nlp"]:
        cmd.append("--skip-peer-nlp")
    if not cfg["run_ablation"]:
        cmd.append("--skip-high-density")
    if cfg["run_market_impact"]:
        cmd.append("--market-impact")
    if cfg["run_legacy"]:
        cmd.append("--legacy-stock-nlp")

    progress = st.progress(0, text="正在启动…")
    stage_label = st.empty()
    log_box = st.expander("实时日志", expanded=False)
    log_buffer = log_box.empty()
    log_lines: list[str] = []

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
        encoding="utf-8",
        errors="replace",
    )

    stage_regex = re.compile(r"\[(ingestion|nlp|rl|ablation|evaluation)\]", re.I)
    epoch_regex = re.compile(r"epoch\s+(\d+)\s*/\s*(\d+)", re.I)
    current_stage = "starting"
    stage_weight = {"starting": 0, "ingestion": 15, "nlp": 35, "rl": 50, "ablation": 85, "evaluation": 95}

    assert proc.stdout is not None
    for line in iter(proc.stdout.readline, ""):
        if not line:
            break
        log_lines.append(line.rstrip())
        if len(log_lines) > 500:
            log_lines = log_lines[-500:]
        log_buffer.code("\n".join(log_lines[-50:]), language=None)

        m_stage = stage_regex.search(line)
        if m_stage:
            current_stage = m_stage.group(1).lower()
            stage_label.markdown(f"**当前阶段:** `{current_stage}`")

        pct = stage_weight.get(current_stage, 0)
        m_epoch = epoch_regex.search(line)
        if m_epoch and current_stage == "rl":
            cur, total = int(m_epoch.group(1)), int(m_epoch.group(2))
            pct = 50 + int(35 * cur / max(total, 1))
        progress.progress(min(pct, 99), text=f"阶段: {current_stage}")

    proc.wait()
    if proc.returncode == 0:
        progress.progress(100, text="完成")
        st.session_state["run_completed"] = True
        st.session_state["selected_symbol"] = cfg["symbol"]
        st.success(f"✅ {cfg['symbol']} 完成。")
        if st.button("→ 立即查看结果", type="primary", key="goto_results_after_run"):
            st.session_state.pop("pending_run", None)
            st.switch_page("pages/results.py")
    else:
        st.error(f"❌ 失败，退出码 {proc.returncode}。展开实时日志查看。")
        st.session_state.pop("pending_run", None)

if st.session_state.get("run_completed"):
    if st.button("清理当前运行状态（开始下一次）", key="reset_state"):
        for k in ["pending_run", "run_completed", "run_started_at"]:
            st.session_state.pop(k, None)
        st.rerun()

st.divider()
st.subheader("最近实验")

if st.button("刷新 ↻", key="refresh_recent"):
    st.cache_data.clear()

runs = dl.discover_recent_runs(limit=10)
if not runs:
    st.info("还没有跑过任何实验。上面填表点开始即可。")
else:
    rows = []
    for r in runs:
        rows.append({
            "股票": r["symbol"],
            "跑完时间": _format_relative_time(r["mtime"]),
            "最终净值": cmp.fmt_pct(r["final_equity"]),
            "状态": (
                f"{cmp.status_badge_emoji(r['checks_passed'] or 0, r['checks_total'] or 12)} "
                f"{r['checks_passed'] or 0}/{r['checks_total'] or 12}"
            ),
            "来源": r.get("successful_source") or "—",
        })
    table = pd.DataFrame(rows)
    st.dataframe(table, use_container_width=True, hide_index=True)

    # Quick links – up to 5 quick-jump buttons
    st.caption("快速跳转：")
    cols = st.columns(min(len(runs), 5) or 1)
    for i, r in enumerate(runs[:5]):
        with cols[i]:
            if st.button(f"看 {r['symbol']} →", key=f"go_{r['symbol']}"):
                st.session_state["selected_symbol"] = r["symbol"]
                st.switch_page("pages/results.py")
