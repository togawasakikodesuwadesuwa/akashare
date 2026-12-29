from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Optional

import pandas as pd

from akq.capital.constraints import apply_capital_constraints
from akq.config import get_settings
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import feat_factors, fact_status, sig_targets
from akq.db.upsert import upsert_df
from akq.features.factors import compute_factors_for_date, zscore
from akq.signals.rebalance import (
    apply_rebalance_to_rows,
    compute_rebalance_plan,
    fetch_prev_targets,
    get_rebalance_settings,
)
from akq.signals.strategies import ScoreWeights, StrategySpec, get_strategy, resolve_core_index
from akq.signals.timing import timing_gate_v1, timing_gate_v2
from akq.tradability import apply_risk_filters

log = logging.getLogger("akq.signals.pipeline")

INDEX_SYMBOL_PREFIX = "IDX:"


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def _timing_gate(trade_date: str, spec: StrategySpec) -> tuple[float, dict]:
    if spec.timing_mode == "v2_floor":
        return timing_gate_v2(trade_date, use_northbound=spec.use_northbound, floor=0.2)
    if spec.timing_mode == "v2":
        return timing_gate_v2(trade_date, use_northbound=spec.use_northbound, floor=0.0)
    return timing_gate_v1(trade_date)


def _score_frame(f: pd.DataFrame, weights: ScoreWeights) -> pd.Series:
    score = pd.Series(0.0, index=f.index)
    if weights.mom_60:
        score = score + weights.mom_60 * zscore(f["mom_60"])
    if weights.mom_120:
        score = score + weights.mom_120 * zscore(f["mom_120"])
    if weights.rev_5:
        score = score + weights.rev_5 * zscore(f["rev_5"])
    if weights.vol_20:
        score = score + weights.vol_20 * zscore(f["vol_20"])
    if weights.liq_amount_20:
        score = score + weights.liq_amount_20 * zscore(f["liq_amount_20"])
    return score


