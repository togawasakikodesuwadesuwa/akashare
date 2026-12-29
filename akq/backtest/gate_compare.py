"""闸门 A/B：同一核心指数 × 多种仓位映射（v1 / v2 / v2_floor）。"""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from akq.backtest.core_compare import (
    CoreIndexSpec,
    _build_index_history,
    _simulate_buy_hold,
    _simulate_timed_core,
    ensure_core_index_data,
)
from akq.backtest.metrics import compute_metrics
from akq.config import get_settings
from akq.data.tushare_market_timing import load_index_close_frame, load_market_timing_frame
from akq.signals.timing import _compute_timing_v1, _compute_timing_v2

log = logging.getLogger("akq.backtest.gate_compare")

GATE_MODES = (
    ("v1", "MA200(不清零，弱仓0.2)"),
    ("v2", "多层闸门(可清零)"),
    ("v2_floor", "多层闸门保底20%"),
)


def _exposure_map(
    mode: str,
    trade_dates: list[dt.date],
    index_hist: pd.DataFrame,
    mkt: pd.DataFrame,
    timing_index: str,
) -> dict[dt.date, float]:
    out: dict[dt.date, float] = {}
    for d in trade_dates:
        idx_slice = index_hist[index_hist["trade_date"] <= d]
        if mode == "v1":
            exp, _ = _compute_timing_v1(idx_slice, d, timing_index)
        elif mode == "v2_floor":
            exp, _ = _compute_timing_v2(idx_slice, mkt, d, timing_index, floor=0.2)
        else:
            exp, _ = _compute_timing_v2(idx_slice, mkt, d, timing_index, floor=0.0)
        out[d] = float(exp)
    return out


