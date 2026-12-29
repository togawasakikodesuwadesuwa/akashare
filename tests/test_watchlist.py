"""观察池粘性与结构标签（不连库）。"""

from __future__ import annotations

from akq.portfolio.clusters import (
    TAG_COMPLEMENT,
    TAG_NEUTRAL,
    TAG_SAME,
    classify_symbol,
    held_clusters_from_profile,
    tag_for_candidate,
)
from akq.signals.watchlist import WatchlistParams, apply_stickiness, format_watchlist_section


def test_tag_same_vs_complement():
    held = {"周期商品", "贵金属"}
    assert tag_for_candidate("600309", "万华化学", held_clusters=held) == TAG_SAME
    assert (
        tag_for_candidate("510300", "沪深300ETF", held_clusters=held) == TAG_COMPLEMENT
    )
    assert tag_for_candidate("600000", "浦发银行", held_clusters=held) == TAG_NEUTRAL
    # 银行：未持有银行簇时不因关键词变同簇
    assert classify_symbol("601939", "建设银行") == "银行红利"


def test_held_clusters_from_profile_names():
    profile = {
        "accounts": [
            {
                "id": "xingye_brokerage",
                "holdings": [
                    {"symbol": "002714", "name": "牧原股份"},
                    {"name": "黄金ETF", "type": "etf"},
                    {"name": "A500基金", "type": "fund"},
                ],
            }
        ]
    }
    clusters = held_clusters_from_profile(profile)
    assert "周期商品" in clusters
    assert "贵金属" in clusters
    assert "宽基" in clusters


def test_stickiness_keeps_buffer_and_limits_churn(monkeypatch):
    # 避免访问真实日历库：用自然日近似
    monkeypatch.setattr(
        "akq.signals.watchlist._trading_days_between",
        lambda start, end, engine: max(0, (end - start).days + 1),
    )
    ranked = [f"{i:06d}" for i in range(1, 31)]  # 000001..000030
    prev = [
        {
            "symbol": "000001",
            "entered_date": "2026-08-01",
            "out_of_buffer_days": 0,
        },
        {
            "symbol": "000002",
            "entered_date": "2026-08-01",
            "out_of_buffer_days": 0,
        },
        {
            "symbol": "000020",  # 将掉出 Top15
            "entered_date": "2026-08-01",
            "out_of_buffer_days": 1,  # 再掉一天应剔除
        },
    ]
    # Day: 000020 not in top15 → out_days=2 → drop; fill from top ranks
    kept, added, dropped = apply_stickiness(
        ranked,
        prev,
        trade_date="20260813",
        params=WatchlistParams(size=10, buffer=15, min_stay_days=3, out_buffer_streak=2),
        engine=None,
    )
    kept_syms = {x["symbol"] for x in kept}
    assert "000001" in kept_syms
    assert "000002" in kept_syms
    assert "000020" in dropped
    assert "000020" not in kept_syms
    assert len(kept) == 10
    assert len(added) >= 1


def test_stickiness_min_stay_protects_newcomer(monkeypatch):
    monkeypatch.setattr(
        "akq.signals.watchlist._trading_days_between",
        lambda start, end, engine: 1,  # 刚进池
    )
    ranked = [f"{i:06d}" for i in range(1, 31)]
    prev = [
        {
            "symbol": "000020",
            "entered_date": "2026-08-12",
            "out_of_buffer_days": 0,
        }
    ]
    kept, added, dropped = apply_stickiness(
        ranked,
        prev,
        trade_date="20260813",
        params=WatchlistParams(size=10, buffer=15, min_stay_days=3, out_buffer_streak=2),
        engine=None,
    )
    assert "000020" not in dropped
    assert any(x["symbol"] == "000020" for x in kept)
    assert any(x["symbol"] == "000020" and x["out_of_buffer_days"] == 1 for x in kept)


def test_format_watchlist_section_no_buy_language():
    text = format_watchlist_section(
        {
            "headline": "观察 Top10：新进 1 · 剔除 0 · 仅关注非买卖建议",
            "items": [
                {
                    "symbol": "600519",
                    "name": "贵州茅台",
                    "tag": "中性",
                    "status": "新进",
                    "score": 1.23,
                }
            ],
            "added": ["600519"],
            "dropped": [],
            "dashboard_url": "http://example/akq/",
            "note": "观察池非目标仓",
        }
    )
    assert "非买卖建议" in text
    assert "建议买" not in text
    assert "600519" in text
    assert "深读：" in text
