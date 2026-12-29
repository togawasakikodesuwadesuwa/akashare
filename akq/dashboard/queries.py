from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pandas as pd
from sqlalchemy import text

from akq.dashboard.explain import attach_holdings_explanations
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import dim_symbol, sig_targets
from akq.signals.strategies import STRATEGIES, get_strategy
from akq.signals.rebalance import _parse_meta
from akq.signals.timing import timing_gate_v1, timing_gate_v2

from akq.signals.indices import INDEX_PROFILES, index_display_label, index_symbol

INDEX_SYMBOL_PREFIX = "IDX:"

_SYMBOL_LABELS = {
    index_symbol(code): index_display_label(code) for code in INDEX_PROFILES
}

_SIGNAL_LABELS = {
    "ma200": "沪深300 站上 MA200",
    "ebs": "股债利差高于中位数",
    "congestion": "拥挤度低于 80 分位",
    "northbound": "北向 5 日净流入为正",
}


def check_db() -> tuple[bool, Optional[str]]:
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, None
    except Exception as e:
        return False, str(e)


def list_strategy_options() -> list[tuple[str, str]]:
    return [(s.strategy_id, f"{s.strategy_id} · {s.label}") for s in STRATEGIES.values()]


def _resolve_display_names(engine, symbols: list[str]) -> dict[str, str]:
    """代码 -> 展示名（指数用固定标签，个股查 dim_symbol）。"""
    out: dict[str, str] = {}
    stock_codes: list[str] = []
    for sym in symbols:
        if sym in _SYMBOL_LABELS:
            out[sym] = _SYMBOL_LABELS[sym]
        elif sym.startswith(INDEX_SYMBOL_PREFIX):
            out[sym] = _SYMBOL_LABELS.get(sym, sym)
        else:
            stock_codes.append(str(sym).zfill(6))

    if not stock_codes:
        return out

    q = f"""
    SELECT symbol, name
    FROM {dim_symbol.name}
    WHERE symbol IN :syms
    """
    df = db_read_sql(q, engine, params={"syms": tuple(sorted(set(stock_codes)))})
    for _, row in df.iterrows():
        code = str(row["symbol"]).zfill(6)
        out[code] = str(row["name"])
    for code in stock_codes:
        out.setdefault(code, code)
    return out


