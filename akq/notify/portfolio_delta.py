from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from akq.notify.price_alerts import load_enabled_alerts
from akq.notify.pushplus import send_pushplus
from akq.portfolio.profile import (
    DEFAULT_STALE_DAYS,
    load_profile,
    portfolio_age_days,
    portfolio_is_stale,
    xingye_tradable_holdings,
)

log = logging.getLogger("akq.notify.portfolio_delta")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_REPORTS = _PROJECT_ROOT / "reports"
_CONFIG_PATH = _PROJECT_ROOT / "data" / "intraday-config.json"
DEFAULT_WEIGHT_GAP = 0.03

_DEFAULT_INDEX_ETF_MAP = {
    "IDX:sh000300": ["510300"],
    "IDX:sh000905": ["510500", "510300"],
    "IDX:csi000922": ["515180", "512890"],
    "IDX:sh000852": ["512100"],
}
_DEFAULT_CORE_SLEEVE = ["510300", "510500", "512890", "512100", "515180"]


def _load_config() -> dict[str, Any]:
    if not _CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _delta_cfg() -> dict[str, Any]:
    return dict(_load_config().get("delta") or {})


def _load_stale_days() -> int:
    cfg = _load_config()
    try:
        return int(cfg.get("portfolio_stale_days") or DEFAULT_STALE_DAYS)
    except (TypeError, ValueError):
        return DEFAULT_STALE_DAYS


def _load_rebalance(strategy_id: str, trade_date: str) -> Optional[dict[str, Any]]:
    path = _REPORTS / f"rebalance_{strategy_id}_{trade_date}.json"
    if not path.exists():
        log.warning("找不到调仓报告：%s", path)
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _fmt_pct(w: float) -> str:
    return f"{float(w) * 100:.1f}%"


def _norm_sym(raw: str) -> str:
    s = str(raw or "")
    if s.startswith("IDX:"):
        return s
    if s.isdigit():
        return s.zfill(6)
    return s


def _actual_weights(profile: dict[str, Any]) -> tuple[dict[str, float], float, float]:
    total = float((profile.get("summary") or {}).get("total_assets") or 0)
    if total <= 0:
        return {}, 0.0, 0.0

    by_sym: dict[str, float] = {}
    mapped_mv = 0.0
    for h in xingye_tradable_holdings(profile):
        sym = str(h["symbol"]).zfill(6)
        mv = float(h.get("market_value") or 0)
        by_sym[sym] = by_sym.get(sym, 0.0) + mv / total
        mapped_mv += mv

    invested = float((profile.get("summary") or {}).get("total_invested") or 0)
    unmapped_mv = max(0.0, invested - mapped_mv)
    return by_sym, unmapped_mv / total, total


