from __future__ import annotations

from typing import Optional


def fmt_pct(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "-"
    return f"{value * 100:.{digits}f}%"


def fmt_change(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "-"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.{digits}f}"


def fmt_amount(value: Optional[float]) -> str:
    if value is None:
        return "-"
    v = float(value)
    if abs(v) >= 1e8:
        return f"{v / 1e8:.2f}亿"
    if abs(v) >= 1e4:
        return f"{v / 1e4:.2f}万"
    return f"{v:.0f}"


def fmt_volume(value: Optional[float]) -> str:
    if value is None:
        return "-"
    v = float(value)
    if v >= 1e8:
        return f"{v / 1e8:.2f}亿手"
    if v >= 1e4:
        return f"{v / 1e4:.2f}万手"
    return f"{v:.0f}"


def pct_color(value: Optional[float]) -> str:
    if value is None:
        return "gray"
    if value > 0:
        return "#e74c3c"
    if value < 0:
        return "#27ae60"
    return "gray"
