"""盈利研究统一评价口径（150 万 / 固定区间）。"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pandas as pd

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import sig_targets
from akq.signals.pipeline import INDEX_SYMBOL_PREFIX

# 研究固定区间与资金（与既有 150 万对照报告对齐）
EVAL_START = "20210104"
EVAL_END = "20260707"
EVAL_INIT_CASH = 1_500_000.0

# 成功门槛（主策略 / 卫星实验）
MAIN_MIN_ANNUAL = 0.0
MAIN_EXCESS_VS_HS300 = 0.02
SAT_MIN_SHARPE = 0.3


def enrich_nav_metrics(m: dict[str, Any], nav_df: pd.DataFrame) -> dict[str, Any]:
    """附加平均仓位等净值衍生指标。"""
    out = dict(m)
    if nav_df is None or nav_df.empty:
        return out
    if "exposure" in nav_df.columns:
        exp = pd.to_numeric(nav_df["exposure"], errors="coerce").dropna()
        if len(exp):
            out["avg_exposure"] = round(float(exp.mean()), 4)
    return out


def satellite_fill_stats(
    strategy_id: str,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """核对信号层是否真有卫星成交日（非仅核心）。"""
    engine = get_engine()
    d0 = dt.datetime.strptime(start_date, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end_date, "%Y%m%d").date()
    q = f"""
    SELECT trade_date,
           SUM(CASE WHEN symbol LIKE :pfx THEN 1 ELSE 0 END) AS n_core,
           SUM(CASE WHEN symbol NOT LIKE :pfx AND target_weight > 1e-12 THEN 1 ELSE 0 END) AS n_sat
    FROM {sig_targets.name}
    WHERE strategy_id = :sid AND trade_date >= :d0 AND trade_date <= :d1
    GROUP BY trade_date
    """
    df = db_read_sql(
        q,
        engine,
        params={"sid": strategy_id, "d0": d0, "d1": d1, "pfx": f"{INDEX_SYMBOL_PREFIX}%"},
    )
    if df.empty:
        return {
            "signal_days": 0,
            "satellite_days": 0,
            "core_only_days": 0,
            "satellite_fill_rate": 0.0,
        }
    signal_days = int(len(df))
    sat_days = int((df["n_sat"].astype(float) > 0).sum())
    core_only = int(((df["n_core"].astype(float) > 0) & (df["n_sat"].astype(float) <= 0)).sum())
    return {
        "signal_days": signal_days,
        "satellite_days": sat_days,
        "core_only_days": core_only,
        "satellite_fill_rate": round(sat_days / signal_days, 4) if signal_days else 0.0,
    }


def relative_metrics(
    strat: dict[str, Any],
    *,
    bench_hs300: Optional[dict[str, Any]] = None,
    core_bh: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """相对沪深300 / 同核心买入持有的超额年化。"""
    out: dict[str, Any] = {}
    ann = strat.get("annual_return")
    if ann is None:
        return out
    if bench_hs300 and "annual_return" in bench_hs300:
        out["excess_vs_hs300"] = round(float(ann) - float(bench_hs300["annual_return"]), 4)
        out["excess_vs_hs300_dd"] = round(
            float(strat.get("max_drawdown", 0)) - float(bench_hs300.get("max_drawdown", 0)),
            4,
        )
    if core_bh and "annual_return" in core_bh:
        out["core_bh_annual"] = core_bh["annual_return"]
        out["core_bh_max_drawdown"] = core_bh.get("max_drawdown")
        out["excess_vs_core_bh"] = round(float(ann) - float(core_bh["annual_return"]), 4)
    return out


def passes_main_bar(m: dict[str, Any], hs300: Optional[dict[str, Any]] = None) -> bool:
    ann = m.get("annual_return")
    if ann is None:
        return False
    if float(ann) < MAIN_MIN_ANNUAL:
        return False
    if hs300 and "annual_return" in hs300:
        if float(ann) - float(hs300["annual_return"]) >= MAIN_EXCESS_VS_HS300:
            return True
        # 绝对正收益且回撤不差于同核心 buy-hold（若有）也算过主策略底线
        if float(ann) > 0 and m.get("excess_vs_core_bh") is not None:
            return float(m["excess_vs_core_bh"]) >= -0.01
    return float(ann) > 0
