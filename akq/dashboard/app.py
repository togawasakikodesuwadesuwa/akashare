from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pandas as pd
import streamlit as st

from akq.api.services.report_loader import (
    list_backtest_reports,
    load_backtest_report,
    load_latest_data_quality,
)
from akq.dashboard.cockpit_page import page_market_cockpit
from akq.dashboard.daily_page import page_daily
from akq.dashboard.exam_notebook_page import page_exam_notebook
from akq.dashboard.portfolio_page import page_portfolio
from akq.dashboard.school_district_page import page_school_district
from akq.dashboard.queries import (
    check_db,
    drawdown_series_to_chart_df,
    fetch_latest_signals,
    fetch_latest_watchlist,
    fetch_timing,
    list_strategy_options,
    nav_series_to_chart_df,
)

st.set_page_config(
    page_title="AkShare 量化仪表盘",
    layout="wide",
    initial_sidebar_state="expanded",
)

SERIES_LABELS = {
    "v1": "v1 择时(MA200)",
    "v2": "v2 择时(多层闸门)",
    "v4": "v4 温和反转",
    "v5": "v5 核心卫星",
    "v6": "v6 省心守护",
    "v7": "v7 红利核心",
    "v7f": "v7f 红利+可清零闸门",
    "v8": "v8 低波卫星实验",
    "benchmark": "沪深300买入持有",
}


def _pct(value: float, digits: int = 2) -> str:
    return f"{value * 100:.{digits}f}%"


def _action_label(action: Optional[str], trade_required: Optional[bool]) -> str:
    if trade_required is True:
        mapping = {"buy": "买入", "sell": "卖出", "adjust": "调仓", "init": "建仓"}
        return mapping.get(str(action or ""), "建议交易")
    return "可忽略"


