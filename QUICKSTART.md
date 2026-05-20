# Quickstart 快速上手

5 步内跑出第一个实验结果。完整文档请看 [README.md](README.md)。

---

## 前置要求

- Python **3.9+**（推荐 3.10）
- 8GB+ 内存（torch + transformers 较占内存）
- 5GB+ 磁盘（含 FinBERT 模型缓存）
- 联网（首次运行要下 FinBERT 和爬 A 股新闻）

## 步骤

### 1. 克隆 + 装环境

```bash
git clone https://github.com/RyanLu0203/Fintech-data-scratching-and-analysis.git
cd Fintech-data-scratching-and-analysis
python -m venv .venv
```

**激活虚拟环境**：

| 系统 | 命令 |
|------|------|
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |
| Windows CMD | `.venv\Scripts\activate.bat` |
| macOS / Linux | `source .venv/bin/activate` |

### 2. 装依赖

```bash
# Windows 用户先装 greenlet 二进制版（避免编译失败）
pip install "greenlet==3.0.3" --only-binary=:all:

# 装全部依赖
pip install -r requirements.txt
```

> 时间提示：torch + transformers 大约 500MB，首次会下载 5-15 分钟。
> 如果国内网络慢，加 `-i https://pypi.tuna.tsinghua.edu.cn/simple/` 用清华源（但部分新版本镜像可能没同步）。

### 3. 跑测试确认环境正常

```bash
pytest tests/ -v
```

期望：8 个测试文件全部通过或 skip，不应有 import error。

### 4. 启动 Dashboard

```bash
streamlit run src/dashboard/peer_nlp_dashboard.py
```

浏览器自动打开 http://localhost:8501。

### 5. 跑第一个实验

在 Dashboard 左侧面板填：

| 字段 | 示例值 |
|------|--------|
| Target symbol | `002475` |
| Company name | `立讯精密` |
| Start date | `2024-01-01` |
| End date | `2026-04-30` |
| DQN episodes | `200`（先小一点测试） |
| Peer corpus scope | `sector_only` |

点 **Run target experiment**，等待 5-20 分钟（视网络和算力）。

完成后看：
- `outputs/stocks/002475/results/` — 核心 CSV 指标
- `outputs/stocks/002475/reports/` — 诊断报告

---

## 命令行替代方式（不用 Dashboard）

```bash
python main.py \
  --symbol 002475 \
  --company-name 立讯精密 \
  --start-date 2024-01-01 \
  --end-date 2026-04-30 \
  --run-ingestion --run-nlp --run-rl --run-ablation \
  --run-market-impact-nlp \
  --use-sqlite \
  --episodes 200
```

---

## 常见问题

### ❌ greenlet 编译失败
**症状**：`error: Microsoft Visual C++ 14.0 or greater is required`
**解决**：单独装预编译版本
```bash
pip install "greenlet==3.0.3" --only-binary=:all:
```

### ❌ FinBERT 下载失败
**症状**：HuggingFace 连接超时
**解决**：设置镜像
```bash
# Windows
$env:HF_ENDPOINT="https://hf-mirror.com"
# macOS/Linux
export HF_ENDPOINT=https://hf-mirror.com
```

### ❌ A 股新闻爬取为空
**症状**：`Coverage = 0` 或 `news count = 0`
**解决**：换数据源 `--sources tencent,sina` 或扩大日期范围

### ❌ DQN 训练慢
**解决**：减小 episodes（`--episodes 50` 用于快速测试），或装 CUDA torch

---

## 验证安装成功

跑这条最小命令，应该 30 秒内返回不报错：

```bash
python -c "import torch, transformers, pandas, streamlit, sqlalchemy; print('OK', torch.__version__)"
```

输出例：`OK 2.8.0`
