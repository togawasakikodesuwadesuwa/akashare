from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Iterable, Optional, Set

import pandas as pd

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import fact_price_daily, fact_status
from akq.db.upsert import upsert_df

log = logging.getLogger("akq.tradability")

NEGATIVE_NEWS_KEYWORDS = ("减持", "立案", "退市", "亏损", "警示", "违规")
LIMIT_UP_THRESHOLD = 0.095
LIMIT_UP_WINDOW = 5
LIMIT_UP_MAX_COUNT = 3
NEWS_LOOKBACK_DAYS = 3


def fetch_st_list() -> set[str]:
    from akq.data.tushare_ingest import fetch_st_symbols_tushare

    return fetch_st_symbols_tushare()


def build_status_for_dates(trade_dates: Iterable[dt.date]) -> int:
    engine = get_engine()
    st = fetch_st_list()
    dates = list(trade_dates)
    if not dates:
        return 0

    d0, d1 = min(dates), max(dates)
    q = f"""
    SELECT symbol, trade_date, volume, amount
    FROM {fact_price_daily.name}
    WHERE trade_date >= :d0 AND trade_date <= :d1
    """
    df = db_read_sql(q, engine, params={"d0": d0, "d1": d1})
    if df.empty:
        return 0

    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df["is_suspended"] = ((df["volume"].fillna(0) == 0) | (df["amount"].fillna(0) == 0)).astype(int)
    df["is_st"] = df["symbol"].astype(str).str.zfill(6).isin(st).astype(int)
    df["flags"] = None

    out = df[["symbol", "trade_date", "is_suspended", "is_st", "flags"]].copy()
    n = upsert_df(engine, fact_status, out, update_cols=["is_suspended", "is_st", "flags"])
    log.info("可交易状态更新：%s 行（%s ~ %s）", n, d0, d1)
    return n


def fetch_stock_news(symbol: str) -> pd.DataFrame:
    """
    Tushare 公告/新闻需更高积分；当前返回空表，负面新闻过滤不生效。
    """
    log.debug("新闻过滤未启用（Tushare 公告接口需更高权限）：%s", symbol)
    return pd.DataFrame()


def _has_negative_news(symbol: str, as_of: dt.date, lookback_days: int = NEWS_LOOKBACK_DAYS) -> bool:
    try:
        df = fetch_stock_news(symbol)
    except Exception as e:
        log.debug("新闻拉取失败 %s: %s", symbol, e)
        return False
    if df.empty:
        return False

    title_col = "title" if "title" in df.columns else df.columns[0]
    date_col = None
    for c in ("ann_date", "pub_date", "发布时间", "date", "日期"):
        if c in df.columns:
            date_col = c
            break

    cutoff = as_of - dt.timedelta(days=lookback_days)
    pattern = re.compile("|".join(re.escape(k) for k in NEGATIVE_NEWS_KEYWORDS))

    for _, row in df.iterrows():
        title = str(row.get(title_col, ""))
        if not pattern.search(title):
            continue
        if date_col is not None:
            try:
                news_date = pd.to_datetime(row[date_col]).date()
                if news_date < cutoff:
                    continue
            except Exception:
                pass
        return True
    return False


def filter_negative_news(symbols: Iterable[str], as_of: dt.date) -> set[str]:
    """返回近 N 日有负面新闻标题的股票集合。"""
    bad: set[str] = set()
    for sym in symbols:
        sym = str(sym).zfill(6)
        if _has_negative_news(sym, as_of):
            bad.add(sym)
    return bad


def filter_limit_up_chasers(
    symbols: Iterable[str],
    as_of: dt.date,
    window: int = LIMIT_UP_WINDOW,
    max_count: int = LIMIT_UP_MAX_COUNT,
) -> set[str]:
    """
    近 window 日涨停次数 >= max_count 的标的（用日线涨幅近似涨停）。
    返回应剔除的股票集合。
    """
    syms = [str(s).zfill(6) for s in symbols]
    if not syms:
        return set()

    engine = get_engine()
    start = as_of - dt.timedelta(days=int(window * 2.5))
    q = f"""
    SELECT symbol, trade_date, close
    FROM {fact_price_daily.name}
    WHERE symbol IN :syms AND trade_date >= :start AND trade_date <= :end
    ORDER BY symbol, trade_date
    """
    df = db_read_sql(q, engine, params={"syms": tuple(syms), "start": start, "end": as_of})
    if df.empty:
        return set()

    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df["close"] = df["close"].astype(float)
    bad: set[str] = set()

    for sym, g in df.groupby("symbol"):
        g = g.sort_values("trade_date").tail(window + 1)
        if len(g) < 2:
            continue
        g = g.copy()
        g["pct"] = g["close"].pct_change()
        limit_days = int((g["pct"] >= LIMIT_UP_THRESHOLD).sum())
        if limit_days >= max_count:
            bad.add(str(sym).zfill(6))
    return bad


def apply_risk_filters(
    candidates: pd.DataFrame,
    as_of: dt.date,
    check_news: bool = False,
) -> pd.DataFrame:
    """
    对候选池应用避雷过滤（涨停妖股 + 可选负面新闻）。
    candidates 需含 symbol、score 列，按 score 降序。
    """
    if candidates.empty:
        return candidates

    syms = candidates["symbol"].astype(str).str.zfill(6).tolist()
    exclude: Set[str] = set()
    exclude |= filter_limit_up_chasers(syms, as_of)
    if check_news:
        exclude |= filter_negative_news(syms, as_of)

    if not exclude:
        return candidates

    kept = candidates[~candidates["symbol"].astype(str).str.zfill(6).isin(exclude)].copy()
    log.info("避雷过滤剔除 %s 只（news=%s）", len(exclude), check_news)
    return kept
