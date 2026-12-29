from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import asdict, dataclass
from typing import Any, Optional

import pandas as pd
from sqlalchemy.engine import Engine

from akq.config import get_settings
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import sig_targets

log = logging.getLogger("akq.signals.rebalance")

INDEX_SYMBOL_PREFIX = "IDX:"


@dataclass(frozen=True)
class RebalanceSettings:
    """实盘调仓阈值：减少无意义的小幅换手。"""

    enabled: bool = True
    weight_threshold: float = 0.03
    exposure_threshold: float = 0.05
    satellite_roster_only: bool = True


def get_rebalance_settings() -> RebalanceSettings:
    s = get_settings()
    return RebalanceSettings(
        enabled=s.rebalance_enabled,
        weight_threshold=s.rebalance_weight_threshold,
        exposure_threshold=s.rebalance_exposure_threshold,
        satellite_roster_only=s.rebalance_satellite_roster_only,
    )


def is_index_symbol(symbol: str) -> bool:
    return str(symbol).startswith(INDEX_SYMBOL_PREFIX)


@dataclass
class RebalanceAction:
    symbol: str
    target_weight: float
    prev_weight: float
    effective_weight: float
    weight_delta: float
    trade_required: bool
    action: str
    reason: str
    is_core: bool

    def to_meta(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "trade_required": self.trade_required,
            "prev_weight": round(self.prev_weight, 6),
            "effective_weight": round(self.effective_weight, 6),
            "weight_delta": round(self.weight_delta, 6),
            "reason": self.reason,
            "is_core": self.is_core,
        }


def _parse_meta(raw: Any) -> dict[str, Any]:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return {}


def fetch_prev_targets(
    engine: Engine,
    strategy_id: str,
    trade_date: dt.date,
) -> tuple[Optional[dt.date], list[dict[str, Any]]]:
    q = f"""
    SELECT MAX(trade_date) AS trade_date
    FROM {sig_targets.name}
    WHERE strategy_id = :sid AND trade_date < :d
    """
    latest = db_read_sql(q, engine, params={"sid": strategy_id, "d": trade_date})
    if latest.empty or pd.isna(latest["trade_date"].iloc[0]):
        return None, []

    prev_date = pd.to_datetime(latest["trade_date"].iloc[0]).date()
    q_rows = f"""
    SELECT symbol, target_weight, meta
    FROM {sig_targets.name}
    WHERE strategy_id = :sid AND trade_date = :d
    """
    df = db_read_sql(q_rows, engine, params={"sid": strategy_id, "d": prev_date})
    rows = []
    for _, row in df.iterrows():
        rows.append(
            {
                "symbol": str(row["symbol"]),
                "target_weight": float(row["target_weight"]),
                "meta": _parse_meta(row["meta"]),
            }
        )
    return prev_date, rows


