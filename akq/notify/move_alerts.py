from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from akq.data.realtime import Quote
from akq.notify.price_alerts import load_enabled_alerts
from akq.notify.pushplus import send_pushplus
from akq.portfolio.profile import infer_shares

log = logging.getLogger("akq.notify.move_alerts")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _PROJECT_ROOT / "data" / "intraday-config.json"
_PORTFOLIO_PATH = _PROJECT_ROOT / "data" / "portfolio-profile.json"
_STATE_PATH = _PROJECT_ROOT / "reports" / "intraday_move_state.json"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _save_state(state: dict[str, Any]) -> None:
    _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def reset_move_alert_state() -> Path:
    """清空异动边沿状态，保存持仓后调用以便新名单可立即再提醒。"""
    _save_state({})
    log.info("已重置盘中异动状态：%s", _STATE_PATH)
    return _STATE_PATH


def reset_remote_move_alert_state(
    *,
    remote: str = "akq:/opt/akq/reports/intraday_move_state.json",
    timeout: float = 30,
) -> tuple[bool, str]:
    """把空状态 scp 到服务器（本机改持仓并同步后使用）。"""
    import subprocess
    import tempfile

    _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".json", delete=False
    ) as f:
        f.write("{}\n")
        tmp = Path(f.name)
    try:
        proc = subprocess.run(
            ["scp", str(tmp), remote],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return False, f"重置服务器异动状态失败：{e}"
    tmp.unlink(missing_ok=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        return False, f"重置服务器异动状态失败：{err[:300]}"
    return True, f"已重置服务器异动状态 → {remote}"


def _plan_action_by_symbol() -> dict[str, str]:
    out: dict[str, str] = {}
    for a in load_enabled_alerts():
        sym = str(a.get("symbol") or "").zfill(6)
        act = str(a.get("action") or "").strip()
        if sym and act:
            out[sym] = act
    return out


def _threshold_for(
    sym: str,
    side: str,
    *,
    default_drop: float,
    default_rise: float,
    overrides: dict[str, Any],
) -> float:
    ov = overrides.get(sym) or {}
    if side == "drop":
        return abs(float(ov.get("drop_pct") if ov.get("drop_pct") is not None else default_drop))
    return abs(float(ov.get("rise_pct") if ov.get("rise_pct") is not None else default_rise))


def load_watch_holdings() -> list[dict[str, Any]]:
    """兴业持仓（有 symbol）+ config.extra_symbols。"""
    cfg = _load_json(_CONFIG_PATH)
    move = cfg.get("move") or {}
    account_ids = set(move.get("account_ids") or ["xingye_brokerage"])
    min_mv = float(move.get("min_market_value") or 0)

    portfolio = _load_json(_PORTFOLIO_PATH)
    out: dict[str, dict[str, Any]] = {}
    for acc in portfolio.get("accounts") or []:
        if acc.get("id") not in account_ids:
            continue
        for h in acc.get("holdings") or []:
            sym = h.get("symbol")
            if not sym:
                continue
            sym = str(sym).zfill(6)
            mv = float(h.get("market_value") or 0)
            if mv < min_mv:
                continue
            shares = infer_shares(h)
            out[sym] = {
                "symbol": sym,
                "name": str(h.get("name") or sym),
                "market_value": mv,
                "cost": float(h["cost"]) if h.get("cost") is not None else None,
                "holding_pnl": float(h["holding_pnl"])
                if h.get("holding_pnl") is not None
                else None,
                "holding_pnl_pct": float(h["holding_pnl_pct"])
                if h.get("holding_pnl_pct") is not None
                else None,
                "shares": float(shares) if shares is not None else None,
            }

    for item in move.get("extra_symbols") or []:
        sym = str(item.get("symbol") or "").zfill(6)
        if not sym or sym == "000000":
            continue
        out.setdefault(
            sym,
            {
                "symbol": sym,
                "name": str(item.get("name") or sym),
                "market_value": 0.0,
                "cost": None,
                "holding_pnl": None,
                "holding_pnl_pct": None,
                "shares": None,
            },
        )
    return list(out.values())


def _format_line(
    *,
    name: str,
    sym: str,
    price: float,
    pct: float,
    side: str,
    threshold: float,
    holding: dict[str, Any],
    plan_action: Optional[str],
) -> str:
    arrow = "跌" if side == "drop" else "涨"
    line = (
        f"· {name}({sym}) 现价 {price:.3f} 今日{arrow} {pct:+.2f}%"
        f"（阈值 {threshold:g}%）"
    )
    mv = holding.get("market_value") or 0
    if mv:
        line += f"｜市值 {float(mv):,.0f}"
    shares = holding.get("shares")
    if shares:
        line += f"｜{shares:g}股"
    pnl_pct = holding.get("holding_pnl_pct")
    if pnl_pct is not None:
        line += f"｜持仓盈亏 {float(pnl_pct):+.1f}%"
    if plan_action:
        line += f"｜计划：{plan_action}"
    return line


def evaluate_move_alerts(
    quotes: dict[str, Quote],
    *,
    dry_run: bool = False,
    push: bool = True,
) -> list[dict[str, Any]]:
    """P1：持仓当日涨跌幅边沿触发（PushPlus）。"""
    cfg = (_load_json(_CONFIG_PATH).get("move") or {})
    drop_pct = abs(float(cfg.get("drop_pct") or 5.0))
    rise_pct = abs(float(cfg.get("rise_pct") or 7.0))
    overrides = cfg.get("symbol_overrides") or {}
    if not isinstance(overrides, dict):
        overrides = {}

    holdings = load_watch_holdings()
    if not holdings:
        log.info("无监控持仓，跳过急涨跌")
        return []

    plan_map = _plan_action_by_symbol()
    state = _load_json(_STATE_PATH)
    fired: list[dict[str, Any]] = []
    lines: list[str] = []

    for h in holdings:
        sym = h["symbol"]
        q = quotes.get(sym)
        if q is None:
            continue
        name = h.get("name") or q.name or sym
        pct = float(q.pct_chg)

        for side in ("drop", "rise"):
            threshold = _threshold_for(
                sym,
                side,
                default_drop=drop_pct,
                default_rise=rise_pct,
                overrides=overrides,
            )
            hit = pct <= -threshold if side == "drop" else pct >= threshold
            aid = f"move_{side}_{sym}"
            st = state.get(aid) or {"armed": True}
            armed = bool(st.get("armed", True))
            clear_band = threshold * 0.6

            if hit and armed:
                detail = {
                    "id": aid,
                    "side": side,
                    "symbol": sym,
                    "name": name,
                    "price": q.price,
                    "pct_chg": pct,
                    "threshold": threshold,
                    "plan_action": plan_map.get(sym),
                }
                fired.append(detail)
                lines.append(
                    _format_line(
                        name=str(name),
                        sym=sym,
                        price=float(q.price),
                        pct=pct,
                        side=side,
                        threshold=threshold,
                        holding=h,
                        plan_action=plan_map.get(sym),
                    )
                )
                state[aid] = {
                    "armed": False,
                    "last_fired_pct": pct,
                    "last_price": q.price,
                }
            elif not hit and abs(pct) < clear_band:
                state[aid] = {
                    "armed": True,
                    "last_price": q.price,
                    "last_pct": pct,
                }

    if not dry_run:
        _save_state(state)

    if fired and push and not dry_run:
        title = f"AkQ 持仓异动｜{len(fired)}条"
        content = "持仓急涨跌触发：\n\n" + "\n".join(lines)
        content += "\n\n（同一方向需回落后才会再次提醒；阈值见 data/intraday-config.json → move）"
        send_pushplus(title, content, template="txt")
    elif fired and dry_run:
        log.info("dry-run 异动 %d 条：%s", len(fired), [x["id"] for x in fired])
        for ln in lines:
            log.info("%s", ln)
    else:
        log.info("盘中异动：无新触发（监控 %d 只）", len(holdings))

    return fired
