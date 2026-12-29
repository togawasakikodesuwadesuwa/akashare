from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pandas as pd

from akq.config import get_settings
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import (
    dim_calendar,
    dim_symbol,
    fact_index_daily,
    fact_market_timing,
    fact_price_daily,
    fact_status,
    feat_factors,
    sig_targets,
)

INDEX_LABELS = {
    "sh000300": "沪深300",
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sz399006": "创业板指",
}


def _parse_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def _fmt_date(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def fetch_latest_trade_date() -> str:
    engine = get_engine()
    q = f"""
    SELECT MAX(trade_date) AS d FROM (
        SELECT trade_date FROM {fact_index_daily.name}
        UNION ALL
        SELECT trade_date FROM {fact_price_daily.name}
    ) t
    """
    df = db_read_sql(q, engine)
    if df.empty or pd.isna(df["d"].iloc[0]):
        return dt.date.today().strftime("%Y%m%d")
    return pd.to_datetime(df["d"].iloc[0]).strftime("%Y%m%d")


def fetch_recent_trade_dates(limit: int = 400) -> list[str]:
    """返回最近 N 个**已有行情或指数数据**的交易日（避免日历未来日导致空榜）。"""
    engine = get_engine()
    max_d = _parse_date(fetch_latest_trade_date())
    q = f"""
    SELECT c.trade_date
    FROM {dim_calendar.name} c
    WHERE c.is_open = 1
      AND c.trade_date <= :max_d
      AND EXISTS (
          SELECT 1 FROM {fact_price_daily.name} p
          WHERE p.trade_date = c.trade_date
          LIMIT 1
      )
    ORDER BY c.trade_date DESC
    LIMIT :lim
    """
    df = db_read_sql(q, engine, params={"max_d": max_d, "lim": int(limit)})
    if df.empty:
        latest = fetch_latest_trade_date()
        return [latest] if latest else []
    return [pd.to_datetime(x).strftime("%Y%m%d") for x in df["trade_date"].tolist()]


def fetch_prev_trade_date(trade_date: str) -> Optional[str]:
    engine = get_engine()
    d = _parse_date(trade_date)
    q = f"""
    SELECT MAX(trade_date) AS d FROM {dim_calendar.name}
    WHERE is_open = 1 AND trade_date < :d
    """
    df = db_read_sql(q, engine, params={"d": d})
    if df.empty or pd.isna(df["d"].iloc[0]):
        q2 = f"""
        SELECT MAX(trade_date) AS d FROM {fact_price_daily.name}
        WHERE trade_date < :d
        """
        df = db_read_sql(q2, engine, params={"d": d})
    if df.empty or pd.isna(df["d"].iloc[0]):
        return None
    return pd.to_datetime(df["d"].iloc[0]).strftime("%Y%m%d")


def fetch_db_coverage() -> dict[str, Any]:
    engine = get_engine()
    q = f"""
    SELECT
        (SELECT COUNT(*) FROM {dim_calendar.name} WHERE is_open = 1) AS calendar_open_days,
        (SELECT COUNT(*) FROM {dim_symbol.name}) AS symbol_count,
        (SELECT COUNT(*) FROM {fact_price_daily.name}) AS price_rows,
        (SELECT COUNT(DISTINCT symbol) FROM {fact_price_daily.name}) AS price_symbols,
        (SELECT MIN(trade_date) FROM {fact_price_daily.name}) AS price_min_date,
        (SELECT MAX(trade_date) FROM {fact_price_daily.name}) AS price_max_date,
        (SELECT COUNT(*) FROM {fact_index_daily.name}) AS index_rows,
        (SELECT MAX(trade_date) FROM {fact_index_daily.name}) AS index_max_date
    """
    df = db_read_sql(q, engine)
    row = df.iloc[0].to_dict() if not df.empty else {}

    latest = fetch_latest_trade_date()
    prev_30_start = (_parse_date(latest) - dt.timedelta(days=45)).strftime("%Y%m%d")
    q_cov = f"""
    SELECT
        (SELECT COUNT(*) FROM {dim_calendar.name}
         WHERE is_open = 1 AND trade_date >= :s AND trade_date <= :e) AS cal_days,
        (SELECT COUNT(DISTINCT trade_date) FROM {fact_price_daily.name}
         WHERE trade_date >= :s AND trade_date <= :e) AS price_days
    """
    cov = db_read_sql(q_cov, engine, params={"s": _parse_date(prev_30_start), "e": _parse_date(latest)})
    cov_row = cov.iloc[0].to_dict() if not cov.empty else {}
    cal_days = int(cov_row.get("cal_days") or 0)
    price_days = int(cov_row.get("price_days") or 0)
    coverage_pct = (price_days / cal_days) if cal_days else 0.0

    return {
        "calendar_open_days": int(row.get("calendar_open_days") or 0),
        "symbol_count": int(row.get("symbol_count") or 0),
        "price_rows": int(row.get("price_rows") or 0),
        "price_symbols": int(row.get("price_symbols") or 0),
        "price_min_date": _fmt_date(row["price_min_date"])
        if row.get("price_min_date") and not pd.isna(row.get("price_min_date"))
        else None,
        "price_max_date": _fmt_date(row["price_max_date"])
        if row.get("price_max_date") and not pd.isna(row.get("price_max_date"))
        else None,
        "index_rows": int(row.get("index_rows") or 0),
        "index_max_date": _fmt_date(row["index_max_date"])
        if row.get("index_max_date") and not pd.isna(row.get("index_max_date"))
        else None,
        "recent_coverage_pct": coverage_pct,
        "recent_cal_days": cal_days,
        "recent_price_days": price_days,
    }


def fetch_index_board(index_code: str, trade_date: str) -> Optional[dict[str, Any]]:
    engine = get_engine()
    d = _parse_date(trade_date)
    prev = fetch_prev_trade_date(trade_date)
    if not prev:
        return None

    q = f"""
    SELECT trade_date, open, high, low, close, volume, amount
    FROM {fact_index_daily.name}
    WHERE index_code = :code AND (trade_date = :d OR trade_date = :prev)
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"code": index_code, "d": d, "prev": _parse_date(prev)})
    if df.empty or len(df) < 1:
        return None

    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    cur = df[df["trade_date"] == d]
    if cur.empty:
        return None
    row = cur.iloc[0]
    prev_row = df[df["trade_date"] == _parse_date(prev)]
    prev_close = float(prev_row.iloc[0]["close"]) if not prev_row.empty else None
    close = float(row["close"])
    chg = close - prev_close if prev_close else None
    pct = (chg / prev_close) if prev_close and prev_close != 0 else None

    return {
        "index_code": index_code,
        "label": INDEX_LABELS.get(index_code, index_code),
        "trade_date": trade_date,
        "close": close,
        "open": float(row["open"]) if pd.notna(row["open"]) else None,
        "high": float(row["high"]) if pd.notna(row["high"]) else None,
        "low": float(row["low"]) if pd.notna(row["low"]) else None,
        "volume": float(row["volume"]) if pd.notna(row["volume"]) else None,
        "amount": float(row["amount"]) if pd.notna(row["amount"]) else None,
        "prev_close": prev_close,
        "change": chg,
        "pct_chg": pct,
    }


def _daily_snapshot(trade_date: str, prev_date: str, exclude_st: bool) -> pd.DataFrame:
    engine = get_engine()
    st_filter = "AND (st.is_st IS NULL OR st.is_st = 0)" if exclude_st else ""
    q = f"""
    SELECT
        p.symbol,
        s.name,
        p.close,
        p.amount,
        p.volume,
        (p.close - p1.close) / NULLIF(p1.close, 0) AS pct_chg,
        COALESCE(st.is_suspended, 0) AS is_suspended,
        COALESCE(st.is_st, 0) AS is_st
    FROM {fact_price_daily.name} p
    INNER JOIN {dim_symbol.name} s ON s.symbol = p.symbol
    INNER JOIN {fact_price_daily.name} p1
        ON p1.symbol = p.symbol AND p1.trade_date = :prev_date
    LEFT JOIN {fact_status.name} st
        ON st.symbol = p.symbol AND st.trade_date = p.trade_date
    WHERE p.trade_date = :trade_date
      AND (st.is_suspended IS NULL OR st.is_suspended = 0)
      {st_filter}
    """
    return db_read_sql(
        q,
        engine,
        params={"trade_date": _parse_date(trade_date), "prev_date": _parse_date(prev_date)},
    )


def fetch_market_breadth(trade_date: str, exclude_st: bool = True) -> dict[str, Any]:
    prev = fetch_prev_trade_date(trade_date)
    if not prev:
        return {"error": "无法确定前一交易日", "trade_date": trade_date}

    df = _daily_snapshot(trade_date, prev, exclude_st=exclude_st)
    if df.empty:
        return {"error": "当日无行情数据", "trade_date": trade_date, "prev_date": prev}

    pct = df["pct_chg"].astype(float)
    up = int((pct > 0).sum())
    down = int((pct < 0).sum())
    flat = int((pct == 0).sum())
    limit_up = int((pct >= 0.099).sum())
    limit_down = int((pct <= -0.099).sum())
    total_amount = float(df["amount"].astype(float).sum())

    return {
        "trade_date": trade_date,
        "prev_date": prev,
        "total": len(df),
        "up": up,
        "down": down,
        "flat": flat,
        "limit_up": limit_up,
        "limit_down": limit_down,
        "total_amount": total_amount,
    }


def fetch_daily_rankings(
    trade_date: str,
    sort: str = "pct_desc",
    limit: int = 50,
    exclude_st: bool = True,
) -> pd.DataFrame:
    prev = fetch_prev_trade_date(trade_date)
    if not prev:
        return pd.DataFrame()

    df = _daily_snapshot(trade_date, prev, exclude_st=exclude_st)
    if df.empty:
        return df

    if sort == "pct_desc":
        df = df.sort_values("pct_chg", ascending=False)
    elif sort == "pct_asc":
        df = df.sort_values("pct_chg", ascending=True)
    elif sort == "amount_desc":
        df = df.sort_values("amount", ascending=False)
    else:
        df = df.sort_values("pct_chg", ascending=False)

    return df.head(int(limit)).reset_index(drop=True)


def search_symbols(keyword: str, limit: int = 20) -> pd.DataFrame:
    if not keyword or not keyword.strip():
        return pd.DataFrame()
    engine = get_engine()
    kw = keyword.strip()
    q = f"""
    SELECT symbol, name, exchange
    FROM {dim_symbol.name}
    WHERE symbol LIKE :pat OR name LIKE :pat
    ORDER BY symbol
    LIMIT :lim
    """
    pat = f"%{kw}%"
    return db_read_sql(q, engine, params={"pat": pat, "lim": int(limit)})


def fetch_stock_ohlc(symbol: str, end_date: str, lookback_days: int = 120) -> pd.DataFrame:
    engine = get_engine()
    sym = str(symbol).zfill(6)
    end = _parse_date(end_date)
    start = end - dt.timedelta(days=int(lookback_days) * 2)
    q = f"""
    SELECT trade_date, open, high, low, close, volume, amount
    FROM {fact_price_daily.name}
    WHERE symbol = :sym AND trade_date <= :end AND trade_date >= :start
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"sym": sym, "end": end, "start": start})
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.tail(int(lookback_days)).reset_index(drop=True)


