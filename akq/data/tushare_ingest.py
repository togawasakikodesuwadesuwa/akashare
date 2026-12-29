from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Iterable, Optional

import pandas as pd

from akq.data.tushare_client import (
    call_pro,
    index_code_to_ts_code,
    infer_exchange,
    ts_code_to_symbol,
)
from akq.db.engine import get_engine
from akq.db.schema import dim_calendar, dim_symbol, fact_index_daily, fact_price_daily
from akq.db.upsert import upsert_df

log = logging.getLogger("akq.data.tushare_ingest")

SOURCE = "tushare"
# Tushare amount 单位为千元，入库统一为元
_AMOUNT_SCALE = 1000.0


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def _date_str(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def fetch_trade_dates_tushare(start_date: str = "20150101") -> list[dt.date]:
    end = dt.date.today().strftime("%Y%m%d")
    df = call_pro("trade_cal", exchange="SSE", start_date=start_date, end_date=end, is_open="1")
    if df.empty:
        raise RuntimeError("Tushare trade_cal 返回空")
    out = pd.to_datetime(df["cal_date"]).dt.date.tolist()
    return sorted(out)


def update_calendar_tushare() -> int:
    engine = get_engine()
    from sqlalchemy import text

    with engine.connect() as conn:
        cnt = conn.execute(text(f"SELECT COUNT(*) FROM {dim_calendar.name}")).scalar() or 0
    if int(cnt) > 4000:
        log.info("交易日历已存在 %s 行，跳过 Tushare 全量刷新", cnt)
        return 0

    ds = fetch_trade_dates_tushare()
    df = pd.DataFrame({"trade_date": ds, "is_open": 1, "source": SOURCE})
    n = upsert_df(engine, dim_calendar, df, update_cols=["is_open", "source"])
    log.info("交易日历更新（Tushare）：%s 行", n)
    return n


def fetch_symbols_tushare() -> pd.DataFrame:
    df = call_pro(
        "stock_basic",
        exchange="",
        list_status="L",
        fields="ts_code,symbol,name,area,industry,list_date",
    )
    if df.empty:
        raise RuntimeError("Tushare stock_basic 返回空")
    out = df.rename(columns={"symbol": "sym_raw"}).copy()
    out["symbol"] = out["ts_code"].map(ts_code_to_symbol)
    out["exchange"] = out["symbol"].map(infer_exchange)
    out["raw"] = out.apply(
        lambda r: {
            "ts_code": r["ts_code"],
            "area": r.get("area"),
            "industry": r.get("industry"),
            "list_date": str(r.get("list_date")) if pd.notna(r.get("list_date")) else None,
        },
        axis=1,
    )
    return out[["symbol", "name", "exchange", "raw"]]


def update_symbols_tushare() -> int:
    engine = get_engine()
    from sqlalchemy import text

    with engine.connect() as conn:
        cnt = conn.execute(text(f"SELECT COUNT(*) FROM {dim_symbol.name}")).scalar() or 0
    if int(cnt) > 4000:
        log.info("股票列表已存在 %s 行，跳过 Tushare 刷新", cnt)
        return 0

    df = fetch_symbols_tushare()
    n = upsert_df(engine, dim_symbol, df, update_cols=["name", "exchange", "raw"])
    log.info("股票列表更新（Tushare）：%s 行", n)
    return n


def fetch_index_daily_tushare(index_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    ts_code = index_code_to_ts_code(index_code)
    df = call_pro(
        "index_daily",
        ts_code=ts_code,
        start_date=start_date,
        end_date=end_date,
    )
    if df.empty:
        raise RuntimeError(f"Tushare 无法拉取指数 {index_code} ({ts_code})")

    out = df.rename(
        columns={
            "vol": "volume",
        }
    ).copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.date
    out["index_code"] = index_code
    out["source"] = SOURCE
    if "amount" in out.columns:
        out["amount"] = pd.to_numeric(out["amount"], errors="coerce") * _AMOUNT_SCALE
    for col in ("open", "high", "low", "close", "volume", "amount"):
        if col not in out.columns:
            out[col] = None
    cols = ["index_code", "trade_date", "open", "high", "low", "close", "volume", "amount", "source"]
    return out[cols]


def update_index_tushare(
    index_code: str,
    start_date: str,
    end_date: str,
    *,
    force: bool = False,
    min_coverage: float = 0.9,
) -> int:
    engine = get_engine()
    from sqlalchemy import text

    expected_days = len(_open_trade_dates(start_date, end_date))
    q = text(
        f"SELECT COUNT(*) FROM {fact_index_daily.name} "
        "WHERE index_code = :idx AND trade_date >= :s AND trade_date <= :e"
    )
    with engine.connect() as conn:
        cnt = int(
            conn.execute(
                q,
                {"idx": index_code, "s": _to_date(start_date), "e": _to_date(end_date)},
            ).scalar()
            or 0
        )

    if not force and expected_days > 0:
        coverage = cnt / expected_days
        if coverage >= min_coverage:
            log.info(
                "指数 %s 区间 %s~%s 已有 %s/%s 行（覆盖率 %.1f%%），跳过 Tushare 刷新",
                index_code,
                start_date,
                end_date,
                cnt,
                expected_days,
                coverage * 100,
            )
            return 0
        log.info(
            "指数 %s 覆盖率 %.1f%%（%s/%s）低于阈值 %.0f%%，补拉全历史",
            index_code,
            (cnt / expected_days) * 100 if expected_days else 0,
            cnt,
            expected_days,
            min_coverage * 100,
        )

    df = fetch_index_daily_tushare(index_code, start_date, end_date)
    n = upsert_df(
        engine,
        fact_index_daily,
        df,
        update_cols=["open", "high", "low", "close", "volume", "amount", "source"],
    )
    log.info("指数日线更新（Tushare）：%s 行（%s）", n, index_code)
    return n


def open_trade_dates_in_range(start_date: str, end_date: str) -> list[dt.date]:
    return _open_trade_dates(start_date, end_date)


def _open_trade_dates(start_date: str, end_date: str) -> list[dt.date]:
    """优先从 dim_calendar 读取，避免 120 积分 trade_cal 小时级限频。"""
    engine = get_engine()
    s, e = _to_date(start_date), _to_date(end_date)
    from sqlalchemy import text

    q = text(
        f"SELECT trade_date FROM {dim_calendar.name} "
        "WHERE is_open = 1 AND trade_date >= :s AND trade_date <= :e ORDER BY trade_date"
    )
    with engine.connect() as conn:
        rows = conn.execute(q, {"s": s, "e": e}).fetchall()
    if rows:
        return [r[0] for r in rows]

    log.warning("dim_calendar 无数据，回退 Tushare trade_cal")
    df = call_pro(
        "trade_cal",
        exchange="SSE",
        start_date=start_date,
        end_date=end_date,
        is_open="1",
    )
    if df.empty:
        return []
    return sorted(pd.to_datetime(df["cal_date"]).dt.date.tolist())


def _standardize_daily_day(daily: pd.DataFrame, adj: pd.DataFrame) -> pd.DataFrame:
    if daily.empty:
        return daily

    out = daily.rename(columns={"vol": "volume"}).copy()
    out["symbol"] = out["ts_code"].map(ts_code_to_symbol)
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.date
    out["source"] = SOURCE

    for col in ("open", "high", "low", "close", "volume"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    if "amount" in out.columns:
        out["amount"] = pd.to_numeric(out["amount"], errors="coerce") * _AMOUNT_SCALE

    if not adj.empty:
        adj_part = adj[["ts_code", "trade_date", "adj_factor"]].copy()
        adj_part["trade_date"] = pd.to_datetime(adj_part["trade_date"]).dt.date
        adj_part["adj_factor"] = pd.to_numeric(adj_part["adj_factor"], errors="coerce")
        out = out.merge(adj_part, on=["ts_code", "trade_date"], how="left")
    else:
        out["adj_factor"] = None

    cols = ["symbol", "trade_date", "open", "high", "low", "close", "volume", "amount", "adj_factor", "source"]
    for c in cols:
        if c not in out.columns:
            out[c] = None
    return out[cols]


def update_prices_tushare(
    start_date: str,
    end_date: str,
    symbols: Optional[Iterable[str]] = None,
    sleep_sec: float = 0.35,
) -> tuple[int, int, dict[str, str]]:
    """
    按交易日批量拉取全市场日线 + 复权因子并入库。
    返回：(成功交易日数, 入库行数, 失败日期->原因)
    """
    engine = get_engine()
    sym_filter: Optional[set[str]] = None
    if symbols is not None:
        sym_filter = {str(s).zfill(6) for s in symbols}

    trade_dates = _open_trade_dates(start_date, end_date)
    if not trade_dates:
        log.warning("区间内无交易日：%s ~ %s", start_date, end_date)
        return 0, 0, {}

    ok_days = 0
    total_rows = 0
    failed: dict[str, str] = {}
    skip_adj = False

    log.info("Tushare 按日批量拉取：%s 个交易日", len(trade_dates))
    from akq.pipeline.checkpoint import save_data_update_progress

    last_completed: Optional[str] = None
    for i, d in enumerate(trade_dates, start=1):
        ds = _date_str(d)
        try:
            daily = call_pro("daily", trade_date=ds)
            adj = pd.DataFrame()
            if not skip_adj:
                try:
                    adj = call_pro("adj_factor", trade_date=ds)
                except Exception as e:
                    if "小时" in str(e) or "hour" in str(e).lower():
                        skip_adj = True
                        log.warning("复权因子触发小时级限频，后续仅写入未复权行情")
                    else:
                        log.warning("复权因子 %s 拉取失败，仅写入未复权行情：%s", ds, e)

            df = _standardize_daily_day(daily, adj)
            if sym_filter is not None:
                df = df[df["symbol"].isin(sym_filter)].copy()
            if df.empty:
                ok_days += 1
                continue

            n = upsert_df(
                engine,
                fact_price_daily,
                df,
                update_cols=["open", "high", "low", "close", "volume", "amount", "adj_factor", "source"],
            )
            ok_days += 1
            total_rows += n
            last_completed = ds
            if i % 10 == 0 or i == len(trade_dates):
                log.info("  进度 %s/%s：%s 入库 %s 行", i, len(trade_dates), ds, n)
        except Exception as e:
            failed[ds] = repr(e)
            log.warning("交易日 %s 拉取失败：%s", ds, e)
        save_data_update_progress(
            {
                "phase": "prices",
                "start_date": start_date,
                "end_date": end_date,
                "expected_dates": len(trade_dates),
                "completed_count": ok_days,
                "last_completed": last_completed,
                "failed": failed,
                "total_rows": total_rows,
                "status": "completed" if i == len(trade_dates) else "in_progress",
            }
        )
        time.sleep(sleep_sec)

    return ok_days, total_rows, failed


def fetch_st_symbols_tushare() -> set[str]:
    df = fetch_symbols_tushare()
    names = df["name"].astype(str)
    mask = names.str.upper().str.contains("ST", na=False)
    return set(df.loc[mask, "symbol"].astype(str).str.zfill(6).tolist())
