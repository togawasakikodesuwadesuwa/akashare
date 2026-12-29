from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import fact_price_daily
from akq.notify.pushplus import send_pushplus

log = logging.getLogger("akq.notify.price_alerts")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ALERTS_PATH = _PROJECT_ROOT / "data" / "price-alerts.json"
_STATE_PATH = _PROJECT_ROOT / "reports" / "price_alert_state.json"

_OPS = {
    "le": lambda px, th: px <= th,
    "lt": lambda px, th: px < th,
    "ge": lambda px, th: px >= th,
    "gt": lambda px, th: px > th,
}

_OP_LABEL = {"le": "≤", "lt": "<", "ge": "≥", "gt": ">"}


def load_enabled_alerts() -> list[dict[str, Any]]:
    if not _ALERTS_PATH.exists():
        log.info("无价格告警配置：%s", _ALERTS_PATH)
        return []
    data = json.loads(_ALERTS_PATH.read_text(encoding="utf-8"))
    alerts = data.get("alerts") if isinstance(data, dict) else data
    if not isinstance(alerts, list):
        return []
    return [a for a in alerts if a.get("enabled", True)]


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


def _fetch_latest_closes(symbols: list[str]) -> dict[str, tuple[str, float]]:
    """返回 symbol -> (trade_date_iso, close)。"""
    if not symbols:
        return {}
    eng = get_engine()
    q = f"""
        SELECT p.symbol, p.trade_date, p.close
        FROM {fact_price_daily.name} p
        INNER JOIN (
            SELECT symbol, MAX(trade_date) AS max_d
            FROM {fact_price_daily.name}
            WHERE symbol IN :syms AND close IS NOT NULL AND close > 0
            GROUP BY symbol
        ) t ON p.symbol = t.symbol AND p.trade_date = t.max_d
    """
    df = db_read_sql(q, eng, params={"syms": tuple(symbols)})
    out: dict[str, tuple[str, float]] = {}
    for _, row in df.iterrows():
        sym = str(row["symbol"]).zfill(6)
        d = row["trade_date"]
        d_s = d.isoformat() if hasattr(d, "isoformat") else str(d)
        out[sym] = (d_s, float(row["close"]))
    return out


def evaluate_price_alerts(
    *,
    dry_run: bool = False,
    prices: Optional[dict[str, tuple[str, float]]] = None,
    push: bool = True,
    title_prefix: str = "AkQ 价格提醒",
    stamp: Optional[str] = None,
) -> list[dict[str, Any]]:
    """
    检查 data/price-alerts.json。
    边沿触发：条件成立且 armed 时推送一次，随后 disarm；
    条件解除后重新 arm，避免重复刷屏。

    prices: 可选，symbol -> (标签, 现价)；缺省则用库内最新收盘价。
    """
    alerts = load_enabled_alerts()
    if not alerts:
        return []

    symbols = sorted({str(a["symbol"]).zfill(6) for a in alerts if a.get("symbol")})
    price_map = prices if prices is not None else _fetch_latest_closes(symbols)
    state = _load_state()
    fired: list[dict[str, Any]] = []
    lines: list[str] = []

    for a in alerts:
        aid = str(a.get("id") or f"{a.get('symbol')}_{a.get('op')}_{a.get('price')}")
        sym = str(a["symbol"]).zfill(6)
        op = str(a.get("op", "le")).lower()
        threshold = float(a["price"])
        name = str(a.get("name") or sym)
        action = str(a.get("action") or "").strip()
        fn = _OPS.get(op)
        if fn is None:
            log.warning("未知比较符 %s（alert=%s），跳过", op, aid)
            continue

        st = state.get(aid) or {"armed": True}
        armed = bool(st.get("armed", True))

        if sym not in price_map:
            log.warning("无行情数据，跳过告警 %s（%s）", aid, sym)
            continue

        trade_date, px = price_map[sym]
        hit = bool(fn(px, threshold))
        op_s = _OP_LABEL.get(op, op)

        if hit and armed:
            detail = {
                "id": aid,
                "symbol": sym,
                "name": name,
                "price": px,
                "threshold": threshold,
                "op": op,
                "trade_date": trade_date,
                "action": action,
            }
            fired.append(detail)
            line = f"· {name}({sym}) 现价 {px:.3f} {op_s}{threshold}"
            if action:
                line += f" → {action}"
            tag = stamp or f"数据 {trade_date}"
            line += f"（{tag}）"
            lines.append(line)
            state[aid] = {
                "armed": False,
                "last_fired": trade_date,
                "last_price": px,
            }
        elif not hit:
            state[aid] = {
                "armed": True,
                "last_cleared": trade_date,
                "last_price": px,
            }

    if not dry_run:
        _save_state(state)

    if fired and push and not dry_run:
        title = f"{title_prefix}｜{len(fired)}条触发"
        content = "以下条件已触发：\n\n" + "\n".join(lines)
        content += "\n\n（同一条件需先解除再重新触发，才会再次提醒）"
        send_pushplus(title, content, template="txt")
    elif fired and dry_run:
        log.info("dry-run 触发 %d 条：%s", len(fired), [x["id"] for x in fired])
    else:
        log.info("价格告警：无新触发")

    return fired


def notify_price_alerts(*, dry_run: bool = False) -> list[dict[str, Any]]:
    try:
        return evaluate_price_alerts(dry_run=dry_run)
    except Exception as e:
        log.warning("价格告警检查失败：%s", e)
        return []
