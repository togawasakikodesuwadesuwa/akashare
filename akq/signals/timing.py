from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

import numpy as np
import pandas as pd

from akq.config import get_settings
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import fact_index_daily, fact_market_timing

log = logging.getLogger("akq.signals.timing")

LOOKBACK_DAYS = 252
PCTL_CONGESTION = 0.80


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def exposure_from_green_count(green: int, total: int, floor: float = 0.0) -> float:
    """根据绿灯数量映射仓位敞口；floor>0 时「只减仓不清零」。"""
    if total <= 0:
        return 1.0
    if green >= total:
        raw = 1.0
    elif green == total - 1:
        raw = 0.6
    elif green == total - 2:
        raw = 0.2
    else:
        raw = 0.0
    return max(float(floor), float(raw))


def _load_index_series(trade_date: dt.date, index_code: str, lookback: int = 400) -> pd.DataFrame:
    engine = get_engine()
    start = trade_date - dt.timedelta(days=lookback)
    q = f"""
    SELECT trade_date, close
    FROM {fact_index_daily.name}
    WHERE index_code = :idx AND trade_date >= :start AND trade_date <= :end
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"idx": index_code, "start": start, "end": trade_date})
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df["close"] = df["close"].astype(float)
    return df


def _load_market_timing(trade_date: dt.date, lookback: int = LOOKBACK_DAYS) -> pd.DataFrame:
    engine = get_engine()
    start = trade_date - dt.timedelta(days=int(lookback * 1.8))
    q = f"""
    SELECT trade_date, ebs_spread, congestion, northbound_net
    FROM {fact_market_timing.name}
    WHERE trade_date >= :start AND trade_date <= :end
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"start": start, "end": trade_date})
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    for c in ("ebs_spread", "congestion", "northbound_net"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _signal_ma200(index_df: pd.DataFrame, trade_date: dt.date) -> tuple[Optional[bool], dict]:
    if index_df.empty:
        return None, {}
    df = index_df.copy()
    df["ma200"] = df["close"].rolling(200).mean()
    row = df[df["trade_date"] == trade_date].tail(1)
    if row.empty:
        return None, {}
    close = float(row["close"].iloc[0])
    ma200 = float(row["ma200"].iloc[0]) if pd.notna(row["ma200"].iloc[0]) else float("nan")
    if not pd.notna(ma200):
        return None, {"close": close, "ma200": ma200}
    return bool(close >= ma200), {"close": close, "ma200": ma200}


def _signal_ebs(mkt_df: pd.DataFrame, trade_date: dt.date) -> tuple[Optional[bool], dict]:
    if mkt_df.empty:
        return None, {}
    hist = mkt_df[mkt_df["trade_date"] <= trade_date].dropna(subset=["ebs_spread"]).tail(LOOKBACK_DAYS)
    row = hist[hist["trade_date"] == trade_date]
    if row.empty:
        return None, {}
    spread = float(row["ebs_spread"].iloc[0])
    median = float(hist["ebs_spread"].median())
    return bool(spread > median), {"ebs_spread": spread, "ebs_median": median}


def _signal_congestion(mkt_df: pd.DataFrame, trade_date: dt.date) -> tuple[Optional[bool], dict]:
    if mkt_df.empty:
        return None, {}
    hist = mkt_df[mkt_df["trade_date"] <= trade_date].dropna(subset=["congestion"]).tail(LOOKBACK_DAYS)
    row = hist[hist["trade_date"] == trade_date]
    if row.empty:
        return None, {}
    cong = float(row["congestion"].iloc[0])
    p80 = float(hist["congestion"].quantile(PCTL_CONGESTION))
    return bool(cong < p80), {"congestion": cong, "congestion_p80": p80}


def _signal_northbound(mkt_df: pd.DataFrame, trade_date: dt.date, window: int = 5) -> tuple[Optional[bool], dict]:
    if mkt_df.empty:
        return None, {}
    hist = mkt_df[mkt_df["trade_date"] <= trade_date].dropna(subset=["northbound_net"]).copy()
    if hist.empty:
        return None, {}
    hist["northbound_net_5d"] = hist["northbound_net"].rolling(window).sum()
    row = hist[hist["trade_date"] == trade_date].tail(1)
    if row.empty or pd.isna(row["northbound_net_5d"].iloc[0]):
        return None, {}
    net5 = float(row["northbound_net_5d"].iloc[0])
    return bool(net5 > 0), {"northbound_net_5d": net5}


def _compute_timing_v1(index_df: pd.DataFrame, trade_date: dt.date, index_code: str) -> tuple[float, dict]:
    ma200_ok, ma_meta = _signal_ma200(index_df, trade_date)
    if ma200_ok is None:
        return 1.0, {"mode": "v1", "reason": "no_index_data_fallback_exposure_1"}
    exposure = 1.0 if ma200_ok else 0.2
    return exposure, {
        "mode": "v1",
        "index": index_code,
        "risk_on": ma200_ok,
        "signals": {"ma200": ma200_ok},
        **ma_meta,
    }


def _compute_timing_v2(
    index_df: pd.DataFrame,
    mkt_df: pd.DataFrame,
    trade_date: dt.date,
    index_code: str,
    use_northbound: bool = False,
    floor: float = 0.0,
) -> tuple[float, dict]:
    checks: list[tuple[str, Optional[bool], dict]] = [
        ("ma200", *_signal_ma200(index_df, trade_date)),
        ("ebs", *_signal_ebs(mkt_df, trade_date)),
        ("congestion", *_signal_congestion(mkt_df, trade_date)),
    ]
    if use_northbound:
        checks.append(("northbound", *_signal_northbound(mkt_df, trade_date)))

    mode = "v2_floor" if float(floor) > 0 else "v2"
    signals: dict[str, Optional[bool]] = {}
    meta: dict = {"mode": mode, "index": index_code, "floor": float(floor)}
    greens = 0
    valid = 0
    for name, ok, detail in checks:
        signals[name] = ok
        meta.update({f"{name}_{k}" if k not in ("close",) else k: v for k, v in detail.items()})
        if ok is None:
            continue
        valid += 1
        if ok:
            greens += 1

    if valid == 0:
        return 1.0, {**meta, "reason": "no_timing_data_fallback_exposure_1", "signals": signals}

    exposure = exposure_from_green_count(greens, valid, floor=floor)
    return exposure, {
        **meta,
        "signals": signals,
        "green_count": greens,
        "valid_count": valid,
        "risk_on": greens >= max(1, valid - 1),
    }


def timing_gate_v1(trade_date: str) -> tuple[float, dict]:
    """单层 MA200 闸门（原策略）。"""
    s = get_settings()
    d = _to_date(trade_date)
    idx = _load_index_series(d, s.timing_index)
    return _compute_timing_v1(idx, d, s.timing_index)


def timing_gate_v2(trade_date: str, use_northbound: bool = False, floor: float = 0.0) -> tuple[float, dict]:
    """
    多层防守闸门：MA200 + 股债利差 + 拥挤度（+ 可选北向 5 日净流入）。
    floor>0 时最低仓位不低于 floor（只减仓不清零）。
    """
    s = get_settings()
    d = _to_date(trade_date)
    idx = _load_index_series(d, s.timing_index)
    mkt = _load_market_timing(d)
    return _compute_timing_v2(
        idx, mkt, d, s.timing_index, use_northbound=use_northbound, floor=floor
    )
