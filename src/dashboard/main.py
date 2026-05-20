"""Streamlit dashboard entry. Run with:
    streamlit run src/dashboard/main.py
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="Fintech Peer-NLP 实验仪表盘",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)


def main() -> None:
    pages = [
        st.Page("pages/collect.py", title="数据采集", icon="📥", default=True),
        st.Page("pages/results.py", title="结果总览", icon="📊"),
        st.Page("peer_nlp_dashboard.py", title="Peer 跨股深度", icon="🌐"),
        st.Page("explainer_dashboard.py", title="SHAP 可解释", icon="🔍"),
        st.Page("classic_view.py", title="经典视图（旧）", icon="📜"),
    ]
    nav = st.navigation(pages)
    nav.run()


main()