def page_home() -> None:
    st.title("策略仪表盘")
    st.caption("T 日收盘算信号，T+1 执行 · 研究推荐底座 v7（红利核心）")

    options = list_strategy_options()
    id_map = {label: sid for sid, label in options}
    labels = [label for _, label in options]
    default_idx = next((i for i, (_, sid) in enumerate(options) if sid == "v7"), min(4, len(labels) - 1) if labels else 0)

    col1, col2 = st.columns([2, 1])
    with col1:
        selected_label = st.selectbox("策略", labels, index=default_idx if labels else 0)
    strategy_id = id_map.get(selected_label, "v7")

    timing, timing_err = fetch_timing(strategy_id)
    if timing_err:
        st.warning(timing_err)
    elif timing:
        c1, c2, c3 = st.columns([1, 1, 2])
        c1.metric("建议总仓位", f"{timing['exposure_pct']}%")
        c2.metric("择时模式", str(timing["timing_mode"]).upper())
        c3.caption(f"信号日 {timing['trade_date']}")

        sig_df = pd.DataFrame(timing["signals"])
        if not sig_df.empty:
            st.subheader("择时闸门")
            for _, row in sig_df.iterrows():
                ok = row.get("ok")
                prefix = "[通过]" if ok is True else ("[未通过]" if ok is False else "[未知]")
                st.markdown(f"**{prefix}** {row['指标']} — {row['状态']}")

    st.divider()

    signals, sig_err = fetch_latest_signals(strategy_id)

    if signals and signals.get("capital"):
        cap = signals["capital"]
        st.info(cap.get("note") or "试运行资金模式已启用")

    if signals and signals.get("rebalance"):
        rb = signals["rebalance"]
        st.subheader("调仓建议")
        headline = rb.get("headline") or "—"
        if rb.get("trade_count", 0) == 0:
            st.success(headline)
        else:
            st.warning(headline)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("建议交易", rb.get("trade_count", 0))
        c2.metric("可忽略", rb.get("hold_count", 0))
        c3.metric("总仓位变动", _pct(rb.get("exposure_delta", 0)))
        c4.metric("对比信号日", rb.get("prev_trade_date") or "首次")
        st.caption(
            f"阈值：单标的 { _pct(rb.get('weight_threshold', 0.03)) } · "
            f"总仓位 { _pct(rb.get('exposure_threshold', 0.05)) } · "
            f"卫星仅名单变化时调仓"
        )
        items = rb.get("items") or []
        if items:
            rb_table = pd.DataFrame(items)
            rb_table["建议"] = rb_table.apply(
                lambda r: _action_label(r.get("action"), r.get("trade_required")),
                axis=1,
            )
            show_cols = ["display_name", "建议", "target_weight", "prev_weight", "reason"]
            rb_table = rb_table[[c for c in show_cols if c in rb_table.columns]]
            rb_table = rb_table.rename(
                columns={
                    "display_name": "标的",
                    "target_weight": "目标权重",
                    "prev_weight": "上期权重",
                    "reason": "说明",
                }
            )
            if "目标权重" in rb_table.columns:
                rb_table["目标权重"] = rb_table["目标权重"].map(lambda x: _pct(float(x)))
            if "上期权重" in rb_table.columns:
                rb_table["上期权重"] = rb_table["上期权重"].map(
                    lambda x: _pct(float(x)) if x is not None and pd.notna(x) else "-"
                )
            st.dataframe(rb_table, use_container_width=True, hide_index=True)

    left, right = st.columns([1, 1])

    with left:
        st.subheader("持仓分布")
        if sig_err:
            st.info(sig_err)
        elif signals:
            st.caption(f"信号日 {signals['trade_date']} · 总仓位 {_pct(signals['total_weight'])}")
            hdf = pd.DataFrame(signals["holdings"])
            pie_df = hdf[["display_name", "target_weight"]].rename(
                columns={"display_name": "标的", "target_weight": "权重"}
            )
            st.bar_chart(pie_df.set_index("标的"))
        else:
            st.info("暂无持仓数据")

    with right:
        st.subheader("持仓明细")
        if signals and not sig_err:
            table = pd.DataFrame(signals["holdings"])[
                ["display_name", "symbol", "target_weight", "trade_required"]
            ]
            table["target_weight"] = table["target_weight"].map(lambda x: _pct(x))
            table["trade_required"] = table["trade_required"].map(
                lambda x: "是" if x is True else ("否" if x is False else "-")
            )
            table.columns = ["标的", "代码", "权重", "建议交易"]
            st.dataframe(table, use_container_width=True, hide_index=True)
        else:
            st.info("暂无持仓明细")

    if signals and not sig_err and signals.get("holdings"):
        st.subheader("推荐理由")
        st.caption("基于当前策略规则生成目标仓（v7=红利核心；v8=实验卫星）")
        for h in signals["holdings"]:
            exp = h.get("explanation") or {}
            title = f"{h['display_name']}（{h['symbol']}）· 权重 {_pct(h['target_weight'])}"
            with st.expander(title, expanded=(exp.get("role") == "core")):
                for line in exp.get("lines", []):
                    st.markdown(line)

    st.divider()
    st.subheader("观察池 Top10")
    st.caption("同策略分数延长名单 · 仅关注非买卖建议 · 排除已持有 · 粘性控换手")
    wl, wl_err = fetch_latest_watchlist(strategy_id)
    if wl_err and not wl:
        st.info(wl_err)
    elif wl:
        if wl_err:
            st.caption(wl_err)
        st.caption(
            f"日期 {wl.get('trade_date')} · {wl.get('headline') or ''}"
        )
        items = wl.get("items") or []
        if items:
            table = pd.DataFrame(items)
            for col in ("symbol", "name", "tag", "status", "score", "rank"):
                if col not in table.columns:
                    table[col] = None
            show = table[["symbol", "name", "tag", "status", "score", "rank"]].copy()
            show["score"] = show["score"].map(
                lambda x: f"{float(x):.2f}" if x is not None and pd.notna(x) else "—"
            )
            show.columns = ["代码", "名称", "标签", "状态", "得分", "排名"]
            st.dataframe(show, use_container_width=True, hide_index=True)
            for it in items:
                exp = it.get("explanation") or {}
                title = f"{it.get('name') or it.get('symbol')}（{it.get('symbol')}）· {it.get('tag') or '中性'}"
                with st.expander(title, expanded=False):
                    for line in exp.get("lines") or ["暂无因子分解"]:
                        st.markdown(line)
        else:
            st.info("观察池为空")
    else:
        st.info("暂无观察池数据")


