from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from akq.backtest.metrics import compute_metrics
from akq.config import get_settings
from akq.data.tushare_market_timing import load_index_close_frame, load_market_timing_frame
from akq.signals.timing import _compute_timing_v1, _compute_timing_v2

log = logging.getLogger("akq.backtest.timing_backtest")

INIT_CASH = 1_000_000.0


def _build_index_history(index_df: pd.DataFrame) -> pd.DataFrame:
    df = index_df.sort_values("trade_date").copy()
    df["ma200"] = df["close"].astype(float).rolling(200).mean()
    return df


def _exposure_on_date(
    mode: str,
    trade_date: dt.date,
    index_hist: pd.DataFrame,
    mkt: pd.DataFrame,
    index_code: str,
) -> float:
    idx_slice = index_hist[index_hist["trade_date"] <= trade_date]
    if mode == "v1":
        exp, _ = _compute_timing_v1(idx_slice, trade_date, index_code)
    elif mode == "v2_floor":
        exp, _ = _compute_timing_v2(idx_slice, mkt, trade_date, index_code, floor=0.2)
    else:
        exp, _ = _compute_timing_v2(idx_slice, mkt, trade_date, index_code, floor=0.0)
    return float(exp)


def run_timing_comparison(
    start_date: str = "20220101",
    end_date: str = "20260414",
    rebalance_step: int = 5,
) -> str:
    """
    择时层离线对比：从 MySQL 读取指数与择时数据，无需 AkShare。
    """
    Path("reports").mkdir(parents=True, exist_ok=True)
    d0 = dt.datetime.strptime(start_date, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end_date, "%Y%m%d").date()
    index_code = get_settings().timing_index

    warm_start = d0 - dt.timedelta(days=500)
    idx = load_index_close_frame(index_code, warm_start, d1)
    if idx.empty:
        raise RuntimeError(
            f"库内无指数 {index_code} 数据，请先运行：python -m jobs.update_data --start {start_date} --end {end_date}"
        )

    mkt = load_market_timing_frame(warm_start, d1)
    index_hist = _build_index_history(idx)

    idx = idx[idx["trade_date"] >= d0].copy()
    idx["trade_date"] = pd.to_datetime(idx["trade_date"])
    idx = idx.set_index("trade_date").sort_index()
    idx["close"] = idx["close"].astype(float)
    idx["ret"] = idx["close"].pct_change().fillna(0.0)

    bench_nav = INIT_CASH * (1 + idx["ret"]).cumprod()
    bench_df = pd.DataFrame({"trade_date": bench_nav.index, "nav": bench_nav.values}).reset_index(drop=True)

    results = []
    nav_paths = {}
    trade_dates = [x.date() for x in idx.index]

    for mode, label in [
        ("v1", "v1 择时(MA200)"),
        ("v2", "v2 择时(多层闸门)"),
        ("v2_floor", "v2_floor 择时(保底20%)"),
    ]:
        exp_map = {
            d: _exposure_on_date(mode, d, index_hist, mkt, index_code) for d in trade_dates
        }
        exp_s = pd.Series(exp_map)
        exp_s.index = pd.to_datetime(exp_s.index)
        exp_s = exp_s.reindex(idx.index).ffill().fillna(1.0)
        if rebalance_step > 1:
            mask = np.zeros(len(exp_s), dtype=bool)
            mask[::rebalance_step] = True
            exp_s = exp_s.where(mask).ffill()
        exp_lag = exp_s.shift(1).fillna(1.0)
        strat_ret = idx["ret"] * exp_lag
        nav = INIT_CASH * (1 + strat_ret).cumprod()
        nav_df = pd.DataFrame({"trade_date": nav.index, "nav": nav.values}).reset_index(drop=True)
        m = compute_metrics(nav_df, label=label)
        m["strategy_id"] = mode
        results.append(m)
        p = Path("reports") / f"timing_only_{mode}_{start_date}_{end_date}.csv"
        nav_df.to_csv(p, index=False, encoding="utf-8-sig")
        nav_paths[mode] = str(p)

    bench_m = compute_metrics(bench_df, label="沪深300买入持有")
    bench_m["strategy_id"] = "benchmark"
    results.append(bench_m)
    bench_path = Path("reports") / f"timing_only_benchmark_{start_date}_{end_date}.csv"
    bench_df.to_csv(bench_path, index=False, encoding="utf-8-sig")
    nav_paths["benchmark"] = str(bench_path)

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = Path("reports") / f"backtest_compare_{start_date}_{end_date}_{ts}.json"
    md_path = Path("reports") / f"backtest_compare_{start_date}_{end_date}_{ts}.md"

    payload = {
        "mode": "timing_only_offline",
        "note": "仅择时层对比（库内指数×仓位闸门），数据源 Tushare/MySQL。",
        "start_date": start_date,
        "end_date": end_date,
        "rebalance_step": rebalance_step,
        "results": results,
        "nav_paths": nav_paths,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 回测对比报告（择时层离线）({start_date} ~ {end_date})",
        "",
        "> 本报告在沪深300收益上施加仓位闸门，数据来自 MySQL（Tushare 入库）。",
        "",
        "| 策略 | 年化收益 | 最大回撤 | 夏普 | 月胜率 | 期末净值 |",
        "|------|---------|---------|------|--------|---------|",
    ]
    for r in results:
        lines.append(
            f"| {r['label']} | {r['annual_return']:.2%} | {r['max_drawdown']:.2%} | "
            f"{r['sharpe']:.2f} | {r['monthly_win_rate']:.2%} | {r['final_nav']:,.0f} |"
        )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    log.info("择时离线对比报告：%s", md_path)
    return str(md_path)
