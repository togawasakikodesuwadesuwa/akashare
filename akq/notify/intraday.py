from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any, Optional

from akq.data.realtime import fetch_quotes
from akq.notify.exec_window import maybe_notify_exec_window
from akq.notify.move_alerts import evaluate_move_alerts, load_watch_holdings
from akq.notify.price_alerts import evaluate_price_alerts, load_enabled_alerts

log = logging.getLogger("akq.notify.intraday")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _PROJECT_ROOT / "data" / "intraday-config.json"


def _load_config() -> dict[str, Any]:
    if not _CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _parse_hhmm(s: str) -> dt.time:
    h, m = s.strip().split(":")
    return dt.time(int(h), int(m))


def in_trading_session(now: Optional[dt.datetime] = None) -> bool:
    """是否在配置的盘中监控时段（不含午休）。"""
    now = now or dt.datetime.now()
    if now.weekday() >= 5:
        return False
    cfg = (_load_config().get("session") or {})
    morning = cfg.get("morning") or ["09:35", "11:30"]
    afternoon = cfg.get("afternoon") or ["13:00", "14:55"]
    t = now.time()
    ranges = [
        (_parse_hhmm(morning[0]), _parse_hhmm(morning[1])),
        (_parse_hhmm(afternoon[0]), _parse_hhmm(afternoon[1])),
    ]
    return any(a <= t <= b for a, b in ranges)


def is_open_trade_date(trade_date: Optional[dt.date] = None) -> bool | None:
    """查 dim_calendar；库无记录返回 None。"""
    from sqlalchemy import text

    from akq.db.engine import get_engine

    d = trade_date or dt.date.today()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT is_open FROM dim_calendar WHERE trade_date = :d"),
                {"d": d},
            ).fetchone()
    except Exception as e:
        log.warning("读交易日历失败：%s", e)
        return None
    if row is None:
        return None
    return int(row[0]) == 1


def collect_watch_symbols() -> list[str]:
    syms: set[str] = set()
    for a in load_enabled_alerts():
        if a.get("symbol"):
            syms.add(str(a["symbol"]).zfill(6))
    for h in load_watch_holdings():
        syms.add(str(h["symbol"]).zfill(6))
    return sorted(syms)


def run_intraday_check(
    *,
    dry_run: bool = False,
    force: bool = False,
    push: bool = True,
    force_window: Optional[str] = None,
) -> dict[str, Any]:
    """
    盘中一轮：拉实时行情 → 计划窗口摘要 → P0 限价/止损 → P1 急涨跌。
    force=True 时忽略时段与交易日（用于手工测试）。
    force_window: 'morning'|'afternoon'，配合 force 可强制跑窗口文案。
    """
    now = dt.datetime.now()
    result: dict[str, Any] = {
        "ts": now.isoformat(timespec="seconds"),
        "skipped": False,
        "price_fired": [],
        "move_fired": [],
        "exec_window": None,
        "quotes": 0,
    }

    if not force:
        open_flag = is_open_trade_date(now.date())
        if open_flag is False:
            log.info("非交易日，跳过盘中检查")
            result["skipped"] = True
            result["reason"] = "closed"
            return result
        if not in_trading_session(now):
            log.info("非盘中时段，跳过")
            result["skipped"] = True
            result["reason"] = "off_session"
            return result

    symbols = collect_watch_symbols()
    if not symbols:
        log.warning("无监控标的")
        result["skipped"] = True
        result["reason"] = "no_symbols"
        return result

    quotes = fetch_quotes(symbols)
    result["quotes"] = len(quotes)
    if not quotes:
        if push and not dry_run:
            # 连续失败才值得告警；单次只记日志，避免刷屏
            log.warning("本轮行情为空，不推送")
        result["reason"] = "no_quotes"
        return result

    exec_res = maybe_notify_exec_window(
        dry_run=dry_run,
        push=push,
        force=force,
        force_window=force_window,
        quotes=quotes,
        now=now,
    )
    result["exec_window"] = exec_res

    price_map = {s: (now.date().isoformat(), q.price) for s, q in quotes.items()}
    price_fired = evaluate_price_alerts(
        dry_run=dry_run,
        prices=price_map,
        push=push,
        title_prefix="AkQ 盘中到价",
        stamp=f"盘中 {now.strftime('%H:%M')}",
    )
    move_fired = evaluate_move_alerts(
        quotes, dry_run=dry_run, push=push
    )
    result["price_fired"] = [x["id"] for x in price_fired]
    result["move_fired"] = [x["id"] for x in move_fired]
    log.info(
        "盘中检查完成 quotes=%d price=%d move=%d window=%s",
        len(quotes),
        len(price_fired),
        len(move_fired),
        exec_res.get("window") or exec_res.get("reason"),
    )
    return result
