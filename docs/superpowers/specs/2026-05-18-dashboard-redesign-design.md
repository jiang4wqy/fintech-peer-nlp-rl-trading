# Dashboard 改造 — 设计稿 (v1)

> 状态：已与用户对齐线框，待 spec 审阅后进入 writing-plans
> 关联：handoff.md 2026-05-17 第三次会话；现有 `src/dashboard/streamlit_app.py` (3584 行) 信息冗杂、采集与展示混在一起
> 顺序：本任务优先于 AKShare 集成；AKShare 完成后直接对接新两页结构

## 目标

把单文件 3584 行的 streamlit dashboard 改造成"采集 → 结果"两段式多页应用：

1. **采集页**：极简表单 + 实时进度 + 最近实验快速入口
2. **结果页**：顶部 5 个 HERO KPI + 价格×买卖点主图 + 单层 3-tab + 跨股对比（位置靠后）+ 底部跳到深度子页

核心诉求：**一屏内能看到结论**，细节默认折叠，前端薄、后端零改动。

## 非目标

- 不删现有 `streamlit_app.py`（重命名为 `pages/9_经典视图.py` 作为回退/对照）。
- 不新增中间数据层、metadata 表、缓存层。所有 UI 读已存在的 CSV/JSON/PNG。
- 不改 `peer_nlp_dashboard.py` / `explainer_dashboard.py` 的内部逻辑（仅在主页加跳转）。
- 不动 `src/cli/pipeline.py` 任何 API；表单提交直接调既有 `run_pipeline_for_symbol(...)`。
- 不引入新框架（坚持 Streamlit 原生 multipage）。
- 不做权限/账号/历史持久化。

## 关键设计决策（与用户确认）

| 决策 | 选择 |
|---|---|
| 多页方案 | Streamlit 原生 `pages/` 目录 + `st.switch_page` |
| HERO KPI 数量 | 5 张卡片：最终净值 / Sharpe / 最大回撤 / 测试交易数 / vs Buy&Hold |
| 结果页主图 | 价格 × 买卖点叠加图（不是净值曲线） |
| 跨股对比位置 | 保留在结果页主体内，但放在主图+tab 之后的靠后位置 |
| 采集页底部 | 显示"最近实验"快速入口表 |
| 深度分析（市场冲击 / SHAP / 文件浏览 / 日志） | 移到独立 `pages/`，主页底部一行图标跳转 |
| 旧 streamlit_app.py | 不删，挪成 `pages/9_经典视图.py` |
| 中间数据层 | 不新增；UI 直接读现有 outputs/ 产物 |

## 架构

### 新增文件

- `src/dashboard/main.py`（~30 行）：Streamlit 入口，定义 `st.Page` 路由，启动命令变为 `streamlit run src/dashboard/main.py`
- `src/dashboard/pages/1_数据采集.py`（~250 行）：表单 + 进度 + 最近实验入口
- `src/dashboard/pages/2_结果总览.py`（~350 行）：HERO KPI + 主图 + 3-tab + 跨股
- `src/dashboard/_components.py`（~150 行）：可复用组件
  - `kpi_card(label, value, delta, hint)`
  - `status_badge(checks_passed, checks_total)`
  - `recent_runs_table(scan_outputs_dir)`
  - `fmt_pct(x)` / `fmt_money(x)` / `fmt_int(x)` / `fmt_pp(x)` / `fmt_signed(x)`
  - `autosummary(effect_summary, symbol)`
- `src/dashboard/_data_loaders.py`（~200 行）：每个数据源一个带 `@st.cache_data(ttl=60)` 的 loader 函数
  - `load_effect_summary(symbol) -> dict`（读 `..._peer_nlp_effect_summary.csv`）
  - `load_trading_log(symbol) -> pd.DataFrame`
  - `load_portfolio_curves(symbol) -> pd.DataFrame`
  - `load_audit(symbol) -> dict`
  - `load_cross_stock_summary() -> pd.DataFrame`
  - `discover_recent_runs(limit=10) -> list[dict]`（扫 `outputs/stocks/*/data/*_diagnostic_*.json` mtime）
