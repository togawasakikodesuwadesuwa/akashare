# 实时辅助交易（双轨）与仪表盘

> 更新：2026-08-09  
> 定位：手工执行 + 计划再平衡；**不自动下单**。推送走 PushPlus → 微信。

## 1. 能力总览

| 能力 | 时机 | 说明 |
|------|------|------|
| 计划轨 · 早盘可挂单 | 交易日 ~10:00（一次） | `price-alerts` + 实时价 + 兴业现金 |
| 盘中到价 / 急涨跌 | 每 15 分钟 | P0 限价止损；P1 **持仓异动**（见下） |

### 持仓异动提醒（P1）

- **已启用**：`akq-intraday.timer` → `jobs.intraday_alerts` → `akq/notify/move_alerts.py`
- **监控范围**：`portfolio-profile` 兴业账户有代码的持仓 + `intraday-config.move.extra_symbols`
- **默认阈值**：跌 ≥4% / 涨 ≥6%（可按标的覆盖，如建行更敏感）；边沿触发，回落后才再提醒
- **推送内容**：现价、今日涨跌、市值/股数、持仓盈亏%、关联 `price-alerts` 计划动作
- **调阈值**：改 `data/intraday-config.json` → `move`，部署或 scp 到服务器后下一轮生效
- **验收**：`python -m jobs.intraday_alerts --force --dry-run`
- **保存持仓时**：仪表盘「持仓更新」保存成功后会清空 `reports/intraday_move_state.json`（本机同步服务器时一并清空远程状态），以便新持仓可立即再次触发提醒
| 计划轨 · 尾盘仍可执行 | 交易日 ~14:30（一次） | 无事则跳过 |
| 策略轨 · 收盘差额 | daily 16:30 后 | 核心篮子 + 卫星名单 vs 实盘；计划持仓单独列出 |
| 收盘摘要 / 价格告警 | daily 后 | 原有 rebalance 摘要 + **观察 Top10** + 日线到价 |
| 任务失败告警 | daily / intraday 异常 | PushPlus 通知 |

### 观察池（日频）

- **定位**：同 v6 分数的延长关注名单；**不是**目标仓 / 买卖建议
- **规则**：排除已持有；纯分排序 + 粘性（缓冲 Top15、最短留存 3 日、连续 2 日掉出缓冲才剔）；展示 Top10
- **标签**：同簇 / 互补 / 中性（按 `portfolio-profile` 暴露簇，宽基为结构缺口）
- **推送**：并入 16:30 收盘摘要末节；深读见仪表盘首页「观察池」
- **产物**：`reports/watchlist_{strategy}_{date}.json`、`data/watchlist_state_{strategy}.json`
- **验收**：`python -m jobs.daily --notify-only --dry-run-notify --strategy v6 --date YYYYMMDD`

### 差额口径（避免噪音）

- **核心**：`IDX:*` 目标 vs 映射 ETF 篮子（见 `data/intraday-config.json` → `delta`）
- **卫星**：仅策略 Top 名单进出
- **计划持仓（discretionary）**：牧原/紫金/万华/建行等，**不**当作相对策略 0% 的「超配」

## 2. 服务器访问

| 项 | 值 |
|----|-----|
| SSH | `ssh akq`（先配置 `~/.ssh/config`，HostName 填你的服务器地址） |
| 仪表盘（推荐） | **http://YOUR_SERVER_HOST:8112/akq/** |
| 认证 | Basic Auth；账号密码由服务器 `.secrets` 目录提供（勿入库） |
| 备用隧道 | `ssh -L 8501:127.0.0.1:8501 akq` → http://127.0.0.1:8501/akq/ |
| 本机仪表盘 | `python -m jobs.dashboard` → http://127.0.0.1:8501（无 `/akq` 前缀） |

systemd：

- `akq-daily.timer` — 周一至周五 16:30
- `akq-intraday.timer` — 交易日每 15 分钟（脚本内再判时段）
- `akq-dashboard.service` — Streamlit（`127.0.0.1:8501`，经 nginx `/akq/` 反代）

部署：

```bash
python scripts/remote_exec.py deploy   # 含 dashboard 安装/重启
```

## 3. 如何更新持仓

1. 打开仪表盘 → 侧栏 **持仓更新**
2. 「快捷记账」或改明细（含**股数**；买卖会加权成本并重算盈亏）
3. **保存持仓**
   - **在服务器仪表盘**：保存即写 `/opt/akq/data/portfolio-profile.json`，盘中/差额立即生效
   - **在本机仪表盘**：勾选「保存后同步到服务器」会 `scp` 到 `akq:/opt/akq/...`
4. `updated_at` 超过约 3 天会在推送里提示过期（`portfolio_stale_days`）

相关文件：

- `data/portfolio-profile.json` — 实盘快照（gitignore，不同步进 git）
- `data/price-alerts.json` — 计划限价/止损
- `data/intraday-config.json` — 时段、窗口、异动、差额映射

## 4. 关键代码

| 模块 | 路径 |
|------|------|
| 持仓读写 / 股数盈亏 / scp | `akq/portfolio/profile.py` |
| 持仓更新页 | `akq/dashboard/portfolio_page.py` |
| 计划窗口推送 | `akq/notify/exec_window.py` |
| 策略差额推送 | `akq/notify/portfolio_delta.py` |
| 任务失败 | `akq/notify/job_failure.py` |
| 盘中编排 | `akq/notify/intraday.py` ← `jobs/intraday_alerts.py` |
| 日频通知 | `jobs/daily.py`（`--notify-only` / `--dry-run-notify`） |
| 观察池 | `akq/signals/watchlist.py`、`akq/portfolio/clusters.py` |
| Dashboard 服务 | `deploy/akq-dashboard.service`、`scripts/server_dashboard.sh`、`scripts/server_setup_dashboard.sh` |

## 5. 验收命令

```bash
# 早盘窗口文案（不推送）
python -m jobs.intraday_alerts --force --force-window morning --dry-run

# 仅测收盘摘要 + 差额（不跑数据/信号）
python -m jobs.daily --notify-only --dry-run-notify --strategy v6 --date YYYYMMDD

# 服务器上同上（加 PYTHONPATH=/opt/akq，用 .venv/bin/python）
```

## 6. 刻意未做

- 自动下单 / 券商 API  
- 组合级浮亏、相关持仓同向踩踏  
- 挂单成交状态机、截图 OCR  
- `price-alerts` 管理 UI  
- 观察池：第二套打分、新闻叙事、「建议买」措辞、自动写入限价、盘中重算、独立第二条推送 

## 7. 分工提醒

- **重计算**（update_data / 因子 / 回测 / daily 信号）只在服务器  
- **本机**：改代码、看仪表盘、SSH/scp、拉报告  
- 改仪表盘代码后：本机需重启 8501；服务器 `systemctl restart akq-dashboard`
