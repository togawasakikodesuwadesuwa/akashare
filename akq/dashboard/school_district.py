from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

WARNING_LABELS = {
    "red": "红色",
    "yellow": "黄色",
    "green": "绿色",
    "none": "未发布",
}

TIER_LABELS = {"T1": "第一梯队", "T2": "第二梯队", "T3": "第三梯队"}

FEASIBILITY_LABELS = {"high": "较可行", "medium": "中等", "low": "风险较高"}

DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "hangzhou-schools.json"
PORTFOLIO_PATH = Path(__file__).resolve().parents[2] / "data" / "portfolio-profile.json"


def load_school_data() -> dict[str, Any]:
    with DATA_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def load_portfolio_summary() -> Optional[dict[str, Any]]:
    if not PORTFOLIO_PATH.exists():
        return None
    with PORTFOLIO_PATH.open(encoding="utf-8") as f:
        data = json.load(f)
    return data.get("summary")


def _months_between(start: dt.date, end: dt.date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month)


def settle_months_required(school: dict[str, Any]) -> int:
    explicit = school.get("settle_months_required")
    if explicit is not None:
        return int(explicit)
    settle_date_str = school.get("latest_settle_date")
    ref_year = school.get("reference_enrollment_year", 2024)
    if not settle_date_str:
        return 0
    settle_date = dt.date.fromisoformat(settle_date_str)
    enrollment = dt.date(ref_year, 9, 1)
    return max(0, _months_between(settle_date, enrollment))


def months_until_enrollment(enrollment_year: int, today: Optional[dt.date] = None) -> int:
    today = today or dt.date.today()
    enrollment = dt.date(enrollment_year, 9, 1)
    return max(0, _months_between(today, enrollment))


def is_feasible(
    school: dict[str, Any],
    enrollment_year: int,
    buffer_months: int = 12,
    today: Optional[dt.date] = None,
) -> bool:
    required = settle_months_required(school) + buffer_months
    available = months_until_enrollment(enrollment_year, today)
    return available >= required


def feasibility_detail(
    school: dict[str, Any],
    enrollment_year: int,
    buffer_months: int = 12,
    today: Optional[dt.date] = None,
) -> dict[str, Any]:
    required = settle_months_required(school)
    available = months_until_enrollment(enrollment_year, today)
    total_needed = required + buffer_months
    ok = available >= total_needed
    return {
        "required_months": required,
        "buffer_months": buffer_months,
        "total_needed_months": total_needed,
        "available_months": available,
        "margin_months": available - total_needed,
        "feasible": ok,
    }


def warning_label(level: Optional[str]) -> str:
    return WARNING_LABELS.get(str(level or "none"), str(level))


