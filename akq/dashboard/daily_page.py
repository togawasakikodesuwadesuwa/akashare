"""今日待办：减肥 / 股票 / 软考收在一页。"""

from __future__ import annotations

import datetime as dt
from copy import deepcopy
from typing import Any

import pandas as pd
import streamlit as st

from akq.notify.ruankao import load_user_config, set_user_flags
from akq.planner.schedule import (
    SLOT_LABELS,
    SLOT_ORDER,
    TRACK_LABELS,
    DayPlan,
    Task,
    build_day,
    progress,
    visible_tasks,
    week_preview,
)
from akq.planner.store import (
    day_done,
    load_log,
    once_done,
    recent_weight_avg,
    save_log,
    set_task,
    sync_log_to_server,
    upsert_weight,
)
from akq.portfolio.profile import running_on_server


def _ensure_log() -> dict[str, Any]:
    if "daily_log" not in st.session_state:
        st.session_state.daily_log = load_log()
    return st.session_state.daily_log


def _persist(data: dict[str, Any]) -> dict[str, Any]:
    saved = save_log(data)
    st.session_state.daily_log = deepcopy(saved)
    return saved


def _on_toggle(day_iso: str, task_id: str, once: bool) -> None:
    key = f"daily_chk_{day_iso}_{task_id}"
    checked = bool(st.session_state.get(key))
    updated = set_task(
        _ensure_log(),
        day_iso=day_iso,
        task_id=task_id,
        checked=checked,
        once=once,
    )
    _persist(updated)


def _task_checked(task: Task, log: dict[str, Any], day_iso: str) -> bool:
    if task.once:
        return task.id in once_done(log)
    return task.id in day_done(log, day_iso)


def _render_task(task: Task, log: dict[str, Any], day_iso: str) -> None:
    key = f"daily_chk_{day_iso}_{task.id}"
    if key not in st.session_state:
        st.session_state[key] = _task_checked(task, log, day_iso)
    left, right = st.columns([6, 1])
    with left:
        st.checkbox(
            task.title,
            key=key,
            on_change=_on_toggle,
            args=(day_iso, task.id, task.once),
        )
        bits = []
        if task.duration:
            bits.append(task.duration)
        if task.detail:
            bits.append(task.detail)
        if bits:
            st.caption(" · ".join(bits))
    with right:
        st.caption(TRACK_LABELS.get(task.track, task.track))


def _headline(plan: DayPlan, log: dict[str, Any]) -> None:
    done_n, total = progress(plan, log)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("今日完成", f"{done_n}/{total}" if total else "—")
    if plan.fat_day_no:
        avg = recent_weight_avg(log)
        last = (log.get("weight_logs") or [])[-1] if log.get("weight_logs") else None
        last_s = f"{last['jin']:g} 斤" if last else "未称"
        extra = f" · 7日均 {avg:g}" if avg is not None else ""
        c2.metric("减肥", f"第 {plan.fat_day_no} 天", delta=f"{last_s}{extra}")
    else:
        c2.metric("减肥", "明天早餐开始")
    c3.metric("股票", "交易日" if plan.trading else "休市")
    left = plan.exam_days_left
    if left > 0:
        c4.metric("距软考", f"{left} 天")
    elif left == 0:
        c4.metric("距软考", "今天开考")
    else:
        c4.metric("距软考", "考试窗口中")
    if total:
        st.progress(min(1.0, done_n / total), text=f"勾选 {done_n} / {total}")


_FAT_SHORT = {
    "fat-weigh": "称重",
    "fat-breakfast": "早餐",
    "fat-lunch": "午饭",
    "fat-dinner": "晚饭",
    "fat-walk": "走路",
    "fat-mint": "记账",
    "fat-strength": "力量",
    "fat-waist": "腰围",
    "once-sleep-observe": "观察打鼾",
    "once-sleep-booking": "预约睡眠",
}


