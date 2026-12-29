from __future__ import annotations

"""核心宽基指数代码与展示标签。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class IndexProfile:
    index_code: str
    label: str
    etf_hint: str


INDEX_PROFILES: dict[str, IndexProfile] = {
    "sh000300": IndexProfile("sh000300", "沪深300", "510300"),
    "sh000905": IndexProfile("sh000905", "中证500", "510500"),
    "csi000922": IndexProfile("csi000922", "中证红利", "515180"),
    "sh000852": IndexProfile("sh000852", "中证1000", "512100"),
}

# 核心卫星 / 省心策略默认宽基（择时仍用 HS300）
DEFAULT_CORE_INDEX = "sh000905"
V6_DEFAULT_CORE_INDEX = DEFAULT_CORE_INDEX  # 兼容旧引用


def index_display_label(index_code: str) -> str:
    p = INDEX_PROFILES.get(index_code.strip().lower())
    if p:
        return f"{p.label} ETF ({p.etf_hint})"
    return index_code


def index_symbol(index_code: str) -> str:
    return f"IDX:{index_code.strip().lower()}"
