# AKShare 数据源集成 — 设计稿 (v1)

> 日期：2026-05-17
> 状态：已与用户对齐，待 spec 审阅后进入 writing-plans
> 关联：handoff.md 第 222-256 行 "下次会话主任务：AKShare 数据源集成"

## 目标

为 Fintech 项目的数据采集层接入 AKShare，作为现有 Tencent/EastMoney/Yahoo 手写 scraper 的同级源。优先用于 A 股日线 OHLCV 的稳定回看，并顺带提供宏观新闻语料池以缓解现有 sector-peer 语料不足的问题。

## 非目标

- 替换或重构现有 `program/finance_scraper/scraper.py`（2045 行）。
- 接入 AKShare 的个股新闻 `stock_news_em`（历史回看不如 Tencent）。
- 接入研报维度 `stock_research_report_em`（需新 schema + 下游消费链，工作量大）。
- 美股 / 港股扩展。
- 复权 OHLCV（与 Tencent 现状对齐，未来加 `--adjust` 旗标再说）。
- 把宏观新闻接入 sector/marketwide peer NLP pipeline（v1 只造池子，接入留给下一会话）。
- AKShare 池子的自动轮转/归档。

## 关键设计决策（与用户多选确认）

| 决策 | 选择 | 弃用方案 |
|---|---|---|
| 集成点 | `program/finance_scraper/runner.py` 的源回退链（新增 `akshare` 源名） | 在 src/data_ingestion/{MarketIngestor,NewsIngestor} 加方法（这俩类生产路径根本没用）；hybrid |
| v1 范围 | OHLCV (`stock_zh_a_hist`) + 宏观新闻 (`news_cctv` / `news_economic_baidu`) | 个股新闻、研报 |
| 宏观新闻接入方式 | 独立语料池 `outputs/system/macro_news/`，不污染主集成 CSV | 广播填入 event_titles；混合 |
| akshare 源输出 | OHLCV + 共享 ohlcv_summary 生成的伪事件（schema 与 tencent 100% 一致） | 仅价格留空 event_*；akshare 自己拼文本 |
| 宏观新闻刷新触发 | ingest 时顺带（sources 含 akshare 时），mtime TTL 24h 控制复用 | 单独 supplement-macro-news 子命令；双路径 |

## 架构

### 新增文件

- `program/finance_scraper/akshare_source.py`（~180 行 CLI 脚本）
  - 命令行参数：`symbol --start-date --end-date --output [--news-count --company-name --require-news --pause]`，与 finance_text_scraper.py 入口约定保持一致，便于 runner.py 复用 `run_source()`。
- `src/data_ingestion/macro_news_pool.py`（~100 行）
  - 公共 API：`refresh_macro_news_pool(start_date, end_date, force=False) -> None`、`load_macro_news(start_date, end_date) -> pd.DataFrame`。
- `program/finance_scraper/ohlcv_summary.py`（~40 行）
  - 从现有 `scraper.py` 抽出的 `generate_ohlcv_summary(row: dict) -> dict` 纯函数，akshare_source.py 与原 scraper 共用。**风险见 §风险**。
- `tests/test_akshare_source.py`、`tests/test_macro_news_pool.py`、`tests/test_ohlcv_summary.py`

### 修改文件

- `program/finance_scraper/runner.py`
  - `unsupported_source_reason()` 白名单加 `"akshare"`。
  - `run_source()` 加分支：`if source == "akshare":` → subprocess 调 akshare_source.py。
  - 其他逻辑（fallback 循环、diagnostic JSON 写盘、错误归因）不变。
- `program/finance_scraper/scraper.py`
  - 把 OHLCV-summary 生成逻辑替换成 `from ohlcv_summary import generate_ohlcv_summary`。**逻辑不改、仅函数迁移**。
- `requirements.txt`：新增 `akshare>=1.12.0`。

### 不动的文件（重要）

- `src/data_ingestion/ingestion.py`：runner 这一层已经把 sources 透传出去，上层无感。
- `src/data_ingestion/cache.py`：schema 完全一致，缓存、master CSV 合并、gap 算法天然复用。
- `src/data_ingestion/market_ingestor.py` / `news_ingestor.py`：确认是遗留 skeleton，本任务**不动**它们。handoff 描述"在 MarketIngestor 加 fetch_akshare"的措辞在落地后由 handoff 文档自身修正。
- 下游所有消费方（NLP、RL、dashboard）：零改动。