def _week_table(plans: list[DayPlan], log: dict[str, Any], today: dt.date) -> pd.DataFrame:
    rows = []
    for p in plans:
        vis = visible_tasks(p, log)
        done_n, total = progress(p, log)
        fat = "、".join(_FAT_SHORT.get(t.id, t.title[:8]) for t in vis if t.track == "fat") or "—"
        stock = "交易日三节点" if p.trading else "休市"
        exam = p.exam.subject if p.exam else "—"
        rows.append(
            {
                " ": "今天" if p.day == today else "",
                "日期": f"{p.day.month}/{p.day.day} 周{p.weekday_cn}",
                "完成": f"{done_n}/{total}" if total else "—",
                "减肥": fat,
                "股票": stock,
                "软考": exam,
            }
        )
    return pd.DataFrame(rows)


def page_daily() -> None:
    st.title("今日待办")
    st.caption("减肥 · 股票 · 软考收在一页。勾选即时写入 data/daily-log.json，不必另开三份计划。")

    log = _ensure_log()
    today = dt.date.today()
    picked = st.date_input("查看日期", value=today, key="daily_date")
    if isinstance(picked, tuple):
        picked = picked[0] if picked else today
    day: dt.date = picked  # type: ignore[assignment]
    day_iso = day.isoformat()

    cfg = load_user_config()
    plan = build_day(day, log=log, ruankao_cfg=cfg)
    vis = visible_tasks(plan, log)

    _headline(plan, log)

    if any(t.id == "exam-pay" for t in vis):
        st.warning(
            "浙江报名窗口很短：你已填报，审核通过后立刻缴费。"
            "缴完点下面按钮，这条就不会每天再跳出来。"
        )
        if st.button("我已缴费", key="daily_mark_paid"):
            set_user_flags(paid=True)
            st.success("已把 ruankao-reminder.json 的 paid 设为 true")
            st.rerun()

    if not vis:
        st.success("这一天没有待办。")
    else:
        grouped: dict[str, list[Task]] = {s: [] for s in SLOT_ORDER}
        for t in vis:
            grouped.setdefault(t.slot, []).append(t)
        for slot in SLOT_ORDER:
            items = grouped.get(slot) or []
            if not items:
                continue
            st.subheader(SLOT_LABELS.get(slot, slot))
            for t in items:
                _render_task(t, log, day_iso)

        done_n, total = progress(plan, log)
        if total and done_n == total:
            st.success("今天这几件都勾完了。")

    st.divider()
    st.subheader("记下体重")
    last_rows = list(log.get("weight_logs") or [])
    last_jin = float(last_rows[-1]["jin"]) if last_rows else 150.0
    last_waist = 0.0
    for row in reversed(last_rows):
        if row.get("waist_cm"):
            last_waist = float(row["waist_cm"])
            break
    with st.form("daily_weight"):
        w1, w2 = st.columns(2)
        jin = w1.number_input("体重（斤）", min_value=80.0, max_value=250.0, value=last_jin, step=0.2)
        waist = w2.number_input(
            "腰围 cm（0 表示不记）",
            min_value=0.0,
            max_value=150.0,
            value=last_waist,
            step=0.5,
        )
        if st.form_submit_button("保存体重", type="primary"):
            updated = upsert_weight(
                _ensure_log(),
                day_iso=day_iso,
                jin=float(jin),
                waist_cm=float(waist) if float(waist) > 0 else None,
            )
            _persist(updated)
            st.success(f"已记 {day_iso} · {float(jin):g} 斤")
            st.rerun()

    if last_rows:
        chart = pd.DataFrame(last_rows)
        chart = chart.set_index("date")[["jin"]].rename(columns={"jin": "体重（斤）"})
        st.line_chart(chart)
        st.caption("来源：本页体重记录 · 看 7 日均线，单日波动当噪声")

    with st.expander("未来 7 天预览", expanded=False):
        preview = week_preview(day, log=log, ruankao_cfg=cfg, days=7)
        st.dataframe(_week_table(preview, log, today), use_container_width=True, hide_index=True)

    st.caption("错题记到侧栏「架构师错题本」；成交记到「持仓更新」。")

    on_server = running_on_server()
    if on_server:
        st.info("当前在服务器运行：勾选和体重已写入 /opt/akq/data/daily-log.json。")
        return
    b1, b2 = st.columns(2)
    with b1:
        if st.button("从文件重新加载", key="daily_reload"):
            st.session_state.daily_log = load_log()
            st.rerun()
    with b2:
        if st.button("同步到服务器", key="daily_sync_now"):
            ok, msg = sync_log_to_server()
            if ok:
                st.success(msg)
            else:
                st.error(msg)
