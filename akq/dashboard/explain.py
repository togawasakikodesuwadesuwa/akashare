from __future__ import annotations

import datetime as dt
import json
from typing import Any, Optional

import pandas as pd

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import feat_factors, fact_status
from akq.signals.pipeline import INDEX_SYMBOL_PREFIX, _score_frame
from akq.signals.strategies import StrategySpec, get_strategy

MIN_LIQ_AMOUNT_20 = 1e7

_SIGNAL_LABELS = {
    "ma200": "沪深300 站上 MA200",
    "ebs": "股债利差高于中位数",
    "congestion": "拥挤度低于 80 分位",
    "northbound": "北向 5 日净流入为正",
}


def _parse_meta(raw: Any) -> dict[str, Any]:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw.replace("'", '"'))
        except json.JSONDecodeError:
            try:
                import ast

                return ast.literal_eval(raw)
            except Exception:
                return {}
    return {}


def _meta_get(meta: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in meta and meta[k] is not None:
            return meta[k]
    return None


def _fmt_pct_ratio(v: Optional[float]) -> str:
    if v is None or pd.isna(v):
        return "—"
    return f"{float(v) * 100:.1f}%"


def _fmt_amount_yi(v: Optional[float]) -> str:
    if v is None or pd.isna(v):
        return "—"
    return f"{float(v) / 1e8:.2f} 亿"


def _ranked_universe(engine, trade_date: dt.date, spec: StrategySpec) -> pd.DataFrame:
    q_u = f"""
    SELECT symbol FROM {fact_status.name}
    WHERE trade_date = :d AND is_suspended = 0 AND is_st = 0
    """
    uni = db_read_sql(q_u, engine, params={"d": trade_date})
    q_f = f"""
    SELECT symbol, mom_60, mom_120, rev_5, vol_20, liq_amount_20
    FROM {feat_factors.name}
    WHERE trade_date = :d
    """
    f = db_read_sql(q_f, engine, params={"d": trade_date})
    f = f.merge(uni, on="symbol", how="inner")
    f["liq_amount_20"] = f["liq_amount_20"].astype(float)
    f = f[f["liq_amount_20"] >= MIN_LIQ_AMOUNT_20].copy()
    if f.empty:
        return f
    f["score"] = _score_frame(f, spec.score_weights)
    f = f.sort_values("score", ascending=False).reset_index(drop=True)
    f["rank"] = f.index + 1
    f["symbol"] = f["symbol"].astype(str).str.zfill(6)
    return f


def explain_core_holding(meta: dict[str, Any], spec: StrategySpec, weight: float) -> dict[str, Any]:
    from akq.signals.indices import index_display_label
    from akq.signals.strategies import resolve_core_index
    from akq.config import get_settings

    core_code = resolve_core_index(spec, get_settings().timing_index)
    core_label = index_display_label(core_code)
    lines = [
        f"**角色**：核心仓（跟{core_label}，降低单股风险）",
    ]
    if spec.core_weight is not None and weight > 0:
        implied_exp = weight / float(spec.core_weight)
        lines.append(
            f"**权重**：{weight * 100:.1f}% = 择时总仓位 {implied_exp * 100:.0f}% × 核心比例 {spec.core_weight * 100:.0f}%"
        )
    else:
        lines.append(f"**权重**：{weight * 100:.1f}%")

    signals = meta.get("signals") or {}
    if signals:
        lines.append("**择时闸门**（决定总仓位高低）：")
        for k, v in signals.items():
            label = _SIGNAL_LABELS.get(k, k)
            status = "通过" if v is True else ("未通过" if v is False else "数据不足")
            lines.append(f"- {label}：{status}")

    close = _meta_get(meta, "close")
    ma200 = _meta_get(meta, "ma200", "ma200_ma200")
    if close is not None and ma200 is not None:
        # 择时闸门仍基于 timing_index（默认沪深300），与核心宽基可不同
        lines.append(f"- 择时指数收盘 **{float(close):.2f}**，MA200 **{float(ma200):.2f}**")

    ebs = _meta_get(meta, "ebs_spread", "ebs_ebs_spread")
    ebs_med = _meta_get(meta, "ebs_median", "ebs_ebs_median")
    if ebs is not None and ebs_med is not None:
        lines.append(f"- 股债利差 **{float(ebs):.4f}**（历史中位数 {float(ebs_med):.4f}）")

    greens = meta.get("green_count")
    valid = meta.get("valid_count")
    if greens is not None and valid is not None:
        lines.append(f"- 绿灯 **{greens}/{valid}** → 见页顶「建议总仓位」")

    return {"role": "core", "lines": lines}


def explain_satellite_holding(
    symbol: str,
    ranked: pd.DataFrame,
    spec: StrategySpec,
    weight: float,
) -> dict[str, Any]:
    sym = str(symbol).zfill(6)
    w = spec.score_weights
    sat_pct = (1.0 - float(spec.core_weight or 0)) * 100
    lines = [
        f"**角色**：卫星仓（Top {spec.top_n} 动量选股，占卫星部分均分）",
        f"**权重**：{weight * 100:.1f}%（卫星合计 {sat_pct:.0f}% × 当前择时仓位后均分）",
        "**打分公式**（全市场横截面标准化后加权）：",
        (
            f"- 60日动量×{w.mom_60} + 120日动量×{w.mom_120} "
            f"- 20日波动×{abs(w.vol_20)} + 20日流动性×{w.liq_amount_20}"
        ),
        "**已通过过滤**：非 ST、非停牌、日均成交额≥1000万；剔除近5日多次涨停与近3日负面新闻",
    ]

    row = ranked[ranked["symbol"] == sym]
    if row.empty:
        return {"role": "satellite", "lines": lines}

    r = row.iloc[0]
    lines.extend(
        [
            f"**全市场排名**：第 **{int(r['rank'])}** / {len(ranked)} 只",
            f"**综合得分**：**{float(r['score']):.2f}**",
            f"- 60日涨幅：{_fmt_pct_ratio(r['mom_60'])}",
            f"- 120日涨幅：{_fmt_pct_ratio(r['mom_120'])}",
            (
                f"- 20日波动：{float(r['vol_20']):.4f}"
                if pd.notna(r["vol_20"])
                else "- 20日波动：—"
            ),
            f"- 20日日均成交额：{_fmt_amount_yi(r['liq_amount_20'])}",
        ]
    )
    return {"role": "satellite", "lines": lines}


def explain_watchlist_item(
    symbol: str,
    ranked: pd.DataFrame,
    spec: StrategySpec,
    *,
    tag: str = "",
    status: str = "",
) -> dict[str, Any]:
    """观察池条目解释（非目标仓）。"""
    base = explain_satellite_holding(symbol, ranked, spec, weight=0.0)
    lines = [
        "**角色**：观察池（仅关注，**不是**买卖建议 / 非目标仓）",
    ]
    if tag:
        lines.append(f"**结构标签**：{tag}（同簇=加重已有暴露；互补=相对结构缺口；中性=未归类）")
    if status:
        lines.append(f"**名单状态**：{status}")
    for line in base.get("lines") or []:
        if line.startswith("**角色**") or line.startswith("**权重**"):
            continue
        lines.append(line)
    return {"role": "watchlist", "lines": lines}


def attach_holdings_explanations(
    holdings: list[dict[str, Any]],
    strategy_id: str,
    trade_date: dt.date,
) -> list[dict[str, Any]]:
    spec = get_strategy(strategy_id)
    engine = get_engine()
    ranked = _ranked_universe(engine, trade_date, spec)

    out: list[dict[str, Any]] = []
    for h in holdings:
        item = dict(h)
        raw = str(h.get("raw_symbol", h["symbol"]))
        if raw.startswith(INDEX_SYMBOL_PREFIX):
            meta = _parse_meta(h.get("meta"))
            item["explanation"] = explain_core_holding(meta, spec, float(h["target_weight"]))
        else:
            item["explanation"] = explain_satellite_holding(
                raw, ranked, spec, float(h["target_weight"])
            )
        out.append(item)
    return out
