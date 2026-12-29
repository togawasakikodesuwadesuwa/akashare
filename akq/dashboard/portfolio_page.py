from __future__ import annotations

from copy import deepcopy
from typing import Any, Optional

import pandas as pd
import streamlit as st

from akq.notify.move_alerts import (
    reset_move_alert_state,
    reset_remote_move_alert_state,
)
from akq.portfolio.profile import (
    DEFAULT_STALE_DAYS,
    XINGYE_ID,
    apply_trade_to_holding,
    infer_shares,
    load_profile,
    portfolio_age_days,
    portfolio_is_stale,
    recompute_summary,
    running_on_server,
    save_profile,
    sync_profile_to_server,
)


def _account_by_id(profile: dict[str, Any], acc_id: str) -> Optional[dict[str, Any]]:
    for acc in profile.get("accounts") or []:
        if acc.get("id") == acc_id:
            return acc
    return None


def _holding_label(h: dict[str, Any]) -> str:
    name = str(h.get("name") or "")
    sym = h.get("symbol")
    sh = infer_shares(h)
    base = f"{name} ({str(sym).zfill(6)})" if sym else (name or "(未命名)")
    if sh is not None:
        return f"{base} · {sh:g}股"
    return base


def _apply_quick_trade(
    profile: dict[str, Any],
    *,
    account_id: str,
    mode: str,
    holding_idx: Optional[int],
    new_name: str,
    new_symbol: str,
    new_type: str,
    price: float,
    qty: float,
    cash_delta: float,
) -> dict[str, Any]:
    data = deepcopy(profile)
    acc = _account_by_id(data, account_id)
    if acc is None:
        raise ValueError(f"找不到账户 {account_id}")
    holdings: list[dict[str, Any]] = list(acc.get("holdings") or [])

    if holding_idx is None:
        if mode == "sell":
            raise ValueError("减持须选择已有持仓")
        if not new_name.strip():
            raise ValueError("新增持仓需要名称")
        h: dict[str, Any] = {
            "name": new_name.strip(),
            "type": new_type or "stock",
            "market_value": 0.0,
            "shares": 0,
        }
        if new_symbol.strip():
            h["symbol"] = new_symbol.strip().zfill(6)
        holdings.append(h)
        holding_idx = len(holdings) - 1

    if holding_idx < 0 or holding_idx >= len(holdings):
        raise ValueError("持仓索引无效")

    updated = apply_trade_to_holding(
        holdings[holding_idx], mode=mode, price=price, qty=qty
    )
    if updated is None:
        holdings.pop(holding_idx)
    else:
        holdings[holding_idx] = updated
    acc["holdings"] = holdings

    if account_id == XINGYE_ID:
        acc["available_cash"] = round(float(acc.get("available_cash") or 0) + cash_delta, 2)
    elif cash_delta != 0:
        data["external_cash"] = round(float(data.get("external_cash") or 0) + cash_delta, 2)

    return recompute_summary(data)


def _df_from_holdings(holdings: list[dict[str, Any]], *, with_symbol: bool) -> pd.DataFrame:
    rows = []
    for h in holdings:
        sh = infer_shares(h)
        row = {
            "名称": h.get("name") or "",
            "类型": h.get("type") or "",
            "股数": float(sh) if sh is not None else None,
            "市值": float(h.get("market_value") or 0),
            "现价": float(h["price"]) if h.get("price") is not None else None,
            "成本": float(h["cost"]) if h.get("cost") is not None else None,
            "持有盈亏": float(h["holding_pnl"]) if h.get("holding_pnl") is not None else None,
            "盈亏%": float(h["holding_pnl_pct"]) if h.get("holding_pnl_pct") is not None else None,
        }
        if with_symbol:
            row["代码"] = str(h["symbol"]).zfill(6) if h.get("symbol") else ""
        rows.append(row)
    cols = (["代码"] if with_symbol else []) + [
        "名称",
        "类型",
        "股数",
        "市值",
        "现价",
        "成本",
        "持有盈亏",
        "盈亏%",
    ]
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows)[cols]