def fetch_market_timing_snapshot(trade_date: str) -> Optional[dict[str, Any]]:
    engine = get_engine()
    q = f"""
    SELECT trade_date, ebs_spread, congestion, northbound_net
    FROM {fact_market_timing.name}
    WHERE trade_date = :d
    """
    df = db_read_sql(q, engine, params={"d": _parse_date(trade_date)})
    if df.empty:
        return None
    row = df.iloc[0]
    return {
        "trade_date": trade_date,
        "ebs_spread": float(row["ebs_spread"]) if pd.notna(row["ebs_spread"]) else None,
        "congestion": float(row["congestion"]) if pd.notna(row["congestion"]) else None,
        "northbound_net": float(row["northbound_net"]) if pd.notna(row["northbound_net"]) else None,
    }


def fetch_market_sentiment(trade_date: str) -> dict[str, Any]:
    """原始入库指标 + v2 择时闸门（与策略首页一致）。"""
    from akq.signals.timing import timing_gate_v2

    raw = fetch_market_timing_snapshot(trade_date) or {}
    exposure, meta = timing_gate_v2(trade_date, use_northbound=True)
    signals = meta.get("signals") or {}

    gate_labels = {
        "ma200": "沪深300 站上 MA200",
        "ebs": "股债利差高于中位数",
        "congestion": "拥挤度低于 80 分位",
        "northbound": "北向 5 日净流入为正",
    }
    gate_rows = [
        {
            "指标": gate_labels.get(k, k),
            "状态": "通过" if v is True else ("未通过" if v is False else "数据不足"),
            "ok": v,
        }
        for k, v in signals.items()
    ]

    has_raw = any(
        raw.get(k) is not None for k in ("ebs_spread", "congestion", "northbound_net")
    )
    has_gates = any(v is not None for v in signals.values())

    notes: list[str] = []
    if not has_raw and not raw:
        notes.append("该日无 fact_market_timing 记录，可运行 update_data 补全。")
    elif raw and not has_raw:
        notes.append("该日有记录但原始指标为空，请运行 update_data 补全 Tushare 择时数据。")
    if not has_gates:
        notes.append("择时闸门无法计算：常见原因是指数行情未覆盖所选交易日（指数常比个股晚 1 日）。")

    return {
        "trade_date": trade_date,
        "raw": raw,
        "exposure_pct": round(float(exposure) * 100, 1),
        "gate_rows": gate_rows,
        "meta": meta,
        "notes": notes,
    }


