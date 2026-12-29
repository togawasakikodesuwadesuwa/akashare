from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Any, Optional

import pandas as pd
from sqlalchemy.engine import Engine

from akq.config import get_settings
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import fact_price_daily

log = logging.getLogger("akq.capital.constraints")

INDEX_SYMBOL_PREFIX = "IDX:"

LOT_SIZE = 100


@dataclass(frozen=True)
class CapitalPlan:
    init_cash: float
    trial_mode: bool
    core_only: bool
    min_satellite_capital: float
    skipped_satellites: tuple[str, ...]
    note: str

    def to_meta(self) -> dict[str, Any]:
        return {
            "init_cash": self.init_cash,
            "trial_mode": self.trial_mode,
            "core_only": self.core_only,
            "min_satellite_capital": self.min_satellite_capital,
            "skipped_satellites": list(self.skipped_satellites),
            "note": self.note,
        }


def min_capital_for_lot(price: float, weight: float) -> float:
    """买 1 手且达到目标权重所需的最低总资金。"""
    if weight <= 0 or price <= 0:
        return float("inf")
    return price * LOT_SIZE / weight


def _fetch_close_prices(engine: Engine, trade_date: dt.date, symbols: list[str]) -> dict[str, float]:
    if not symbols:
        return {}
    q = f"""
    SELECT symbol, close
    FROM {fact_price_daily.name}
    WHERE trade_date = :d AND symbol IN :syms
    """
    df = db_read_sql(q, engine, params={"d": trade_date, "syms": tuple(symbols)})
    out: dict[str, float] = {}
    for _, row in df.iterrows():
        px = float(row["close"])
        if px > 0:
            out[str(row["symbol"]).zfill(6)] = px
    return out


def build_capital_plan(
    rows: list[dict[str, Any]],
    *,
    exposure: float,
    core_weight: Optional[float],
    init_cash: Optional[float] = None,
    allow_satellite: bool = False,
) -> CapitalPlan:
    s = get_settings()
    cash = float(init_cash if init_cash is not None else s.init_cash)
    trial = s.trial_mode
    min_sat_cap = s.trial_satellite_min_capital

    if not trial or core_weight is None:
        return CapitalPlan(
            init_cash=cash,
            trial_mode=trial,
            core_only=False,
            min_satellite_capital=min_sat_cap,
            skipped_satellites=(),
            note="标准模式：按策略目标权重",
        )

    core_only = s.trial_core_only and not (
        allow_satellite and cash >= min_sat_cap
    )

    if cash < min_sat_cap or core_only:
        skipped = tuple(
            str(r["symbol"]) for r in rows if not str(r["symbol"]).startswith(INDEX_SYMBOL_PREFIX)
        )
        note = (
            f"试运行资金 {cash:,.0f} 元低于卫星仓建议门槛 {min_sat_cap:,.0f} 元，"
            f"仅保留核心 ETF（总仓位 {exposure:.0%}），卫星暂不配置"
        )
        return CapitalPlan(
            init_cash=cash,
            trial_mode=True,
            core_only=True,
            min_satellite_capital=min_sat_cap,
            skipped_satellites=skipped,
            note=note,
        )

    return CapitalPlan(
        init_cash=cash,
        trial_mode=True,
        core_only=False,
        min_satellite_capital=min_sat_cap,
        skipped_satellites=(),
        note=f"试运行资金 {cash:,.0f} 元，尝试按整手约束配置卫星",
    )


def apply_capital_constraints(
    rows: list[dict[str, Any]],
    *,
    trade_date: dt.date,
    exposure: float,
    core_weight: Optional[float],
    engine: Engine,
    init_cash: Optional[float] = None,
    allow_satellite: bool = False,
) -> tuple[list[dict[str, Any]], CapitalPlan]:
    """
    按初始资金约束目标持仓：
    - 试运行（默认 5 万）：仅核心 ETF，卫星权重不强行配置
    - 非试运行：剔除买不起 1 手的卫星，剩余权重留给现金
    """
    plan = build_capital_plan(
        rows,
        exposure=exposure,
        core_weight=core_weight,
        init_cash=init_cash,
        allow_satellite=allow_satellite,
    )
    if not rows:
        return rows, plan

    index_rows = [r for r in rows if str(r["symbol"]).startswith(INDEX_SYMBOL_PREFIX)]
    stock_rows = [r for r in rows if not str(r["symbol"]).startswith(INDEX_SYMBOL_PREFIX)]

    if plan.core_only:
        if not index_rows:
            return rows, plan
        idx = dict(index_rows[0])
        idx["target_weight"] = float(exposure)
        idx["reason"] = f"trial_core_only; {idx.get('reason', '')}"
        meta = idx.get("meta") or {}
        if isinstance(meta, str):
            meta = {}
        idx["meta"] = {**meta, "capital": plan.to_meta()}
        log.info("资金约束：%s", plan.note)
        return [idx], plan

    if not stock_rows or core_weight is None:
        return rows, plan

    cash = plan.init_cash
    symbols = [str(r["symbol"]).zfill(6) for r in stock_rows]
    prices = _fetch_close_prices(engine, trade_date, symbols)
    affordable: list[dict[str, Any]] = []
    skipped: list[str] = []

    for row in stock_rows:
        sym = str(row["symbol"]).zfill(6)
        w = float(row["target_weight"])
        px = prices.get(sym)
        if px is None:
            skipped.append(sym)
            continue
        need = min_capital_for_lot(px, w)
        if cash >= need:
            affordable.append(row)
        else:
            skipped.append(sym)
            log.debug(
                "资金不足跳过卫星 %s：需 %.0f 元，当前试运行 %.0f 元",
                sym,
                need,
                cash,
            )

    if not affordable and stock_rows:
        if not index_rows:
            return rows, plan
        idx = dict(index_rows[0])
        idx["target_weight"] = float(exposure)
        idx["reason"] = f"trial_core_only_fallback; {idx.get('reason', '')}"
        meta = idx.get("meta") or {}
        if isinstance(meta, str):
            meta = {}
        plan = CapitalPlan(
            init_cash=cash,
            trial_mode=plan.trial_mode,
            core_only=True,
            min_satellite_capital=plan.min_satellite_capital,
            skipped_satellites=tuple(skipped or symbols),
            note=f"试运行 {cash:,.0f} 元：卫星均买不起 1 手，仅保留核心 ETF",
        )
        idx["meta"] = {**meta, "capital": plan.to_meta()}
        log.info("资金约束：%s", plan.note)
        return [idx], plan

    out = []
    for row in index_rows:
        r = dict(row)
        meta = r.get("meta") or {}
        if isinstance(meta, str):
            meta = {}
        r["meta"] = {**meta, "capital": plan.to_meta()}
        out.append(r)
    for row in affordable:
        r = dict(row)
        meta = r.get("meta") or {}
        if isinstance(meta, str):
            meta = {}
        r["meta"] = {**meta, "capital": plan.to_meta()}
        out.append(r)

    if skipped:
        plan = CapitalPlan(
            init_cash=cash,
            trial_mode=plan.trial_mode,
            core_only=False,
            min_satellite_capital=plan.min_satellite_capital,
            skipped_satellites=tuple(skipped),
            note=f"试运行 {cash:,.0f} 元：已跳过 {len(skipped)} 只买不起 1 手的卫星",
        )
        for r in out:
            meta = r.get("meta") or {}
            if isinstance(meta, str):
                meta = {}
            r["meta"] = {**meta, "capital": plan.to_meta()}

    return out, plan
