from __future__ import annotations

from typing import Any, Optional

import pandas as pd
import streamlit as st

from akq.dashboard.school_district import (
    FEASIBILITY_LABELS,
    TIER_LABELS,
    community_names,
    feasibility_detail,
    filter_schools,
    load_portfolio_summary,
    load_school_data,
    mortgage_monthly_payment,
    normalize_communities,
    official_school_search_url,
    school_ke_listing_url,
    school_lianjia_listing_url,
    settle_months_required,
    warning_label,
)

WARNING_COLORS = {
    "red": "🔴",
    "yellow": "🟡",
    "green": "🟢",
    "none": "⚪",
}


def _warn_cell(level: Optional[str]) -> str:
    icon = WARNING_COLORS.get(str(level or "none"), "⚪")
    return f"{icon} {warning_label(level)}"


def _render_listing_table(school: dict[str, Any]) -> None:
    communities = normalize_communities(school)
    if not communities:
        st.info("暂无小区数据。")
        return

    st.caption("参考价为手工维护或估算，实时挂牌请点击右侧链接查看。")

    listing_rows = []
    for c in communities:
        listing_rows.append(
            {
                "小区": c["name"],
                "参考最低价(万)": c.get("min_price_wan"),
                "参考单价(元/㎡)": c.get("price_per_sqm"),
                "典型面积(㎡)": c.get("area_sqm"),
                "价格来源": c.get("price_source", "—"),
                "数据来源": c.get("source_url"),
                "贝壳二手房": c.get("ke_url"),
                "链家小区": c.get("lianjia_url"),
            }
        )

    listing_df = pd.DataFrame(listing_rows)
    st.dataframe(
        listing_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "数据来源": st.column_config.LinkColumn("数据来源", display_text="查看出处"),
            "贝壳二手房": st.column_config.LinkColumn("贝壳二手房", display_text="查看挂牌"),
            "链家小区": st.column_config.LinkColumn("链家小区", display_text="查看小区"),
        },
    )

    l1, l2 = st.columns(2)
    with l1:
        st.link_button("贝壳：该校学区全部挂牌", school_ke_listing_url(school), use_container_width=True)
    with l2:
        st.link_button("链家：该校学区全部挂牌", school_lianjia_listing_url(school), use_container_width=True)


def _pick_school(filtered: list[dict[str, Any]], default_idx: int = 0) -> dict[str, Any]:
    if "school_district_pick" not in st.session_state:
        st.session_state.school_district_pick = filtered[default_idx]["id"] if filtered else None

    valid_ids = {s["id"] for s in filtered}
    if st.session_state.school_district_pick not in valid_ids and filtered:
        st.session_state.school_district_pick = filtered[0]["id"]

    return next(s for s in filtered if s["id"] == st.session_state.school_district_pick)