## 数据流

```
src/cli/pipeline.py → run_ingestion(IngestionConfig(sources="akshare,tencent", ...))
    ↓
src/data_ingestion/ingestion.py
    ├─ 命中缓存？→ 直接返回（行为不变；akshare 不被调用）
    └─ 否 → _run_existing_scraper() → subprocess
        ↓
program/run_scraper.py → finance_scraper/runner.py
    sources = ["akshare", "tencent"]  ← split by ","
    for source in sources:
        if source == "akshare":
            subprocess → akshare_source.py
                1. ak.stock_zh_a_hist(symbol, period="daily", start_date, end_date, adjust="")
                2. 列名映射（中文 → 英文 schema）
                3. macro_news_pool.refresh_macro_news_pool(start, end)
                     · 检查 outputs/system/macro_news/*.csv mtime
                     · 若 <24h 且范围已覆盖 → no-op
                     · 否则 ak.news_cctv(逐日) + ak.news_economic_baidu() 拉取，原子写月份分片
                4. 复用 ohlcv_summary.generate_ohlcv_summary 生成 event_*
                5. 写最终 CSV（data_source="akshare"）
            returncode == 0 ? → 成功，复制到 final_output，跳出循环
            returncode != 0 ? → 尝试 tencent
        if source == "tencent":
            原 run_source 路径（不动）
    ↓
final_output 是单一 CSV，schema 与现状 100% 一致
    ↓
下游（cache.py / fetch_market_data / fetch_news_data / NLP / RL）零改动
```

### 关键不变量

1. **CSV schema 严格不变**：`date, symbol, open, high, low, close, volume, event_titles, event_summaries, event_publishers, event_links, event_count, data_source, company_name` —— 仅 `data_source` 增加 `"akshare"` 这个取值。
2. **runner.py "首个成功源即停"语义不变**：sources 仍是回退链不是合并链。
3. **缓存键不含 sources**：`(symbol, start_date, end_date)` 是命中键。已存档的 tencent 数据视为可信，重复 ingest 不会触发 akshare（强制走 akshare 需 `reuse_existing_csv=False`）。
4. **master CSV 跨源去重**：同一 `(symbol, date)` 若 akshare 和 tencent 都来过，保留先来的，warning 显示丢弃方。
5. **macro_news 与主 CSV 解耦**：macro_news 失败不阻断 OHLCV；主 CSV 不依赖 macro_news 是否新鲜。

## AKShare API 契约

### OHLCV：`ak.stock_zh_a_hist`

调用：
```python
ak.stock_zh_a_hist(symbol="002475", period="daily",
                   start_date="20240101", end_date="20260430",
                   adjust="")
```

| AKShare 返回列 | 我方 schema | 处理 |
|---|---|---|
| 日期 | `date` | `pd.to_datetime` |
| 股票代码 | `symbol` | 统一成 6 位 |
| 开盘 / 收盘 / 最高 / 最低 | `open` / `close` / `high` / `low` | float |
| 成交量 | `volume` | 单位 "手" × 100 → "股"（需实数据校准） |
| 成交额、振幅、涨跌幅、涨跌额、换手率 | （丢弃） | v1 不入 schema |

Symbol 规整：入口 `re.sub(r"[^\d]", "", symbol)[-6:]`。

### 宏观新闻

| API | 历史回看 | 调用粒度 | 落盘文件 |
|---|---|---|---|
| `ak.news_cctv(date="YYYYMMDD")` | ✅ | 单日 | `outputs/system/macro_news/cctv_<YYYYMM>.csv`，按月分片 |
| `ak.news_economic_baidu()` | ❌（只有当前快照） | 无日期参数 | `outputs/system/macro_news/baidu_snapshot.csv`，去重 append |

统一 schema：`date, source, title, content, url`。`source ∈ {"cctv", "baidu"}`。

TTL：mtime < 24h 且范围已覆盖 → no-op。

## 异常路径

| akshare_source.py 内的情况 | 退出码 | runner 行为 | 是否写 CSV |
|---|---|---|---|
| `import akshare` 失败 | 2 | fallback tencent | 否 |
| `stock_zh_a_hist` 抛异常 | 1 | fallback tencent | 否 |
| 返回 None / empty DF | 1 | fallback tencent | 否 |
| 日期全在请求范围外 | 1 | fallback tencent | 否 |
| 部分覆盖（≥1 个交易日） | 0 | 视为成功，gap 算法补 | 是 |
| OHLCV OK 但宏观新闻刷新失败 | 0 | 视为成功，stderr warning | 是 |