def page_backtest() -> None:
    st.title("回测对比")
    st.caption("读取 reports/ 下的回测 JSON 与净值 CSV")

    reports = list_backtest_reports()
    if not reports:
        st.warning("reports/ 目录下暂无回测报告。可先运行：")
        st.code("python -m jobs.run_backtest_compare --offline", language="bash")
        return

    names = [r["name"] for r in reports]

    def _fmt(n: str) -> str:
        r = next((x for x in reports if x["name"] == n), None)
        if not r:
            return n
        rng = f"{r.get('start_date') or '?'}~{r.get('end_date') or '?'}"
        strats = ",".join(r.get("strategies") or []) or "?"
        cash = r.get("init_cash")
        cash_s = f" · {cash:,.0f}元" if isinstance(cash, (int, float)) else ""
        return f"{rng} · [{strats}]{cash_s} · {n}"

    selected = st.selectbox("选择报告", names, format_func=_fmt)

    try:
        report = load_backtest_report(selected)
    except FileNotFoundError as e:
        st.error(str(e))
        return

    meta = report["meta"]
    if meta.get("mode") == "timing_only_offline":
        st.warning(meta.get("note") or "本报告仅包含择时层对比，不含选股 Alpha。")

    results = report.get("results") or []
    rows = []
    for r in results:
        if r.get("error"):
            rows.append({"策略": r.get("label", r.get("strategy_id")), "说明": r["error"]})
            continue
        rows.append(
            {
                "策略": r.get("label"),
                "年化收益": _pct(r.get("annual_return", 0)),
                "最大回撤": _pct(r.get("max_drawdown", 0)),
                "夏普": f"{r.get('sharpe', 0):.2f}",
                "月胜率": _pct(r.get("monthly_win_rate", 0)),
                "期末净值": f"{r.get('final_nav', 0):,.0f}",
            }
        )
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    label_map = {r.get("strategy_id", ""): r.get("label", "") for r in results if r.get("strategy_id")}
    label_map.update(SERIES_LABELS)

    nav_series = report.get("navSeries") or {}
    nav_df = nav_series_to_chart_df(nav_series, label_map)
    if not nav_df.empty:
        st.subheader("净值曲线")
        st.line_chart(nav_df)

    dd_df = drawdown_series_to_chart_df(nav_series, label_map)
    if not dd_df.empty:
        st.subheader("回撤曲线")
        st.area_chart(dd_df)


PHASE_LABELS = {
    "calendar": "交易日历",
    "symbols": "股票列表",
    "index": "指数行情",
    "prices": "个股日线",
    "status": "可交易状态",
    "done": "完成",
}


@st.fragment(run_every=dt.timedelta(seconds=5))
def _render_job_progress_panel(start: str, end: str, strategy: str, signal_step: int) -> None:
    from akq.pipeline.checkpoint import get_unified_task_status

    status = get_unified_task_status(start=start, end=end, strategy=strategy, signal_step=signal_step)
    active = status.get("active_job") or {}
    pipeline = status.get("pipeline") or {}
    data_up = status.get("data_update") or {}
    sig_prog = pipeline.get("signal_progress") or {}

    if status.get("job_running"):
        st.info(
            f"任务运行中：**{active.get('job_type', '-')}** · PID `{active.get('pid', '-')}` · "
            f"启动于 {active.get('started_at', '-')}"
        )
    else:
        st.caption("当前无后台任务在跑")

    st.subheader("Pipeline（信号 + 回测）")
    sig_exp = pipeline.get("signals_expected") or 0
    sig_ex = pipeline.get("signals_existing") or 0
    if sig_exp:
        st.progress(min(1.0, sig_ex / sig_exp), text=f"v6 信号 {sig_ex}/{sig_exp}")
    c1, c2, c3 = st.columns(3)
    c1.metric("剩余调仓日", pipeline.get("signals_remaining", "-"))
    c2.metric("上次成功日", sig_prog.get("last_completed") or "-")
    c3.metric("回测报告", "已生成" if pipeline.get("backtest_report") else "未生成")
    remaining = pipeline.get("remaining_dates") or []
    if remaining:
        st.caption("待补日期：" + ", ".join(remaining))

    st.subheader("数据拉取")
    phase = data_up.get("phase")
    st.caption(f"阶段：{PHASE_LABELS.get(str(phase), phase or '—')}")
    exp = int(data_up.get("expected_dates") or 0)
    done = int(data_up.get("completed_count") or 0)
    if exp:
        st.progress(min(1.0, done / exp), text=f"交易日 {done}/{exp}")
    d1, d2, d3 = st.columns(3)
    d1.metric("上次成功日", data_up.get("last_completed") or "-")
    d2.metric("入库行数", data_up.get("total_rows") or "-")
    d3.metric("状态", data_up.get("status") or "-")
    failed = data_up.get("failed") or {}
    if failed:
        st.warning(f"失败 {len(failed)} 天")
        for k, v in list(failed.items())[:5]:
            st.text(f"{k}: {str(v)[:120]}")


