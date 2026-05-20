# 完善 Fintech 项目执行计划

> **目标**：本地部署 + 完成 P0/P1/P2 所有未完成功能
> **预计总工时**：5-7 天，分 3 个阶段
> **执行原则**：每阶段完成 → 验证 → 用户确认 → 进入下一阶段

---

## 阶段 0：本地部署（约 1-2 小时）

### 目标
让项目在 Windows + Python 3.9 上跑起来，dashboard 能打开。

### 步骤

| # | 步骤 | 验证标准 |
|---|------|---------|
| 0.1 | 创建 venv 虚拟环境 | `.venv\Scripts\python.exe` 存在 |
| 0.2 | 安装 requirements.txt | `pip list` 显示 torch/transformers/streamlit |
| 0.3 | 跑 `pytest tests/` | 至少不报 import error |
| 0.4 | 启动 streamlit dashboard | 浏览器能打开 http://localhost:8501 |
| 0.5 | 检查跨平台兼容性 | 路径分隔符、编码问题 |

### 风险
- 🟠 torch 国内下载慢（~2GB）→ 必要时换清华镜像
- 🟠 transformers 模型首次运行要下载 FinBERT（~500MB）
- 🟠 macOS 写的代码可能有 `/` vs `\` 问题

---

## 阶段 1：P0 严重问题修复（约 4-6 小时）

### 目标
让项目"看起来正常"，外人能跟着 README 跑起来。

### 步骤

| # | 任务 | 文件 | 验证 |
|---|------|------|------|
| 1.1 | 修硬编码路径 | `README.md` | grep 不到 `/Users/luxinyu/` |
| 1.2 | Dashboard 错误透明化 | `src/dashboard/streamlit_app.py` | 把所有 `except: pass` 改为带 traceback |
| 1.3 | 跑一次完整 demo 生成 outputs/ | `main.py` | 生成至少 1 只股票的 outputs/ |
| 1.4 | 写 quickstart 文档 | `QUICKSTART.md` | 5 步内跑出第一个结果 |
| 1.5 | 提交 P0 成果 | git commit | 一个 P0 commit |

---

## 阶段 2：P1 测试 + 工程化（约 2-3 天）

### 目标
代码可维护、有测试保护、可复跑。

### 步骤

| # | 任务 | 验证 |
|---|------|------|
| 2.1 | 拆 main.py 为子命令 | 用 typer，每子模块 < 200 行 |
| 2.2 | 补 test_ingestion_cache.py | master timeline 去重测试通过 |
| 2.3 | 补 test_news_alignment.py | 新闻→交易日映射测试通过 |
| 2.4 | 补 test_label_leakage.py | 验证目标股票未进训练集 |
| 2.5 | 补 test_dqn_state_shape.py | 8 维状态一致性 |
| 2.6 | 补 test_eval_metrics.py | Sharpe/Sortino/Calmar 公式 |
| 2.7 | `pytest --cov` 覆盖率报告 | 核心模块 > 60% |

---

## 阶段 3：P2 清理（约 半天）

### 目标
代码库整洁，没有死代码。

### 步骤

| # | 任务 | 验证 |
|---|------|------|
| 3.1 | 删 `archive/legacy_src/` | 目录消失，pytest 不挂 |
| 3.2 | 合并 `scripts/cleanup_*` | 11 个脚本 → 3 个 |
| 3.3 | 补 `examples/quickstart.ipynb` | 能 Run All 跑完 |
| 3.4 | 加 README 顶部 dashboard 截图 | 图能显示 |
| 3.5 | 加 `.github/workflows/test.yml` CI | push 后自动跑 pytest |

---

## 跨会话恢复机制

如果 token 不够，每阶段结束时生成 `handoff.md`：

```
当前已完成：
当前正在做：
下一步：
已知问题：
```

新会话只需 `阅读 handoff.md 继续`。

---

## 验收标准（最终）

- [ ] 全新 clone 后能 5 步内跑起来
- [ ] `pytest` 全绿，核心模块覆盖率 > 60%
- [ ] `main.py` < 200 行
- [ ] `archive/` 不存在
- [ ] Dashboard 不再吞异常
- [ ] 有真实的 `examples/sample_outputs/`
