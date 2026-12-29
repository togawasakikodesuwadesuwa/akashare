from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from akq.backtest.metrics import compute_metrics
from akq.config import get_settings
from akq.data.tushare_market_timing import load_index_close_frame, load_market_timing_frame
from akq.signals.timing import _compute_timing_v2

log = logging.getLogger("akq.backtest.core_compare")


@dataclass(frozen=True)
class CoreIndexSpec:
    index_code: str
    label: str
    etf_hint: str = ""


DEFAULT_CORE_INDICES: tuple[CoreIndexSpec, ...] = (
    CoreIndexSpec("sh000300", "沪深300", "510300"),
    CoreIndexSpec("sh000905", "中证500", "510500"),
    CoreIndexSpec("csi000922", "中证红利", "515180"),
    CoreIndexSpec("sh000852", "中证1000", "512100"),
)


def ensure_core_index_data(
    index_codes: Iterable[str],
    start_date: str,
    end_date: str,
) -> dict[str, int]:
    """补拉对照指数日线（库内覆盖率不足时）。"""
    from akq.data import tushare_ingest as ti

    rows: dict[str, int] = {}
    for code in index_codes:
        try:
            n = ti.update_index_tushare(
                index_code=code,
                start_date=start_date,
                end_date=end_date,
                force=False,
                min_coverage=0.85,
            )
            rows[code] = n
        except Exception as e:
            log.warning("指数 %s 补拉失败：%s", code, e)
            rows[code] = -1
    return rows


def _build_index_history(index_df: pd.DataFrame) -> pd.DataFrame:
    df = index_df.sort_values("trade_date").copy()
    df["ma200"] = df["close"].astype(float).rolling(200).mean()
    return df


def _v2_exposure_map(
    trade_dates: list[dt.date],
    index_hist: pd.DataFrame,
    mkt: pd.DataFrame,
    timing_index: str,
) -> dict[dt.date, float]:
    out: dict[dt.date, float] = {}
    for d in trade_dates:
        idx_slice = index_hist[index_hist["trade_date"] <= d]
        exp, _ = _compute_timing_v2(idx_slice, mkt, d, timing_index)
        out[d] = float(exp)
    return out


def _simulate_timed_core(
    core_df: pd.DataFrame,
    exp_map: dict[dt.date, float],
    *,
    init_cash: float,
    rebalance_step: int,
) -> pd.DataFrame:
    """指数收益 × v2 仓位（T+1 生效，每 rebalance_step 日才调仓）。"""
    df = core_df.sort_values("trade_date").copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.set_index("trade_date").sort_index()
    df["close"] = df["close"].astype(float)
    df["ret"] = df["close"].pct_change().fillna(0.0)

    exp_s = pd.Series(exp_map)
    exp_s.index = pd.to_datetime(exp_s.index)
    exp_s = exp_s.reindex(df.index).ffill().fillna(1.0)
    if rebalance_step > 1:
        mask = np.zeros(len(exp_s), dtype=bool)
        mask[::rebalance_step] = True
        exp_s = exp_s.where(mask).ffill()
    exp_lag = exp_s.shift(1).fillna(exp_s.iloc[0] if len(exp_s) else 1.0)

    nav = init_cash * (1 + df["ret"] * exp_lag).cumprod()
    out = pd.DataFrame({"trade_date": nav.index, "nav": nav.values, "exposure": exp_lag.values})
    return out.reset_index(drop=True)


def _simulate_buy_hold(core_df: pd.DataFrame, init_cash: float) -> pd.DataFrame:
    df = core_df.sort_values("trade_date").copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["close"] = df["close"].astype(float)
    base = float(df["close"].iloc[0])
    df["nav"] = init_cash * df["close"] / base
    return df[["trade_date", "nav"]]