def _discretionary_symbols(cfg: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for s in cfg.get("discretionary_symbols") or []:
        out.add(_norm_sym(str(s)))
    # 计划轨里带代码的股票类告警，默认视为 discretionary
    for a in load_enabled_alerts():
        sym = _norm_sym(str(a.get("symbol") or ""))
        if not sym or sym.startswith("IDX:"):
            continue
        # ETF/基金代码常见 51xxxx / 15xxxx / 56xxxx 等；个股进计划名单
        typ = str(a.get("type") or "").lower()
        name = str(a.get("name") or "")
        if typ in ("etf", "fund") or "ETF" in name.upper():
            continue
        if sym.startswith(("51", "15", "56", "58")):
            continue
        out.add(sym)
    return out


def _core_sleeve(cfg: dict[str, Any]) -> set[str]:
    raw = cfg.get("core_sleeve_symbols") or _DEFAULT_CORE_SLEEVE
    return {_norm_sym(str(s)) for s in raw}


def _index_etf_map(cfg: dict[str, Any]) -> dict[str, list[str]]:
    raw = cfg.get("index_etf_map") or _DEFAULT_INDEX_ETF_MAP
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        out[str(k)] = [_norm_sym(str(x)) for x in (v or [])]
    return out


def build_portfolio_delta(
    strategy_id: str,
    trade_date: str,
    *,
    weight_gap: Optional[float] = None,
) -> tuple[str, str]:
    """
    拼策略 vs 实盘差额：
    - 核心：IDX 目标 vs 映射 ETF 篮子权重
    - 卫星：仅策略名单进出
    - 计划持仓（discretionary）：单独列出，不当作相对策略 0% 的超配
    """
    rb = _load_rebalance(strategy_id, trade_date)
    try:
        profile = load_profile()
    except Exception as e:
        title = f"AkQ 差额｜{strategy_id}｜持仓缺失"
        return title, f"无法读取 portfolio-profile：{e}"

    cfg = _delta_cfg()
    gap_th = float(weight_gap if weight_gap is not None else cfg.get("weight_gap") or DEFAULT_WEIGHT_GAP)
    stale_days = _load_stale_days()
    stale = portfolio_is_stale(profile, stale_days=stale_days)
    age = portfolio_age_days(profile)
    actual, unmapped_w, total = _actual_weights(profile)
    discretionary = _discretionary_symbols(cfg)
    core_sleeve = _core_sleeve(cfg)
    idx_map = _index_etf_map(cfg)

    if rb is None:
        title = f"AkQ 差额｜{strategy_id}｜{trade_date}｜无报告"
        lines = [
            f"总资产：{total:,.0f}",
            "未找到当日 rebalance 报告，无法对比策略目标。",
        ]
        if stale:
            lines.append("[!] 持仓可能过期，请打开仪表盘「持仓更新」。")
        return title, "\n".join(lines)

    actions = list(rb.get("actions") or [])
    core_target = 0.0
    sat_target: dict[str, float] = {}
    sat_trades: dict[str, dict[str, Any]] = {}
    idx_keys: list[tuple[str, float]] = []

    for a in actions:
        sym = _norm_sym(str(a.get("symbol") or ""))
        tw = float(a.get("target_weight") or 0)
        if not sym:
            continue
        if sym.startswith("IDX:") or a.get("is_core"):
            core_target += tw
            if sym.startswith("IDX:") and tw > 0:
                idx_keys.append((sym, tw))
            continue
        sat_target[sym] = tw
        if a.get("trade_required"):
            sat_trades[sym] = a

    # 核心实盘：映射 ETF ∪ 核心袖套
    mapped_etfs: set[str] = set()
    for idx, _tw in idx_keys:
        mapped_etfs.update(idx_map.get(idx) or [])
    if not mapped_etfs:
        mapped_etfs = set(core_sleeve)
    else:
        mapped_etfs |= core_sleeve

    core_actual = sum(actual.get(s, 0.0) for s in mapped_etfs)
    core_gap = core_actual - core_target

    # 卫星差额：只看策略名单
    sat_lines: list[str] = []
    sat_syms = sorted(set(sat_target) | set(sat_trades))
    for sym in sat_syms:
        aw = actual.get(sym, 0.0)
        tw = sat_target.get(sym, 0.0)
        gap = aw - tw
        ta = sat_trades.get(sym)
        if abs(gap) < gap_th and ta is None:
            continue
        if aw == 0.0 and tw == 0.0:
            continue
        side = "超配" if gap > 0 else "低配"
        if tw > 0 and aw <= 0:
            tag = "名单有、实盘无"
        elif tw <= 0 and aw > 0:
            tag = "名单无、实盘仍持"
        else:
            tag = f"{side} {_fmt_pct(abs(gap))}"
        line = f"· {sym} 实盘{_fmt_pct(aw)} vs 目标{_fmt_pct(tw)}｜{tag}"
        if ta:
            act = ta.get("action") or ""
            reason = str(ta.get("reason") or "").strip()
            line += f"｜策略[{act}]"
            if reason:
                line += f" {reason}"
        sat_lines.append(line)

    # 计划持仓摘要（不当事偏离）
    disc_held = [
        (s, actual[s])
        for s in sorted(discretionary)
        if actual.get(s, 0.0) > 0
    ]
    disc_w = sum(w for _, w in disc_held)

    issue_n = (1 if abs(core_gap) >= gap_th else 0) + len(sat_lines)
    stale_tag = "｜持仓可能过期" if stale else ""
    title = f"AkQ 差额｜{strategy_id}｜{trade_date}｜{issue_n}项{stale_tag}"

    lines: list[str] = [
        f"策略：{strategy_id}",
        f"日期：{trade_date}",
        f"总资产：{total:,.0f}",
        f"结论：{rb.get('headline') or '—'}",
    ]
    if stale:
        age_s = f"{age} 天前" if age is not None else "未知"
        lines.append(f"[!] 持仓更新于 {profile.get('updated_at')}（{age_s}），请到「持仓更新」页同步")
    if unmapped_w > 0.01:
        lines.append(f"未映射资产（无代码/基金平台等）：{_fmt_pct(unmapped_w)}")

    lines.append("")
    lines.append("核心篮子（指数目标 vs 宽基/红利 ETF）：")
    if idx_keys:
        for k, v in idx_keys:
            etfs = ",".join(idx_map.get(k) or []) or "—"
            lines.append(f"· {k} 目标{_fmt_pct(v)}｜映射 {etfs}")
    lines.append(
        f"· 合计 实盘{_fmt_pct(core_actual)} vs 目标{_fmt_pct(core_target)}"
        f"｜{'超配' if core_gap > 0 else '低配'} {_fmt_pct(abs(core_gap))}"
        + (f"（≥阈值 {_fmt_pct(gap_th)}）" if abs(core_gap) >= gap_th else "（在阈值内）")
    )
    held_core = [s for s in sorted(mapped_etfs) if actual.get(s, 0) > 0]
    if held_core:
        detail = "、".join(f"{s} {_fmt_pct(actual[s])}" for s in held_core)
        lines.append(f"· 实盘核心明细：{detail}")

    lines.append("")
    if sat_lines:
        lines.append("卫星名单差额：")
        lines.extend(sat_lines[:15])
        if len(sat_lines) > 15:
            lines.append(f"…另有 {len(sat_lines) - 15} 项")
    else:
        lines.append("卫星名单：无超过阈值的差额。")

    lines.append("")
    if disc_held:
        lines.append(f"计划持仓（discretionary，不计入策略偏离）合计 {_fmt_pct(disc_w)}：")
        for s, w in disc_held:
            lines.append(f"· {s} {_fmt_pct(w)}")
    else:
        lines.append("计划持仓：当前无计入。")

    lines.append("")
    lines.append("说明：原收盘摘要=信号变化；本条=核心篮子+卫星名单相对你的钱。")
    return title, "\n".join(lines)


def notify_portfolio_delta(
    strategy_id: str,
    trade_date: str,
    *,
    dry_run: bool = False,
    weight_gap: Optional[float] = None,
) -> bool:
    try:
        title, content = build_portfolio_delta(
            strategy_id, trade_date, weight_gap=weight_gap
        )
        if dry_run:
            log.info("portfolio_delta dry-run：%s\n%s", title, content)
            return False
        return send_pushplus(title, content, template="txt")
    except Exception as e:
        log.warning("差额推送失败：%s", e)
        return False
