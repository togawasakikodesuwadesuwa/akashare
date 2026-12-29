"""突破纪律 vs 对照：同期买入持有、无过滤突破、有过滤突破。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text

from akq.db.engine import get_engine

SYMBOLS = [
    ("601899", "紫金矿业"),
    ("002714", "牧原股份"),
    ("600309", "万华化学"),
    ("601939", "建设银行"),
    ("000001", "平安银行"),
    ("600519", "贵州茅台"),
    ("601318", "中国平安"),
]
START = "2024-01-01"
OUT = Path("reports/breakout_vs_baseline.json")


def load(sym: str) -> pd.DataFrame:
    eng = get_engine()
    q = """
    SELECT trade_date, open, high, low, close
    FROM fact_price_daily
    WHERE symbol=:s AND trade_date>='2022-01-01'
    ORDER BY trade_date
    """
    df = pd.read_sql(text(q), eng, params={"s": sym})
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df["ma60"] = df["close"].rolling(60).mean()
    df["ma120"] = df["close"].rolling(120).mean()
    df["box_hi"] = df["high"].rolling(20).max().shift(1)
    return df.dropna(subset=["ma120", "box_hi"]).reset_index(drop=True)


def buy_hold(df: pd.DataFrame, start: str) -> dict:
    sub = df[df["trade_date"] >= start]
    if len(sub) < 2:
        return {"ret_pct": None}
    r0 = float(sub.iloc[0]["close"])
    r1 = float(sub.iloc[-1]["close"])
    # 最大回撤
    nav = sub["close"] / r0
    dd = float((nav / nav.cummax() - 1).min() * 100)
    return {
        "ret_pct": round((r1 / r0 - 1) * 100, 2),
        "max_dd_pct": round(dd, 2),
        "start_px": round(r0, 3),
        "end_px": round(r1, 3),
    }


def run_breakouts(df: pd.DataFrame, start: str, require_filter: bool) -> dict:
    """返回：交易列表收益、资金曲线（按每次用 30% 资金独立试错，重叠持仓简化为串行）。"""
    trades = []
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
        if not brk:
            i += 1
            continue
        f_ok = bool(row["close"] > row["ma60"] and row["close"] > row["ma120"])
        if require_filter and not f_ok:
            i += 1
            continue
        box_hi = float(row["box_hi"])
        stop = box_hi
        if i + 1 >= len(df):
            break
        entry = df.iloc[i + 1]
        entry_px = float(entry["open"])
        add_px = None
        above = 0
        exit_px = None
        exit_reason = ""
        for j in range(i + 1, len(df)):
            r = df.iloc[j]
            if float(r["low"]) <= stop:
                exit_px = stop
                exit_reason = "stop"
                break
            if float(r["close"]) > box_hi:
                above += 1
            else:
                above = 0
            if add_px is None and above >= 3:
                add_px = float(r["close"])
            if float(r["close"]) < float(r["ma60"]):
                exit_px = float(r["close"])
                exit_reason = "ma60"
                break
            if j - (i + 1) >= 60:
                exit_px = float(r["close"])
                exit_reason = "time"
                break
        if exit_px is None:
            exit_px = float(df.iloc[-1]["close"])
            exit_reason = "eod"
        if add_px is not None:
            full = 0.5 * ((exit_px - entry_px) / entry_px) + 0.5 * (
                (exit_px - add_px) / add_px
            )
        else:
            full = (exit_px - entry_px) / entry_px
        trades.append(
            {
                "ret": round(full * 100, 2),
                "reason": exit_reason,
                "filtered_ok": f_ok,
            }
        )
        i = j + 1

    if not trades:
        return {
            "n": 0,
            "win_rate": None,
            "avg_ret": None,
            "strategy_pnl_pct": 0.0,
            "max_dd_pct": 0.0,
            "time_in_market_pct": None,
        }

    rets = [t["ret"] for t in trades]
    # 策略资金：每次用总资产 30% 参与，串行，其余现金为 0 收益
    eq = [1.0]
    for ret in rets:
        # 30% 仓位承受 ret%，组合变动 = 0.3 * ret/100
        eq.append(eq[-1] * (1 + 0.3 * ret / 100))
    arr = np.array(eq)
    dd = float((arr / np.maximum.accumulate(arr) - 1).min() * 100)
    wins = sum(1 for r in rets if r > 0)
    return {
        "n": len(trades),
        "win_rate": round(wins / len(trades) * 100, 1),
        "avg_ret": round(float(np.mean(rets)), 2),
        "strategy_pnl_pct": round((eq[-1] - 1) * 100, 2),
        "max_dd_pct": round(dd, 2),
        "stop_rate": round(
            sum(1 for t in trades if t["reason"] == "stop") / len(trades) * 100, 1
        ),
    }


def main() -> None:
    rows = []
    for sym, name in SYMBOLS:
        df = load(sym)
        bh = buy_hold(df, START)
        filt = run_breakouts(df, START, require_filter=True)
        raw = run_breakouts(df, START, require_filter=False)
        # 相对买入持有：策略盈亏 - 若把同样 30% 仓位一直拿着的收益
        # 对照：全程 30% 仓位买入持有 = bh * 0.3
        bh_scaled = None if bh["ret_pct"] is None else round(bh["ret_pct"] * 0.3, 2)
        edge_vs_bh30 = (
            None
            if bh_scaled is None
            else round(filt["strategy_pnl_pct"] - bh_scaled, 2)
        )
        edge_vs_raw = round(filt["strategy_pnl_pct"] - raw["strategy_pnl_pct"], 2)
        row = {
            "name": name,
            "symbol": sym,
            "buy_hold_pct": bh["ret_pct"],
            "buy_hold_max_dd": bh.get("max_dd_pct"),
            "bh_30pct_pnl": bh_scaled,
            "breakout_filter": filt,
            "breakout_no_filter": raw,
            "edge_filter_vs_bh30": edge_vs_bh30,
            "edge_filter_vs_raw": edge_vs_raw,
        }
        rows.append(row)
        print(
            f"{name:8} BH={bh['ret_pct']}%  "
            f"规则(滤)={filt['strategy_pnl_pct']}%  "
            f"规则(无滤)={raw['strategy_pnl_pct']}%  "
            f"vsBH30={edge_vs_bh30}  vs无滤={edge_vs_raw}"
        )

    # 组合视角：等权 7 只
    def avg(key_path):
        vals = []
        for r in rows:
            v = r
            for k in key_path:
                v = v[k]
            if v is not None:
                vals.append(v)
        return round(float(np.mean(vals)), 2) if vals else None

    summary = {
        "avg_buy_hold": avg(["buy_hold_pct"]),
        "avg_bh30": avg(["bh_30pct_pnl"]),
        "avg_filter_pnl": avg(["breakout_filter", "strategy_pnl_pct"]),
        "avg_raw_pnl": avg(["breakout_no_filter", "strategy_pnl_pct"]),
        "n_filter_beat_bh30": sum(
            1
            for r in rows
            if r["edge_filter_vs_bh30"] is not None and r["edge_filter_vs_bh30"] > 0
        ),
        "n_filter_beat_raw": sum(1 for r in rows if r["edge_filter_vs_raw"] > 0),
        "n_total": len(rows),
    }
    print("SUMMARY", summary)
    OUT.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("WROTE", OUT)


if __name__ == "__main__":
    main()