def run_gate_comparison(
    start_date: str = "20210104",
    end_date: str = "20260707",
    rebalance_step: int = 5,
    init_cash: Optional[float] = None,
    core_specs: Optional[Iterable[CoreIndexSpec]] = None,
    ensure_data: bool = True,
) -> str:
    """
    选「回撤可接受下年化最高」的闸门档位。
    默认核心：中证500 + 中证红利（主研究标的）。
    """
    Path("reports").mkdir(parents=True, exist_ok=True)
    s = get_settings()
    cash = float(init_cash if init_cash is not None else s.init_cash)
    specs = list(
        core_specs
        or (
            CoreIndexSpec("sh000905", "中证500", "510500"),
            CoreIndexSpec("csi000922", "中证红利", "515180"),
            CoreIndexSpec("sh000300", "沪深300", "510300"),
        )
    )
    d0 = dt.datetime.strptime(start_date, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end_date, "%Y%m%d").date()
    warm_start = d0 - dt.timedelta(days=500)

    codes = [spec.index_code for spec in specs]
    if ensure_data:
        pulled = ensure_core_index_data(codes + [s.timing_index], start_date, end_date)
        log.info("指数补拉结果：%s", pulled)

    timing_idx = s.timing_index
    gate_idx = load_index_close_frame(timing_idx, warm_start, d1)
    if gate_idx.empty:
        raise RuntimeError(f"择时指数 {timing_idx} 无数据")
    mkt = load_market_timing_frame(warm_start, d1)
    gate_hist = _build_index_history(gate_idx)

    anchor = load_index_close_frame(timing_idx, d0, d1)
    trade_dates = anchor["trade_date"].tolist()

    exp_maps: dict[str, dict[dt.date, float]] = {}
    avg_exps: dict[str, float] = {}
    for mode, _label in GATE_MODES:
        em = _exposure_map(mode, trade_dates, gate_hist, mkt, timing_idx)
        exp_maps[mode] = em
        avg_exps[mode] = sum(em.values()) / len(em) if em else 0.0
        log.info("闸门 %s 平均仓位：%.1f%%", mode, avg_exps[mode] * 100)

    results: list[dict] = []
    nav_paths: dict[str, str] = {}

    for spec in specs:
        core = load_index_close_frame(spec.index_code, d0, d1)
        if core.empty:
            results.append(
                {
                    "core_index": spec.index_code,
                    "label": spec.label,
                    "error": "no_index_data",
                }
            )
            continue

        bh = _simulate_buy_hold(core, cash)
        bh_m = compute_metrics(bh, label=f"{spec.label} 买入持有")
        bh_m["core_index"] = spec.index_code
        bh_m["gate_mode"] = "buy_hold"
        bh_m["etf_hint"] = spec.etf_hint
        results.append(bh_m)
        bp = Path("reports") / f"gate_bh_{spec.index_code}_{start_date}_{end_date}.csv"
        bh.to_csv(bp, index=False, encoding="utf-8-sig")
        nav_paths[f"bh_{spec.index_code}"] = str(bp)

        for mode, mode_label in GATE_MODES:
            timed = _simulate_timed_core(
                core, exp_maps[mode], init_cash=cash, rebalance_step=rebalance_step
            )
            m = compute_metrics(timed[["trade_date", "nav"]], label=f"{spec.label} + {mode_label}")
            m["core_index"] = spec.index_code
            m["gate_mode"] = mode
            m["etf_hint"] = spec.etf_hint
            m["avg_exposure"] = round(avg_exps[mode], 4)
            m["excess_vs_bh"] = round(float(m["annual_return"]) - float(bh_m["annual_return"]), 4)
            results.append(m)
            p = Path("reports") / f"gate_{mode}_{spec.index_code}_{start_date}_{end_date}.csv"
            timed.to_csv(p, index=False, encoding="utf-8-sig")
            nav_paths[f"{mode}_{spec.index_code}"] = str(p)

    # 在「最大回撤不差于 v2 超 5pp」约束下选年化最高
    picks: list[dict] = []
    for spec in specs:
        rows = [
            r
            for r in results
            if r.get("core_index") == spec.index_code
            and r.get("gate_mode") in ("v1", "v2", "v2_floor")
            and "error" not in r
        ]
        if not rows:
            continue
        v2 = next((r for r in rows if r["gate_mode"] == "v2"), None)
        dd_floor = (v2["max_drawdown"] - 0.05) if v2 else -1.0
        eligible = [r for r in rows if float(r["max_drawdown"]) >= dd_floor]
        if not eligible:
            eligible = rows
        best = max(eligible, key=lambda x: float(x["annual_return"]))
        picks.append(
            {
                "core_index": spec.index_code,
                "core_label": spec.label,
                "best_gate": best["gate_mode"],
                "annual_return": best["annual_return"],
                "max_drawdown": best["max_drawdown"],
                "avg_exposure": best.get("avg_exposure"),
                "label": best["label"],
            }
        )

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = Path("reports") / f"gate_compare_{start_date}_{end_date}_{ts}.json"
    md_path = Path("reports") / f"gate_compare_{start_date}_{end_date}_{ts}.md"

    payload = {
        "mode": "gate_ab",
        "note": "同一核心 × v1/v2/v2_floor；推荐 = 回撤不劣于 v2 超5pp 下年化最高",
        "timing_index": timing_idx,
        "start_date": start_date,
        "end_date": end_date,
        "rebalance_step": rebalance_step,
        "init_cash": cash,
        "avg_exposures": avg_exps,
        "picks": picks,
        "results": results,
        "nav_paths": nav_paths,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 闸门 A/B 对照 ({start_date} ~ {end_date})",
        "",
        f"- 择时指数：{timing_idx}",
        f"- 调仓步长：{rebalance_step}",
        f"- 初始资金：{cash:,.0f}",
        "",
        "## 推荐档位",
        "",
    ]
    for p in picks:
        lines.append(
            f"- **{p['core_label']}**：`{p['best_gate']}` "
            f"（年化 {p['annual_return']:.2%} / 回撤 {p['max_drawdown']:.2%} / 均仓 {p.get('avg_exposure', 0):.1%}）"
        )

    lines.extend(
        [
            "",
            "## 明细",
            "",
            "| 核心 | 闸门 | 年化 | vs买持 | 最大回撤 | 均仓 | 期末净值 |",
            "|------|------|------|--------|---------|------|---------|",
        ]
    )
    for r in results:
        if "error" in r or r.get("gate_mode") == "buy_hold":
            continue
        lines.append(
            f"| {r['label'].split(' + ')[0]} | {r['gate_mode']} | {r['annual_return']:.2%} | "
            f"{r.get('excess_vs_bh', 0):+.2%} | {r['max_drawdown']:.2%} | "
            f"{r.get('avg_exposure', 0):.1%} | {r['final_nav']:,.0f} |"
        )

    lines.extend(
        [
            "",
            "## 读法",
            "- **v2_floor**：多层信号同 v2，但仓位保底 20%（只减仓不清零）",
            "- **推荐规则**：在相对 v2 回撤恶化不超过 5pp 的候选中，取年化最高者",
            "- 指数点位模拟，未计跟踪误差与交易费率",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    log.info("闸门对照报告：%s", md_path)
    return str(md_path)
