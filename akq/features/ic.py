"""截面因子 IC / 分层收益诊断。"""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import dim_calendar, fact_price_daily, fact_status, feat_factors
from akq.features.factors import zscore
from akq.signals.strategies import ScoreWeights, V4_MEAN_REVERT

log = logging.getLogger("akq.features.ic")

DEFAULT_FACTORS = ["mom_20", "mom_60", "mom_120", "rev_5", "vol_20", "liq_amount_20"]
# 低波质量合成：用现有列重打分（与 v8 卫星权重一致）
COMPOSITE_SPECS = {
    "score_momentum": ScoreWeights(),
    "score_mean_revert": V4_MEAN_REVERT.score_weights,
    "score_lowvol_quality": ScoreWeights(
        mom_60=0.0, mom_120=0.0, rev_5=0.5, vol_20=-1.5, liq_amount_20=0.0
    ),
}


def _ymd(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def _open_dates(start: str, end: str) -> list[dt.date]:
    engine = get_engine()
    d0 = dt.datetime.strptime(start, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end, "%Y%m%d").date()
    q = f"""
    SELECT trade_date FROM {dim_calendar.name}
    WHERE is_open = 1 AND trade_date >= :d0 AND trade_date <= :d1
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"d0": d0, "d1": d1})
    if df.empty:
        return []
    return [pd.to_datetime(x).date() for x in df["trade_date"]]


def _score_cols(f: pd.DataFrame, weights: ScoreWeights) -> pd.Series:
    score = pd.Series(0.0, index=f.index)
    mapping = {
        "mom_60": weights.mom_60,
        "mom_120": weights.mom_120,
        "rev_5": weights.rev_5,
        "vol_20": weights.vol_20,
        "liq_amount_20": weights.liq_amount_20,
    }
    for col, w in mapping.items():
        if w and col in f.columns:
            score = score + float(w) * zscore(f[col])
    return score


def _load_cross_section(trade_date: dt.date, min_liq: float) -> pd.DataFrame:
    engine = get_engine()
    q = f"""
    SELECT f.symbol, f.mom_20, f.mom_60, f.mom_120, f.rev_5, f.vol_20, f.liq_amount_20
    FROM {feat_factors.name} f
    INNER JOIN {fact_status.name} s
      ON s.symbol = f.symbol AND s.trade_date = f.trade_date
    WHERE f.trade_date = :d
      AND s.is_suspended = 0 AND s.is_st = 0
    """
    f = db_read_sql(q, engine, params={"d": trade_date})
    if f.empty:
        return f
    f["liq_amount_20"] = pd.to_numeric(f["liq_amount_20"], errors="coerce")
    f = f[f["liq_amount_20"] >= float(min_liq)].copy()
    for c in DEFAULT_FACTORS:
        if c in f.columns:
            f[c] = pd.to_numeric(f[c], errors="coerce")
    for name, w in COMPOSITE_SPECS.items():
        f[name] = _score_cols(f, w)
    return f


def _forward_returns(
    symbols: list[str],
    trade_date: dt.date,
    forward_days: int,
    date_index: list[dt.date],
) -> pd.Series:
    """T 收盘 → T+forward_days 收盘收益（调仓频对齐）。"""
    if trade_date not in date_index:
        return pd.Series(dtype=float)
    i = date_index.index(trade_date)
    j = i + forward_days
    if j >= len(date_index):
        return pd.Series(dtype=float)
    d1 = date_index[j]
    engine = get_engine()
    # 分块 IN 查询
    out = {}
    chunk = 800
    for k in range(0, len(symbols), chunk):
        part = symbols[k : k + chunk]
        q = f"""
        SELECT symbol, trade_date, close
        FROM {fact_price_daily.name}
        WHERE trade_date IN (:d0, :d1) AND symbol IN :syms
        """
        px = db_read_sql(
            q, engine, params={"d0": trade_date, "d1": d1, "syms": tuple(part)}
        )
        if px.empty:
            continue
        px["close"] = pd.to_numeric(px["close"], errors="coerce")
        wide = px.pivot(index="symbol", columns="trade_date", values="close")
        # columns may be date objects
        cols = list(wide.columns)
        if len(cols) < 2:
            continue
        c0 = wide[trade_date] if trade_date in wide.columns else None
        c1 = wide[d1] if d1 in wide.columns else None
        if c0 is None or c1 is None:
            continue
        ret = c1 / c0 - 1.0
        out.update(ret.dropna().to_dict())
    return pd.Series(out)


def compute_daily_ic(
    start_date: str,
    end_date: str,
    *,
    forward_days: int = 5,
    step: int = 5,
    min_liq_amount_20: float = 1e7,
    factor_cols: Optional[Iterable[str]] = None,
    min_names: int = 50,
    layer_factors: Optional[Iterable[str]] = None,
    n_quantiles: int = 5,
) -> tuple[pd.DataFrame, list[dict]]:
    """按调仓日计算 Spearman Rank IC；同屏计算分层多空价差，避免二次全表扫描。"""
    dates = _open_dates(start_date, end_date)
    if not dates:
        raise RuntimeError("交易日历为空")
    pick = dates[:: max(1, int(step))]
    factors = list(factor_cols) if factor_cols else list(DEFAULT_FACTORS) + list(COMPOSITE_SPECS)
    layer_set = list(layer_factors) if layer_factors is not None else [
        "mom_60",
        "mom_120",
        "rev_5",
        "vol_20",
        "score_lowvol_quality",
        "score_momentum",
    ]
    layer_spreads: dict[str, list[float]] = {f: [] for f in layer_set}
    rows: list[dict] = []

    for i, d in enumerate(pick, start=1):
        xs = _load_cross_section(d, min_liq_amount_20)
        if xs.empty or len(xs) < min_names:
            continue
        fwd = _forward_returns(xs["symbol"].astype(str).tolist(), d, forward_days, dates)
        if fwd.empty:
            continue
        merged = xs.set_index("symbol").join(fwd.rename("fwd"), how="inner")
        if len(merged) < min_names:
            continue
        for col in factors:
            if col not in merged.columns:
                continue
            a = merged[col].astype(float)
            b = merged["fwd"].astype(float)
            mask = a.notna() & b.notna()
            if mask.sum() < min_names:
                continue
            # 用名次的 Pearson 相关 = Spearman，避免依赖 scipy
            ic = float(a[mask].rank().corr(b[mask].rank(), method="pearson"))
            if np.isnan(ic):
                continue
            rows.append(
                {
                    "trade_date": _ymd(d),
                    "factor": col,
                    "ic": ic,
                    "n": int(mask.sum()),
                }
            )
        for fac in layer_set:
            if fac not in merged.columns:
                continue
            sub = merged[[fac, "fwd"]].dropna()
            if len(sub) < min_names:
                continue
            try:
                q = pd.qcut(sub[fac].rank(method="first"), n_quantiles, labels=False)
            except ValueError:
                continue
            sub = sub.assign(q=q)
            top = sub.loc[sub["q"] == n_quantiles - 1, "fwd"].mean()
            bot = sub.loc[sub["q"] == 0, "fwd"].mean()
            if pd.notna(top) and pd.notna(bot):
                layer_spreads[fac].append(float(top - bot))
        if i % 40 == 0 or i == len(pick):
            log.info("IC 进度 %s/%s，累计点 %s", i, len(pick), len(rows))

    layers = []
    for fac, spreads in layer_spreads.items():
        if not spreads:
            layers.append({"factor": fac, "layer_spread_mean": None, "layer_n": 0})
        else:
            layers.append(
                {
                    "factor": fac,
                    "layer_spread_mean": round(float(np.mean(spreads)), 6),
                    "layer_spread_std": round(float(np.std(spreads)), 6),
                    "layer_n": len(spreads),
                }
            )
    return pd.DataFrame(rows), layers


def summarize_ic(daily_ic: pd.DataFrame) -> pd.DataFrame:
    if daily_ic.empty:
        return pd.DataFrame()
    rows = []
    for fac, g in daily_ic.groupby("factor"):
        ic = g["ic"].astype(float)
        mean_ic = float(ic.mean())
        std = float(ic.std(ddof=0)) if len(ic) > 1 else 0.0
        ir = mean_ic / std if std > 1e-12 else 0.0
        rows.append(
            {
                "factor": fac,
                "mean_ic": round(mean_ic, 4),
                "ic_ir": round(ir, 4),
                "pct_positive": round(float((ic > 0).mean()), 4),
                "n_days": int(len(ic)),
            }
        )
    return pd.DataFrame(rows).sort_values("ic_ir", ascending=False)


def segment_summaries(daily_ic: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """全样本 + 前后半段稳健性。"""
    if daily_ic.empty:
        return {}
    d = daily_ic.copy()
    d["trade_date"] = pd.to_datetime(d["trade_date"])
    mid = d["trade_date"].median()
    return {
        "full": summarize_ic(daily_ic),
        "first_half": summarize_ic(daily_ic[d["trade_date"] <= mid]),
        "second_half": summarize_ic(daily_ic[d["trade_date"] > mid]),
    }


def factor_passes_satellite_bar(summary_row: dict, *, min_ir: float = 0.15, min_mean_ic: float = 0.01) -> bool:
    """卫星准入：Rank IC 均值与 IR 底线（可按样本调整）。"""
    return float(summary_row.get("mean_ic", 0)) >= min_mean_ic and float(summary_row.get("ic_ir", 0)) >= min_ir


def run_factor_ic_report(
    start_date: str = "20210104",
    end_date: str = "20260707",
    *,
    forward_days: int = 5,
    step: int = 5,
    min_liq_amount_20: float = 1e7,
) -> str:
    Path("reports").mkdir(parents=True, exist_ok=True)
    log.info("开始 IC：%s~%s forward=%s step=%s", start_date, end_date, forward_days, step)
    daily, layers = compute_daily_ic(
        start_date,
        end_date,
        forward_days=forward_days,
        step=step,
        min_liq_amount_20=min_liq_amount_20,
    )
    segs = segment_summaries(daily)
    full = segs.get("full", pd.DataFrame())

    pass_list = []
    reject_mom = []
    if not full.empty:
        for _, row in full.iterrows():
            r = row.to_dict()
            ok = factor_passes_satellite_bar(r)
            r["pass_satellite_bar"] = ok
            if r["factor"] in ("mom_20", "mom_60", "mom_120", "score_momentum"):
                if float(r["mean_ic"]) < 0:
                    reject_mom.append(r["factor"])
            if ok:
                pass_list.append(r["factor"])

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = Path("reports") / f"factor_ic_daily_{start_date}_{end_date}_{ts}.csv"
    json_path = Path("reports") / f"factor_ic_{start_date}_{end_date}_{ts}.json"
    md_path = Path("reports") / f"factor_ic_{start_date}_{end_date}_{ts}.md"

    if not daily.empty:
        daily.to_csv(csv_path, index=False, encoding="utf-8-sig")

    payload = {
        "start_date": start_date,
        "end_date": end_date,
        "forward_days": forward_days,
        "step": step,
        "summary_full": full.to_dict(orient="records") if not full.empty else [],
        "summary_first_half": segs.get("first_half", pd.DataFrame()).to_dict(orient="records"),
        "summary_second_half": segs.get("second_half", pd.DataFrame()).to_dict(orient="records"),
        "layer_spreads": layers,
        "pass_satellite_bar": pass_list,
        "negative_momentum_factors": reject_mom,
        "daily_ic_path": str(csv_path) if not daily.empty else None,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 截面因子 IC 报告 ({start_date} ~ {end_date})",
        "",
        f"- 远期收益：T → T+{forward_days} 收盘",
        f"- 调仓步长：每 {step} 个交易日",
        f"- 流动性门槛：20 日均成交额 ≥ {min_liq_amount_20:,.0f}",
        "",
        "## 全样本 Rank IC",
        "",
        "| 因子 | mean_ic | IC_IR | 正IC占比 | 天数 | 过卫星线 |",
        "|------|---------|-------|----------|------|----------|",
    ]
    if not full.empty:
        for _, row in full.iterrows():
            ok = "Y" if factor_passes_satellite_bar(row.to_dict()) else "N"
            lines.append(
                f"| {row['factor']} | {row['mean_ic']:.4f} | {row['ic_ir']:.4f} | "
                f"{row['pct_positive']:.1%} | {row['n_days']} | {ok} |"
            )

    for title, key in (("前半段", "first_half"), ("后半段", "second_half")):
        sm = segs.get(key, pd.DataFrame())
        lines.extend(["", f"## {title}稳健性", ""])
        if sm.empty:
            lines.append("（无数据）")
            continue
        lines.append("| 因子 | mean_ic | IC_IR |")
        lines.append("|------|---------|-------|")
        for _, row in sm.iterrows():
            lines.append(f"| {row['factor']} | {row['mean_ic']:.4f} | {row['ic_ir']:.4f} |")

    lines.extend(
        [
            "",
            "## 分层多空价差（Top−Bottom 均值）",
            "",
            "| 因子 | 均价差 | 标准差 | 样本日 |",
            "|------|--------|--------|--------|",
        ]
    )
    for ly in layers:
        if ly.get("layer_spread_mean") is None:
            lines.append(f"| {ly['factor']} | - | - | 0 |")
        else:
            lines.append(
                f"| {ly['factor']} | {ly['layer_spread_mean']:.4%} | "
                f"{ly.get('layer_spread_std', 0):.4%} | {ly['layer_n']} |"
            )

    lines.extend(
        [
            "",
            "## 结论建议",
            f"- **动量负 IC 因子（建议永久降权）**：{', '.join(reject_mom) if reject_mom else '无（或未算出）'}",
            f"- **过卫星准入线**：{', '.join(pass_list) if pass_list else '无 — 暂不放大卫星，保持核心为主'}",
            "- 卫星权重建议从 ≤10% 起步（见策略 v8），且需前后半段 IC 同向",
            "",
            f"明细 CSV：`{csv_path.name if not daily.empty else 'N/A'}`",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    log.info("IC 报告：%s", md_path)
    return str(md_path)