def fetch_symbol_factors(symbol: str, trade_date: str) -> Optional[dict[str, Any]]:
    engine = get_engine()
    sym = str(symbol).zfill(6)
    q = f"""
    SELECT mom_20, mom_60, mom_120, rev_5, vol_20, liq_amount_20
    FROM {feat_factors.name}
    WHERE symbol = :sym AND trade_date = :d
    """
    df = db_read_sql(q, engine, params={"sym": sym, "d": _parse_date(trade_date)})
    if df.empty:
        return None
    row = df.iloc[0]
    return {k: float(row[k]) if pd.notna(row[k]) else None for k in df.columns if k != "trade_date"}


def fetch_v6_weight(symbol: str, trade_date: str) -> Optional[float]:
    engine = get_engine()
    sym = str(symbol).zfill(6)
    idx_sym = f"IDX:{get_settings().timing_index}"
    d = _parse_date(trade_date)
    q = f"""
    SELECT symbol, target_weight FROM {sig_targets.name}
    WHERE strategy_id = 'v6' AND trade_date = :d
      AND (symbol = :sym OR symbol = :idx)
    """
    df = db_read_sql(q, engine, params={"d": d, "sym": sym, "idx": idx_sym})
    if df.empty:
        return None
    for code in (sym, idx_sym):
        hit = df[df["symbol"] == code]
        if not hit.empty:
            return float(hit.iloc[0]["target_weight"])
    return None


def index_codes_with_data(trade_date: str) -> list[str]:
    """返回指定日有数据的指数代码列表。"""
    engine = get_engine()
    q = f"""
    SELECT DISTINCT index_code FROM {fact_index_daily.name}
    WHERE trade_date = :d
    ORDER BY index_code
    """
    df = db_read_sql(q, engine, params={"d": _parse_date(trade_date)})
    return df["index_code"].astype(str).tolist() if not df.empty else []
