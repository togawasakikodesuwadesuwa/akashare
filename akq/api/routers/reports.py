from __future__ import annotations

from fastapi import APIRouter, HTTPException

from akq.api.services.report_loader import (
    list_backtest_reports,
    load_backtest_report,
    load_latest_data_quality,
)

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/backtest")
def get_backtest_list() -> list[dict]:
    return list_backtest_reports()


@router.get("/backtest/{name}")
def get_backtest_report(name: str) -> dict:
    try:
        return load_backtest_report(name)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/data-quality/latest")
def get_data_quality_latest() -> dict:
    data = load_latest_data_quality()
    if data is None:
        raise HTTPException(status_code=404, detail="暂无数据质量报告，请先运行 update_data")
    return data
