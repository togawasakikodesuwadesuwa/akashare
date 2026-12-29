"""Quick diagnostics for strategy backtest performance."""
from __future__ import annotations

from collections import Counter

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql
from akq.signals.timing import timing_gate_v2


def main() -> None:
    e = get_engine()
    dates = read_sql(
        """
        SELECT DISTINCT trade_date FROM dim_calendar
        WHERE is_open = 1 AND trade_date BETWEEN :s AND :e
        ORDER BY trade_date
        """,
        e,
        params={"s": "2021-01-04", "e": "2026-07-07"},
    )["trade_date"].tolist()
    sample = dates[::5]

    exps = []
    for d in sample:
        ds = d.strftime("%Y%m%d")
        exp, _ = timing_gate_v2(ds, use_northbound=False)
        exps.append(exp)

    print("=== v2 timing exposure (every 5 trading days) ===")
    c = Counter(exps)
    for k in sorted(c):
        print(f"  {k:.0%}: {c[k]} days ({100 * c[k] / len(exps):.1f}%)")
    print(f"  avg exposure: {sum(exps) / len(exps):.2%}")

    sig = read_sql(
        """
        SELECT trade_date, SUM(target_weight) AS tw
        FROM sig_targets WHERE strategy_id = 'v6'
        GROUP BY trade_date ORDER BY trade_date
        """,
        e,
    )
    print("\n=== v6 total target_weight ===")
    print(sig["tw"].describe())
    print(f"zero/near-zero days: {(sig['tw'] < 0.01).sum()} / {len(sig)}")

    nav = read_sql(
        """
        SELECT trade_date, nav, drawdown FROM bt_nav
        WHERE bt_id = 'bt_v6_20210104_20260707' ORDER BY trade_date
        """,
        e,
    )
    if not nav.empty:
        print("\n=== bt_nav v6 (if saved) ===")
        print(nav.tail(3))
    else:
        print("\n(bt_nav empty — backtest failed at DB save)")

    # timing vs buy-hold attribution
    idx = read_sql(
        """
        SELECT trade_date, close FROM fact_index_daily
        WHERE index_code = 'sh000300'
          AND trade_date BETWEEN '2021-01-04' AND '2026-07-07'
        ORDER BY trade_date
        """,
        e,
    )
    idx["close"] = idx["close"].astype(float)
    idx["ret"] = idx["close"].pct_change()

    rebalance_dates = read_sql(
        """
        SELECT DISTINCT trade_date FROM sig_targets
        WHERE strategy_id = 'v6' ORDER BY trade_date
        """,
        e,
    )["trade_date"].tolist()

    exp_map = {}
    for d in rebalance_dates:
        ds = d.strftime("%Y%m%d")
        exp, _ = timing_gate_v2(ds, use_northbound=False)
        exp_map[d] = exp

    # map each trading day to last known exposure
    idx["trade_date"] = pd.to_datetime(idx["trade_date"]).dt.date
    sorted_rebal = sorted(exp_map.keys())
    current_exp = 1.0
    timed_rets = []
    for _, row in idx.iterrows():
        d = row["trade_date"]
        while sorted_rebal and d >= sorted_rebal[0]:
            current_exp = exp_map[sorted_rebal.pop(0)]
        r = row["ret"]
        if pd.notna(r):
            timed_rets.append(current_exp * r)

    bh = idx["close"].iloc[-1] / idx["close"].iloc[0] - 1
    timed_nav = (1 + pd.Series(timed_rets)).prod() - 1
    print(f"\n=== attribution (HS300) ===")
    print(f"buy-hold total return: {bh:.2%}")
    print(f"static avg-exp ({sum(exps)/len(exps):.0%}) scaled: {(1+bh*(sum(exps)/len(exps))):.2%} approx")
    print(f"dynamic v2 gate compounded: {timed_nav:.2%}")

    # exposure vs forward 20d index return
    idx2 = idx.copy()
    idx2["fwd20"] = idx2["close"].shift(-20) / idx2["close"] - 1
    daily_exp = []
    sorted_rebal = sorted(exp_map.keys())
    cur = 1.0
    ri = 0
    for _, row in idx2.iterrows():
        d = row["trade_date"]
        while ri < len(sorted_rebal) and d >= sorted_rebal[ri]:
            cur = exp_map[sorted_rebal[ri]]
            ri += 1
        daily_exp.append(cur)
    idx2["exposure"] = daily_exp
    valid = idx2.dropna(subset=["fwd20"])
    corr = valid["exposure"].corr(valid["fwd20"])
    print(f"exposure vs forward-20d return correlation: {corr:.3f}")
    print("(negative => reduce exposure before rallies; positive => before drops)")

    sig_detail = read_sql(
        """
        SELECT symbol, target_weight, reason FROM sig_targets
        WHERE strategy_id = 'v6' AND trade_date = '2026-06-30'
        """,
        e,
    )
    print("\n=== sample v6 signal 2026-06-30 ===")
    print(sig_detail.to_string(index=False))

    sat_n = read_sql(
        """
        SELECT COUNT(1) AS n FROM sig_targets
        WHERE strategy_id = 'v6' AND symbol NOT LIKE 'IDX:%'
        """,
        e,
    ).iloc[0, 0]
    print(f"\nsatellite rows in sig_targets (all dates): {sat_n}")



if __name__ == "__main__":
    main()