def page_background_jobs() -> None:
    st.title("后台任务")
    st.caption("启动数据拉取或 Pipeline 续跑，进度每 5 秒自动刷新")

    from akq.jobs.runner import is_job_running, start_job, tail_log

    default_start = "20210104"
    default_end = "20260707"
    default_strategy = "v7"
    default_step = 5

    running = is_job_running()

    col_a, col_b = st.columns(2)

    with col_a:
        st.subheader("Pipeline 续跑")
        p_start = st.text_input("开始日期", value=default_start, key="pipe_start")
        p_end = st.text_input("结束日期", value=default_end, key="pipe_end")
        p_strategy = st.text_input("策略", value=default_strategy, key="pipe_strategy")
        p_step = st.number_input("调仓步长", min_value=1, value=default_step, key="pipe_step")
        if st.button("续跑 Pipeline", disabled=running, type="primary", key="btn_pipeline"):
            try:
                start_job(
                    "pipeline",
                    {
                        "start": p_start,
                        "end": p_end,
                        "strategy": p_strategy,
                        "signal_step": int(p_step),
                        "skip_factors": True,
                        "max_batches": 30,
                        "signal_batch_size": 10,
                    },
                )
                st.success("Pipeline 已在后台启动")
                st.rerun()
            except RuntimeError as e:
                st.error(str(e))

    with col_b:
        st.subheader("数据拉取")
        use_range = st.checkbox("指定日期区间", value=False, key="data_use_range")
        if use_range:
            d_start = st.text_input("开始", value=default_end[:4] + "0101", key="data_start")
            d_end = st.text_input("结束", value=default_end, key="data_end")
            data_params: dict[str, Any] = {"start": d_start, "end": d_end}
        else:
            days = st.number_input("回看自然日", min_value=1, value=30, key="data_days")
            data_params = {"days": int(days)}
        if st.button("开始拉取数据", disabled=running, key="btn_data"):
            try:
                start_job("update_data", data_params)
                st.success("数据拉取已在后台启动")
                st.rerun()
            except RuntimeError as e:
                st.error(str(e))

    st.divider()
    _render_job_progress_panel(default_start, default_end, default_strategy, default_step)

    st.subheader("最近日志")
    log_tail = tail_log()
    if log_tail:
        st.code(log_tail, language="text")
    else:
        st.caption("暂无 logs/app.log")


def page_data_quality() -> None:
    st.title("数据状态")
    st.caption("最近一次 update_data 入库结果（已脱敏）")

    report = load_latest_data_quality()
    if report is None:
        st.warning("暂无数据质量报告，请先运行：python -m jobs.update_data --days 30")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("报告文件", report.get("_report_name", "-"))
    modified = report.get("_modified_at")
    c2.metric(
        "更新时间",
        dt.datetime.fromtimestamp(modified).strftime("%Y-%m-%d %H:%M") if modified else "-",
    )
    c3.metric("数据区间", f"{report.get('start_date', '-')} ~ {report.get('end_date', '-')}")
    c4.metric(
        "行情成功/失败",
        f"{report.get('price_symbols_ok', 0)} / {report.get('price_symbols_failed', 0)}",
    )

    st.subheader("入库统计")
    s1, s2, s3 = st.columns(3)
    s1.metric("交易日历", report.get("calendar_rows_upserted", 0))
    s2.metric("股票代码", report.get("symbol_rows_upserted", 0))
    s3.metric("指数行情", report.get("index_rows_upserted", 0))

    settings = report.get("settings")
    if settings:
        st.subheader("运行配置（脱敏）")
        st.json(settings)

    failed = report.get("failed_examples") or {}
    if failed:
        st.subheader("失败样例（最多 10 条）")
        for sym, msg in list(failed.items())[:10]:
            st.markdown(f"**{sym}**")
            st.text(str(msg)[:200] + ("..." if len(str(msg)) > 200 else ""))


def main() -> None:
    db_ok, db_err = check_db()
    with st.sidebar:
        st.header("AkShare 量化")
        st.caption("报告可视化仪表盘")
        page = st.radio(
            "导航",
            [
                "今日待办",
                "首页",
                "数据驾驶舱",
                "持仓更新",
                "架构师错题本",
                "学区决策",
                "回测对比",
                "数据状态",
                "后台任务",
            ],
            label_visibility="collapsed",
        )
        st.divider()
        if db_ok:
            st.success("数据库已连接")
        else:
            st.error("数据库未连接")
            if db_err:
                st.caption(db_err[:120])
        st.caption("仅本地使用，请勿暴露到公网")

    if page == "今日待办":
        page_daily()
    elif page == "首页":
        page_home()
    elif page == "数据驾驶舱":
        page_market_cockpit()
    elif page == "持仓更新":
        page_portfolio()
    elif page == "架构师错题本":
        page_exam_notebook()
    elif page == "学区决策":
        page_school_district()
    elif page == "回测对比":
        page_backtest()
    elif page == "后台任务":
        page_background_jobs()
    else:
        page_data_quality()


if __name__ == "__main__":
    main()