def fetch_latest_signals(strategy_id: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    try:
        get_strategy(strategy_id)
        engine = get_engine()

        q_latest = f"""
        SELECT MAX(trade_date) AS trade_date
        FROM {sig_targets.name}
        WHERE strategy_id = :sid
        """
        latest = db_read_sql(q_latest, engine, params={"sid": strategy_id})
        if latest.empty or pd.isna(latest["trade_date"].iloc[0]):
            return None, f"策略 {strategy_id} 暂无信号，请先运行：python -m jobs.daily --strategy {strategy_id}"

        trade_date = pd.to_datetime(latest["trade_date"].iloc[0]).date()
        q = f"""
        SELECT symbol, score, target_weight, reason, meta
        FROM {sig_targets.name}
        WHERE strategy_id = :sid AND trade_date = :d
        ORDER BY target_weight DESC
        """
        df = db_read_sql(q, engine, params={"sid": strategy_id, "d": trade_date})
        if df.empty:
            return None, f"策略 {strategy_id} 在 {trade_date} 无信号记录"

        symbols = [str(row["symbol"]) for _, row in df.iterrows()]
        name_map = _resolve_display_names(engine, symbols)

        holdings = []
        total_weight = 0.0
        rebalance_summary_raw: Optional[dict[str, Any]] = None
        for _, row in df.iterrows():
            sym = str(row["symbol"])
            weight = float(row["target_weight"])
            total_weight += weight
            is_core = sym.startswith(INDEX_SYMBOL_PREFIX)
            meta = _parse_meta(row["meta"])
            rb = meta.get("rebalance") or {}
            if meta.get("rebalance_summary") and rebalance_summary_raw is None:
                rebalance_summary_raw = meta.get("rebalance_summary")
            holdings.append(
                {
                    "raw_symbol": sym,
                    "symbol": sym.split(":")[-1] if is_core else str(sym).zfill(6),
                    "display_name": name_map.get(sym, name_map.get(str(sym).zfill(6), sym)),
                    "target_weight": weight,
                    "score": float(row["score"]) if pd.notna(row["score"]) else None,
                    "reason": row["reason"],
                    "meta": meta,
                    "rebalance_action": rb.get("action"),
                    "trade_required": rb.get("trade_required"),
                    "rebalance_reason": rb.get("reason"),
                    "prev_weight": rb.get("prev_weight"),
                    "effective_weight": rb.get("effective_weight"),
                }
            )

        holdings = attach_holdings_explanations(holdings, strategy_id, trade_date)

        capital = None
        for h in holdings:
            cap = (h.get("meta") or {}).get("capital")
            if cap:
                capital = cap
                break

        rebalance = None
        if rebalance_summary_raw or any(h.get("rebalance_action") for h in holdings):
            rebalance = {
                **(rebalance_summary_raw or {}),
                "items": [
                    {
                        "symbol": h["raw_symbol"],
                        "display_symbol": h["symbol"],
                        "display_name": h["display_name"],
                        "action": h.get("rebalance_action"),
                        "trade_required": h.get("trade_required"),
                        "target_weight": h["target_weight"],
                        "prev_weight": h.get("prev_weight"),
                        "effective_weight": h.get("effective_weight"),
                        "reason": h.get("rebalance_reason"),
                    }
                    for h in holdings
                    if h.get("rebalance_action")
                ],
            }

        return {
            "strategy_id": strategy_id,
            "trade_date": trade_date.isoformat(),
            "total_weight": total_weight,
            "holdings": holdings,
            "rebalance": rebalance,
            "capital": capital,
        }, None
    except Exception as e:
        return None, f"数据库不可用：{e}"


def _latest_trade_date_str() -> str:
    """取库内已有行情/指数的最新交易日（避免非交易日或当日未入库时择时全空）。"""
    engine = get_engine()
    q = """
    SELECT MAX(trade_date) AS d FROM (
        SELECT trade_date FROM fact_index_daily
        UNION ALL
        SELECT trade_date FROM fact_price_daily
    ) t
    """
    df = db_read_sql(q, engine)
    if df.empty or pd.isna(df["d"].iloc[0]):
        return dt.date.today().strftime("%Y%m%d")
    return pd.to_datetime(df["d"].iloc[0]).strftime("%Y%m%d")


def fetch_timing(strategy_id: str, trade_date: Optional[str] = None) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    try:
        spec = get_strategy(strategy_id)
        if trade_date:
            dt.datetime.strptime(trade_date, "%Y%m%d")
            date_str = trade_date
        else:
            date_str = _latest_trade_date_str()

        if spec.timing_mode == "v2":
            exposure, meta = timing_gate_v2(date_str, use_northbound=spec.use_northbound)
        else:
            exposure, meta = timing_gate_v1(date_str)

        signals = meta.get("signals") or {}
        signal_rows = [
            {
                "指标": _SIGNAL_LABELS.get(k, k),
                "状态": "通过" if v is True else ("未通过" if v is False else "数据不足"),
                "ok": v,
            }
            for k, v in signals.items()
        ]

        return {
            "trade_date": date_str,
            "exposure": float(exposure),
            "exposure_pct": round(float(exposure) * 100, 1),
            "timing_mode": meta.get("mode", spec.timing_mode),
            "signals": signal_rows,
            "meta": meta,
        }, None
    except Exception as e:
        return None, f"择时计算失败：{e}"


def nav_series_to_chart_df(nav_series: dict[str, list[dict[str, Any]]], label_map: dict[str, str]) -> pd.DataFrame:
    frames = []
    for sid, points in nav_series.items():
        if not points:
            continue
        df = pd.DataFrame(points)
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        df = df.set_index("trade_date")["nav"].rename(label_map.get(sid, sid))
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, axis=1).sort_index()
    return out


def drawdown_series_to_chart_df(nav_series: dict[str, list[dict[str, Any]]], label_map: dict[str, str]) -> pd.DataFrame:
    frames = []
    for sid, points in nav_series.items():
        if not points:
            continue
        df = pd.DataFrame(points)
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        df = df.set_index("trade_date")["drawdown"].rename(label_map.get(sid, sid))
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, axis=1).sort_index()


def fetch_latest_watchlist(
    strategy_id: str,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """读取最近一日观察池报告，并附上因子解释。"""
    from pathlib import Path

    from akq.dashboard.explain import _ranked_universe, explain_watchlist_item
    from akq.signals.watchlist import load_watchlist_report

    reports_dir = Path(__file__).resolve().parents[2] / "reports"
    if not reports_dir.exists():
        return None, "尚无观察池报告（等日频推送生成）"

    prefix = f"watchlist_{strategy_id}_"
    candidates = sorted(
        (p for p in reports_dir.glob(f"{prefix}*.json")),
        key=lambda p: p.name,
        reverse=True,
    )
    if not candidates:
        return None, f"策略 {strategy_id} 暂无观察池，请先跑日频或 --notify-only"

    path = candidates[0]
    trade_date = path.name[len(prefix) : -5]
    report = load_watchlist_report(strategy_id, trade_date)
    if not report:
        return None, f"无法读取 {path.name}"

    try:
        spec = get_strategy(strategy_id)
        d = dt.datetime.strptime(trade_date, "%Y%m%d").date()
        engine = get_engine()
        ranked = _ranked_universe(engine, d, spec)
        items = []
        for it in report.get("items") or []:
            row = dict(it)
            row["explanation"] = explain_watchlist_item(
                str(it.get("symbol") or ""),
                ranked,
                spec,
                tag=str(it.get("tag") or ""),
                status=str(it.get("status") or ""),
            )
            items.append(row)
        out = dict(report)
        out["items"] = items
        return out, None
    except Exception as e:
        return report, f"观察池解释未附上：{e}"