def _holdings_from_df(df: pd.DataFrame, *, with_symbol: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        name = str(r.get("名称") or "").strip()
        if not name:
            continue
        h: dict[str, Any] = {
            "name": name,
            "type": str(r.get("类型") or "stock").strip() or "stock",
            "market_value": float(r.get("市值") or 0),
        }
        if with_symbol:
            sym = str(r.get("代码") or "").strip()
            if sym:
                h["symbol"] = sym.zfill(6)
        for src, dst in [
            ("股数", "shares"),
            ("现价", "price"),
            ("成本", "cost"),
            ("持有盈亏", "holding_pnl"),
            ("盈亏%", "holding_pnl_pct"),
        ]:
            v = r.get(src)
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                try:
                    h[dst] = float(v)
                except (TypeError, ValueError):
                    pass
        out.append(h)
    return out


def page_portfolio() -> None:
    st.title("持仓更新")
    st.caption("交易后在此更新实盘快照；保存可同步到服务器，供盘中告警与差额推送使用。")

    try:
        profile = load_profile()
    except Exception as e:
        st.error(f"无法读取持仓：{e}")
        return

    if "portfolio_draft" not in st.session_state:
        st.session_state.portfolio_draft = recompute_summary(deepcopy(profile))

    draft: dict[str, Any] = st.session_state.portfolio_draft
    age = portfolio_age_days(draft)
    stale = portfolio_is_stale(draft, stale_days=DEFAULT_STALE_DAYS)
    summary = draft.get("summary") or {}

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("总资产", f"{float(summary.get('total_assets') or 0):,.0f}")
    xingye = _account_by_id(draft, XINGYE_ID) or {}
    c2.metric("兴业可用现金", f"{float(xingye.get('available_cash') or 0):,.0f}")
    c3.metric("账外现金", f"{float(draft.get('external_cash') or 0):,.0f}")
    updated = draft.get("updated_at") or "—"
    if stale:
        c4.error(f"更新于 {updated}" + (f"（{age} 天前）" if age is not None else ""))
    else:
        c4.success(f"更新于 {updated}" + (f"（{age} 天前）" if age is not None else ""))

    st.divider()
    st.subheader("快捷记账")
    accounts = draft.get("accounts") or []
    acc_labels = {a.get("id"): a.get("name") or a.get("id") for a in accounts}
    acc_ids = [a.get("id") for a in accounts if a.get("id")]

    qc1, qc2 = st.columns(2)
    with qc1:
        acc_id = st.selectbox(
            "账户",
            acc_ids,
            format_func=lambda i: str(acc_labels.get(i, i)),
            key="pf_quick_acc",
        )
    acc = _account_by_id(draft, str(acc_id)) or {}
    holdings = list(acc.get("holdings") or [])
    hold_options = ["（新增持仓）"] + [_holding_label(h) for h in holdings]
    with qc2:
        hold_sel = st.selectbox("标的", hold_options, key="pf_quick_hold")

    mode = st.radio(
        "操作",
        ["buy", "sell", "set_mv"],
        horizontal=True,
        format_func=lambda m: {
            "buy": "买入/加仓",
            "sell": "卖出/减仓",
            "set_mv": "设定股数/市值",
        }[m],
        key="pf_quick_mode",
    )

    is_new = hold_sel == "（新增持仓）"
    n1, n2, n3, n4 = st.columns(4)
    with n1:
        price = st.number_input("成交价", min_value=0.0, value=0.0, step=0.01, key="pf_price")
    with n2:
        if mode == "set_mv" and price <= 0:
            qty_label = "目标市值"
        else:
            qty_label = "数量（股/份）"
        qty = st.number_input(qty_label, min_value=0.0, value=0.0, step=100.0, key="pf_qty")
    with n3:
        default_cash = 0.0
        if mode == "buy" and price > 0 and qty > 0:
            default_cash = -round(price * qty, 2)
        elif mode == "sell" and price > 0 and qty > 0:
            default_cash = round(price * qty, 2)
        cash_delta = st.number_input(
            "现金变动（买入多为负）",
            value=float(default_cash),
            step=100.0,
            key="pf_cash_delta",
            help="兴业账户改 available_cash；基金平台改账外现金。买入会加权平均成本。",
        )
    with n4:
        new_name = st.text_input("新名称", value="", key="pf_new_name", disabled=not is_new)
        new_symbol = st.text_input("新代码", value="", key="pf_new_symbol", disabled=not is_new)
        new_type = st.selectbox(
            "类型",
            ["stock", "etf", "fund"],
            key="pf_new_type",
            disabled=not is_new,
        )

    if st.button("应用到草稿", type="primary", key="pf_apply_quick"):
        try:
            idx = None if is_new else hold_options.index(hold_sel) - 1
            st.session_state.portfolio_draft = _apply_quick_trade(
                draft,
                account_id=str(acc_id),
                mode=str(mode),
                holding_idx=idx,
                new_name=new_name,
                new_symbol=new_symbol,
                new_type=str(new_type),
                price=float(price),
                qty=float(qty),
                cash_delta=float(cash_delta),
            )
            st.success("已应用到草稿（股数/成本/盈亏已重算），请检查后保存。")
            st.rerun()
        except Exception as e:
            st.error(str(e))

    st.divider()
    st.subheader("明细编辑")
    st.caption("有股数+现价时，保存会按股数×现价重算市值与浮盈亏。")

    cash_cols = st.columns(2)
    with cash_cols[0]:
        xy_cash = st.number_input(
            "兴业可用现金",
            min_value=0.0,
            value=float(xingye.get("available_cash") or 0),
            step=100.0,
            key="pf_xy_cash",
        )
    with cash_cols[1]:
        ext_cash = st.number_input(
            "账外现金",
            min_value=0.0,
            value=float(draft.get("external_cash") or 0),
            step=100.0,
            key="pf_ext_cash",
        )

    st.markdown("**兴业证券持仓**")
    xy_df = _df_from_holdings(list(xingye.get("holdings") or []), with_symbol=True)
    edited_xy = st.data_editor(
        xy_df,
        num_rows="dynamic",
        use_container_width=True,
        key="pf_xy_editor",
        column_config={
            "股数": st.column_config.NumberColumn(format="%.0f"),
            "市值": st.column_config.NumberColumn(format="%.2f"),
            "现价": st.column_config.NumberColumn(format="%.3f"),
            "成本": st.column_config.NumberColumn(format="%.3f"),
        },
    )

    fund = None
    for a in accounts:
        if a.get("id") == "fund_platform":
            fund = a
            break
    st.markdown("**基金平台持仓**")
    fund_df = _df_from_holdings(list((fund or {}).get("holdings") or []), with_symbol=False)
    edited_fund = st.data_editor(
        fund_df,
        num_rows="dynamic",
        use_container_width=True,
        key="pf_fund_editor",
        column_config={
            "股数": st.column_config.NumberColumn(format="%.2f"),
            "市值": st.column_config.NumberColumn(format="%.2f"),
        },
    )

    on_server = running_on_server()
    if on_server:
        st.info("当前在服务器运行：保存后盘中告警与差额推送会立即读到新持仓，无需再 scp。")
        sync = False
    else:
        sync = st.checkbox(
            "保存后同步到服务器（scp → akq:/opt/akq）",
            value=True,
            key="pf_sync",
        )

    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("从文件重新加载", key="pf_reload"):
            st.session_state.portfolio_draft = recompute_summary(deepcopy(load_profile()))
            st.rerun()
    with b2:
        save_label = "保存持仓" if on_server else "保存到本地"
        save_clicked = st.button(save_label, type="primary", key="pf_save")
    with b3:
        if not on_server and st.button("仅同步当前文件到服务器", key="pf_sync_only"):
            ok, msg = sync_profile_to_server()
            if ok:
                st.success(msg)
                reset_move_alert_state()
                ok2, msg2 = reset_remote_move_alert_state()
                if ok2:
                    st.success(msg2)
                else:
                    st.error(msg2)
            else:
                st.error(msg)

    if save_clicked:
        try:
            new_draft = deepcopy(draft)
            xy_acc = _account_by_id(new_draft, XINGYE_ID)
            if xy_acc is not None:
                xy_acc["available_cash"] = float(xy_cash)
                xy_acc["holdings"] = _holdings_from_df(edited_xy, with_symbol=True)
            fund_acc = _account_by_id(new_draft, "fund_platform")
            if fund_acc is not None:
                fund_acc["holdings"] = _holdings_from_df(edited_fund, with_symbol=False)
            new_draft["external_cash"] = float(ext_cash)

            saved = save_profile(new_draft)
            st.session_state.portfolio_draft = deepcopy(saved)
            where = "服务器" if on_server else "本地"
            st.success(f"已保存到{where}，updated_at={saved.get('updated_at')}")

            # 保存后重置异动边沿状态，避免「推过一次就一直哑火」
            reset_move_alert_state()
            st.info("已重置持仓异动提醒状态（下一轮触及阈值会重新推送）")

            if sync and not on_server:
                ok, msg = sync_profile_to_server()
                if ok:
                    st.success(msg)
                    ok2, msg2 = reset_remote_move_alert_state()
                    if ok2:
                        st.success(msg2)
                    else:
                        st.error(msg2)
                else:
                    st.error(msg)
        except Exception as e:
            st.error(f"保存失败：{e}")
