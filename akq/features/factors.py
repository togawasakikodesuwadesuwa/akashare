from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Iterable, Optional

import numpy as np
import pandas as pd
from sqlalchemy import text

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import feat_factors, fact_price_daily
from akq.db.upsert import upsert_df

log = logging.getLogger("akq.features.factors")

DEFAULT_MIN_FACTOR_ROWS = 4000


@dataclass(frozen=True)
class FactorParams:
    lookback_days: int = 260


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def factors_exist_for_date(trade_date: str, min_rows: int = DEFAULT_MIN_FACTOR_ROWS) -> bool:
    """当日 feat_factors 行数是否达到可跳过全量重算阈值。"""
    covered = factor_coverage_for_dates([trade_date], min_rows=min_rows)
    return trade_date in covered


def factor_coverage_for_dates(
    dates: list[str],
    min_rows: int = DEFAULT_MIN_FACTOR_ROWS,
    *,
    chunk: int = 400,
) -> set[str]:
    """一次（或分块）查询已有足够因子行的 trade_date，返回 YYYYMMDD 集合。"""
    if not dates:
        return set()
    engine = get_engine()
    covered: set[str] = set()
    for i in range(0, len(dates), chunk):
        part = dates[i : i + chunk]
        dvals = [_to_date(d) for d in part]
        q = text(
            f"""
            SELECT trade_date, COUNT(*) AS cnt
            FROM {feat_factors.name}
            WHERE trade_date IN :ds
            GROUP BY trade_date
            HAVING cnt >= :min_rows
            """
        )
        with engine.connect() as conn:
            rows = conn.execute(q, {"ds": tuple(dvals), "min_rows": min_rows}).fetchall()
        for r in rows:
            td = r[0]
            if isinstance(td, dt.date):
                covered.add(td.strftime("%Y%m%d"))
            else:
                covered.add(str(td)[:10].replace("-", ""))
    return covered


def missing_factor_dates(
    dates: list[str],
    min_rows: int = DEFAULT_MIN_FACTOR_ROWS,
) -> list[str]:
    if not dates:
        return []
    covered = factor_coverage_for_dates(dates, min_rows=min_rows)
    return [d for d in dates if d not in covered]


def compute_factors_for_date(
    trade_date: str,
    symbols: Optional[Iterable[str]] = None,
    *,
    force: bool = False,
    min_rows: int = DEFAULT_MIN_FACTOR_ROWS,
) -> int:
    """
    计算并落库某一天的因子（会拉取所需窗口）。
    force=False 且当日因子已足够时直接跳过。
    """
    if not force and symbols is None and factors_exist_for_date(trade_date, min_rows=min_rows):
        log.debug("因子已存在，跳过 %s", trade_date)
        return 0

    engine = get_engine()
    d = _to_date(trade_date)
    params = FactorParams()
    start = d - dt.timedelta(days=params.lookback_days)

    if symbols is None:
        sym_filter = ""
        sym_params: dict = {}
    else:
        syms = [str(x).zfill(6) for x in symbols]
        if not syms:
            return 0
        sym_filter = " AND symbol IN :syms"
        sym_params = {"syms": tuple(syms)}

    q = f"""
    SELECT symbol, trade_date, close, amount
    FROM {fact_price_daily.name}
    WHERE trade_date >= :start AND trade_date <= :end
    {sym_filter}
    """
    df = db_read_sql(q, engine, params={"start": start, "end": d, **sym_params})
    if df.empty:
        return 0

    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df = df.sort_values(["symbol", "trade_date"])

    def _calc(g: pd.DataFrame) -> pd.DataFrame:
        g = g.copy()
        g["ret"] = g["close"].astype(float).pct_change()
        g["mom_20"] = g["close"].astype(float).pct_change(20)
        g["mom_60"] = g["close"].astype(float).pct_change(60)
        g["mom_120"] = g["close"].astype(float).pct_change(120)
        g["rev_5"] = -g["close"].astype(float).pct_change(5)
        g["vol_20"] = g["ret"].rolling(20).std()
        g["liq_amount_20"] = g["amount"].astype(float).rolling(20).mean()
        return g

    # 避免 groupby.apply 的 FutureWarning，并保留 symbol 列
    df = pd.concat([_calc(g) for _, g in df.groupby("symbol", sort=False)])
    out = df[df["trade_date"] == d][
        ["symbol", "trade_date", "mom_20", "mom_60", "mom_120", "rev_5", "vol_20", "liq_amount_20"]
    ].copy()
    out["raw"] = None

    n = upsert_df(
        engine,
        feat_factors,
        out,
        update_cols=["mom_20", "mom_60", "mom_120", "rev_5", "vol_20", "liq_amount_20", "raw"],
    )
    log.info("因子落库：%s 行（%s）", n, trade_date)
    return n


def compute_factors_for_dates(
    dates: list[str],
    *,
    force: bool = False,
    min_rows: int = DEFAULT_MIN_FACTOR_ROWS,
) -> dict[str, int]:
    """批量计算缺失因子日，返回 date -> rows upserted。"""
    if not force:
        todo = missing_factor_dates(dates, min_rows=min_rows)
        skipped = len(dates) - len(todo)
        if skipped:
            log.info("因子批量：跳过已存在 %s 日", skipped)
    else:
        todo = dates

    log.info("因子批量：待计算 %s 日", len(todo))
    results: dict[str, int] = {}
    for i, d in enumerate(todo, start=1):
        try:
            results[d] = compute_factors_for_date(d, force=force, min_rows=min_rows)
        except Exception as e:
            log.warning("因子计算失败 %s: %s", d, e)
            results[d] = -1
        if i % 20 == 0 or i == len(todo):
            log.info("  因子进度 %s/%s", i, len(todo))
    return results


def zscore(s: pd.Series) -> pd.Series:
    x = s.astype(float)
    mu = x.mean()
    sigma = x.std(ddof=0)
    if sigma == 0 or np.isnan(sigma):
        return x * 0
    return (x - mu) / sigma
