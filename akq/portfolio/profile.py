from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("akq.portfolio.profile")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = _PROJECT_ROOT / "data" / "portfolio-profile.json"
BACKUP_PATH = _PROJECT_ROOT / "data" / "portfolio-profile.bak.json"
DEFAULT_STALE_DAYS = 3
REMOTE_PROFILE = "akq:/opt/akq/data/portfolio-profile.json"
XINGYE_ID = "xingye_brokerage"


def running_on_server() -> bool:
    """是否运行在 /opt/akq 服务器部署环境（保存即写服务器持仓，无需 scp）。"""
    workdir = (os.environ.get("AKQ_WORKDIR") or "").replace("\\", "/")
    if workdir.rstrip("/") == "/opt/akq":
        return True
    root = str(_PROJECT_ROOT.resolve()).replace("\\", "/")
    return root.rstrip("/") == "/opt/akq"


def load_profile(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or PROFILE_PATH
    if not p.exists():
        raise FileNotFoundError(f"持仓文件不存在：{p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("portfolio-profile.json 根节点必须是对象")
    return data


def _parse_updated_at(raw: Any) -> Optional[dt.date]:
    if not raw:
        return None
    s = str(raw).strip()[:10]
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def portfolio_age_days(
    profile: Optional[dict[str, Any]] = None,
    *,
    today: Optional[dt.date] = None,
) -> Optional[int]:
    """距 updated_at 的自然日天数；无法解析则返回 None。"""
    data = profile if profile is not None else load_profile()
    d = _parse_updated_at(data.get("updated_at"))
    if d is None:
        return None
    return (today or dt.date.today()).toordinal() - d.toordinal()


def portfolio_is_stale(
    profile: Optional[dict[str, Any]] = None,
    *,
    stale_days: int = DEFAULT_STALE_DAYS,
    today: Optional[dt.date] = None,
) -> bool:
    age = portfolio_age_days(profile, today=today)
    if age is None:
        return True
    return age > stale_days


def xingye_tradable_holdings(
    profile: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """兴业账户中带 symbol 的可交易持仓。"""
    data = profile if profile is not None else load_profile()
    out: list[dict[str, Any]] = []
    for acc in data.get("accounts") or []:
        if acc.get("id") != XINGYE_ID:
            continue
        for h in acc.get("holdings") or []:
            sym = h.get("symbol")
            if not sym:
                continue
            row = dict(h)
            row["symbol"] = str(sym).zfill(6)
            out.append(row)
    return out


def all_held_symbols(profile: Optional[dict[str, Any]] = None) -> set[str]:
    """全部账户中带 6 位代码的持仓（观察池排除用）。"""
    data = profile if profile is not None else load_profile()
    out: set[str] = set()
    for acc in data.get("accounts") or []:
        for h in acc.get("holdings") or []:
            sym = h.get("symbol")
            if not sym:
                continue
            s = str(sym).strip()
            if s.isdigit():
                out.add(s.zfill(6))
    return out


def xingye_available_cash(profile: Optional[dict[str, Any]] = None) -> float:
    data = profile if profile is not None else load_profile()
    for acc in data.get("accounts") or []:
        if acc.get("id") == XINGYE_ID:
            return float(acc.get("available_cash") or 0)
    return float((data.get("summary") or {}).get("cash_breakdown", {}).get("brokerage_available") or 0)


def infer_shares(holding: dict[str, Any]) -> Optional[float]:
    """优先用 shares；否则用市值/现价反推（整股取整）。"""
    if holding.get("shares") is not None:
        try:
            s = float(holding["shares"])
            if s >= 0:
                return s
        except (TypeError, ValueError):
            pass
    try:
        mv = float(holding.get("market_value") or 0)
        px = float(holding.get("price") or 0)
    except (TypeError, ValueError):
        return None
    if px <= 0 or mv <= 0:
        return None
    return round(mv / px)


def recompute_holding_fields(holding: dict[str, Any]) -> dict[str, Any]:
    """根据股数/现价/成本重算市值与浮盈亏；缺股数时尝试反推。"""
    h = dict(holding)
    px = float(h["price"]) if h.get("price") is not None else None
    cost = float(h["cost"]) if h.get("cost") is not None else None
    shares = infer_shares(h)
    if shares is not None:
        h["shares"] = round(shares, 4) if shares != int(shares) else int(shares)
    if shares is not None and px is not None and px > 0:
        h["market_value"] = round(shares * px, 2)
        if cost is not None and cost > 0:
            h["holding_pnl"] = round((px - cost) * shares, 2)
            h["holding_pnl_pct"] = round((px / cost - 1.0) * 100.0, 2)
    elif h.get("market_value") is not None and cost is not None and cost > 0 and px is not None and px > 0:
        # 无股数时用市值近似
        mv = float(h["market_value"])
        approx = mv / px if px else 0
        h["holding_pnl"] = round((px - cost) * approx, 2)
        h["holding_pnl_pct"] = round((px / cost - 1.0) * 100.0, 2)
    return h


def apply_trade_to_holding(
    holding: dict[str, Any],
    *,
    mode: str,
    price: float,
    qty: float,
) -> Optional[dict[str, Any]]:
    """
    对单条持仓做买卖/改市值。返回更新后的 holding；清仓返回 None。
    qty: buy/sell 为股数；set_mv 在 price>0 时为股数，否则为市值。
    """
    h = dict(holding)
    old_shares = float(infer_shares(h) or 0)
    old_cost = float(h["cost"]) if h.get("cost") is not None else None
    old_px = float(h["price"]) if h.get("price") is not None else None

    if mode == "buy":
        if price <= 0 or qty <= 0:
            raise ValueError("买入需要有效的成交价与数量")
        new_shares = old_shares + qty
        if old_shares > 0 and old_cost is not None and old_cost > 0:
            h["cost"] = round((old_shares * old_cost + qty * price) / new_shares, 4)
        else:
            h["cost"] = price
        h["shares"] = new_shares
        h["price"] = price
        return recompute_holding_fields(h)

    if mode == "sell":
        if price <= 0 or qty <= 0:
            raise ValueError("卖出需要有效的成交价与数量")
        if old_shares > 0 and qty > old_shares + 1e-6:
            raise ValueError(f"卖出数量 {qty:g} 超过持仓 {old_shares:g}")
        new_shares = max(0.0, old_shares - qty) if old_shares > 0 else 0.0
        if old_shares <= 0:
            # 无股数时按市值扣减
            mv = float(h.get("market_value") or 0)
            notional = price * qty
            h["market_value"] = round(max(0.0, mv - notional), 2)
            h["price"] = price
            if h["market_value"] <= 0.01:
                return None
            return recompute_holding_fields(h)
        if new_shares <= 0.01:
            return None
        h["shares"] = new_shares
        h["price"] = price
        # 成本不变
        return recompute_holding_fields(h)

    if mode == "set_mv":
        if price > 0 and qty > 0:
            h["shares"] = qty
            h["price"] = price
            if h.get("cost") is None:
                h["cost"] = price
        else:
            if qty < 0:
                raise ValueError("设定市值不能为负")
            h["market_value"] = round(float(qty), 2)
            if price > 0:
                h["price"] = price
                h["shares"] = round(float(qty) / price) if price else h.get("shares")
            elif old_px and old_px > 0:
                h["shares"] = round(float(qty) / old_px)
        return recompute_holding_fields(h)

    raise ValueError(f"未知模式 {mode}")


def recompute_summary(profile: dict[str, Any]) -> dict[str, Any]:
    """按账户持仓与现金重算 summary / 账户合计。返回新对象，不修改入参。"""
    data = deepcopy(profile)
    external = float(data.get("external_cash") or 0)
    invested = 0.0
    brokerage_cash = 0.0

    for acc in data.get("accounts") or []:
        holdings = [recompute_holding_fields(h) for h in (acc.get("holdings") or [])]
        acc["holdings"] = holdings
        mv = sum(float(h.get("market_value") or 0) for h in holdings)
        acc["market_value"] = round(mv, 2)
        if acc.get("id") == XINGYE_ID:
            cash = float(acc.get("available_cash") or 0)
            brokerage_cash = cash
            acc["total_assets"] = round(mv + cash, 2)
        else:
            acc["total_assets"] = round(mv, 2)
        invested += mv

    total_cash = brokerage_cash + external
    total_assets = invested + total_cash
    summary = dict(data.get("summary") or {})
    summary["total_assets"] = round(total_assets, 2)
    summary["total_invested"] = round(invested, 2)
    summary["total_cash"] = round(total_cash, 2)
    breakdown = dict(summary.get("cash_breakdown") or {})
    breakdown["brokerage_available"] = round(brokerage_cash, 2)
    breakdown["external_cash"] = round(external, 2)
    summary["cash_breakdown"] = breakdown
    data["summary"] = summary
    return data


def validate_profile(profile: dict[str, Any]) -> list[str]:
    """返回错误列表；空列表表示通过。"""
    errors: list[str] = []
    if float(profile.get("external_cash") or 0) < 0:
        errors.append("账外现金不能为负")
    for acc in profile.get("accounts") or []:
        acc_id = acc.get("id") or "?"
        if float(acc.get("available_cash") or 0) < 0:
            errors.append(f"账户 {acc_id} 可用现金不能为负")
        for i, h in enumerate(acc.get("holdings") or []):
            name = h.get("name") or f"#{i}"
            mv = float(h.get("market_value") or 0)
            if mv < 0:
                errors.append(f"{acc_id}/{name} 市值不能为负")
            if h.get("shares") is not None and float(h.get("shares") or 0) < 0:
                errors.append(f"{acc_id}/{name} 股数不能为负")
            sym = h.get("symbol")
            if sym is not None and str(sym).strip():
                s = str(sym).strip()
                if not (s.isdigit() and len(s.zfill(6)) == 6):
                    errors.append(f"{acc_id}/{name} symbol 须为 6 位数字，当前={sym!r}")
    return errors


def save_profile(
    profile: dict[str, Any],
    *,
    path: Optional[Path] = None,
    updated_at: Optional[str] = None,
    backup: bool = True,
) -> dict[str, Any]:
    """校验、重算、备份并写入。返回写入后的 profile。"""
    data = recompute_summary(profile)
    data["updated_at"] = updated_at or dt.date.today().isoformat()
    errs = validate_profile(data)
    if errs:
        raise ValueError("；".join(errs))

    p = path or PROFILE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    if backup and p.exists():
        shutil.copy2(p, BACKUP_PATH)
    p.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("已保存持仓：%s updated_at=%s", p, data["updated_at"])
    return data


def sync_profile_to_server(
    *,
    local_path: Optional[Path] = None,
    remote: str = REMOTE_PROFILE,
    timeout: float = 60,
) -> tuple[bool, str]:
    """scp 同步到服务器。返回 (ok, message)。"""
    src = local_path or PROFILE_PATH
    if not src.exists():
        return False, f"本地文件不存在：{src}"
    cmd = ["scp", str(src), remote]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return False, "未找到 scp 命令，请确认 OpenSSH 已安装"
    except subprocess.TimeoutExpired:
        return False, f"scp 超时（>{timeout}s）"
    except Exception as e:
        return False, f"scp 异常：{e}"

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        return False, f"scp 失败 exit={proc.returncode}：{err[:300]}"
    return True, f"已同步到 {remote}"
