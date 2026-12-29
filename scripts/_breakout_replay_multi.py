"""轻量复盘：DS 突破纪律在多标的上的表现（只读库，不写信号）。"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy import text

from akq.db.engine import get_engine

SYMBOLS = [
    ("600309", "万华化学"),
    ("601939", "建设银行"),
    ("000001", "平安银行"),
    ("600519", "贵州茅台"),
    ("601318", "中国平安"),
    ("601899", "紫金矿业"),
    ("002714", "牧原股份"),
]

START = "2024-01-01"
OUT = Path("reports/breakout_replay_multi.json")


def load(sym: str, d0: str = "2022-01-01") -> pd.DataFrame:
    eng = get_engine()
    q = """
    SELECT trade_date, open, high, low, close, volume
    FROM fact_price_daily
    WHERE symbol=:s AND trade_date>=:d0
    ORDER BY trade_date
    """
    df = pd.read_sql(text(q), eng, params={"s": sym, "d0": d0})
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df["ma60"] = df["close"].rolling(60).mean()
    df["ma120"] = df["close"].rolling(120).mean()
    df["ma250"] = df["close"].rolling(250).mean()
    df["box_hi"] = df["high"].rolling(20).max().shift(1)
    return df


@dataclass
class Trade:
    symbol: str
    entry_date: str
    entry_px: float
    box_hi: float
    stop: float
    stop_pct: float
    filter_60_120: bool
    filter_250: bool
    add_date: Optional[str]
    add_px: Optional[float]
    exit_date: str
    exit_px: float
    exit_reason: str
    trial_ret: float
    full_ret: float
    bars_held: int
    outcome: str


def stats(ts: list[Trade]) -> dict[str, Any]:
    if not ts:
        return {"n": 0}
    rets = [t.full_ret for t in ts]
    wins = [t for t in ts if t.full_ret > 0]
    losses = [t for t in ts if t.full_ret <= 0]
    eq = [0.0]
    for t in ts:
        eq.append(eq[-1] + t.full_ret * 0.3)
    arr = np.array(eq)
    return {
        "n": len(ts),
        "win_rate": round(len(wins) / len(ts) * 100, 1),
        "avg_ret": round(float(np.mean(rets)), 2),
        "avg_win": round(float(np.mean([t.full_ret for t in wins])), 2) if wins else None,
        "avg_loss": round(float(np.mean([t.full_ret for t in losses])), 2) if losses else None,
        "sum_ret_naive": round(float(np.sum(rets)), 2),
        "stop_exits": sum(1 for t in ts if t.exit_reason == "stop"),
        "avg_stop_pct": round(float(np.mean([t.stop_pct for t in ts])), 2),
        "added": sum(1 for t in ts if t.add_date),
        "above_250": sum(1 for t in ts if t.filter_250),
        "equity_end": round(eq[-1], 2),
        "equity": [round(x, 2) for x in eq],
        "max_dd": round(float(np.min(arr - np.maximum.accumulate(arr))), 2),
        "big_wins": sorted([t.full_ret for t in ts if t.full_ret > 10], reverse=True)[:3],
    }


def simulate(sym: str, name: str, start: str = START) -> dict[str, Any]:
    df = load(sym)
    if df.empty or len(df) < 150:
        return {"name": name, "symbol": sym, "error": f"数据不足 rows={len(df)}"}
    df = df.dropna(subset=["ma120", "box_hi"]).reset_index(drop=True)
    trades: list[Trade] = []
    i = 0
    j = 0
    while i < len(df) - 5:
        row = df.iloc[i]
        if row["trade_date"] < pd.Timestamp(start):
            i += 1
            continue
        brk = (
            row["close"] > row["box_hi"]
            and df.iloc[i - 1]["close"] <= df.iloc[i - 1]["box_hi"]
        )
        if not brk or not np.isfinite(row["box_hi"]):
            i += 1
            continue
        f_ok = bool(row["close"] > row["ma60"] and row["close"] > row["ma120"])
        f250 = bool(row["close"] > row["ma250"]) if np.isfinite(row["ma250"]) else False
        box_hi = float(row["box_hi"])
        stop = box_hi
        if i + 1 >= len(df):
            break
        entry = df.iloc[i + 1]
        entry_px = float(entry["open"])
        stop_pct = (entry_px - stop) / entry_px
        add_date = None
        add_px = None
        above_count = 0
        exit_date = None
        exit_px = None
        exit_reason = None
        trial_shares = 0.3
        add_shares = 0.0
        for j in range(i + 1, len(df)):
            r = df.iloc[j]
            if float(r["low"]) <= stop:
                exit_date = r["trade_date"]
                exit_px = stop
                exit_reason = "stop"
                break
            if float(r["close"]) > box_hi:
                above_count += 1
            else:
                above_count = 0
            if add_shares == 0 and above_count >= 3 and f_ok:
                add_date = str(r["trade_date"].date())
                add_px = float(r["close"])
                add_shares = 0.3
            if float(r["close"]) < float(r["ma60"]):
                exit_date = r["trade_date"]
                exit_px = float(r["close"])
                exit_reason = "ma60_fail"
                break
            if j - (i + 1) >= 60:
                exit_date = r["trade_date"]
                exit_px = float(r["close"])
                exit_reason = "time"
                break
        if exit_date is None:
            r = df.iloc[-1]
            exit_date = r["trade_date"]
            exit_px = float(r["close"])
            exit_reason = "eod"
        trial_ret = (exit_px - entry_px) / entry_px
        if add_px is not None:
            w = trial_shares + add_shares
            full_ret = (
                trial_shares * (exit_px - entry_px) / entry_px
                + add_shares * (exit_px - add_px) / add_px
            ) / w
        else:
            full_ret = trial_ret
        outcome = (
            "win" if full_ret > 0 else ("flat" if abs(full_ret) < 0.005 else "loss")
        )
        trades.append(
            Trade(
                symbol=sym,
                entry_date=str(entry["trade_date"].date()),
                entry_px=round(entry_px, 3),
                box_hi=round(box_hi, 3),
                stop=round(stop, 3),
                stop_pct=round(stop_pct * 100, 2),
                filter_60_120=f_ok,
                filter_250=f250,
                add_date=add_date,
                add_px=None if add_px is None else round(add_px, 3),
                exit_date=str(pd.Timestamp(exit_date).date()),
                exit_px=round(exit_px, 3),
                exit_reason=exit_reason or "",
                trial_ret=round(trial_ret * 100, 2),
                full_ret=round(full_ret * 100, 2),
                bars_held=int((pd.Timestamp(exit_date) - entry["trade_date"]).days),
                outcome=outcome,
            )
        )
        i = j + 1

    taken = [t for t in trades if t.filter_60_120]
    skipped = [t for t in trades if not t.filter_60_120]
    end = str(df["trade_date"].max().date())
    return {
        "name": name,
        "symbol": sym,
        "period": f"{start} ~ {end}",
        "rows": int(len(df)),
        "stats_filtered": stats(taken),
        "stats_all": stats(trades),
        "stats_skipped": stats(skipped),
        "trades_filtered": [asdict(t) for t in taken],
        "top_trades": [asdict(t) for t in sorted(taken, key=lambda x: -x.full_ret)[:3]],
        "worst_trades": [asdict(t) for t in sorted(taken, key=lambda x: x.full_ret)[:3]],
    }


def main() -> None:
    results = []
    for sym, name in SYMBOLS:
        r = simulate(sym, name)
        results.append(r)
        sf = r.get("stats_filtered") or {}
        if r.get("error"):
            print(f"{name:10} {sym} ERROR {r['error']}")
        else:
            print(
                f"{name:10} {sym} n={sf.get('n')} wr={sf.get('win_rate')} "
                f"avg={sf.get('avg_ret')} eq={sf.get('equity_end')} "
                f"dd={sf.get('max_dd')} big={sf.get('big_wins')}"
            )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE", OUT)


if __name__ == "__main__":
    main()
