from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from akq.notify.pushplus import send_pushplus

log = logging.getLogger("akq.notify.daily_summary")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_REPORTS = _PROJECT_ROOT / "reports"


def _load_rebalance(strategy_id: str, trade_date: str) -> Optional[dict[str, Any]]:
    path = _REPORTS / f"rebalance_{strategy_id}_{trade_date}.json"
    if not path.exists():
        log.warning("找不到调仓报告：%s", path)
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _fmt_pct(w: float) -> str:
    return f"{float(w) * 100:.1f}%"


def _action_line(a: dict[str, Any]) -> str:
    sym = str(a.get("symbol", ""))
    act = str(a.get("action", ""))
    tw = _fmt_pct(float(a.get("target_weight") or 0))
    pw = _fmt_pct(float(a.get("prev_weight") or 0))
    reason = str(a.get("reason") or "").strip()
    core = "核心" if a.get("is_core") else "卫星"
    base = f"· [{act}] {sym}（{core}）{pw} → {tw}"
    return f"{base}｜{reason}" if reason else base


def _append_watchlist(
    lines: list[str],
    strategy_id: str,
    trade_date: str,
    *,
    build_watchlist: bool = True,
    persist_watchlist: bool = True,
) -> None:
    """附加观察池小节；失败不影响主摘要。"""
    try:
        from akq.signals.watchlist import (
            build_watchlist as _build_wl,
            format_watchlist_section,
            load_watchlist_report,
        )

        report = None
        if build_watchlist:
            report = _build_wl(
                trade_date,
                strategy_id,
                persist=persist_watchlist,
            )
        else:
            report = load_watchlist_report(strategy_id, trade_date)
        if report:
            lines.append("")
            lines.append(format_watchlist_section(report))
    except Exception as e:
        log.warning("观察池小节跳过：%s", e)
        lines.append("")
        lines.append("——")
        lines.append("今日观察 Top10：生成失败（已忽略，见日志）")


def build_eod_summary(
    strategy_id: str,
    trade_date: str,
    *,
    include_watchlist: bool = True,
    persist_watchlist: bool = True,
) -> tuple[str, str]:
    """从 rebalance_*.json 拼收盘摘要，返回 (title, content)。"""
    rb = _load_rebalance(strategy_id, trade_date)
    if rb is None:
        title = f"AkQ {strategy_id} {trade_date} 信号缺失"
        lines = [
            f"日频已跑完，但未找到 reports/rebalance_{strategy_id}_{trade_date}.json"
        ]
        if include_watchlist:
            _append_watchlist(
                lines,
                strategy_id,
                trade_date,
                persist_watchlist=persist_watchlist,
            )
        return title, "\n".join(lines)

    headline = str(rb.get("headline") or "信号已生成")
    trade_count = int(rb.get("trade_count") or 0)
    exposure = rb.get("curr_exposure")
    prev_exp = rb.get("prev_exposure")
    title = f"AkQ {strategy_id}｜{trade_date}｜交易{trade_count}项"

    lines: list[str] = [
        f"策略：{strategy_id}",
        f"日期：{trade_date}",
        f"结论：{headline}",
    ]
    if exposure is not None:
        exp_s = _fmt_pct(float(exposure))
        if prev_exp is not None:
            lines.append(f"敞口：{_fmt_pct(float(prev_exp))} → {exp_s}")
        else:
            lines.append(f"敞口：{exp_s}")

    actions = rb.get("actions") or []
    trades = [a for a in actions if a.get("trade_required")]
    if trades:
        lines.append("")
        lines.append("建议交易：")
        for a in trades[:15]:
            lines.append(_action_line(a))
        if len(trades) > 15:
            lines.append(f"…另有 {len(trades) - 15} 项")
    else:
        lines.append("")
        lines.append("今日无需调仓。")

    lines.append("")
    lines.append(f"报告：reports/rebalance_{strategy_id}_{trade_date}.json")

    if include_watchlist:
        _append_watchlist(
            lines,
            strategy_id,
            trade_date,
            persist_watchlist=persist_watchlist,
        )
    return title, "\n".join(lines)


def notify_eod_summary(strategy_id: str, trade_date: str) -> bool:
    """发送日频收盘摘要。异常吞掉，返回是否发送成功。"""
    try:
        title, content = build_eod_summary(strategy_id, trade_date)
        return send_pushplus(title, content, template="txt")
    except Exception as e:
        log.warning("收盘摘要推送失败：%s", e)
        return False