def page_school_district() -> None:
    data = load_school_data()
    meta = data.get("meta", {})
    schools: list[dict[str, Any]] = data.get("schools", [])

    st.title("学区决策")
    st.caption(
        f"目标：辅助 2029 年小学入学选房 · 数据更新 {meta.get('updated_at', '—')} · "
        f"{meta.get('disclaimer', '')}"
    )

    st.warning(
        "本页数据为民间参考 + 教育局预警摘要，**不能替代**「入学早知道」官方认定。"
        f" 请在 [{meta.get('official_portal_hint', '浙里办')}]({meta.get('official_portal', '#')}) 核验学区与预警。"
    )

    with st.expander("数据来源与更新说明", expanded=False):
        st.markdown(f"- 官方学区/预警：[浙江政务服务网 · 入学早知道]({meta.get('official_portal', '#')})")
        st.markdown(f"- 教育资讯：[杭州网教育频道]({meta.get('official_news', '#')})")
        st.markdown(f"- 更新节奏：{meta.get('update_schedule', '每年招生季更新')}")
        st.markdown(f"- 房价说明：{meta.get('price_note', '')}")
        st.markdown("**房价数据来源（参考价，非实时抓取）**")
        for ps in meta.get("price_sources", []):
            st.markdown(
                f"- [{ps.get('name', '—')}]({ps.get('url', '#')})：{ps.get('provides', '')}"
            )
        st.markdown("**综合引用**")
        for src in meta.get("sources", []):
            st.markdown(f"- {src}")

    st.divider()
    st.subheader("筛选条件")

    all_districts = sorted({s["district"] for s in schools})
    all_tiers = sorted({s["tier"] for s in schools})
    all_strategies = sorted({s["strategy_type"] for s in schools})

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        enrollment_year = st.number_input("目标入学年", min_value=2026, max_value=2035, value=2029)
    with c2:
        max_budget = st.selectbox(
            "最高总价（万）",
            ["不限", 150, 200, 250, 300, 400],
            index=0,
        )
    with c3:
        buffer_months = st.slider("落户缓冲（月）", min_value=0, max_value=24, value=12)
    with c4:
        only_feasible = st.checkbox("仅显示落户可行", value=False)

    c5, c6, c7 = st.columns(3)
    with c5:
        selected_districts = st.multiselect("区域", all_districts, default=all_districts)
    with c6:
        selected_tiers = st.multiselect("梯队", all_tiers, default=all_tiers)
    with c7:
        selected_strategies = st.multiselect("策略分型", all_strategies, default=all_strategies)

    st.divider()
    st.subheader("个人偏好（可选）")
    st.caption("补充约束后进一步缩小短名单；可在下方记录你的最终决定。")

    p1, p2, p3 = st.columns(3)
    with p1:
        accept_old_small = st.radio(
            "老破小接受度",
            ["可接受（总价优先）", "不接受（总价≥200万）"],
            index=0,
        )
    with p2:
        commute_pref = st.text_input("通勤圈（备注）", placeholder="如：城西 / 滨江 / 市中心")
    with p3:
        use_mortgage = st.radio("购房方式", ["贷款", "全款"], index=0)

    user_notes = st.text_area(
        "个人备注 / 短名单记录",
        placeholder="例：优先考虑学军求智、闻涛；2026 Q3 实地看房…",
        height=80,
    )

    budget_val: Optional[float] = None if max_budget == "不限" else float(max_budget)

    filtered = filter_schools(
        schools,
        districts=selected_districts or None,
        tiers=selected_tiers or None,
        max_budget_wan=budget_val,
        enrollment_year=int(enrollment_year),
        buffer_months=buffer_months,
        only_feasible=only_feasible,
        strategy_types=selected_strategies or None,
        accept_old_small=accept_old_small.startswith("可接受"),
    )

    st.divider()
    st.subheader(f"候选学校（{len(filtered)} 所）")

    if not filtered:
        st.info("无符合筛选条件的学校，请放宽预算或取消「仅显示落户可行」。")
        return

    rows = []
    for s in filtered:
        detail = s["_feasibility"]
        status = "✅ 可行" if detail["feasible"] else "⚠️ 偏紧"
        rows.append(
            {
                "状态": status,
                "学校": s["name"],
                "区域": s["district"],
                "梯队": TIER_LABELS.get(s["tier"], s["tier"]),
                "对口初中": s["junior_high"],
                "策略": s["strategy_type"],
                "2029判断": FEASIBILITY_LABELS.get(s.get("feasibility_2029", ""), "—"),
                "最低总价(万)": s.get("min_price_wan"),
                "落户需(月)": settle_months_required(s),
                "距入学(月)": detail["available_months"],
                "余量(月)": detail["margin_months"],
                "2027预警": _warn_cell(s.get("warning_2027")),
                "代表小区": "、".join(community_names(s)[:3]),
            }
        )

    df = pd.DataFrame(rows)
    st.caption("👇 点击表格中的学校行，下方将展示该学区房源列表")
    pick_event = st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="school_district_table",
    )

    if pick_event.selection.rows:
        picked_idx = pick_event.selection.rows[0]
        if 0 <= picked_idx < len(filtered):
            st.session_state.school_district_pick = filtered[picked_idx]["id"]

    selected = _pick_school(filtered)

    school_id_by_name = {s["name"]: s["id"] for s in filtered}
    name_options = list(school_id_by_name.keys())
    current_name = selected["name"]
    picked_name = st.selectbox(
        "选择学校查看学区房",
        name_options,
        index=name_options.index(current_name) if current_name in name_options else 0,
        key="school_district_select",
    )
    if school_id_by_name.get(picked_name) != st.session_state.school_district_pick:
        st.session_state.school_district_pick = school_id_by_name[picked_name]
        selected = _pick_school(filtered)

    st.divider()
    st.subheader(f"学区房列表 · {selected['name']}")
    _render_listing_table(selected)

    st.divider()
    st.subheader("学校详情")
    detail = selected["_feasibility"]

    d1, d2, d3, d4 = st.columns(4)
    d1.metric("最低总价", f"{selected.get('min_price_wan', '—')} 万")
    d2.metric("落户需", f"{detail['required_months']} 月 + 缓冲 {detail['buffer_months']} 月")
    d3.metric("距入学", f"{detail['available_months']} 月")
    d4.metric("可行性", "可行" if detail["feasible"] else "偏紧")

    w1, w2, w3 = st.columns(3)
    w1.markdown(f"**2025 预警** {_warn_cell(selected.get('warning_2025'))}")
    w2.markdown(f"**2026 预警** {_warn_cell(selected.get('warning_2026'))}")
    w3.markdown(f"**2027 预警** {_warn_cell(selected.get('warning_2027'))}")

    st.markdown(f"**说明**：{selected.get('notes', '—')}")

    if selected.get("latest_settle_date"):
        st.caption(
            f"参考：{selected['reference_enrollment_year']} 年一表生最晚落户 "
            f"{selected['latest_settle_date']}"
        )

    st.link_button(
        "在入学早知道核验（浙江政务服务网）",
        official_school_search_url(selected["name"], meta),
    )

    st.divider()
    st.subheader("购房测算")

    price = st.number_input(
        "意向总价（万）",
        min_value=50.0,
        max_value=2000.0,
        value=float(selected.get("min_price_wan") or 200),
        step=10.0,
    )
    m1, m2, m3 = st.columns(3)
    with m1:
        down_pct = st.slider("首付比例", min_value=0.2, max_value=0.8, value=0.30, step=0.05)
    with m2:
        loan_years = st.selectbox("贷款年限", [20, 25, 30], index=2)
    with m3:
        annual_rate = st.number_input("年利率", min_value=0.01, max_value=0.08, value=0.035, step=0.005)

    if use_mortgage == "全款":
        st.info(f"全款需 **{price:.0f} 万**")
    else:
        calc = mortgage_monthly_payment(price, down_pct, annual_rate, loan_years)
        f1, f2, f3 = st.columns(3)
        f1.metric("首付", f"{calc['down_payment_wan']:.1f} 万")
        f2.metric("贷款", f"{calc['loan_wan']:.1f} 万")
        f3.metric("月供（等额本息）", f"{calc['monthly_payment']:,.0f} 元")

    portfolio = load_portfolio_summary()
    if portfolio:
        st.caption("投资账户现金（只读参考，与购房预算分开核算）")
        cash = portfolio.get("total_cash", 0)
        breakdown = portfolio.get("cash_breakdown") or {}
        c1, c2, c3 = st.columns(3)
        c1.metric("账户现金合计", f"{cash:,.0f} 元")
        c2.metric("券商可用", f"{breakdown.get('brokerage_available', 0):,.0f} 元")
        c3.metric("账外现金", f"{breakdown.get('external_cash', 0):,.0f} 元")
        if use_mortgage == "贷款":
            need_down = price * down_pct * 10000
            gap = need_down - cash
            if gap > 0:
                st.warning(f"按当前总价与首付比例，还需额外资金约 **{gap:,.0f} 元**（不含税费中介）。")
            else:
                st.success(f"账户现金可覆盖首付（余约 {abs(gap):,.0f} 元，未计税费）。")

    if commute_pref or user_notes:
        st.divider()
        st.subheader("你的偏好记录")
        if commute_pref:
            st.markdown(f"- **通勤圈**：{commute_pref}")
        if user_notes:
            st.markdown(f"- **备注**：{user_notes}")

    st.divider()
    st.subheader("2029 友好短名单（系统推荐）")
    shortlist = [s for s in filtered if s.get("feasibility_2029") == "high"][:5]
    if shortlist:
        for i, s in enumerate(shortlist, 1):
            d = s["_feasibility"]
            st.markdown(
                f"{i}. **{s['name']}**（{s['district']}）— "
                f"{s['junior_high']} · 约 {s.get('min_price_wan')} 万起 · "
                f"余量 {d['margin_months']} 月"
            )
    else:
        st.caption("请放宽筛选条件以生成推荐短名单。")

    with st.expander("执行时间轴（2029 入学）"):
        st.markdown(
            """
| 时间 | 动作 |
|------|------|
| 2026 Q2–Q3 | 完成短名单 + 实地看房 + 确认当年预警 |
| 2026 Q4–2027 Q1 | 落定购房落户（留足 2.5 年+ 缓冲） |
| 2028 Q2 | 复查新三年预警；确认三户一致 |
| 2029 Q2 | 浙里办幼升小报名 |
            """
        )
