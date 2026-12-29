from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pandas as pd
from fastapi import APIRouter, HTTPException, Query

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import sig_targets
from akq.signals.rebalance import _parse_meta
from akq.signals.strategies import get_strategy

router = APIRouter(prefix="/api/signals", tags=["signals"])

from akq.signals.indices import INDEX_PROFILES, index_display_label, index_symbol

INDEX_SYMBOL_PREFIX = "IDX:"

_SYMBOL_LABELS = {
    index_symbol(code): index_display_label(code) for code in INDEX_PROFILES
}


def _format_symbol(symbol: str) -> str:
    return _SYMBOL_LABELS.get(symbol, symbol)


def _to_date_str(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def _fetch_signals(strategy_id: str, trade_date: Optional[dt.date] = None) -> dict[str, Any]:
    get_strategy(strategy_id)
    engine = get_engine()

    if trade_date is None:
        q_latest = f"""
        SELECT MAX(trade_date) AS trade_date
        FROM {sig_targets.name}
        WHERE strategy_id = :sid
        """
        latest = db_read_sql(q_latest, engine, params={"sid": strategy_id})
        if latest.empty or pd.isna(latest["trade_date"].iloc[0]):
            raise HTTPException(
                status_code=404,
                detail=f"策略 {strategy_id} 暂无信号，请先运行 python -m jobs.run_signal --strategy {strategy_id}",
            )
        trade_date = pd.to_datetime(latest["trade_date"].iloc[0]).date()

    q = f"""
    SELECT strategy_id, trade_date, symbol, score, target_weight, reason, meta
    FROM {sig_targets.name}
    WHERE strategy_id = :sid AND trade_date = :d
    ORDER BY target_weight DESC
    """
    df = db_read_sql(q, engine, params={"sid": strategy_id, "d": trade_date})
    if df.empty:
        raise HTTPException(
            status_code=404,
            detail=f"策略 {strategy_id} 在 {trade_date} 无信号记录",
        )

    rows = []
    total_weight = 0.0
    rebalance_summary_raw = None
    for _, row in df.iterrows():
        weight = float(row["target_weight"])
        total_weight += weight
        sym = str(row["symbol"])
        meta = _parse_meta(row["meta"])
        rb = meta.get("rebalance") or {}
        if meta.get("rebalance_summary") and rebalance_summary_raw is None:
            rebalance_summary_raw = meta.get("rebalance_summary")
        rows.append(
            {
                "symbol": sym,
                "display_name": _format_symbol(sym),
                "score": float(row["score"]) if pd.notna(row["score"]) else None,
                "target_weight": weight,
                "reason": row["reason"],
                "meta": meta,
                "rebalance_action": rb.get("action"),
                "trade_required": rb.get("trade_required"),
                "rebalance_reason": rb.get("reason"),
                "prev_weight": rb.get("prev_weight"),
                "effective_weight": rb.get("effective_weight"),
            }
        )

    rebalance = None
    if rebalance_summary_raw or any(r.get("rebalance_action") for r in rows):
        rebalance = {
            **(rebalance_summary_raw or {}),
            "items": [
                {
                    "symbol": r["symbol"],
                    "display_name": r["display_name"],
                    "action": r.get("rebalance_action"),
                    "trade_required": r.get("trade_required"),
                    "target_weight": r["target_weight"],
                    "prev_weight": r.get("prev_weight"),
                    "effective_weight": r.get("effective_weight"),
                    "reason": r.get("rebalance_reason"),
                }
                for r in rows
                if r.get("rebalance_action")
            ],
        }

    return {
        "strategy_id": strategy_id,
        "trade_date": trade_date.isoformat(),
        "trade_date_compact": _to_date_str(trade_date),
        "total_weight": round(total_weight, 6),
        "holdings": rows,
        "rebalance": rebalance,
    }


@router.get("/latest")
def get_latest_signals(strategy: str = Query("v6", alias="strategy")) -> dict[str, Any]:
    try:
        return _fetch_signals(strategy_id=strategy)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"数据库不可用：{e}") from e


@router.get("")
def get_signals(
    strategy: str = Query("v6"),
    date: str = Query(..., description="信号日期 YYYYMMDD"),
) -> dict[str, Any]:
    try:
        d = dt.datetime.strptime(date, "%Y%m%d").date()
    except ValueError as e:
        raise HTTPException(status_code=400, detail="date 格式应为 YYYYMMDD") from e
    try:
        return _fetch_signals(strategy_id=strategy, trade_date=d)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"数据库不可用：{e}") from e