def filter_schools(
    schools: list[dict[str, Any]],
    *,
    districts: Optional[list[str]] = None,
    tiers: Optional[list[str]] = None,
    max_budget_wan: Optional[float] = None,
    enrollment_year: int = 2029,
    buffer_months: int = 12,
    only_feasible: bool = False,
    min_feasibility: Optional[str] = None,
    strategy_types: Optional[list[str]] = None,
    accept_old_small: bool = True,
    today: Optional[dt.date] = None,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    rank = {"high": 3, "medium": 2, "low": 1}
    min_rank = rank.get(min_feasibility or "", 0)

    for school in schools:
        if districts and school.get("district") not in districts:
            continue
        if tiers and school.get("tier") not in tiers:
            continue
        if max_budget_wan is not None and school.get("min_price_wan", 0) > max_budget_wan:
            continue
        if strategy_types and school.get("strategy_type") not in strategy_types:
            continue
        if min_feasibility and rank.get(school.get("feasibility_2029", ""), 0) < min_rank:
            continue
        if not accept_old_small and school.get("min_price_wan", 0) < 200:
            continue

        detail = feasibility_detail(school, enrollment_year, buffer_months, today)
        if only_feasible and not detail["feasible"]:
            continue

        enriched = {**school, "_feasibility": detail}
        result.append(enriched)

    result.sort(
        key=lambda s: (
            -{"high": 3, "medium": 2, "low": 1}.get(s.get("feasibility_2029", ""), 0),
            -s["_feasibility"]["margin_months"],
            s.get("min_price_wan", 9999),
        )
    )
    return result


def mortgage_monthly_payment(
    principal_wan: float,
    down_payment_pct: float = 0.30,
    annual_rate: float = 0.035,
    years: int = 30,
) -> dict[str, float]:
    principal = principal_wan * 10000 * (1 - down_payment_pct)
    if principal <= 0:
        return {"loan_wan": 0.0, "monthly_payment": 0.0, "down_payment_wan": principal_wan * down_payment_pct}
    monthly_rate = annual_rate / 12
    n = years * 12
    if monthly_rate == 0:
        monthly = principal / n
    else:
        monthly = principal * monthly_rate * (1 + monthly_rate) ** n / ((1 + monthly_rate) ** n - 1)
    return {
        "loan_wan": principal / 10000,
        "monthly_payment": monthly,
        "down_payment_wan": principal_wan * down_payment_pct,
    }


def official_school_search_url(school_name: str, meta: dict[str, Any]) -> str:
    portal = meta.get("official_portal", "https://www.zjzwfw.gov.cn/")
    return f"{portal}?q={school_name}"


def ke_community_url(community_name: str) -> str:
    return f"https://hz.ke.com/xiaoqu/rs{quote(community_name)}/"


def ke_ershoufang_url(community_name: str) -> str:
    return f"https://hz.ke.com/ershoufang/rs{quote(community_name)}/"


def lianjia_community_url(community_name: str) -> str:
    return f"https://hz.lianjia.com/xiaoqu/rs{quote(community_name)}/"


def school_ke_listing_url(school: dict[str, Any]) -> str:
    keyword = f"{school.get('district', '')} {school.get('name', '')} 学区房"
    return f"https://hz.ke.com/ershoufang/rs{quote(keyword.strip())}/"


def school_lianjia_listing_url(school: dict[str, Any]) -> str:
    keyword = f"{school.get('district', '')} {school.get('name', '')}"
    return f"https://hz.lianjia.com/ershoufang/rs{quote(keyword.strip())}/"


def _estimate_community_price(base_wan: float, index: int) -> tuple[int, int, int]:
    """Return (min_price_wan, area_sqm, price_per_sqm) from school floor price."""
    factor = 1.0 + index * 0.07
    price_wan = int(round(base_wan * factor))
    area_sqm = 42 if price_wan < 180 else 50 if price_wan < 250 else 65
    price_per_sqm = int(round(price_wan * 10000 / area_sqm, -2))
    return price_wan, area_sqm, price_per_sqm


def normalize_communities(school: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize community entries to objects with price + listing links."""
    raw = school.get("community_details") or school.get("communities") or []
    base_wan = float(school.get("min_price_wan") or 200)
    result: list[dict[str, Any]] = []

    for i, item in enumerate(raw):
        if isinstance(item, str):
            price_wan, area_sqm, price_per_sqm = _estimate_community_price(base_wan, i)
            entry: dict[str, Any] = {
                "name": item,
                "min_price_wan": price_wan,
                "price_per_sqm": price_per_sqm,
                "area_sqm": area_sqm,
                "price_source": "参考估算（待季度更新）",
            }
        else:
            entry = dict(item)
            if entry.get("price_per_sqm") is None and entry.get("min_price_wan") and entry.get("area_sqm"):
                entry["price_per_sqm"] = int(
                    round(float(entry["min_price_wan"]) * 10000 / float(entry["area_sqm"]), -2)
                )
            entry.setdefault("price_source", "成交简报")

        entry["ke_url"] = ke_ershoufang_url(entry["name"])
        entry["lianjia_url"] = lianjia_community_url(entry["name"])
        entry["ke_xiaoqu_url"] = ke_community_url(entry["name"])
        entry.setdefault("source_url", "https://hz.ke.com")
        result.append(entry)

    result.sort(key=lambda x: x.get("min_price_wan", 9999))
    return result


def community_names(school: dict[str, Any]) -> list[str]:
    return [c["name"] for c in normalize_communities(school)]
