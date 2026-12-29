"""按实盘暴露结构给观察池打「同簇 / 互补 / 中性」短标签。

不引入第二套打分模型：仅规则表 + 持仓符号/名称关键词。
"""

from __future__ import annotations

from typing import Any, Optional

# 结构簇：与 portfolio-profile / 组合规则对齐
CLUSTER_DEFS: dict[str, dict[str, Any]] = {
    "周期商品": {
        "symbols": {"002714", "601899", "600309"},
        "keywords": (
            "猪",
            "禽",
            "饲料",
            "矿业",
            "有色",
            "铜",
            "铝",
            "锂",
            "煤炭",
            "钢铁",
            "化工",
            "石油",
            "油气",
        ),
    },
    "贵金属": {
        "symbols": set(),
        "keywords": ("黄金", "白银", "贵金属"),
    },
    "银行红利": {
        "symbols": {"601939"},
        "keywords": ("银行", "红利"),
    },
    "QDII海外": {
        "symbols": set(),
        "keywords": (
            "QDII",
            "恒生",
            "纳斯达克",
            "标普",
            "美股",
            "港股",
            "印度",
            "亚太",
            "生物科技",
            "互联网",
        ),
    },
    "宽基": {
        "symbols": set(),
        "keywords": (
            "沪深300",
            "中证500",
            "中证1000",
            "中证A500",
            "A500",
            "创业板指",
            "上证50",
            "科创50",
        ),
    },
}

# 组合规则认定的结构缺口（当前宽基底仓偏少）
DEFAULT_GAP_CLUSTERS: frozenset[str] = frozenset({"宽基"})

TAG_SAME = "同簇"
TAG_COMPLEMENT = "互补"
TAG_NEUTRAL = "中性"


def _norm_sym(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if s.isdigit():
        return s.zfill(6)
    return None


def classify_symbol(
    symbol: str,
    name: str = "",
    *,
    cluster_defs: Optional[dict[str, dict[str, Any]]] = None,
) -> Optional[str]:
    """返回所属结构簇名；无法归类则 None。"""
    defs = cluster_defs or CLUSTER_DEFS
    sym = _norm_sym(symbol) or str(symbol).strip()
    nm = name or ""
    for cluster, spec in defs.items():
        symbols = {str(x).zfill(6) for x in (spec.get("symbols") or set())}
        if sym in symbols:
            return cluster
        for kw in spec.get("keywords") or ():
            if kw and kw in nm:
                return cluster
    return None


def held_clusters_from_profile(
    profile: dict[str, Any],
    *,
    cluster_defs: Optional[dict[str, dict[str, Any]]] = None,
) -> set[str]:
    """根据当前持仓推断已暴露的结构簇。"""
    defs = cluster_defs or CLUSTER_DEFS
    found: set[str] = set()
    for acc in profile.get("accounts") or []:
        for h in acc.get("holdings") or []:
            name = str(h.get("name") or "")
            sym = _norm_sym(h.get("symbol")) or ""
            # 无代码的基金/ETF 仍可按名称归类
            c = classify_symbol(sym or "000000", name, cluster_defs=defs)
            if c:
                found.add(c)
            # 名称直接命中关键词（无 symbol 时 classify 仍可用 name）
            if not sym:
                for cluster, spec in defs.items():
                    for kw in spec.get("keywords") or ():
                        if kw and kw in name:
                            found.add(cluster)
    return found


def tag_for_candidate(
    symbol: str,
    name: str = "",
    *,
    held_clusters: set[str],
    gap_clusters: Optional[set[str]] = None,
    cluster_defs: Optional[dict[str, dict[str, Any]]] = None,
) -> str:
    """同簇优先于互补；无法归类 → 中性。"""
    gaps = gap_clusters if gap_clusters is not None else set(DEFAULT_GAP_CLUSTERS)
    cluster = classify_symbol(symbol, name, cluster_defs=cluster_defs)
    if cluster is None:
        return TAG_NEUTRAL
    if cluster in held_clusters:
        return TAG_SAME
    if cluster in gaps:
        return TAG_COMPLEMENT
    return TAG_NEUTRAL
