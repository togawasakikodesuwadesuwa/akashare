from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from akq.config import get_settings

log = logging.getLogger("akq.data.ingest")


def _touch_data_progress(
    phase: str,
    start_date: str,
    end_date: str,
    *,
    status: str = "in_progress",
    **extra: object,
) -> None:
    from akq.pipeline.checkpoint import DATA_UPDATE_PROGRESS_PATH, load_json, save_data_update_progress

    prev = load_json(DATA_UPDATE_PROGRESS_PATH)
    payload = {
        "start_date": start_date,
        "end_date": end_date,
        "phase": phase,
        "status": status,
    }
    for key in ("expected_dates", "completed_count", "last_completed", "failed", "total_rows"):
        if key in prev:
            payload[key] = prev[key]
    payload.update(extra)
    save_data_update_progress(payload)


def _ensure_dirs() -> None:
    Path("reports").mkdir(parents=True, exist_ok=True)
    Path("data").mkdir(parents=True, exist_ok=True)


def write_quality_report(payload: dict) -> str:
    _ensure_dirs()
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = Path("reports") / f"data_quality_{ts}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def update_market_timing(start_date: Optional[str] = None, end_date: Optional[str] = None) -> int:
    """市场择时（股债利差代理 / 拥挤度 / 北向）— 仅 Tushare。"""
    from akq.data.tushare_market_timing import update_market_timing_tushare

    return update_market_timing_tushare(start_date=start_date, end_date=end_date)


def update_all(
    start_date: str,
    end_date: str,
    symbols: Optional[List[str]] = None,
    limit: Optional[int] = None,
    force_index: bool = False,
) -> None:
    """增量拉取并入库（Tushare 专用）。"""
    from akq.data import tushare_ingest as ti

    _ensure_dirs()
    s = get_settings()
    if s.data_provider != "tushare":
        raise RuntimeError(
            f"当前 AKQ_DATA_PROVIDER={s.data_provider!r}，本项目已统一为 tushare，"
            "请在 .env 中设置 AKQ_DATA_PROVIDER=tushare"
        )

    _touch_data_progress("calendar", start_date, end_date)

    cal_n = ti.update_calendar_tushare()
    try:
        sym_n = ti.update_symbols_tushare()
    except Exception as e:
        sym_n = 0
        log.warning("股票列表更新失败（继续）：%s", e)

    _touch_data_progress("symbols", start_date, end_date)

    sym_filter: Optional[List[str]] = None
    if symbols is not None:
        sym_filter = [str(x).zfill(6) for x in symbols]
    elif limit is not None:
        df_syms = ti.fetch_symbols_tushare()
        sym_filter = df_syms["symbol"].tolist()[: int(limit)]

    _touch_data_progress("index", start_date, end_date)
    idx_n = 0
    try:
        idx_n = ti.update_index_tushare(
            index_code=s.timing_index,
            start_date=start_date,
            end_date=end_date,
            force=force_index,
        )
    except Exception as e:
        log.warning("指数日线更新失败（将继续拉取个股）：%s", e)

    from akq.signals.strategies import STRATEGIES, resolve_core_index

    extra_indices = {
        resolve_core_index(spec, s.timing_index)
        for spec in STRATEGIES.values()
    }
    extra_indices.discard(s.timing_index)
    for code in sorted(extra_indices):
        try:
            ti.update_index_tushare(
                index_code=code,
                start_date=start_date,
                end_date=end_date,
                force=False,
            )
        except Exception as e:
            log.warning("辅助指数 %s 更新失败：%s", code, e)

    price_trade_dates_ok = 0
    price_rows_upserted = 0
    price_symbols_ok = 0
    failed: dict[str, str] = {}

    log.info("开始 Tushare 按日批量拉取个股日线（symbols=%s）", sym_filter or "全市场")
    _touch_data_progress("prices", start_date, end_date)
    price_trade_dates_ok, price_rows_upserted, failed = ti.update_prices_tushare(
        start_date=start_date,
        end_date=end_date,
        symbols=sym_filter,
    )
    price_symbols_ok = price_trade_dates_ok

    mkt_n = 0
    try:
        mkt_n = update_market_timing(start_date=start_date, end_date=end_date)
    except Exception as e:
        log.warning("市场择时数据更新失败（不影响行情入库）：%s", e)

    try:
        from akq.tradability import build_status_for_dates

        _touch_data_progress("status", start_date, end_date)
        trade_dates = ti.open_trade_dates_in_range(start_date, end_date)
        build_status_for_dates(trade_dates)
    except Exception as e:
        log.warning("可交易状态更新失败（不影响行情入库）：%s", e)

    report = {
        "start_date": start_date,
        "end_date": end_date,
        "settings": asdict(s),
        "calendar_rows_upserted": cal_n,
        "symbol_rows_upserted": sym_n,
        "index_rows_upserted": idx_n,
        "market_timing_rows_upserted": mkt_n,
        "price_symbols_ok": price_symbols_ok,
        "price_rows_upserted": price_rows_upserted,
        "price_trade_dates_ok": price_trade_dates_ok,
        "price_symbols_failed": len(failed),
        "failed_examples": dict(list(failed.items())[:20]),
    }
    out = write_quality_report(report)
    _touch_data_progress("done", start_date, end_date, status="completed")
    log.info("数据质量报告：%s", out)
