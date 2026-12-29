from __future__ import annotations

from copy import deepcopy
from typing import Any

import pandas as pd
import streamlit as st

from akq.exam.notebook import (
    STATUSES,
    SUBJECTS,
    add_item,
    counts,
    load_notebook,
    new_item,
    replace_items,
    save_notebook,
    sync_notebook_to_server,
)
from akq.portfolio.profile import running_on_server


def _items_to_df(items: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for it in items:
        rows.append(
            {
                "id": it.get("id") or "",
                "科目": it.get("subject") or "综合",
                "来源": it.get("source") or "",
                "题号": it.get("question_no") or "",
                "考点": it.get("topic") or "",
                "一句话原因": it.get("reason") or "",
                "状态": it.get("status") or "未掌握",
                "备注": it.get("note") or "",
                "created_at": it.get("created_at") or "",
            }
        )
    cols = ["id", "科目", "来源", "题号", "考点", "一句话原因", "状态", "备注", "created_at"]
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows)[cols]


def _df_to_items(df: pd.DataFrame) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        items.append(
            {
                "id": str(r.get("id") or ""),
                "subject": str(r.get("科目") or "综合"),
                "source": str(r.get("来源") or ""),
                "question_no": str(r.get("题号") or ""),
                "topic": str(r.get("考点") or ""),
                "reason": str(r.get("一句话原因") or ""),
                "status": str(r.get("状态") or "未掌握"),
                "note": str(r.get("备注") or ""),
                "created_at": str(r.get("created_at") or ""),
            }
        )
    return items


def page_exam_notebook() -> None:
    st.title("架构师错题本")
    st.caption(
        "系统架构设计师过线用。核心三列：题号 / 考点 / 一句话原因。"
        "保存在 data/exam-error-notebook.json（不进 git）。"
    )

    if "exam_notebook_draft" not in st.session_state:
        st.session_state.exam_notebook_draft = load_notebook()

    draft: dict[str, Any] = st.session_state.exam_notebook_draft
    stats = counts(draft)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("合计", stats["合计"])
    c2.metric("未掌握", stats["未掌握"])
    c3.metric("复习中", stats["复习中"])
    c4.metric("已会", stats["已会"])
    if draft.get("updated_at"):
        st.caption(f"上次保存 {draft['updated_at']}")

    st.subheader("记一条")
    with st.form("exam_nb_add", clear_on_submit=True):
        r1, r2, r3 = st.columns([1, 1, 1])
        subject = r1.selectbox("科目", list(SUBJECTS), index=0)
        source = r2.text_input("来源", placeholder="套1 / 2026上半年")
        question_no = r3.text_input("题号", placeholder="12")
        topic = st.text_input("考点", placeholder="质量属性 / 架构风格 / …")
        reason = st.text_input("一句话原因", placeholder="把可用性和可靠性混了")
        submitted = st.form_submit_button("记入错题本", type="primary")
    if submitted:
        try:
            item = new_item(
                question_no=question_no,
                topic=topic,
                reason=reason,
                subject=str(subject),
                source=source,
            )
            st.session_state.exam_notebook_draft = add_item(draft, item)
            st.success(f"已记下 {item['subject']} 第 {item['question_no']} 题")
            st.rerun()
        except ValueError as e:
            st.error(str(e))

    st.subheader("错题列表")
    items = list(draft.get("items") or [])
    f1, f2 = st.columns(2)
    with f1:
        f_subj = st.multiselect("筛科目", list(SUBJECTS), default=list(SUBJECTS))
    with f2:
        f_stat = st.multiselect("筛状态", list(STATUSES), default=list(STATUSES))
    visible = [
        it
        for it in items
        if (it.get("subject") in f_subj and it.get("status") in f_stat)
    ]
    edited = st.data_editor(
        _items_to_df(visible),
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key="exam_nb_editor",
        column_config={
            "id": st.column_config.TextColumn("id", disabled=True, width="small"),
            "科目": st.column_config.SelectboxColumn("科目", options=list(SUBJECTS)),
            "状态": st.column_config.SelectboxColumn("状态", options=list(STATUSES)),
            "created_at": st.column_config.TextColumn("记下时间", disabled=True),
        },
    )

    on_server = running_on_server()
    if on_server:
        st.info("当前在服务器运行：保存即写入 /opt/akq/data，刷新仪表盘即可看到。")
        sync = False
    else:
        sync = st.checkbox(
            "保存后同步到服务器（scp → akq:/opt/akq）",
            value=True,
            key="exam_nb_sync",
        )

    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("从文件重新加载", key="exam_nb_reload"):
            st.session_state.exam_notebook_draft = load_notebook()
            st.rerun()
    with b2:
        save_label = "保存错题本" if on_server else "保存到本地"
        save_clicked = st.button(save_label, type="primary", key="exam_nb_save")
    with b3:
        if not on_server and st.button("仅同步当前文件到服务器", key="exam_nb_sync_only"):
            ok, msg = sync_notebook_to_server()
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    if save_clicked:
        try:
            visible_ids = {str(it.get("id") or "") for it in visible}
            kept = [it for it in items if str(it.get("id") or "") not in visible_ids]
            new_draft = replace_items(deepcopy(draft), kept + _df_to_items(edited))
            saved = save_notebook(new_draft)
            st.session_state.exam_notebook_draft = deepcopy(saved)
            st.success(f"已保存 {len(saved['items'])} 条")
            if sync and not on_server:
                ok, msg = sync_notebook_to_server()
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)
            st.rerun()
        except ValueError as e:
            st.error(str(e))
