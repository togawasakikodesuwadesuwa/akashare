# AkShare A股量化系统（MVP）

面向上班族的日频量化交易MVP：**Tushare Pro** 拉取全A数据入 MySQL → 生成择时+选股信号 → 回测与回撤控制 → 每天收盘后自动产出执行清单。

## 运行约定（重要）

| 环境 | 职责 |
|------|------|
| **服务器** `/opt/akq` | 数据拉取、因子、信号、回测、日频任务（唯一计算环境） |
| **本机** | 改代码、Streamlit 查看、SSH 看进度、拉取报告 |
| **服务器仪表盘** | 持仓更新与信号查看（见下） |

本机 SSH 别名（密钥 `~/.ssh/id_akq`）：

```
Host akq
  HostName YOUR_SERVER_HOST
  User root
  IdentityFile ~/.ssh/id_akq
  IdentitiesOnly yes
```

常用本机命令：

```bash
python scripts/remote_exec.py status          # 查看服务器进度
python scripts/remote_exec.py pull-reports    # 拉取报告到本机 reports/
python scripts/remote_exec.py deploy          # 同步代码到服务器（不覆盖远程 .env）
python scripts/remote_exec.py factors         # 服务器启动因子补全
python scripts/remote_exec.py backtest        # 服务器启动长跑回测
python scripts/remote_exec.py daily           # 启用日频 timer 并立即跑一轮
python -m jobs.dashboard                      # 本机仪表盘
```

**实时辅助交易（双轨推送 + 持仓页）**：见 [`docs/assist-trading.md`](docs/assist-trading.md)。  
服务器仪表盘：http://YOUR_SERVER_HOST:8112/akq/ （账号见服务器 `redacted`）。

部署后服务器会启用 `akq-daily.timer`：**每个交易日（周一至周五）16:30** 自动跑 `update_data` + `v6` 信号；非交易日只更新数据、跳过信号。另有 `akq-intraday.timer`（盘中告警）、`akq-ruankao.timer`（每天 10:00 软考报名微信提醒）与 `akq-dashboard.service`。日志：`/opt/akq/logs/daily.log`。

**禁止**在本机执行 `jobs.update_data` / `run_factors_batch` / 长区间回测。

## 1. 环境准备

- Python 3.10+（建议 3.11）
- 可用的 MySQL 实例与一个数据库（你已具备）

安装依赖：

```bash
python -m pip install -r requirements.txt
# 开发/跑测试
python -m pip install -r requirements-dev.txt
```

## 2. 配置

复制并编辑 `.env.example` 为 `.env`，至少配置：

