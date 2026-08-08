from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any, Optional

from akq.data.realtime import Quote, fetch_quotes
from akq.notify.price_alerts import load_enabled_alerts
from akq.notify.pushplus import send_pushplus
from akq.portfolio.profile import (
    DEFAULT_STALE_DAYS,
    infer_shares,
    load_profile,
    portfolio_age_days,
    portfolio_is_stale,
    xingye_available_cash,
    xingye_tradable_holdings,
)

log = logging.getLogger("akq.notify.exec_window")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _PROJECT_ROOT / "data" / "intraday-config.json"
_STATE_PATH = _PROJECT_ROOT / "reports" / "exec_window_state.json"

_NEAR_PCT = 0.01  # 距限价 1% 内视为可挂


def _load_config() -> dict[str, Any]:
    if not _CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _load_state() -> dict[str, Any]:
    if not _STATE_PATH.exists():
        return {}
    try:
        return json.loads(_STATE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_state(state: dict[str, Any]) -> None:
    _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _parse_hhmm(s: str) -> dt.time:
    h, m = s.strip().split(":")
    return dt.time(int(h), int(m))


def _in_slot(now: dt.datetime, target_hhmm: str, slot_minutes: int) -> bool:
    """当前时刻是否落在目标时刻起的 slot_minutes 分钟窗口内。"""
    target = _parse_hhmm(target_hhmm)
    start = dt.datetime.combine(now.date(), target)
    end = start + dt.timedelta(minutes=slot_minutes)
    return start <= now < end


def which_window(
    now: Optional[dt.datetime] = None,
    *,
    force_window: Optional[str] = None,
) -> Optional[str]:
    """返回 'morning' | 'afternoon' | None。"""
    if force_window in ("morning", "afternoon"):
        return force_window
    now = now or dt.datetime.now()
    cfg = (_load_config().get("windows") or {})
    slot = int(cfg.get("slot_minutes") or 15)
    morning = str(cfg.get("morning") or "10:00")
    afternoon = str(cfg.get("afternoon") or "14:40")
    if _in_slot(now, morning, slot):
        return "morning"
    if _in_slot(now, afternoon, slot):
        return "afternoon"
    return None


def _already_sent(window: str, day: str) -> bool:
    st = _load_state()
    day_st = st.get(day) or {}
    return bool(day_st.get(window))


def _mark_sent(window: str, day: str, *, dry_run: bool) -> None:
    if dry_run:
        return
    st = _load_state()
    day_st = dict(st.get(day) or {})
    day_st[window] = True
    st[day] = day_st
    # 只保留近 14 天
    keep = sorted(st.keys())[-14:]
    _save_state({k: st[k] for k in keep})


def _is_buy_alert(op: str) -> bool:
    return op in ("le", "lt")


def _is_sell_alert(op: str) -> bool:
    return op in ("ge", "gt")


def _near_or_hit(op: str, px: float, threshold: float, near_pct: float = _NEAR_PCT) -> bool:
    if op in ("le", "lt"):
        # 买入限价：现价已到或略高于限价（在 near 内）也提示可挂
        return px <= threshold * (1.0 + near_pct)
    if op in ("ge", "gt"):
        return px >= threshold * (1.0 - near_pct)
    return False


def _lot_shares(cash: float, price: float, lot: int = 100) -> int:
    if price <= 0 or cash <= 0:
        return 0
    n = int(cash // (price * lot)) * lot
    return max(0, n)


def _suggest_line(
    alert: dict[str, Any],
    px: float,
    cash: float,
    *,
    held_shares: Optional[float] = None,
) -> str:
    sym = str(alert["symbol"]).zfill(6)
    name = str(alert.get("name") or sym)
    op = str(alert.get("op", "le")).lower()
    th = float(alert["price"])
    action = str(alert.get("action") or "").strip()
    op_s = {"le": "≤", "lt": "<", "ge": "≥", "gt": ">"}.get(op, op)
    hit = (op in ("le", "lt") and px <= th) or (op in ("ge", "gt") and px >= th)
    tag = "到价" if hit else "接近"

    if _is_buy_alert(op):
        shares = _lot_shares(cash, min(px, th) if px > 0 else th)
        base = f"· [买] {name}({sym}) 现价{px:.3f} 限价{op_s}{th}（{tag}）"
        if shares > 0:
            base += f"｜建议≤{shares}股（受现金约束）"
        else:
            base += "｜现金不足整手"
        if action:
            base += f"｜{action}"
        return base

    base = f"· [卖] {name}({sym}) 现价{px:.3f} 条件{op_s}{th}（{tag}）"
    if held_shares is not None and held_shares > 0:
        base += f"｜持仓{held_shares:g}股"
    if action:
        base += f"｜{action}"
    return base


def build_exec_window_message(
    window: str,
    *,
    quotes: Optional[dict[str, Quote]] = None,
    now: Optional[dt.datetime] = None,
) -> tuple[str, str, int]:
    """
    拼窗口推送。返回 (title, content, actionable_count)。
    actionable_count=0 时：早盘仍建议推「无事」；尾盘可跳过。
    """
    now = now or dt.datetime.now()
    alerts = load_enabled_alerts()
    symbols = sorted({str(a["symbol"]).zfill(6) for a in alerts if a.get("symbol")})
    qmap = quotes if quotes is not None else (fetch_quotes(symbols) if symbols else {})

    try:
        profile = load_profile()
    except Exception as e:
        log.warning("读持仓失败：%s", e)
        profile = {}

    cfg = _load_config()
    stale_days = int(cfg.get("portfolio_stale_days") or DEFAULT_STALE_DAYS)
    cash = xingye_available_cash(profile) if profile else 0.0
    stale = portfolio_is_stale(profile, stale_days=stale_days) if profile else True
    age = portfolio_age_days(profile) if profile else None
    held_by_sym: dict[str, float] = {}
    if profile:
        for h in xingye_tradable_holdings(profile):
            sh = infer_shares(h)
            if sh is not None and sh > 0:
                held_by_sym[str(h["symbol"]).zfill(6)] = float(sh)

    buy_lines: list[str] = []
    sell_lines: list[str] = []

    for a in alerts:
        sym = str(a.get("symbol") or "").zfill(6)
        if not sym or sym not in qmap:
            continue
        px = float(qmap[sym].price)
        op = str(a.get("op", "le")).lower()
        th = float(a["price"])
        if not _near_or_hit(op, px, th):
            continue
        # 各条均按全部可用现金估算上限（互斥，勿加总）
        line = _suggest_line(
            a, px, cash, held_shares=held_by_sym.get(sym)
        )
        if _is_buy_alert(op):
            buy_lines.append(line)
        else:
            sell_lines.append(line)

    actionable = len(buy_lines) + len(sell_lines)
    label = "早盘可挂单" if window == "morning" else "尾盘仍可执行"
    title = f"AkQ {label}｜{now.strftime('%m-%d %H:%M')}"

    lines: list[str] = [
        f"窗口：{label}",
        f"兴业可用现金：{cash:,.0f} 元",
    ]
    if stale:
        age_s = f"{age} 天前" if age is not None else "未知"
        lines.append(f"[!] 持仓可能过期（更新于 {age_s}），请到仪表盘「持仓更新」核对")
    lines.append("")

    if buy_lines:
        lines.append("买入/挂单：")
        lines.extend(buy_lines)
        lines.append("")
    if sell_lines:
        lines.append("卖出/止损观察：")
        lines.extend(sell_lines)
        lines.append("")

    if actionable == 0:
        lines.append(f"今日无到价可挂，现金 {cash:,.0f}。")
    else:
        lines.append(f"合计 {actionable} 项接近或满足计划条件。")
        if len(buy_lines) > 1:
            lines.append("（买入建议股数各自按全部现金估算，互斥勿加总）")

    return title, "\n".join(lines).rstrip() + "\n", actionable


def maybe_notify_exec_window(
    *,
    dry_run: bool = False,
    push: bool = True,
    force: bool = False,
    force_window: Optional[str] = None,
    quotes: Optional[dict[str, Quote]] = None,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    """
    若当前落在配置窗口且本日未推过，则推送。
    force=True 时忽略「是否在窗口」但仍尊重 force_window / 默认 morning，且仍防重除非 dry_run。
    """
    now = now or dt.datetime.now()
    day = now.date().isoformat()
    result: dict[str, Any] = {
        "window": None,
        "skipped": True,
        "actionable": 0,
        "pushed": False,
    }

    window = which_window(now, force_window=force_window)
    if window is None and force:
        window = force_window or "morning"
    if window is None:
        result["reason"] = "off_window"
        return result

    result["window"] = window
    # 已推过则跳过；dry_run 或 force+force_window（显式测试）允许再跑
    allow_resend = dry_run or (force and bool(force_window))
    if _already_sent(window, day) and not allow_resend:
        result["reason"] = "already_sent"
        return result

    title, content, actionable = build_exec_window_message(
        window, quotes=quotes, now=now
    )
    result["actionable"] = actionable
    result["skipped"] = False
    result["title"] = title

    # 尾盘无事则跳过
    if window == "afternoon" and actionable == 0:
        result["skipped"] = True
        result["reason"] = "afternoon_idle"
        _mark_sent(window, day, dry_run=dry_run)  # 标记避免同日再试
        log.info("尾盘无事，跳过推送")
        return result

    if push and not dry_run:
        ok = send_pushplus(title, content, template="txt")
        result["pushed"] = ok
    else:
        log.info("exec_window dry-run/no-push：%s\n%s", title, content)
        result["pushed"] = False

    _mark_sent(window, day, dry_run=dry_run)
    result["reason"] = "sent" if result["pushed"] or dry_run else "push_failed"
    return result