- `tests/test_dashboard_components.py`（~6 用例）
- `tests/test_dashboard_data_loaders.py`（~8 用例）

### 修改文件

- `src/dashboard/streamlit_app.py` → 改名 `src/dashboard/pages/9_经典视图.py`，零代码修改。仅文件移动 + 顶部加一行 `st.info("此为旧版完整视图。新版入口请走侧边栏'数据采集' / '结果总览'。")`
- `src/cli/dashboard.py`：`run_dashboard()` 启动命令从 `streamlit_app.py` 改成 `main.py`
- `main.py`（项目根）：`--use-typer dashboard` 子命令保持向后兼容，仅改 target 文件
- `peer_nlp_dashboard.py` 与 `explainer_dashboard.py`：**不动逻辑**，仅在 `main.py` 中注册为独立 page（`st.Page("src/dashboard/peer_nlp_dashboard.py", title="Peer 跨股深度")`、`st.Page("src/dashboard/explainer_dashboard.py", title="SHAP 可解释")`）。新主页底部跳转条用 `st.page_link` 指向它们。

### 不动的文件

- `src/cli/pipeline.py`：`run_pipeline_for_symbol` API 完全不变
- 任何 `outputs/` 下的 CSV/JSON/PNG 格式：UI 是只读消费者
- 测试 `tests/test_market_impact_addon.py` 等已 grep `src/cli/...` 的：路径未变

## 页面行为详述

### Page 1：数据采集

**布局**（按从上到下）
1. 标题行
2. 表单（一屏内）：
   - 股票代码：`st.selectbox` 从 `config/stock_sector_mapping.csv` 拉所有 symbol
   - 公司名称：`st.text_input`，选股票时从 mapping 自动 populate
   - 日期范围：`st.date_input` 区间 + 快捷按钮 `[1年] [2年] [全部]` 改 session_state
   - 数据源：`st.radio` 三选一（`akshare,tencent` / `tencent` / `akshare`）
   - Episodes：`st.slider` 默认 100
   - 模块开关：4 个 `st.checkbox`（ingestion / nlp / rl / ablation）
   - 主按钮 `[▶ 开始采集 + 训练]`
3. 进度区（提交后才出现）：
   - 进度条 + 当前阶段文字
   - `st.empty()` 用于动态更新
   - expander：实时日志
4. 最近实验表（永远显示，每次重渲染刷新）

**进度实现**
- `subprocess.Popen([sys.executable, "-m", "src.cli", "all", ...], stdout=PIPE, stderr=STDOUT, text=True, bufsize=1)`
- 主线程循环 `for line in iter(proc.stdout.readline, ""):`，每行：
  - 写到滚动日志 expander
  - 用正则匹配阶段标记（如 `"[ingestion]"`、`"epoch \d+/\d+"`）更新进度条
- 完成（returncode==0）→ `st.session_state["last_symbol"] = ...` → `st.switch_page("pages/2_结果总览.py")`
- 失败 → 红色 error box + 不跳转

**最近实验扫描**
- `discover_recent_runs(limit=10)` 扫 `outputs/stocks/*/data/*_diagnostic_*.json`，取 mtime 倒序
- 每行从 JSON 提取 `symbol`, `successful_source`, mtime → "5h 前"，并尝试读对应 `..._peer_nlp_effect_summary.csv` 的最终净值
- 状态徽标：从 `..._peer_nlp_audit.json` 拿 checks_passed/total
- 操作列：`st.page_link("pages/2_结果总览.py", label="看结果 →", query_params={"symbol": sym})`

### Page 2：结果总览

**URL 协议**：通过 `st.query_params.get("symbol")` 决定当前股票；切换股票下拉改 query_params 同步。session_state 兜底。

**布局**（按从上到下）
1. 标题行（symbol / company_name / 日期范围 / episodes）+ 右上 [切换股票] [← 回采集页]
2. 顶部状态条：`status_badge` + 关键单值（情绪覆盖、数据范围、最新更新时间）+ expander 展开 12 项详情
3. 5 张 HERO KPI 卡片（`st.columns(5)`）
4. 主图：价格 × 买卖点
   - 优先复用已生成的 `..._price_with_trading_actions.png`（`st.image`）
   - 若 PNG 缺失，从 `..._trading_log_*.csv` + master CSV 现场用 plotly 画
