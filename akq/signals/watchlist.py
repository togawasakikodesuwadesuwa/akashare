"""日频观察池：同策略分数延长名单 + 粘性 + 持仓排除（非交易信号）。"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import dim_symbol, fact_status, feat_factors
from akq.portfolio.clusters import (
    DEFAULT_GAP_CLUSTERS,
    held_clusters_from_profile,
    tag_for_candidate,
)
from akq.portfolio.profile import all_held_symbols, load_profile
from akq.signals.pipeline import _score_frame
from akq.signals.strategies import get_strategy
from akq.tradability import apply_risk_filters

log = logging.getLogger("akq.signals.watchlist")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_REPORTS = _PROJECT_ROOT / "reports"
_DATA = _PROJECT_ROOT / "data"

WATCHLIST_SIZE = 10
BUFFER_SIZE = 15
MIN_STAY_DAYS = 3
OUT_BUFFER_STREAK = 2
MIN_LIQ_AMOUNT_20 = 1e7
# 观察池需要比卫星 TopN 更大的避雷扫描窗口
_RISK_POOL_HEAD = 80

DEFAULT_DASHBOARD_URL = "http://YOUR_SERVER_HOST:8112/akq/"


@dataclass(frozen=True)
class WatchlistParams:
    size: int = WATCHLIST_SIZE
    buffer: int = BUFFER_SIZE
    min_stay_days: int = MIN_STAY_DAYS
    out_buffer_streak: int = OUT_BUFFER_STREAK


def _to_date(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%Y%m%d").date()


def _norm_sym(raw: Any) -> str:
    s = str(raw or "").strip()
    if s.isdigit():
        return s.zfill(6)
    return s


def state_path(strategy_id: str) -> Path:
    return _DATA / f"watchlist_state_{strategy_id}.json"


def report_path(strategy_id: str, trade_date: str) -> Path:
    return _REPORTS / f"watchlist_{strategy_id}_{trade_date}.json"


def load_state(strategy_id: str, path: Optional[Path] = None) -> dict[str, Any]:
    p = path or state_path(strategy_id)
    if not p.exists():
        return {"strategy_id": strategy_id, "trade_date": None, "items": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        log.warning("观察池状态损坏，将重建：%s", e)
        return {"strategy_id": strategy_id, "trade_date": None, "items": []}
    if not isinstance(data, dict):
        return {"strategy_id": strategy_id, "trade_date": None, "items": []}
    data.setdefault("strategy_id", strategy_id)
    data.setdefault("items", [])
    return data


def save_state(state: dict[str, Any], path: Optional[Path] = None) -> Path:
    sid = str(state.get("strategy_id") or "v6")
    p = path or state_path(sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def _trading_days_between(start: dt.date, end: dt.date, engine) -> int:
    """含 start、含 end 的开市日天数；库不可用时退回自然日近似。"""
    if end < start:
        return 0
    try:
        q = """
        SELECT COUNT(1) AS n FROM dim_calendar
        WHERE trade_date >= :a AND trade_date <= :b AND is_open = 1
        """
        df = db_read_sql(q, engine, params={"a": start, "b": end})
        if df.empty:
            return max(0, (end - start).days + 1)
        return int(df.iloc[0]["n"] or 0)
    except Exception:
        return max(0, (end - start).days + 1)


def rank_candidates(
    trade_date: str,
    strategy_id: str = "v6",
    *,
    held: Optional[set[str]] = None,
    min_liq_amount_20: float = MIN_LIQ_AMOUNT_20,
    check_news: Optional[bool] = None,
    engine=None,
) -> pd.DataFrame:
    """与卫星同源打分；排除已持有；返回按 score 降序（含 rank/name）。"""
    spec = get_strategy(strategy_id)
    use_news = spec.check_news if check_news is None else check_news
    eng = engine or get_engine()
    d = _to_date(trade_date)
    held_syms = {_norm_sym(x) for x in (held or set())}

    q_u = f"""
    SELECT s.symbol
    FROM {fact_status.name} s
    WHERE s.trade_date = :d
      AND s.is_suspended = 0
      AND s.is_st = 0
    """
    uni = db_read_sql(q_u, eng, params={"d": d})
    if uni.empty:
        return pd.DataFrame()

    q_f = f"""
    SELECT symbol, mom_60, mom_120, rev_5, vol_20, liq_amount_20
    FROM {feat_factors.name}
    WHERE trade_date = :d
    """
    f = db_read_sql(q_f, eng, params={"d": d})
    f = f.merge(uni, on="symbol", how="inner")
    if f.empty:
        return pd.DataFrame()

    f["symbol"] = f["symbol"].map(_norm_sym)
    f["liq_amount_20"] = f["liq_amount_20"].astype(float)
    f = f[f["liq_amount_20"] >= float(min_liq_amount_20)].copy()
    if held_syms:
        f = f[~f["symbol"].isin(held_syms)].copy()
    if f.empty:
        return pd.DataFrame()

    f["score"] = _score_frame(f, spec.score_weights)
    f = f.sort_values("score", ascending=False)

    if spec.use_risk_filters:
        pool = f.head(max(_RISK_POOL_HEAD, BUFFER_SIZE * 4)).copy()
        pool = apply_risk_filters(pool, as_of=d, check_news=use_news)
        f = pool.sort_values("score", ascending=False)

    f = f.reset_index(drop=True)
    f["rank"] = f.index + 1

    names = db_read_sql(
        f"SELECT symbol, name FROM {dim_symbol.name}",
        eng,
    )
    if not names.empty:
        names["symbol"] = names["symbol"].map(_norm_sym)
        f = f.merge(names, on="symbol", how="left")
    if "name" not in f.columns:
        f["name"] = ""
    f["name"] = f["name"].fillna("").astype(str)
    return f


def apply_stickiness(
    ranked_symbols: list[str],
    prev_items: list[dict[str, Any]],
    *,
    trade_date: str,
    params: WatchlistParams = WatchlistParams(),
    engine=None,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """
    缓冲 TopN + 最短留存 + 连续掉出缓冲才剔除。
    返回 (新 items 骨架, 新进 symbols, 剔除 symbols)。
    items 含 symbol / entered_date / out_of_buffer_days。
    """
    eng = engine or get_engine()
    today = _to_date(trade_date)
    ranked = [_norm_sym(s) for s in ranked_symbols]
    buffer_set = set(ranked[: params.buffer])
    prev_by = {_norm_sym(it["symbol"]): dict(it) for it in prev_items if it.get("symbol")}

    kept: list[dict[str, Any]] = []
    dropped: list[str] = []

    for sym, it in prev_by.items():
        entered_raw = str(it.get("entered_date") or trade_date)
        try:
            entered = dt.date.fromisoformat(entered_raw[:10])
        except ValueError:
            entered = today
        stay = _trading_days_between(entered, today, eng)
        out_days = int(it.get("out_of_buffer_days") or 0)

        if sym in buffer_set:
            kept.append(
                {
                    "symbol": sym,
                    "entered_date": entered.isoformat(),
                    "out_of_buffer_days": 0,
                }
            )
            continue

        out_days += 1
        # 冷却期内强制保留；掉出缓冲未达连续天数也保留
        if stay < params.min_stay_days or out_days < params.out_buffer_streak:
            kept.append(
                {
                    "symbol": sym,
                    "entered_date": entered.isoformat(),
                    "out_of_buffer_days": out_days,
                }
            )
        else:
            dropped.append(sym)

    kept_syms = {x["symbol"] for x in kept}
    added: list[str] = []

    def _try_add(candidates: list[str]) -> None:
        nonlocal kept, kept_syms, added
        for sym in candidates:
            if len(kept) >= params.size:
                return
            if sym in kept_syms:
                continue
            kept.append(
                {
                    "symbol": sym,
                    "entered_date": today.isoformat(),
                    "out_of_buffer_days": 0,
                }
            )
            kept_syms.add(sym)
            added.append(sym)

    # 优先从缓冲带补位；仍不足再向缓冲外延伸
    _try_add(ranked[: params.buffer])
    if len(kept) < params.size:
        _try_add(ranked[params.buffer :])

    # 粘性可能导致 > size：冷却期内保护，其余按掉出缓冲优先裁掉
    if len(kept) > params.size:
        def _stay_days(it: dict[str, Any]) -> int:
            try:
                entered = dt.date.fromisoformat(str(it["entered_date"])[:10])
            except ValueError:
                entered = today
            return _trading_days_between(entered, today, eng)

        def _trim_key(it: dict[str, Any]) -> tuple:
            return (
                0 if it["symbol"] in buffer_set else 1,
                -int(it.get("out_of_buffer_days") or 0),
                str(it.get("entered_date") or ""),
            )

        protected = [it for it in kept if _stay_days(it) < params.min_stay_days]
        protected_syms = {it["symbol"] for it in protected}
        rest = [it for it in kept if it["symbol"] not in protected_syms]
        rest_sorted = sorted(rest, key=_trim_key)
        need = max(0, params.size - len(protected))
        kept = protected + rest_sorted[:need]
        kept_syms = {x["symbol"] for x in kept}
        added = [s for s in added if s in kept_syms]

    # 展示序：仍在缓冲内的按当日 rank，其余垫后
    rank_pos = {s: i for i, s in enumerate(ranked)}
    kept.sort(key=lambda it: (0 if it["symbol"] in buffer_set else 1, rank_pos.get(it["symbol"], 10**9)))
    kept = kept[: params.size]
    return kept, added, dropped


def _enrich_items(
    skeletons: list[dict[str, Any]],
    ranked: pd.DataFrame,
    *,
    held_clusters: set[str],
    gap_clusters: set[str],
    added: set[str],
    prev_syms: set[str],
) -> list[dict[str, Any]]:
    by = {}
    if not ranked.empty:
        for _, row in ranked.iterrows():
            by[_norm_sym(row["symbol"])] = row

    out: list[dict[str, Any]] = []
    for i, sk in enumerate(skeletons):
        sym = sk["symbol"]
        row = by.get(sym)
        name = str(row["name"]) if row is not None and "name" in row.index else ""
        score = float(row["score"]) if row is not None else None
        rank = int(row["rank"]) if row is not None else None
        tag = tag_for_candidate(
            sym,
            name,
            held_clusters=held_clusters,
            gap_clusters=gap_clusters,
        )
        status = "新进" if sym in added else ("续盯" if sym in prev_syms else "新进")
        out.append(
            {
                "symbol": sym,
                "name": name or sym,
                "score": score,
                "rank": rank,
                "tag": tag,
                "status": status,
                "entered_date": sk.get("entered_date"),
                "out_of_buffer_days": int(sk.get("out_of_buffer_days") or 0),
                "display_order": i + 1,
            }
        )
    return out


def build_watchlist(
    trade_date: str,
    strategy_id: str = "v6",
    *,
    persist: bool = True,
    params: WatchlistParams = WatchlistParams(),
    profile: Optional[dict[str, Any]] = None,
    state: Optional[dict[str, Any]] = None,
    check_news: Optional[bool] = None,
    dashboard_url: str = DEFAULT_DASHBOARD_URL,
) -> dict[str, Any]:
    """生成观察池报告；persist=True 时写入 state + reports JSON。"""
    try:
        prof = profile if profile is not None else load_profile()
        held = all_held_symbols(prof)
        held_clusters = held_clusters_from_profile(prof)
    except FileNotFoundError:
        log.warning("无 portfolio-profile，观察池不排除持仓、标签全中性")
        held = set()
        held_clusters = set()
        prof = {}

    gap_clusters = set(DEFAULT_GAP_CLUSTERS)
    ranked = rank_candidates(
        trade_date,
        strategy_id,
        held=held,
        check_news=check_news,
    )
    ranked_syms = [] if ranked.empty else [_norm_sym(s) for s in ranked["symbol"].tolist()]

    prev = state if state is not None else load_state(strategy_id)
    prev_items = list(prev.get("items") or [])
    # 已持有的昨日观察票直接剔除
    prev_items = [it for it in prev_items if _norm_sym(it.get("symbol")) not in held]
    prev_syms = {_norm_sym(it["symbol"]) for it in prev_items}

    skeletons, added, dropped = apply_stickiness(
        ranked_syms,
        prev_items,
        trade_date=trade_date,
        params=params,
    )
    items = _enrich_items(
        skeletons,
        ranked,
        held_clusters=held_clusters,
        gap_clusters=gap_clusters,
        added=set(added),
        prev_syms=prev_syms,
    )

    report = {
        "strategy_id": strategy_id,
        "trade_date": trade_date,
        "headline": (
            f"观察 Top{params.size}："
            f"新进 {len(added)} · 剔除 {len(dropped)} · 仅关注非买卖建议"
        ),
        "params": {
            "size": params.size,
            "buffer": params.buffer,
            "min_stay_days": params.min_stay_days,
            "out_buffer_streak": params.out_buffer_streak,
        },
        "held_excluded": sorted(held),
        "held_clusters": sorted(held_clusters),
        "gap_clusters": sorted(gap_clusters),
        "added": added,
        "dropped": dropped,
        "items": items,
        "dashboard_url": dashboard_url,
        "note": "观察池非目标仓；深读见仪表盘。满约 3 个月再复盘是否升级。",
    }

    if persist:
        new_state = {
            "strategy_id": strategy_id,
            "trade_date": trade_date,
            "items": [
                {
                    "symbol": it["symbol"],
                    "entered_date": it.get("entered_date"),
                    "out_of_buffer_days": it.get("out_of_buffer_days", 0),
                    "name": it.get("name"),
                    "tag": it.get("tag"),
                }
                for it in items
            ],
        }
        save_state(new_state)
        _REPORTS.mkdir(parents=True, exist_ok=True)
        rp = report_path(strategy_id, trade_date)
        rp.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        log.info("观察池已写入 %s（新进 %d / 剔除 %d）", rp, len(added), len(dropped))

    return report


def format_watchlist_section(report: dict[str, Any]) -> str:
    """拼进收盘摘要的纯文本小节。"""
    lines = [
        "——",
        "今日观察 Top10（非买卖建议）",
        str(report.get("headline") or ""),
    ]
    items = report.get("items") or []
    if not items:
        lines.append("（今日无观察名单，请检查因子/持仓数据）")
    else:
        for it in items:
            sym = it.get("symbol", "")
            name = it.get("name") or sym
            tag = it.get("tag") or "中性"
            status = it.get("status") or ""
            score = it.get("score")
            score_s = f"{float(score):.2f}" if score is not None else "—"
            mark = f"[{status}]" if status else ""
            lines.append(f"· {mark} {sym} {name}｜{tag}｜分{score_s}")

    added = report.get("added") or []
    dropped = report.get("dropped") or []
    if added or dropped:
        lines.append(
            f"变动：新进 {', '.join(added) if added else '无'}；"
            f"剔除 {', '.join(dropped) if dropped else '无'}"
        )
    url = str(report.get("dashboard_url") or DEFAULT_DASHBOARD_URL).rstrip("/")
    lines.append(f"深读：{url}/ （侧栏首页 · 观察池）")
    lines.append(str(report.get("note") or ""))
    return "\n".join(lines)


def load_watchlist_report(
    strategy_id: str, trade_date: str
) -> Optional[dict[str, Any]]:
    p = report_path(strategy_id, trade_date)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None
