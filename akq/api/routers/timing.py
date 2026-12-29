from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

from akq.signals.strategies import get_strategy
from akq.signals.timing import timing_gate_v1, timing_gate_v2

router = APIRouter(prefix="/api/timing", tags=["timing"])

_SIGNAL_LABELS = {
    "ma200": "沪深300 站上 MA200",
    "ebs": "股债利差高于中位数",
    "congestion": "拥挤度低于 80 分位",
    "northbound": "北向 5 日净流入为正",
}


@router.get("")
def get_timing(
    date: Optional[str] = Query(None, description="交易日 YYYYMMDD，默认今天"),
    strategy: str = Query("v6"),
) -> dict[str, Any]:
    spec = get_strategy(strategy)
    if date:
        try:
            dt.datetime.strptime(date, "%Y%m%d")
        except ValueError as e:
            raise HTTPException(status_code=400, detail="date 格式应为 YYYYMMDD") from e
        trade_date = date
    else:
        trade_date = dt.date.today().strftime("%Y%m%d")

    try:
        if spec.timing_mode == "v2":
            exposure, meta = timing_gate_v2(trade_date, use_northbound=spec.use_northbound)
        else:
            exposure, meta = timing_gate_v1(trade_date)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"择时计算失败：{e}") from e

    signals = meta.get("signals") or {}
    signal_items = [
        {
            "key": key,
            "label": _SIGNAL_LABELS.get(key, key),
            "ok": value,
            "status": "green" if value is True else ("red" if value is False else "unknown"),
        }
        for key, value in signals.items()
    ]

    return {
        "strategy_id": strategy,
        "trade_date": trade_date,
        "exposure": exposure,
        "exposure_pct": round(float(exposure) * 100, 1),
        "timing_mode": meta.get("mode", spec.timing_mode),
        "risk_on": meta.get("risk_on"),
        "green_count": meta.get("green_count"),
        "valid_count": meta.get("valid_count"),
        "signals": signal_items,
        "meta": meta,
    }
