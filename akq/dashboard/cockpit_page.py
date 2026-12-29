from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pandas as pd
import streamlit as st

from akq.config import get_settings
from akq.dashboard.formatters import fmt_amount, fmt_change, fmt_pct, fmt_volume, pct_color
from akq.dashboard.market_queries import (
    fetch_daily_rankings,
    fetch_db_coverage,
    fetch_index_board,
    fetch_latest_trade_date,
    fetch_market_breadth,
    fetch_market_sentiment,
    fetch_recent_trade_dates,
    fetch_stock_ohlc,
    fetch_symbol_factors,
    fetch_v6_weight,
    index_codes_with_data,
    search_symbols,
)


@st.cache_data(ttl=300, show_spinner=False)
def _cached_index_board(index_code: str, trade_date: str) -> Optional[dict[str, Any]]:
    return fetch_index_board(index_code, trade_date)


@st.cache_data(ttl=300, show_spinner=False)
def _cached_breadth(trade_date: str, exclude_st: bool) -> dict[str, Any]:
    return fetch_market_breadth(trade_date, exclude_st=exclude_st)


@st.cache_data(ttl=300, show_spinner=False)
def _cached_rankings(trade_date: str, sort: str, exclude_st: bool) -> pd.DataFrame:
    return fetch_daily_rankings(trade_date, sort=sort, limit=50, exclude_st=exclude_st)


@st.cache_data(ttl=300, show_spinner=False)
def _cached_coverage() -> dict[str, Any]:
    return fetch_db_coverage()


@st.cache_data(ttl=300, show_spinner=False)
def _cached_ohlc(symbol: str, end_date: str, lookback: int) -> pd.DataFrame:
    return fetch_stock_ohlc(symbol, end_date, lookback_days=lookback)


def _render_index_card(board: dict[str, Any]) -> None:
    pct = board.get("pct_chg")
    color = pct_color(pct)
    st.markdown(
        f"**{board.get('label', board.get('index_code'))}** "
        f"<span style='color:{color};font-size:1.4em'>{board.get('close', 0):.2f}</span>",
        unsafe_allow_html=True,
    )
    st.caption(
        f"{fmt_change(board.get('change'))} ({fmt_pct(pct)}) · "
        f"额 {fmt_amount(board.get('amount'))} · 量 {fmt_volume(board.get('volume'))}"
    )