def compute_rebalance_plan(
    current_rows: list[dict[str, Any]],
    prev_rows: Optional[list[dict[str, Any]]],
    *,
    core_weight: Optional[float],
    settings: Optional[RebalanceSettings] = None,
) -> tuple[list[RebalanceAction], dict[str, Any]]:
    """
    对比上一期信号与本期目标，给出是否建议实盘调仓。

    - 核心 ETF：总仓位或单标的权重偏差超过阈值才调
    - 卫星个股：默认仅 Top 名单变化时买卖（不在名单内微调权重）
    """
    settings = settings or get_rebalance_settings()
    prev_rows = prev_rows or []
    prev_by_sym = {r["symbol"]: float(r["target_weight"]) for r in prev_rows}
    curr_by_sym = {r["symbol"]: float(r["target_weight"]) for r in current_rows}

    prev_exposure = sum(prev_by_sym.values())
    curr_exposure = sum(curr_by_sym.values())
    exposure_delta = abs(curr_exposure - prev_exposure)
    exposure_material = exposure_delta >= settings.exposure_threshold

    prev_satellites = {s for s in prev_by_sym if not is_index_symbol(s)}
    curr_satellites = {s for s in curr_by_sym if not is_index_symbol(s)}
    roster_changed = prev_satellites != curr_satellites

    actions: list[RebalanceAction] = []
    is_core_satellite = core_weight is not None

    if not settings.enabled:
        for row in current_rows:
            sym = str(row["symbol"])
            tw = float(row["target_weight"])
            actions.append(
                RebalanceAction(
                    symbol=sym,
                    target_weight=tw,
                    prev_weight=prev_by_sym.get(sym, 0.0),
                    effective_weight=tw,
                    weight_delta=tw - prev_by_sym.get(sym, 0.0),
                    trade_required=True,
                    action="adjust",
                    reason="调仓阈值已关闭，按目标权重全量调仓",
                    is_core=is_index_symbol(sym),
                )
            )
        summary = _build_summary(actions, settings, prev_exposure, curr_exposure, roster_changed, None)
        return actions, summary

    if not prev_rows:
        for row in current_rows:
            sym = str(row["symbol"])
            tw = float(row["target_weight"])
            actions.append(
                RebalanceAction(
                    symbol=sym,
                    target_weight=tw,
                    prev_weight=0.0,
                    effective_weight=tw,
                    weight_delta=tw,
                    trade_required=True,
                    action="init",
                    reason="首次建仓，按目标权重买入",
                    is_core=is_index_symbol(sym),
                )
            )
        summary = _build_summary(actions, settings, prev_exposure, curr_exposure, roster_changed, None)
        return actions, summary

    for sym, prev_w in prev_by_sym.items():
        if sym in curr_by_sym:
            continue
        actions.append(
            RebalanceAction(
                symbol=sym,
                target_weight=0.0,
                prev_weight=prev_w,
                effective_weight=0.0,
                weight_delta=-prev_w,
                trade_required=True,
                action="sell",
                reason="已移出目标持仓，建议卖出",
                is_core=is_index_symbol(sym),
            )
        )

    for row in current_rows:
        sym = str(row["symbol"])
        tw = float(row["target_weight"])
        prev_w = prev_by_sym.get(sym, 0.0)
        delta = tw - prev_w
        core = is_index_symbol(sym)

        if core:
            if exposure_material or abs(delta) >= settings.weight_threshold:
                trade_required = True
                if sym not in prev_by_sym:
                    action, reason = "buy", "新增核心仓，建议买入"
                elif exposure_material:
                    action = "adjust"
                    reason = (
                        f"总仓位变动 {exposure_delta:.1%} ≥ 阈值 {settings.exposure_threshold:.1%}，"
                        f"建议调整核心 ETF"
                    )
                else:
                    action = "adjust"
                    reason = (
                        f"核心权重偏差 {abs(delta):.1%} ≥ 阈值 {settings.weight_threshold:.1%}，"
                        f"建议调仓"
                    )
            else:
                trade_required = False
                action = "hold"
                reason = (
                    f"核心权重偏差 {abs(delta):.1%}、总仓位变动 {exposure_delta:.1%} "
                    f"均未达阈值，可忽略"
                )
            effective_w = tw if trade_required else prev_w
        elif is_core_satellite:
            if sym not in prev_by_sym:
                trade_required = True
                action = "buy"
                reason = "卫星 Top 名单新增，建议买入"
            elif settings.satellite_roster_only:
                if roster_changed:
                    trade_required = False
                    action = "hold"
                    reason = "卫星名单有变，但本股仍在 Top 内，暂不调整权重"
                else:
                    trade_required = False
                    action = "hold"
                    reason = "卫星名单未变，忽略权重微调"
            elif abs(delta) >= settings.weight_threshold:
                trade_required = True
                action = "adjust"
                reason = f"卫星权重偏差 {abs(delta):.1%} ≥ 阈值，建议调仓"
            else:
                trade_required = False
                action = "hold"
                reason = f"卫星权重偏差 {abs(delta):.1%} < 阈值，可忽略"
            effective_w = tw if trade_required else prev_w
        else:
            if sym not in prev_by_sym:
                trade_required = True
                action = "buy"
                reason = "新进入选股名单，建议买入"
            elif abs(delta) >= settings.weight_threshold:
                trade_required = True
                action = "adjust"
                reason = f"权重偏差 {abs(delta):.1%} ≥ 阈值，建议调仓"
            else:
                trade_required = False
                action = "hold"
                reason = f"权重偏差 {abs(delta):.1%} < 阈值，可忽略"
            effective_w = tw if trade_required else prev_w

        actions.append(
            RebalanceAction(
                symbol=sym,
                target_weight=tw,
                prev_weight=prev_w,
                effective_weight=effective_w,
                weight_delta=delta,
                trade_required=trade_required,
                action=action,
                reason=reason,
                is_core=core,
            )
        )

    summary = _build_summary(actions, settings, prev_exposure, curr_exposure, roster_changed, None)
    return actions, summary


