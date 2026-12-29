from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from akq.config import get_settings
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import bt_nav, bt_trades, fact_index_daily, fact_price_daily, sig_targets
from akq.db.upsert import upsert_df
from akq.signals.rebalance import compute_rebalance_plan, get_rebalance_settings
from akq.signals.strategies import get_strategy
from akq.signals.pipeline import INDEX_SYMBOL_PREFIX

log = logging.getLogger("akq.backtest.engine")


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


@dataclass
class Portfolio:
    cash: float
    holdings: dict[str, int]


def _slip(price: float, bp: int, side: str) -> float:
    k = bp / 10000.0
    return price * (1 + k) if side == "BUY" else price * (1 - k)


def _is_index_symbol(symbol: str) -> bool:
    return str(symbol).startswith(INDEX_SYMBOL_PREFIX)


def _index_code_from_symbol(symbol: str) -> str:
    return str(symbol)[len(INDEX_SYMBOL_PREFIX) :]


def run_backtest(
    start_date: str,
    end_date: str,
    bt_id: Optional[str] = None,
    strategy_id: str = "v1",
    init_cash: Optional[float] = None,
) -> str:
    """
    使用数据库中的 sig_targets 回测：
    - T日信号
    - T+1 以开盘价（加滑点）成交
    - 100股一手约束
    - 支持 IDX: 前缀的指数仓位（创意5 核心卫星）
    """
    Path("reports").mkdir(parents=True, exist_ok=True)
    s = get_settings()
    engine = get_engine()
    cash = float(init_cash if init_cash is not None else s.init_cash)
    d0, d1 = _to_date(start_date), _to_date(end_date)
    if bt_id is None:
        bt_id = f"bt_{strategy_id}_{start_date}_{end_date}"

    q_sig = f"""
    SELECT trade_date, symbol, target_weight
    FROM {sig_targets.name}
    WHERE strategy_id = :sid AND trade_date >= :d0 AND trade_date <= :d1
    ORDER BY trade_date, symbol
    """
    sig = db_read_sql(q_sig, engine, params={"sid": strategy_id, "d0": d0, "d1": d1})
    if sig.empty:
        raise RuntimeError(
            f"sig_targets 为空（strategy={strategy_id}）：请先跑 run_signal 或 run_backtest_compare。"
        )
    sig["trade_date"] = pd.to_datetime(sig["trade_date"]).dt.date

    stock_syms = sorted({x for x in sig["symbol"].unique() if not _is_index_symbol(x)})
    index_codes = sorted(
        {_index_code_from_symbol(x) for x in sig["symbol"].unique() if _is_index_symbol(x)}
    )

    q_px = f"""
    SELECT symbol, trade_date, open, close
    FROM {fact_price_daily.name}
    WHERE trade_date >= :start AND trade_date <= :end
    """
    params: dict = {"start": d0, "end": d1 + dt.timedelta(days=10)}
    if stock_syms:
        q_px += " AND symbol IN :syms"
        params["syms"] = tuple(stock_syms)
    px = db_read_sql(q_px, engine, params=params) if stock_syms else pd.DataFrame()

    idx_px = pd.DataFrame()
    if index_codes:
        q_idx = f"""
        SELECT index_code, trade_date, open, close
        FROM {fact_index_daily.name}
        WHERE index_code IN :codes AND trade_date >= :start AND trade_date <= :end
        """
        idx_px = db_read_sql(
            q_idx,
            engine,
            params={"codes": tuple(index_codes), "start": d0, "end": d1 + dt.timedelta(days=10)},
        )
        idx_px = idx_px.rename(columns={"index_code": "symbol"})
        idx_px["symbol"] = INDEX_SYMBOL_PREFIX + idx_px["symbol"].astype(str)
        idx_px = idx_px[["symbol", "trade_date", "open", "close"]]

    if not px.empty:
        px["trade_date"] = pd.to_datetime(px["trade_date"]).dt.date
        px["open"] = px["open"].astype(float)
        px["close"] = px["close"].astype(float)
    if not idx_px.empty:
        idx_px["trade_date"] = pd.to_datetime(idx_px["trade_date"]).dt.date
        idx_px["open"] = idx_px["open"].astype(float)
        idx_px["close"] = idx_px["close"].astype(float)

    all_px = pd.concat([px, idx_px], ignore_index=True) if not idx_px.empty else px
    if all_px.empty:
        raise RuntimeError("价格数据为空，无法回测。")

    trade_days = sorted(sig["trade_date"].unique().tolist())
    log.info("回测初始资金：%.0f 元（trial=%s）", cash, s.trial_mode)
    p = Portfolio(cash=cash, holdings={})
    nav_rows = []
    trade_rows = []
    rb_settings = get_rebalance_settings()
    spec = get_strategy(strategy_id)

    for i, t in enumerate(trade_days):
        exec_day = _next_trade_day(all_px, t)
        if exec_day is None or exec_day > d1:
            continue

        tgt = sig[sig["trade_date"] == t].copy()
        tgt_w = dict(zip(tgt["symbol"], tgt["target_weight"].astype(float)))

        rebalance_actions = None
        if rb_settings.enabled and i > 0:
            prev_t = trade_days[i - 1]
            prev_tgt = sig[sig["trade_date"] == prev_t]
            prev_rows = [
                {"symbol": str(r["symbol"]), "target_weight": float(r["target_weight"])}
                for _, r in prev_tgt.iterrows()
            ]
            curr_rows = [{"symbol": sym, "target_weight": w} for sym, w in tgt_w.items()]
            rebalance_actions, _ = compute_rebalance_plan(
                curr_rows,
                prev_rows,
                core_weight=spec.core_weight,
                settings=rb_settings,
            )
            action_map = {a.symbol: a for a in rebalance_actions}
            adjusted_w: dict[str, float] = {}
            for sym, w in tgt_w.items():
                act = action_map.get(sym)
                if act and not act.trade_required:
                    adjusted_w[sym] = act.effective_weight
                else:
                    adjusted_w[sym] = w
            tgt_w = adjusted_w

        opens = all_px[all_px["trade_date"] == exec_day][["symbol", "open"]].dropna()
        open_map = dict(zip(opens["symbol"], opens["open"]))

        equity = p.cash + sum(open_map.get(sym, 0.0) * sh for sym, sh in p.holdings.items())
        if equity <= 0:
            raise RuntimeError("组合权益非正，回测中止。")

        target_shares: dict[str, int] = {}
        for sym, w in tgt_w.items():
            op = open_map.get(sym)
            if op is None or op <= 0:
                continue
            target_value = equity * float(w)
            if _is_index_symbol(sym):
                shares = int(target_value / op)
                if shares > 0:
                    target_shares[sym] = shares
            else:
                shares = int(target_value / op / 100) * 100
                if shares > 0:
                    target_shares[sym] = shares

        if rebalance_actions:
            for act in rebalance_actions:
                if not act.trade_required:
                    target_shares[act.symbol] = int(p.holdings.get(act.symbol, 0))
                elif act.action == "sell":
                    target_shares[act.symbol] = 0

        all_syms = set(p.holdings) | set(target_shares)
        for sym in sorted(all_syms):
            cur = int(p.holdings.get(sym, 0))
            tgt_sh = int(target_shares.get(sym, 0))
            delta = tgt_sh - cur
            if delta == 0:
                continue
            op = open_map.get(sym)
            if op is None or op <= 0:
                continue

            side = "BUY" if delta > 0 else "SELL"
            qty = abs(delta)
            exec_price = _slip(op, s.slippage_bp, side)
            notional = exec_price * qty

            def _trade_cost(n: float, trade_side: str) -> float:
                commission = max(s.min_fee, n * s.fee_rate) if n > 0 else 0.0
                stamp = n * float(s.stamp_tax_rate) if trade_side == "SELL" and n > 0 else 0.0
                return commission + stamp

            fee = _trade_cost(notional, side)

            if side == "SELL":
                p.cash += notional - fee
                new_sh = cur - qty
            else:
                cost = notional + fee
                if cost > p.cash:
                    # 买入无印花税；按佣金反推最大可买数量
                    if _is_index_symbol(sym):
                        max_qty = int((p.cash - s.min_fee) / (exec_price * (1 + s.fee_rate)))
                    else:
                        max_qty = int((p.cash - s.min_fee) / (exec_price * (1 + s.fee_rate)) / 100) * 100
                    if max_qty <= 0:
                        continue
                    qty = min(qty, max_qty)
                    notional = exec_price * qty
                    fee = _trade_cost(notional, side)
                    cost = notional + fee
                p.cash -= cost
                new_sh = cur + qty

            if new_sh <= 0:
                p.holdings.pop(sym, None)
            else:
                p.holdings[sym] = new_sh

            trade_rows.append(
                {
                    "bt_id": bt_id,
                    "trade_date": exec_day,
                    "symbol": sym,
                    "qty": qty,
                    "price": exec_price,
                    "fee": fee,
                    "side": side,
                    "raw": None,
                }
            )

        closes = all_px[all_px["trade_date"] == exec_day][["symbol", "close"]].dropna()
        close_map = dict(zip(closes["symbol"], closes["close"]))
        nav = p.cash + sum(close_map.get(sym, 0.0) * sh for sym, sh in p.holdings.items())
        exposure = sum(
            close_map.get(sym, 0.0) * sh for sym, sh in p.holdings.items()
        ) / nav if nav > 0 else 0.0
        nav_rows.append(
            {"bt_id": bt_id, "trade_date": exec_day, "nav": nav, "exposure": exposure, "raw": None}
        )

    nav_df = pd.DataFrame(nav_rows)
    if nav_df.empty:
        raise RuntimeError("回测未产生净值：请检查信号日期与价格日期是否匹配。")

    nav_df = nav_df.sort_values("trade_date")
    nav_df["nav"] = nav_df["nav"].astype(float)
    peak = nav_df["nav"].cummax()
    nav_df["drawdown"] = (nav_df["nav"] / peak - 1.0).astype(float)
    if "exposure" not in nav_df.columns:
        nav_df["exposure"] = 0.0
    nav_df["exposure"] = nav_df["exposure"].fillna(0.0).astype(float)

    upsert_df(
        engine,
        bt_nav,
        nav_df[["bt_id", "trade_date", "nav", "drawdown", "exposure", "raw"]],
        update_cols=["nav", "drawdown", "exposure", "raw"],
    )
    if trade_rows:
        tr = pd.DataFrame(trade_rows)
        upsert_df(engine, bt_trades, tr, update_cols=["qty", "price", "fee", "side", "raw"])

    out_path = Path("reports") / f"{bt_id}_nav.csv"
    nav_df.to_csv(out_path, index=False, encoding="utf-8-sig")
    log.info("回测净值输出：%s", out_path)
    return str(out_path)


def _next_trade_day(px: pd.DataFrame, day: dt.date) -> Optional[dt.date]:
    ds = px["trade_date"].dropna().unique()
    ds = sorted([d if isinstance(d, dt.date) else pd.to_datetime(d).date() for d in ds])
    for x in ds:
        if x > day:
            return x
    return None