5. 单层 3-tab：
   - **净值与交易**：净值曲线（plotly，三条线 with-NLP / no-NLP / B&H）+ 4 个 expander（回撤 / 动作分布 / 价格×买卖点放大版 / 交易明细表）
   - **Peer NLP 效果**：核心条形图 + 自动生成一句话摘要 + 2 个 expander（sector vs marketwide / 信号诊断 CSV）
   - **可靠性 & 诊断**：12 项检查 emoji 列表 + 2 个 expander（原始 JSON / 运行日志）
6. 跨股对比区（位置靠后）：
   - `st.selectbox` 选指标（最终净值 / Sharpe / NLP 效应 / 新闻覆盖率）
   - 一张条形图 + 一张表
7. 底部跳转条：`st.page_link` × 4（市场冲击 / SHAP / 输出文件 / 日志）

**一句话摘要规则**（在 `_components.py` 实现）
```python
def autosummary(effect_summary: dict, symbol: str) -> str:
    tag = effect_summary["tag"]  # "improves" / "neutral" / "harms"
    parts = []
    parts.append(f"Peer NLP 在 {symbol} 上触发 '{tag}' 标签：")
    parts.append(f"最终净值 {fmt_pct(equity_diff)}")
    parts.append(f"Sharpe {fmt_signed(sharpe_diff)}")
    parts.append(f"最大回撤改善 {fmt_pp(dd_diff)}")
    if bnh > with_nlp:
        parts.append(f"Buy & Hold 仍以 {fmt_pct(bnh)} 略胜净值，但风险调整后劣于 with-NLP。")
    return "。".join(parts)
```

## 数据契约（UI ↔ 后端）

| UI 元素 | 现有产物路径 | 缺失时行为 |
|---|---|---|
| HERO 最终净值/Sharpe/回撤/交易数/vs B&H | `outputs/stocks/<sym>/results/<sym>_peer_nlp_effect_summary.csv` | 显示 `—`，徽标改为 🟡 |
| 完整性 X/12 | `outputs/stocks/<sym>/reports/peer_nlp_audit.json` | 徽标 🔴 + "未审计" |
| 价格×买卖点主图 | `outputs/stocks/<sym>/reports/price_with_trading_actions.png`（优先）<br>fallback：`..._trading_log_with_nlp.csv` + master CSV | 显示 placeholder + 提示重跑 |
| 净值曲线 | `outputs/stocks/<sym>/results/<sym>_portfolio_curves.csv` | 跳过这块 |
| Tab 2 NLP 效应条形图 | effect_summary（同上） | 跳过 |
| 跨股对比 | `outputs/system/peer_nlp_cross_stock_summary.csv` | 跳过整块 + 提示先跑 peer-cross |
| 最近实验表 | 扫 `outputs/stocks/*/data/*_diagnostic_*.json` | 表为空 + 提示先做第一次采集 |

**关键约束**：所有 loader 函数 try/except 包死，单个文件缺失只让该组件灰显，不让整页崩。

## 缓存策略

所有 `_data_loaders.py` 函数挂 `@st.cache_data(ttl=60)`，参数：`(symbol, mtime)` —— 把文件 mtime 作为入参显式传入，文件更新即缓存失效。统一一个 `_path_mtime(path)` 工具。

实时跑采集的进度条 / 日志区**不缓存**（无意义）。

## 测试策略

### `tests/test_dashboard_components.py`（6 用例）
1. `test_kpi_card_renders_signed_delta`
2. `test_kpi_card_handles_none_value`（缺数据 → "—"）
3. `test_status_badge_color_rules`（12/12 → 绿；10/12 → 黄；<10 → 红）
4. `test_fmt_pct_handles_negative`
5. `test_autosummary_improves_tag`
6. `test_autosummary_missing_field_does_not_raise`