`macro_news_pool.refresh_macro_news_pool()` 内部 try/except 包死，**绝不向外抛**。失败时 logger.warning + 写 `outputs/system/macro_news/.last_error.json`。

## 并发与原子性

- akshare_source.py 是短生命周期 subprocess，无锁需求。
- 多股并行 ingest 可能同时 refresh macro_news pool。方案：`tempfile.NamedTemporaryFile` + `os.replace` 原子落盘。最坏情况双写互相覆盖一次，**幂等**。

## 测试策略

### `tests/test_akshare_source.py`（~7 个用例）
1. `test_symbol_normalization` — `002475.SZ` / `SZ002475` / `sz002475` 归一到 `002475`。
2. `test_ohlcv_field_mapping` — mock akshare 中文列名 DF，断言输出英文列。
3. `test_volume_unit_conversion` — 手 → 股的 ×100 校准。
4. `test_empty_dataframe_triggers_exit_1` — mock 空 DF，断言 SystemExit(1) 且未写 CSV。
5. `test_akshare_import_failure_exits_2` — monkeypatch import 失败。
6. `test_generated_ohlcv_summary_reused` — 断言 event_titles 用了共享 ohlcv_summary 模板。
7. `test_csv_schema_matches_tencent_baseline` — 用历史 tencent CSV 做 baseline，断言列名/类型一致。

### `tests/test_macro_news_pool.py`（~5 个用例）
1. `test_refresh_skips_when_cache_fresh` — mtime < 24h → no network call。
2. `test_refresh_writes_monthly_shard` — 范围拉取，断言 cctv_<YYYYMM>.csv 出现。
3. `test_load_filters_by_date_range`。
4. `test_refresh_failure_does_not_raise` — 网络失败静默 + warning。
5. `test_atomic_write` — 并发模拟，最终文件可读完整。

### `tests/test_ohlcv_summary.py`（~3 个用例）
1. 模板输出格式稳定。
2. 涨跌不同方向的措辞分支。
3. 与现有 scraper.py 抽出前的 baseline 输出一致（用 golden file）。

### 改动的现有测试
- `tests/test_ingestion_cache.py` 加 2 个用例：
  - cache 命中不调 runner。
  - master CSV 允许 akshare/tencent 混存，按日期去重。

### 回归基线
现有 84 测试必须全绿。

### 手动验证（不入自动化）
- `python -m src.cli ingest --symbol 002475 --sources akshare --start 2024-01-01 --end 2024-03-31` with `reuse_existing_csv=False`。
- diff akshare 与已存 tencent 的 close：差异 > 0.5% 天数比例 < 2%。
- volume 差异 > 5% 天数比例 < 5%。
- 写到 `outputs/system/akshare_vs_tencent_002475_q1_2024.csv`。

## 风险与缓解

1. **AKShare 上游依赖东方财富/新浪**——上游改 API → akshare 包挂。**缓解**：fallback tencent + runner diagnostic JSON 留痕。
2. **`stock_zh_a_hist` 成交量单位**——文档说"手"，实测部分接口给"股"。**缓解**：执行阶段先用真实数据 sanity check 校准 ×100 系数。
3. **抽 ohlcv_summary 函数动到 2045 行 scraper.py**——可能引入 regression。**缓解**：抽函数前后各跑一次全量测试 + golden file diff。**降级方案**：若抽出过程不顺，改为在 akshare_source.py 复制 ~30 行模板 + 注释 dupe。
4. **macro_news 体积膨胀**——20-30 MB/年。**缓解**：按月分片便于手动轮转；v1 不做自动归档。
5. **akshare 包+依赖共 ~50 MB**——venv 已 4-5 GB，不构成压力。

## 验收

- 现有 84 测试 + 新增 ~15 测试全绿。
- 002475 用 `sources=akshare,tencent` 跑完一遍 ingest，CSV schema 与历史 tencent 版本 diff 仅 `data_source` 列取值差异。
- akshare-vs-tencent close 差异 < 0.5% 天数比例 < 2%。
- macro_news pool 至少 1 个月份分片落盘，`load_macro_news` 能正确按日期范围过滤。
- runner diagnostic JSON 出现 `"akshare"` 作为 attempt source 名，且失败时正确切到 tencent。