def _rankings_table(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    out["涨跌幅"] = out["pct_chg"].map(lambda x: fmt_pct(float(x)) if pd.notna(x) else "-")
    out["收盘"] = out["close"].map(lambda x: f"{float(x):.2f}" if pd.notna(x) else "-")
    out["成交额"] = out["amount"].map(lambda x: fmt_amount(float(x)) if pd.notna(x) else "-")
    return out[["symbol", "name", "收盘", "涨跌幅", "成交额"]].rename(
        columns={"symbol": "代码", "name": "名称"}
    )


def page_market_cockpit() -> None:
    st.title("数据驾驶舱")
    st.caption("基于本地 MySQL 已入库行情 · 对标证券网站全市场视图（非实时推送）")

    settings = get_settings()
    try:
        latest = fetch_latest_trade_date()
        date_options = fetch_recent_trade_dates(400)
    except Exception as e:
        st.error(f"无法连接数据库：{e}")
        return

    if not date_options:
        date_options = [latest]

    c_date, c_opts = st.columns([2, 1])
    with c_date:
        trade_date = st.selectbox(
            "交易日",
            date_options,
            index=0,
            format_func=lambda x: f"{x[:4]}-{x[4:6]}-{x[6:8]}",
        )
    with c_opts:
        exclude_st = st.checkbox("隐藏 ST", value=True)

    st.subheader("指数行情")
    idx_row = st.columns(2)
    primary = settings.timing_index
    secondary = "sh000001"
    available = set(index_codes_with_data(trade_date))
    show_codes = [c for c in [primary, secondary] if c in available or c == primary]

    for i, code in enumerate(show_codes[:2]):
        board = _cached_index_board(code, trade_date)
        with idx_row[i]:
            if board:
                _render_index_card(board)
            else:
                st.info(f"{code} 在 {trade_date} 无数据")

    st.divider()
    st.subheader("市场广度")
    breadth = _cached_breadth(trade_date, exclude_st)
    if breadth.get("error"):
        st.warning(breadth["error"])
    else:
        m1, m2, m3, m4, m5, m6 = st.columns(6)
        m1.metric("上涨", breadth.get("up", 0))
        m2.metric("下跌", breadth.get("down", 0))
        m3.metric("平盘", breadth.get("flat", 0))
        m4.metric("涨停≈", breadth.get("limit_up", 0))
        m5.metric("跌停≈", breadth.get("limit_down", 0))
        m6.metric("全市场成交额", fmt_amount(breadth.get("total_amount")))
        bar = pd.DataFrame(
            {
                "家数": [breadth.get("up", 0), breadth.get("down", 0), breadth.get("flat", 0)],
            },
            index=["上涨", "下跌", "平盘"],
        )
        st.bar_chart(bar)

    timing = fetch_market_sentiment(trade_date)
    st.subheader("市场情绪")
    st.metric("建议总仓位（v2 闸门）", f"{timing.get('exposure_pct', '-')} %")
    gate_rows = timing.get("gate_rows") or []
    if gate_rows:
        for row in gate_rows:
            ok = row.get("ok")
            prefix = "[通过]" if ok is True else ("[未通过]" if ok is False else "[未知]")
            st.markdown(f"**{prefix}** {row['指标']} — {row['状态']}")
    raw = timing.get("raw") or {}
    t1, t2, t3 = st.columns(3)
    t1.metric("股债利差（原始）", f"{raw.get('ebs_spread'):.4f}" if raw.get("ebs_spread") is not None else "-")
    t2.metric("拥挤度（原始）", f"{raw.get('congestion'):.4f}" if raw.get("congestion") is not None else "-")
    t3.metric("北向净流入（原始）", fmt_amount(raw.get("northbound_net")))
    for note in timing.get("notes") or []:
        st.caption(note)

    st.divider()
    st.subheader("榜单")
    tab_up, tab_down, tab_amt = st.tabs(["涨幅榜", "跌幅榜", "成交额榜"])

    rank_up = _cached_rankings(trade_date, "pct_desc", exclude_st)
    rank_down = _cached_rankings(trade_date, "pct_asc", exclude_st)
    rank_amt = _cached_rankings(trade_date, "amount_desc", exclude_st)

    with tab_up:
        if rank_up.empty:
            st.warning(f"{trade_date} 无榜单数据，请选择有行情的交易日")
        else:
            st.dataframe(_rankings_table(rank_up), use_container_width=True, hide_index=True)
    with tab_down:
        if rank_down.empty:
            st.warning(f"{trade_date} 无榜单数据，请选择有行情的交易日")
        else:
            st.dataframe(_rankings_table(rank_down), use_container_width=True, hide_index=True)
    with tab_amt:
        if rank_amt.empty:
            st.warning(f"{trade_date} 无榜单数据，请选择有行情的交易日")
        else:
            st.dataframe(_rankings_table(rank_amt), use_container_width=True, hide_index=True)

    symbol_pool: list[str] = []
    for rdf in (rank_up, rank_down, rank_amt):
        if not rdf.empty:
            symbol_pool.extend(rdf["symbol"].astype(str).tolist())
    symbol_pool = list(dict.fromkeys(symbol_pool))

    st.divider()
    st.subheader("个股钻取")

    if "cockpit_symbol" not in st.session_state:
        st.session_state.cockpit_symbol = symbol_pool[0] if symbol_pool else "600519"

    kw = st.text_input("搜索代码或名称", placeholder="如 600519 或 茅台")
    if kw:
        hits = search_symbols(kw, limit=20)
        if not hits.empty:
            choices = [
                f"{row['symbol']} {row['name']}"
                for _, row in hits.iterrows()
            ]
            pick = st.selectbox("搜索结果", choices)
            if pick:
                st.session_state.cockpit_symbol = pick.split()[0]
        else:
            st.caption("无匹配")

    pick_list = symbol_pool[:100] if symbol_pool else ["600519", "000001", "300750"]
    default_sym = st.session_state.cockpit_symbol
    if default_sym not in pick_list:
        pick_list = [default_sym] + pick_list
    symbol = st.selectbox("当前标的", pick_list, index=0)
    st.session_state.cockpit_symbol = symbol

    lookback = st.radio("K 线周期", [60, 120, 250], index=1, horizontal=True)
    ohlc = _cached_ohlc(symbol, trade_date, int(lookback))
    if ohlc.empty:
        st.warning(f"{symbol} 在选定区间无行情")
    else:
        v6_w = fetch_v6_weight(symbol, trade_date)
        if v6_w is not None:
            st.info(f"v6 策略目标权重：{fmt_pct(v6_w)}")

        chart_df = ohlc.set_index("trade_date")[["close"]].rename(columns={"close": symbol})
        st.line_chart(chart_df)

        last = ohlc.iloc[-1]
        f1, f2, f3, f4 = st.columns(4)
        f1.metric("收盘", f"{float(last['close']):.2f}")
        f2.metric("最高", f"{float(ohlc['high'].max()):.2f}")
        f3.metric("最低", f"{float(ohlc['low'].min()):.2f}")
        f4.metric("成交额", fmt_amount(float(last["amount"]) if pd.notna(last["amount"]) else None))

        factors = fetch_symbol_factors(symbol, trade_date)
        if factors:
            st.caption("因子快照（当日）")
            st.json({k: round(v, 4) if v is not None else None for k, v in factors.items()})

    st.divider()
    st.subheader("库内覆盖概览")
    st.caption("以下为数据库总量，与「数据状态」页的「本次入库」不同")
    cov = _cached_coverage()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("交易日历", cov.get("calendar_open_days", 0))
    c2.metric("股票数量", cov.get("symbol_count", 0))
    c3.metric("日线行数", cov.get("price_rows", 0))
    c4.metric("指数行数", cov.get("index_rows", 0))
    st.caption(
        f"行情区间 {cov.get('price_min_date', '-')} ~ {cov.get('price_max_date', '-')} · "
        f"近端覆盖率 {fmt_pct(cov.get('recent_coverage_pct'))} "
        f"({cov.get('recent_price_days', 0)}/{cov.get('recent_cal_days', 0)} 交易日)"
    )
