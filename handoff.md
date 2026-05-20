# Handoff — Fintech 项目完善进度

> **本次会话**：2026-05-18 第二次（CSS 修复 + AKShare 集成 + cache.py dtype 修复）
> **上次会话**：2026-05-18 第一次（Dashboard 多页改造 + schema 修正）

---

## 🎯 本次会话主任务

1. 修 Dashboard 字体白底重叠 bug（用户报告）
2. 落地 AKShare 集成 v1（spec 上次写完，这次执行 Tasks 1-7）
3. 顺手发现并修 cache.py 的 symbol dtype 隐患

---

## ✅ 本次会话完成

### 1. CSS 字体色 bug 修复（systematic-debugging 全流程）

**根因**：项目无 `.streamlit/config.toml` + `peer_nlp_dashboard.py` 注入过宽的 `[class*="css"]` 选择器导致部分组件白字白底重叠。同时 `peer_nlp_dashboard.py` 和 `explainer_dashboard.py` 都有未修的 `st.set_page_config` 冲突（handoff #4 标的隐患）。

**修复**：
- 新建 `.streamlit/config.toml` 强制 light 主题 + 显式色值
- 移除 `peer_nlp_dashboard.py:91-103` 的危险全局 CSS + `set_page_config` 冲突
- 移除 `explainer_dashboard.py:56-60` 的 `set_page_config`

副产物：Peer/SHAP 两个子页之前一进就崩，现在能正常进了。

### 2. AKShare 集成 v1（superpowers 全工作流）

**计划文档**：`docs/superpowers/plans/2026-05-18-akshare-data-source.md`（7 task / ~30 步）

执行方式：subagent-driven。5 个 subagent 派遣 + Task 5 因 subagent 鉴权 403 改 inline 完成 + Task 7 手动 smoke。

**新文件**：
```
program/finance_scraper/
├── ohlcv_summary.py       # 从 scraper.py:1677-1729 抽出的纯函数 + DAILY_CONTEXT_PUBLISHER
└── akshare_source.py      # ~200 行 CLI 脚本，CLI 表面与 finance_text_scraper.py 一致

src/data_ingestion/
└── macro_news_pool.py     # ~180 行，CCTV 月份分片 + Baidu snapshot

tests/
├── test_ohlcv_summary.py        # 3 tests
├── test_akshare_source.py       # 7+2 tests (单元 + runner 集成)
└── test_macro_news_pool.py      # 5 tests
```

**修改文件**：
- `requirements.txt`：`akshare>=1.12.0`（实测装到 1.18.60）
- `program/finance_scraper/scraper.py:1677-1729`：替换为 `from .ohlcv_summary import ...` delegation
- `program/finance_scraper/runner.py`：
  - `unsupported_source_reason` 白名单加 `"akshare"`
  - `SCRAPER` 旁加 `AKSHARE_SCRAPER` 常量
  - `run_source` 加 `scraper_path = AKSHARE_SCRAPER if source == "akshare" else SCRAPER`
- `tests/test_ingestion_cache.py`：+ 2 个集成测试

### 3. Task 7 端到端 smoke

实际跑 `python program/finance_scraper/akshare_source.py 002475 -o ... --start 2024-01-01 --end 2024-03-31`，输出 58 行 Q1 2024 数据。

| 指标 | 结果 | 验收 |
|---|---|---|
| CSV schema | 14 列 + UTF-8 中文正确 | ✅ |
| Volume ×100 换算 | ak/tc ratio = 100.00 (std 0) | ✅ |
| Close vs tencent (raw `adjust=""`) | 系统性高 2.3%，100% 天数超 0.5% | ❌ → 修了 |
| Close vs tencent (`adjust="qfq"`) | 待验证（网络不稳重试 3 次都 ProxyError） | 🟡 留下次 |

**修复**：`akshare_source.py:47` 把 `adjust=""` 改成 `adjust="qfq"`，匹配 tencent 的前复权约定。代码已落、单测仍绿，但端到端 qfq diff 没跑成（eastmoney.com 代理瞬断）。

### 4. cache.py symbol dtype 隐患修复

**根因**：`_read_integrated_csv` 用 `pd.read_csv(path)` 不带 dtype，6 位前缀 0 代码（002475 等）会被静默转 int 2475，然后 `_same_symbol_frame` 拒掉 → `build_master_csv` 静默返回 None。

**修复**：`src/data_ingestion/cache.py:377-379` 加 `dtype={"symbol": str}`。

**测试加强**：
- `test_master_csv_dedupes_across_sources` 把 symbol 从 "600519" 改回 "002475"（之前为绕过 bug 用的）
- 新增 `test_read_integrated_csv_preserves_prefix_zero_symbol` 显式回归

### 5. 测试基线变迁

| 节点 | passed | 说明 |
|---|---|---|
| 会话开始 | 123 | 上次会话留下的 |
| Task 1+2 后 | 126 | + 3 ohlcv_summary 测试 |
| Task 3 后 | 131 | + 5 macro_news_pool 测试 |
| Task 4 后 | 138 | + 7 akshare_source 单元测试 |
| Task 5 后 | 140 | + 2 runner 集成测试 |
| Task 6 后 | 142 | + 2 cache 测试 |
| cache.py 修复后 | **143** | + 1 prefix-0 回归测试 |

---

## 🚧 下次会话主任务（按优先级）

### 1️⃣ AKShare Task 7 端到端 qfq 验证（半成品）

代码层 `adjust="qfq"` 改完单测绿，但实际跟 tencent 对 close 没验过（网络挂）。验证命令：

