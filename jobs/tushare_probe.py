"""一次性 Tushare 连通性探测（Token 从环境变量 TUSHARE_TOKEN 读取）。"""
from __future__ import annotations

import os
import sys
import time

import tushare as ts


def try_call(name: str, fn):
    t0 = time.time()
    try:
        df = fn()
        ms = int((time.time() - t0) * 1000)
        rows = 0 if df is None else len(df)
        cols = [] if df is None else list(df.columns)
        print(f"[OK] {name}: rows={rows}, cols={cols[:8]}, {ms}ms")
        if rows:
            print(df.head(3).to_string(index=False))
        return True, rows
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        print(f"[FAIL] {name}: {e} ({ms}ms)")
        return False, 0


def main() -> None:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        print("请设置环境变量 TUSHARE_TOKEN")
        sys.exit(1)

    ts.set_token(token)
    pro = ts.pro_api()

    print("=== Tushare 积分实验 ===")
    print("token tail:", token[-8:])

    results: dict[str, tuple[bool, int]] = {}
    results["daily_by_date"] = try_call(
        "daily(trade_date=20260707)", lambda: pro.daily(trade_date="20260707")
    )
    time.sleep(0.5)
    results["daily_by_code"] = try_call(
        "daily(ts_code=000001.SZ, 近5日)",
        lambda: pro.daily(ts_code="000001.SZ", start_date="20260701", end_date="20260707"),
    )
    time.sleep(0.5)
    results["trade_cal"] = try_call(
        "trade_cal",
        lambda: pro.trade_cal(exchange="SSE", start_date="20260701", end_date="20260707"),
    )
    time.sleep(0.5)
    results["stock_basic"] = try_call(
        "stock_basic",
        lambda: pro.stock_basic(
            exchange="", list_status="L", fields="ts_code,symbol,name,list_date"
        ),
    )
    time.sleep(0.5)
    results["index_daily"] = try_call(
        "index_daily(000300.SH)",
        lambda: pro.index_daily(
            ts_code="000300.SH", start_date="20260601", end_date="20260707"
        ),
    )
    time.sleep(0.5)
    results["adj_factor"] = try_call(
        "adj_factor(000001.SZ)",
        lambda: pro.adj_factor(
            ts_code="000001.SZ", start_date="20260601", end_date="20260707"
        ),
    )

    ok = sum(1 for v in results.values() if v[0])
    print(f"\n=== 汇总: {ok}/{len(results)} 接口成功 ===")
    for k, v in results.items():
        print(f"  {k}: {'OK' if v[0] else 'FAIL'} ({v[1]} rows)")


if __name__ == "__main__":
    main()