def run_signal_for_date(
    trade_date: str,
    strategy_id: str = "v1",
    top_n: Optional[int] = None,
    min_liq_amount_20: float = 1e7,
    check_news: Optional[bool] = None,
    skip_factors_if_exists: bool = True,
    init_cash: Optional[float] = None,
) -> str:
    """
    生成 T 日（收盘后）的目标持仓；理论最早 T+1 执行。
    """
    spec = get_strategy(strategy_id)
    n_pick = int(top_n if top_n is not None else spec.top_n)
    use_news = spec.check_news if check_news is None else check_news

    Path("reports").mkdir(parents=True, exist_ok=True)
    engine = get_engine()
    d = _to_date(trade_date)
    s = get_settings()

    compute_factors_for_date(trade_date, force=not skip_factors_if_exists)
    exposure, timing_meta = _timing_gate(trade_date, spec)

    q_u = f"""
    SELECT s.symbol
    FROM {fact_status.name} s
    WHERE s.trade_date = :d
      AND s.is_suspended = 0
      AND s.is_st = 0
    """
    uni = db_read_sql(q_u, engine, params={"d": d})
    if uni.empty:
        raise RuntimeError("当日可交易股票为空，请先 update_data 并确保 fact_status 有数据。")

    q_f = f"""
    SELECT symbol, trade_date, mom_60, mom_120, rev_5, vol_20, liq_amount_20
    FROM {feat_factors.name}
    WHERE trade_date = :d
    """
    f = db_read_sql(q_f, engine, params={"d": d})
    f = f.merge(uni, on="symbol", how="inner")
    f["liq_amount_20"] = f["liq_amount_20"].astype(float)
    f = f[f["liq_amount_20"] >= float(min_liq_amount_20)].copy()
    if f.empty:
        raise RuntimeError("流动性过滤后为空：请降低 min_liq_amount_20 或检查行情/因子数据。")

    f["score"] = _score_frame(f, spec.score_weights)
    f = f.sort_values("score", ascending=False)

    if spec.use_risk_filters:
        pool = f.head(max(n_pick * 3, n_pick + 20)).copy()
        pool = apply_risk_filters(pool, as_of=d, check_news=use_news)
        f = pool.sort_values("score", ascending=False)

    picks = f.head(n_pick).copy()

    rows = []
    if spec.core_weight is not None and exposure > 0:
        core_w = float(spec.core_weight) * exposure
        sat_w = (1.0 - float(spec.core_weight)) * exposure
        core_idx = resolve_core_index(spec, s.timing_index)
        idx_sym = f"{INDEX_SYMBOL_PREFIX}{core_idx}"
        # 纯核心或无候选：只写 IDX，不产生零权卫星行
        if sat_w <= 1e-12 or picks.empty:
            rows.append(
                {
                    "strategy_id": spec.strategy_id,
                    "trade_date": d,
                    "symbol": idx_sym,
                    "score": 0.0,
                    "target_weight": exposure if sat_w <= 1e-12 else exposure,
                    "reason": f"core_only,core={spec.core_weight},exposure={exposure}",
                    "meta": timing_meta,
                }
            )
        else:
            per_stock = sat_w / len(picks)
            rows.append(
                {
                    "strategy_id": spec.strategy_id,
                    "trade_date": d,
                    "symbol": idx_sym,
                    "score": 0.0,
                    "target_weight": core_w,
                    "reason": f"core={spec.core_weight},exposure={exposure}",
                    "meta": timing_meta,
                }
            )
            for _, row in picks.iterrows():
                rows.append(
                    {
                        "strategy_id": spec.strategy_id,
                        "trade_date": d,
                        "symbol": row["symbol"],
                        "score": float(row["score"]),
                        "target_weight": per_stock,
                        "reason": (
                            f"satellite; score_weights={spec.score_weights}; "
                            f"timing={timing_meta.get('mode')},exposure={exposure}"
                        ),
                        "meta": None,
                    }
                )
    else:
        w = exposure / len(picks) if len(picks) > 0 else 0.0
        reason = (
            f"score_weights={spec.score_weights}; "
            f"timing={timing_meta.get('mode', spec.timing_mode)},"
            f"risk_on={timing_meta.get('risk_on')},exposure={exposure}"
        )
        for _, row in picks.iterrows():
            rows.append(
                {
                    "strategy_id": spec.strategy_id,
                    "trade_date": d,
                    "symbol": row["symbol"],
                    "score": float(row["score"]),
                    "target_weight": w,
                    "reason": reason,
                    "meta": timing_meta if len(rows) == 0 else None,
                }
            )

    out = pd.DataFrame(rows)
    if out.empty:
        raise RuntimeError("信号为空：请检查过滤条件或 exposure。")

    s = get_settings()
    cash_override = init_cash
    allow_sat = (
        cash_override is not None
        and float(cash_override) >= s.trial_satellite_min_capital
        and spec.core_weight is not None
    )

    capital_rows, capital_plan = apply_capital_constraints(
        out.to_dict(orient="records"),
        trade_date=d,
        exposure=float(exposure),
        core_weight=spec.core_weight,
        engine=engine,
        init_cash=init_cash,
        allow_satellite=allow_sat,
    )
    out = pd.DataFrame(capital_rows)

    prev_date, prev_rows = fetch_prev_targets(engine, spec.strategy_id, d)
    rb_settings = get_rebalance_settings()
    rb_actions, rb_summary = compute_rebalance_plan(
        out.to_dict(orient="records"),
        prev_rows,
        core_weight=spec.core_weight,
        settings=rb_settings,
    )
    if prev_date:
        rb_summary["prev_trade_date"] = prev_date.isoformat()
    enriched = apply_rebalance_to_rows(out.to_dict(orient="records"), rb_actions, rb_summary)
    out = pd.DataFrame(enriched)

    rb_path = Path("reports") / f"rebalance_{spec.strategy_id}_{trade_date}.json"
    rb_path.write_text(
        json.dumps(
            {**rb_summary, "strategy_id": spec.strategy_id, "trade_date": trade_date},
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    log.info(
        "调仓建议 [%s]：%s（建议交易 %d 项）",
        spec.strategy_id,
        rb_summary.get("headline"),
        rb_summary.get("trade_count", 0),
    )
    if capital_plan.trial_mode:
        log.info("资金模式：%s", capital_plan.note)

    upsert_df(
        engine,
        sig_targets,
        out,
        update_cols=["score", "target_weight", "reason", "meta"],
    )

    path = Path("reports") / f"sig_targets_{spec.strategy_id}_{trade_date}.csv"
    out.to_csv(path, index=False, encoding="utf-8-sig")
    log.info("信号输出 [%s]：%s", spec.strategy_id, path)
    return str(path)