```powershell
.\.venv\Scripts\python.exe program/finance_scraper/akshare_source.py 002475 -o outputs/system/_akshare_smoke_002475_q1_2024_qfq.csv --source akshare --start-date 2024-01-01 --end-date 2024-03-31 --company-name "立讯精密"
```

然后跑 diff 脚本（之前已写好，见本会话历史），acceptance：
- close vs tencent close 差异 > 0.5% 天数 < 2%
- volume ratio 应该仍是 100（不影响）

**如果 qfq 后差异还很大**：可能 tencent 用的是后复权（hfq）不是 qfq。改成 `adjust="hfq"` 再试。

### 2️⃣ macro_news_pool 接入 peer NLP（spec 留的 v2）

当前 macro news 池子已成型（`outputs/system/macro_news/` 下有 cctv_202401.csv 等月份分片 + baidu_snapshot.csv），但**还没接入下游**。spec 第 18 行明确说"v1 只造池子，接入留给下一会话"。

集成方向（待 brainstorm）：把 macro_news 当作 sector-peer 语料的全市场补充，进入 `peer_nlp_cross_stock` 训练。

### 3️⃣ 已知小痛点（可选优化）

- **其他 loader 没缓存**：load_effect_summary / load_audit / load_portfolio_curves 切股票时重读 CSV
- **classic view 首次加载 3-5s**：3584 行重 import，不动它的前提下没法快
- **跑 100-episode demo 拿回"+3.75%"漂亮数字**：约 18 分钟 `python -m src.cli all --symbol 002475 --episodes 100`

### 4️⃣ 长远（之前会话留下的）

- 多跑 3-5 只股票拿真正的跨股对比
- 扩 marketwide universe 到跨板块
- 修 RL trading_env 保留 pre-action state
- GitHub README 加截图
- GPU 加速 + 多 seed + Walk-Forward + t 检验

---

## ❌ 本次会话尝试过但失败/翻车的方法

### 1. Spec 的 `adjust=""` 选错

**症状**：100% 天数 close diff > 0.5%。
**根因**：spec §"非目标 #5" 写"复权 OHLCV ... 与 Tencent 现状对齐"，但既没确认 tencent 的复权约定也没在 plan 里强调要验证。AKShare `adjust=""` = 不复权原始价；Tencent 默认是 qfq。
**教训**：spec 写"与 X 对齐"时必须先看 X 的实际值/约定，否则就是空话。
**修法**：line 47 改 `adjust="qfq"`，单测绿，但端到端验证留下次（网络挂）。

### 2. Subagent D 中途 403

**症状**：派遣 Task 5 的 subagent 跑到一半返回 "Failed to authenticate. API Error: 403 Request not allowed"。
**根因**：未知，可能是 subagent 鉴权配额或瞬时鉴权服务故障。
**修法**：发现 subagent 在挂之前已经落盘了文件改动（runner.py + test 都写完了）。我直接跑 pytest 验证 140 passed → 算 Task 5 完成。
**教训**：subagent 鉴权失败 ≠ 工作没做，要核查文件状态再决定重试还是接管。

### 3. 网络代理瞬断重试 3 次都失败

**症状**：smoke test 第二次跑（qfq 验证）连续 SSL/ProxyError。
**根因**：`push2his.eastmoney.com` 代理瞬断。
**降级**：把端到端 qfq 验证推到下次会话；代码改动留盘 + 单测绿足以证明改动语法正确。

### 4. pandas 默认 dtype 静默吞数据

**症状**：smoke 输出的 CSV 文件里 symbol 是 "002475"（字符串），但 `pd.read_csv` 不带 dtype 时读回来是 int 2475。Task 6 的 subagent 写测试时用 "600519" 绕过此 bug。
**根因**：pandas read_csv 自动类型推断，6 位纯数字被识别为 int64。
**修法**：cache.py:378 加 `dtype={"symbol": str}` + 显式回归测试 + 把 Task 6 测试改回用 "002475"。
**Memory**：已存 `project_fintech_cache_dtype_risk.md`，下次见类似"build_master_csv 静默返 None"/"cache 看着有数据但下游为空"先查这里。

---

## 🎯 验收快速通过命令

```powershell
cd F:\claude-output\Fintech-data-scratching-and-analysis
.\.venv\Scripts\Activate.ps1

# 1. 测试（应输出 143 passed）
pytest tests/ -q

# 2. 启动 dashboard（白字 bug 应已修）
.venv\Scripts\python.exe -m streamlit run src\dashboard\main.py

# 3. AKShare 单跑（绕开 cache 短路）
python program/finance_scraper/akshare_source.py 002475 -o outputs/system/_akshare_q1_qfq.csv --source akshare --start-date 2024-01-01 --end-date 2024-03-31 --company-name "立讯精密"

# 4. AKShare 通过 src.cli ingest（会走 cache 短路逻辑，需删现有 csv 才会触发）
python -m src.cli ingest --symbol 002475 --sources akshare --start 2024-01-01 --end 2024-03-31
```

---

## 💬 下次会话恢复指令

```
阅读 F:/claude-output/Fintech-data-scratching-and-analysis/handoff.md。
本次会话主任务（按优先级）：
1. AKShare Task 7 端到端 qfq 验证（代码已改，等网络再跑 + 看 diff）
2. macro_news_pool 接入 peer NLP（spec 留的 v2，需要先 brainstorm）
3. 可选：跑 100-episode 002475 demo 拿回"+3.75%"漂亮数字
```