def run_core_index_comparison(
    start_date: str = "20210104",
    end_date: str = "20260707",
    rebalance_step: int = 5,
    init_cash: Optional[float] = None,
    core_specs: Optional[Iterable[CoreIndexSpec]] = None,
    ensure_data: bool = True,
) -> str:
    """
    同一套 v2 择时闸门（基于 HS300 与市场择时）× 不同核心指数，对比回测。
    另附各指数买入持有基准。
    """
    Path("reports").mkdir(parents=True, exist_ok=True)
    s = get_settings()
    cash = float(init_cash if init_cash is not None else s.init_cash)
    specs = list(core_specs or DEFAULT_CORE_INDICES)
    d0 = dt.datetime.strptime(start_date, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end_date, "%Y%m%d").date()
    warm_start = d0 - dt.timedelta(days=500)

    codes = [spec.index_code for spec in specs]
    if ensure_data:
        pulled = ensure_core_index_data(codes, start_date, end_date)
        log.info("指数补拉结果：%s", pulled)

    timing_idx = s.timing_index
    gate_idx = load_index_close_frame(timing_idx, warm_start, d1)
    if gate_idx.empty:
        raise RuntimeError(
            f"择时指数 {timing_idx} 无数据，请先：python -m jobs.update_data --start {start_date} --end {end_date}"
        )
    mkt = load_market_timing_frame(warm_start, d1)
    gate_hist = _build_index_history(gate_idx)

    # 以 HS300 交易日为对齐基准
    anchor = load_index_close_frame(timing_idx, d0, d1)
    if anchor.empty:
        raise RuntimeError(f"区间 {start_date}~{end_date} 内无 {timing_idx} 数据")
    trade_dates = anchor["trade_date"].tolist()
    exp_map = _v2_exposure_map(trade_dates, gate_hist, mkt, timing_idx)

    avg_exp = sum(exp_map.values()) / len(exp_map) if exp_map else 0.0
    log.info("v2 闸门平均仓位：%.1f%%（%s 个交易日）", avg_exp * 100, len(exp_map))

    results: list[dict] = []
    nav_paths: dict[str, str] = {}

    for spec in specs:
        core = load_index_close_frame(spec.index_code, d0, d1)
        if core.empty:
            log.warning("跳过 %s：库内无数据", spec.label)
            results.append(
                {
                    "strategy_id": spec.index_code,
                    "label": f"{spec.label} + v2闸门",
                    "error": "no_index_data",
                }
            )
            continue

        timed_nav = _simulate_timed_core(
            core, exp_map, init_cash=cash, rebalance_step=rebalance_step
        )
        label = f"{spec.label} + v2闸门"
        m = compute_metrics(timed_nav[["trade_date", "nav"]], label=label)
        m["strategy_id"] = spec.index_code
        m["mode"] = "timed_v2"
        m["etf_hint"] = spec.etf_hint
        m["avg_exposure"] = round(avg_exp, 4)
        results.append(m)

        p = Path("reports") / f"core_timed_{spec.index_code}_{start_date}_{end_date}.csv"
        timed_nav.to_csv(p, index=False, encoding="utf-8-sig")
        nav_paths[f"timed_{spec.index_code}"] = str(p)

        bh = _simulate_buy_hold(core, cash)
        bh_label = f"{spec.label} 买入持有"
        bh_m = compute_metrics(bh, label=bh_label)
        bh_m["strategy_id"] = spec.index_code
        bh_m["mode"] = "buy_hold"
        bh_m["etf_hint"] = spec.etf_hint
        results.append(bh_m)

        bp = Path("reports") / f"core_bh_{spec.index_code}_{start_date}_{end_date}.csv"
        bh.to_csv(bp, index=False, encoding="utf-8-sig")
        nav_paths[f"bh_{spec.index_code}"] = str(bp)

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = Path("reports") / f"core_compare_{start_date}_{end_date}_{ts}.json"
    md_path = Path("reports") / f"core_compare_{start_date}_{end_date}_{ts}.md"

    payload = {
        "mode": "core_index_v2_gate",
        "note": "同一 v2 闸门（HS300 MA200+股债利差+拥挤度），不同核心指数收益对比",
        "timing_index": timing_idx,
        "start_date": start_date,
        "end_date": end_date,
        "rebalance_step": rebalance_step,
        "init_cash": cash,
        "avg_v2_exposure": avg_exp,
        "core_specs": [
            {"index_code": x.index_code, "label": x.label, "etf_hint": x.etf_hint} for x in specs
        ],
        "results": results,
        "nav_paths": nav_paths,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    timed_rows = [r for r in results if r.get("mode") == "timed_v2" and "error" not in r]
    bh_rows = [r for r in results if r.get("mode") == "buy_hold" and "error" not in r]

    lines = [
        f"# 多指数核心对照 ({start_date} ~ {end_date})",
        "",
        f"- 择时闸门：**v2 多层**（基于 {timing_idx} + 市场择时，与 v6 相同逻辑）",
        f"- 调仓频率：每 **{rebalance_step}** 个交易日",
        f"- 初始资金：**{cash:,.0f}** 元",
        f"- 闸门平均仓位：**{avg_exp:.1%}**",
        "",
        "## 同一闸门 · 不同核心",
        "",
        "| 核心指数 | ETF参考 | 年化 | 总收益 | 最大回撤 | 夏普 | 期末净值 |",
        "|---------|--------|------|--------|---------|------|---------|",
    ]
    for r in sorted(timed_rows, key=lambda x: x.get("annual_return", -999), reverse=True):
        lines.append(
            f"| {r['label'].replace(' + v2闸门', '')} | {r.get('etf_hint', '')} | "
            f"{r['annual_return']:.2%} | {r['total_return']:.2%} | {r['max_drawdown']:.2%} | "
            f"{r['sharpe']:.2f} | {r['final_nav']:,.0f} |"
        )

    lines.extend(
        [
            "",
            "## 各指数买入持有（无闸门）",
            "",
            "| 指数 | ETF参考 | 年化 | 总收益 | 最大回撤 | 期末净值 |",
            "|------|--------|------|--------|---------|---------|",
        ]
    )
    for r in sorted(bh_rows, key=lambda x: x.get("annual_return", -999), reverse=True):
        lines.append(
            f"| {r['label'].replace(' 买入持有', '')} | {r.get('etf_hint', '')} | "
            f"{r['annual_return']:.2%} | {r['total_return']:.2%} | {r['max_drawdown']:.2%} | "
            f"{r['final_nav']:,.0f} |"
        )

    lines.extend(
        [
            "",
            "## 读法",
            "- **若换核心后「+v2闸门」明显好于 HS300 + v2**：说明之前是**标的**问题，闸门可保留。",
            "- **若所有核心 + v2 都显著差于各自买入持有**：说明**闸门**在拖后腿，应优先改择时。",
            "- ETF 代码仅供实盘参考；回测使用指数点位，未计跟踪误差与费率。",
            "",
            "## 指数说明",
            "- **沪深300**：大盘蓝筹，原 v6 默认核心",
            "- **中证500**：中盘成长，弹性高于 HS300",
            "- **中证红利**：高股息防守，弱市通常相对抗跌",
            "- **中证1000**：小盘宽基，波动更大",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    log.info("多指数核心对照报告：%s", md_path)
    return str(md_path)