def _build_summary(
    actions: list[RebalanceAction],
    settings: RebalanceSettings,
    prev_exposure: float,
    curr_exposure: float,
    roster_changed: bool,
    prev_trade_date: Optional[dt.date],
) -> dict[str, Any]:
    trade_actions = [a for a in actions if a.trade_required]
    hold_actions = [a for a in actions if not a.trade_required and a.action != "sell"]
    sell_actions = [a for a in actions if a.action == "sell"]

    if not trade_actions:
        headline = "今日无需调仓，可继续持有"
    elif len(trade_actions) == len(actions):
        headline = "建议按目标权重完成调仓"
    else:
        headline = f"部分调仓：建议交易 {len(trade_actions)} 项，其余可忽略"

    return {
        "enabled": settings.enabled,
        "prev_trade_date": prev_trade_date.isoformat() if prev_trade_date else None,
        "prev_exposure": round(prev_exposure, 6),
        "curr_exposure": round(curr_exposure, 6),
        "exposure_delta": round(abs(curr_exposure - prev_exposure), 6),
        "roster_changed": roster_changed,
        "weight_threshold": settings.weight_threshold,
        "exposure_threshold": settings.exposure_threshold,
        "satellite_roster_only": settings.satellite_roster_only,
        "trade_count": len(trade_actions),
        "hold_count": len(hold_actions),
        "sell_count": len(sell_actions),
        "headline": headline,
        "actions": [asdict(a) for a in actions],
    }


def apply_rebalance_to_rows(
    rows: list[dict[str, Any]],
    actions: list[RebalanceAction],
    summary: dict[str, Any],
) -> list[dict[str, Any]]:
    action_map = {a.symbol: a for a in actions}
    out = []
    for row in rows:
        sym = str(row["symbol"])
        action = action_map.get(sym)
        meta = _parse_meta(row.get("meta"))
        if action:
            meta = {**meta, "rebalance": action.to_meta()}
        meta["rebalance_summary"] = {
            k: v
            for k, v in summary.items()
            if k != "actions"
        }
        out.append({**row, "meta": meta})
    return out


def effective_weights_from_plan(actions: list[RebalanceAction]) -> dict[str, float]:
    return {a.symbol: a.effective_weight for a in actions if a.effective_weight > 0}


def summarize_for_display(summary: dict[str, Any], actions: list[RebalanceAction]) -> dict[str, Any]:
    """仪表盘/API 用的精简结构。"""
    return {
        **{k: summary[k] for k in summary if k != "actions"},
        "items": [
            {
                "symbol": a.symbol,
                "action": a.action,
                "trade_required": a.trade_required,
                "target_weight": a.target_weight,
                "prev_weight": a.prev_weight,
                "effective_weight": a.effective_weight,
                "reason": a.reason,
                "is_core": a.is_core,
            }
            for a in actions
        ],
    }
