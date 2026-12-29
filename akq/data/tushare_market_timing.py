from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Iterable, Optional

import pandas as pd

from akq.config import get_settings
from akq.data.tushare_client import call_pro, index_code_to_ts_code
from akq.data.tushare_ingest import open_trade_dates_in_range
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import fact_market_timing, fact_price_daily
from akq.db.upsert import upsert_df

log = logging.getLogger("akq.data.tushare_market_timing")

SOURCE = "tushare"


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def fetch_northbound_tushare(start_date: str, end_date: str) -> pd.DataFrame:
    """北向资金：moneyflow_hsgt.north_money（单位：万元，转为元）。"""
    df = call_pro("moneyflow_hsgt", start_date=start_date, end_date=end_date)
    if df.empty:
        return pd.DataFrame(columns=["trade_date", "northbound_net"])
    out = df[["trade_date", "north_money"]].rename(columns={"north_money": "northbound_net"})
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.date
    out["northbound_net"] = pd.to_numeric(out["northbound_net"], errors="coerce") * 1e4
    return out.dropna(subset=["trade_date"])


def fetch_ebs_proxy_tushare(index_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """
    股债利差代理：100/PE_TTM（盈利收益率 %）。
    无 yc_cb 权限时用指数估值代替 AkShare 乐咕股债利差。
    """
    ts_code = index_code_to_ts_code(index_code)
    df = call_pro(
        "index_dailybasic",
        ts_code=ts_code,
        start_date=start_date,
        end_date=end_date,
        fields="trade_date,pe_ttm",
    )
    if df.empty:
        return pd.DataFrame(columns=["trade_date", "ebs_spread"])
    out = df.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.date
    pe = pd.to_numeric(out["pe_ttm"], errors="coerce")
    out["ebs_spread"] = (100.0 / pe).where(pe > 0)
    return out[["trade_date", "ebs_spread"]].dropna(subset=["trade_date"])


def compute_congestion_from_db(trade_dates: Iterable[dt.date]) -> pd.DataFrame:
    """
    拥挤度代理：当日成交额 Top10% 个股占全市场成交额比例（0~1，越高越拥挤）。
    依赖 fact_price_daily 已入库。
    """
    engine = get_engine()
    rows: list[dict] = []
    dates = list(trade_dates)
    for i, d in enumerate(dates, start=1):
        q = f"""
        SELECT amount FROM {fact_price_daily.name}
        WHERE trade_date = :d AND amount IS NOT NULL AND amount > 0
        """
        df = db_read_sql(q, engine, params={"d": d})
        if df.empty:
            continue
        amt = pd.to_numeric(df["amount"], errors="coerce").dropna()
        if amt.empty:
            continue
        threshold = amt.quantile(0.9)
        top = amt[amt >= threshold].sum()
        total = amt.sum()
        if total <= 0:
            continue
        rows.append({"trade_date": d, "congestion": float(top / total)})
        if i % 50 == 0:
            log.info("  拥挤度计算 %s/%s", i, len(dates))
    return pd.DataFrame(rows)


def fetch_congestion_tushare_daily(trade_date: str) -> Optional[float]:
    """单日拥挤度回退：daily_basic 平均换手率（%）归一化。"""
    df = call_pro(
        "daily_basic",
        trade_date=trade_date,
        fields="ts_code,turnover_rate",
    )
    if df.empty:
        return None
    val = pd.to_numeric(df["turnover_rate"], errors="coerce").mean()
    if pd.isna(val):
        return None
    return float(val) / 100.0


def update_market_timing_tushare(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> int:
    """拉取/计算股债利差代理、拥挤度、北向并入库 fact_market_timing。"""
    engine = get_engine()
    s = get_settings()
    if end_date is None:
        end_date = dt.date.today().strftime("%Y%m%d")
    if start_date is None:
        start_date = (dt.date.today() - dt.timedelta(days=365 * 6)).strftime("%Y%m%d")

    log.info("Tushare 市场择时 %s ~ %s", start_date, end_date)

    nb = fetch_northbound_tushare(start_date, end_date)
    ebs = fetch_ebs_proxy_tushare(s.timing_index, start_date, end_date)

    trade_dates = open_trade_dates_in_range(start_date, end_date)
    cong = compute_congestion_from_db(trade_dates)

    if cong.empty and trade_dates:
        log.info("库内无拥挤度，回退 daily_basic 逐日拉取（区间 %s 天）", len(trade_dates))
        cong_rows = []
        for i, d in enumerate(trade_dates, start=1):
            ds = d.strftime("%Y%m%d")
            try:
                val = fetch_congestion_tushare_daily(ds)
                if val is not None:
                    cong_rows.append({"trade_date": d, "congestion": val})
            except Exception as e:
                log.debug("拥挤度 %s 失败：%s", ds, e)
            if i % 20 == 0:
                time.sleep(0.35)
        cong = pd.DataFrame(cong_rows)

    df = ebs.merge(cong, on="trade_date", how="outer")
    df = df.merge(nb, on="trade_date", how="outer")
    if df.empty:
        log.warning("市场择时合并结果为空")
        return 0

    df["source"] = SOURCE
    n = upsert_df(
        engine,
        fact_market_timing,
        df,
        update_cols=["ebs_spread", "congestion", "northbound_net", "source"],
    )
    log.info("市场择时更新（Tushare）：%s 行", n)
    return n


def load_market_timing_frame(start: dt.date, end: dt.date) -> pd.DataFrame:
    """从库读取择时序列（供离线回测）。"""
    engine = get_engine()
    q = f"""
    SELECT trade_date, ebs_spread, congestion, northbound_net
    FROM {fact_market_timing.name}
    WHERE trade_date >= :s AND trade_date <= :e
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"s": start, "e": end})
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    for c in ("ebs_spread", "congestion", "northbound_net"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def load_index_close_frame(index_code: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    engine = get_engine()
    q = """
    SELECT trade_date, close FROM fact_index_daily
    WHERE index_code = :idx AND trade_date >= :s AND trade_date <= :e
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"idx": index_code, "s": start, "e": end})
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    return df.dropna(subset=["close"])