### `tests/test_dashboard_data_loaders.py`（8 用例）
1. `test_load_effect_summary_happy_path`（写一份 fixture CSV，断言解析结果）
2. `test_load_effect_summary_missing_file_returns_none`
3. `test_load_audit_parses_12_checks`
4. `test_load_portfolio_curves_filters_columns`
5. `test_discover_recent_runs_orders_by_mtime`
6. `test_discover_recent_runs_limit_caps`
7. `test_load_cross_stock_summary_returns_empty_df_on_missing`
8. `test_path_mtime_invalidates_cache`（用 monkeypatch 修改 mtime）

### 不写测试
- subprocess 真实执行（手动验证）
- Streamlit 渲染本身（无单元测试 hook）

### 回归基线
现有 84 测试必须全绿。`tests/test_market_impact_addon.py` 因为 grep 范围已含 `src/cli/...` 不受影响。

### 手动验证
1. `streamlit run src/dashboard/main.py` 启动
2. 采集页填 002475，点开始 → 走完一次完整流程 → 自动跳到结果页
3. 结果页核对：5 张 KPI 数字 = effect_summary CSV 实际值
4. 主图能显示买卖点
5. 跨股对比区在 002475 已有 cross_stock 数据时有内容
6. 切到经典视图（pages/9）能正常打开
7. 关掉 outputs 某个文件验证 loader 不崩

## 风险与缓解

1. **subprocess 实时日志读取在 Windows 下可能阻塞**
   - Streamlit 主线程读 stdout 时若 child process 缓冲未 flush，进度条会卡住
   - 缓解：subprocess 启动加 `env={"PYTHONUNBUFFERED": "1"}`；超过 60 秒无输出显示警告条
2. **st.switch_page 在表单提交回调内可能拿不到 session_state 改动**
   - 缓解：提交时不直接 switch_page；改为提交后渲染"完成"按钮，用户点击再 switch（用户可能需要先看完日志）
3. **price_with_trading_actions.png 可能版本旧不匹配当前 episodes**
   - 缓解：loader 比较 PNG 与 trading_log CSV 的 mtime 差，超过 30 分钟显示警告条
4. **5 KPI 在窄屏（笔记本 1366×768）挤成两行**
   - 缓解：CSS 强制 `min-width`；窄屏自动改成 `st.columns([1,1,1,1,1])` → `st.columns([1,1,1])` + `st.columns([1,1])` 分两行
5. **现有 streamlit_app.py 改名后用户书签失效**
   - 缓解：main.py 顶部加 `pages/9_经典视图.py` 路由，所有旧深链 query_params 兼容；改名期保留原文件一个空 shim `from src.dashboard.pages.classic import *`，1 个月后删除
6. **多页 dashboard 初次进入 query_params 没带 symbol**
   - 缓解：结果页若 `symbol is None`，自动取 `discover_recent_runs()[0]` 作默认；若也没有，重定向到采集页

## 验收

- `streamlit run src/dashboard/main.py` 启动后侧边栏有 "数据采集 / 结果总览 / Peer 跨股深度 / SHAP 可解释 / 经典视图"
- 采集页表单提交能跑通 002475 short-demo（episodes=20）并自动跳结果页
- 结果页 5 张 KPI 数字与 effect_summary CSV 完全一致
- 主图能正确叠加 32 Buy + 44 Sell 点
- 关闭某个 outputs 文件，对应组件灰显但页面不崩
- 跑现有 84 测试 + 新增 14 测试全绿
- 笔记本屏（1366×768）下 KPI 不挤成超窄柱
- 经典视图页能正常打开作回退

## 落地工作量

| 子任务 | 估时 | 改动 |
|---|---|---|
| 新建 `main.py` + `pages/` 目录 + 路由 | 0.5h | ~30 行 |
| `_components.py` + `_data_loaders.py` | 1.5h | ~350 行 |
| `pages/1_数据采集.py` | 1.5h | ~250 行 |
| `pages/2_结果总览.py` | 2h | ~350 行 |
| 旧 streamlit_app.py 改名 + 顶部 info banner | 0.3h | 改 2 行 |
| `src/cli/dashboard.py` + `main.py`（项目根）启动路径切换 | 0.3h | 改 4 行 |
| 测试 | 1h | ~14 用例 |
| 手动验证 + 截图存档 | 1h | — |
| **合计** | **~8 小时** | 新增 ~980 行，旧文件保留 |
