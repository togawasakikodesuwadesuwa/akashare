from __future__ import annotations

import datetime as dt
from typing import Optional

import numpy as np
import pandas as pd

from akq.config import get_settings
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import fact_index_daily


def compute_metrics(nav_df: pd.DataFrame, label: str = "") -> dict:
    """从净值序列计算回测指标。"""
    if nav_df.empty:
        return {"label": label, "error": "empty"}

    df = nav_df.sort_values("trade_date").copy()
    df["nav"] = df["nav"].astype(float)
    df["trade_date"] = pd.to_datetime(df["trade_date"])

    start_nav = float(df["nav"].iloc[0])
    end_nav = float(df["nav"].iloc[-1])
    days = max((df["trade_date"].iloc[-1] - df["trade_date"].iloc[0]).days, 1)
    years = days / 365.25
    total_return = end_nav / start_nav - 1.0
    annual_return = (end_nav / start_nav) ** (1 / years) - 1.0 if years > 0 else 0.0

    peak = df["nav"].cummax()
    dd = df["nav"] / peak - 1.0
    max_drawdown = float(dd.min())

    rets = df["nav"].pct_change().dropna()
    sharpe = 0.0
    if len(rets) > 1 and rets.std() > 0:
        sharpe = float(rets.mean() / rets.std() * np.sqrt(252))

    monthly = df.set_index("trade_date")["nav"].resample("ME").last().pct_change().dropna()
    win_rate = float((monthly > 0).mean()) if len(monthly) > 0 else 0.0

    out = {
        "label": label,
        "start_date": str(df["trade_date"].iloc[0].date()),
        "end_date": str(df["trade_date"].iloc[-1].date()),
        "total_return": round(total_return, 4),
        "annual_return": round(annual_return, 4),
        "max_drawdown": round(max_drawdown, 4),
        "sharpe": round(sharpe, 4),
        "monthly_win_rate": round(win_rate, 4),
        "final_nav": round(end_nav, 2),
    }
    if "exposure" in df.columns:
        exp = pd.to_numeric(df["exposure"], errors="coerce").dropna()
        if len(exp):
            out["avg_exposure"] = round(float(exp.mean()), 4)
    return out


def benchmark_index_nav(
    start_date: str,
    end_date: str,
    index_code: str,
    init_cash: float = 1_000_000.0,
) -> pd.DataFrame:
    """任意指数买入持有净值。"""
    engine = get_engine()
    d0 = dt.datetime.strptime(start_date, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end_date, "%Y%m%d").date()

    q = f"""
    SELECT trade_date, close
    FROM {fact_index_daily.name}
    WHERE index_code = :idx AND trade_date >= :d0 AND trade_date <= :d1
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"idx": index_code, "d0": d0, "d1": d1})
    if df.empty:
        raise RuntimeError(f"指数 {index_code} 数据不足，无法计算买入持有。请先 update_data。")

    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["close"] = df["close"].astype(float)
    base = float(df["close"].iloc[0])
    df["nav"] = init_cash * df["close"] / base
    peak = df["nav"].cummax()
    df["drawdown"] = df["nav"] / peak - 1.0
    return df[["trade_date", "nav", "drawdown"]]


def benchmark_csi300_nav(start_date: str, end_date: str, init_cash: float = 1_000_000.0) -> pd.DataFrame:
    """买入持有沪深300（或 AKQ_TIMING_INDEX）基准净值。"""
    s = get_settings()
    return benchmark_index_nav(start_date, end_date, s.timing_index, init_cash=init_cash)