- `AKQ_DATA_PROVIDER=tushare`（本项目仅支持 Tushare）
- `TUSHARE_TOKEN`（[Tushare Pro](https://tushare.pro) 个人中心获取）
- MySQL 连接项（`AKQ_MYSQL_*`）

```bash
copy .env.example .env
```

## 3. 初始化数据库表

```bash
python -m jobs.init_db
```

## 4. 更新数据（增量拉取入库）

示例：拉取最近 30 个自然日数据（会自动按交易日历对齐）

```bash
python -m jobs.update_data --days 30
```

## 5. 生成信号（T日收盘后算，T+1执行）

```bash
python -m jobs.run_signal --date 20260414
```

输出会写入 `reports/`，同时写入数据库 `sig_targets`。

## 6. 回测

```bash
python -m jobs.run_backtest --start 20220101 --end 20260414
python -m jobs.run_backtest --start 20220101 --end 20260414 --strategy v2
```

## 7. 多策略对比回测

```bash
# 全量对比（需 MySQL 有行情数据）
python -m jobs.run_backtest_compare --start 20220101 --end 20260414

# 数据库不可用时自动降级为择时层离线对比
python -m jobs.run_backtest_compare --start 20220101 --end 20260414 --skip-signals
```

## 8. 策略版本

| ID | 说明 |
|----|------|
| v1 | 动量选股 + MA200 单层闸门（原版） |
| v2 | 多层闸门（MA200+股债利差+拥挤度）+ 涨停妖股避雷 |
| v4 | v2 闸门 + 温和反转选股权重 |
| v5 | v2 闸门 + 70% 中证500 + 30% Top10 个股 |
| v6 | **省心推荐**：v2 闸门 + 90% 中证500 + 10% Top3 个股 + 新闻避雷 |

生成信号示例：

```bash
# 省心型（推荐）：服务器 timer 每天 16:30 自动跑；本机也可手动触发
python scripts/remote_exec.py daily
# 或服务器上：systemctl start akq-daily.service

# 手动生成某日信号
python -m jobs.run_signal --date 20260414 --strategy v6
```

## 9. 可视化仪表盘

本地 **Streamlit** 仪表盘，一条命令查看回测报告、最新信号与择时闸门。

```bash
python -m pip install streamlit
python -m jobs.dashboard
```

浏览器打开 http://localhost:8501

| 页面 | 功能 |
|------|------|
| 首页 | v6 最新持仓、择时闸门、总仓位 |
| 数据驾驶舱 | 市场宏观与仓位参考 |
| 学区决策 | 杭州小学多区对比、落户可行性、购房测算（见下方数据维护） |
| 回测对比 | 读取 `reports/backtest_compare_*.json`，净值/回撤曲线 |
| 数据状态 | 最近一次 `update_data` 入库结果（脱敏） |

说明：回测页无需数据库；首页信号需先运行 `python -m jobs.daily --strategy v6`。仪表盘仅用于本地，请勿暴露到公网。

### 学区决策数据维护

学区页读取 [`data/hangzhou-schools.json`](data/hangzhou-schools.json)，**不爬取**实时房价，需手工更新：

| 字段 | 更新时机 | 来源 |
|------|----------|------|
| `warning_2025/2026/2027` | 每年 4–5 月招生季 | 浙里办「入学早知道」 |
| `latest_settle_date` | 同上 | 教育局公布的一表生最晚落户时间 |
| `min_price_wan` / `community_details` | 每季度 | [hzxqf.com](https://www.hzxqf.com)、[xuequfang.com](https://hz.xuequfang.com) 成交简报；无简报时用贝壳参考挂牌 |
| `feasibility_2029` | 预警更新后 | 结合落户年限与预警趋势人工判断 |

**房价不是 API 实时数据**：JSON 存参考最低价，页面通过贝壳/链家外链查看实时挂牌。

## 10. Linux 服务器长跑回测（本机可关机）

适用于全策略信号 + 回测（v1–v6）等耗时任务。数据写入**现有远程 MySQL**，进度落在服务器 `reports/` 目录。

### 一次性部署（服务器）

```bash
cd /opt && git clone <你的仓库> akq && cd akq
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # 填入 AKQ_MYSQL_* 与 TUSHARE_TOKEN
chmod 600 .env
export AKQ_PYTHON=/opt/akq/.venv/bin/python
$AKQ_PYTHON -m jobs.init_db
$AKQ_PYTHON -m jobs.remote_status --brief
```

确保服务器 IP 已加入 MySQL 白名单，且能访问 Tushare API。

### 启动长跑（systemd 推荐）

```bash
sudo useradd -r -m -s /bin/bash akq || true
sudo chown -R akq:akq /opt/akq
chmod +x /opt/akq/scripts/server_backtest_all.sh
sudo cp deploy/akq-backtest.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable akq-backtest
sudo systemctl start akq-backtest
sudo systemctl status akq-backtest
```

默认参数见 [`deploy/akq-backtest.service`](deploy/akq-backtest.service)（区间 20210104–20260707、50 万资金、五策略）。任务失败 60 秒后自动续跑；成功完成后 exit 0 不再重启。

### 本机查看进度（无需保持开机）

```bash
# 日志
ssh user@server "tail -f /opt/akq/logs/server_backtest.log"

# 进度摘要
ssh user@server "cd /opt/akq && .venv/bin/python -m jobs.remote_status"

# 拉回报告
scp user@server:/opt/akq/reports/backtest_compare_*.md ./reports/
```

### 手动单次运行

```bash
cd /opt/akq && source .venv/bin/activate
export AKQ_PYTHON=$PWD/.venv/bin/python
./scripts/server_backtest_all.sh
```

环境变量：`AKQ_START`、`AKQ_END`、`AKQ_STRATEGIES`、`AKQ_INIT_CASH`（建议 500000）、`AKQ_FORCE_REGEN=1`（清空后重算）。

各策略 checkpoint：`reports/signal_batch_progress_v1.json` … `signal_batch_progress_v6.json`（互不覆盖）。

### 断点状态与因子预计算

```bash
# 查看因子/信号/回测进度
python -m jobs.resume_pipeline --status-only

# 可选：预计算缺失因子（加速后续信号日；默认可跳过，信号日按需计算）
python -m jobs.run_factors_batch --start 20210104 --end 20260707 --batch-size 5 --loop --max-batches 9999
```

流水线总状态：`reports/pipeline_state.json`（`phase=done` 表示信号齐全且已有回测报告）。

<details>
<summary>旧版 FastAPI + React（可选，需 Node.js）</summary>

```bash
python -m akq.api.main          # 终端 1
cd web && npm install && npm run dev   # 终端 2 → http://localhost:5173
```

</details>

