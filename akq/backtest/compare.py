from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from akq.backtest.engine import run_backtest
from akq.backtest.metrics import benchmark_csi300_nav, benchmark_index_nav, compute_metrics
from akq.backtest.research_eval import (
    EVAL_INIT_CASH,
    relative_metrics,
    satellite_fill_stats,
)
from akq.backtest.timing_backtest import run_timing_comparison
from akq.config import get_settings
from akq.db.engine import get_engine
from akq.db.read_sql import read_sql as db_read_sql
from akq.db.schema import dim_calendar
from akq.signals.indices import index_display_label
from akq.signals.strategies import STRATEGIES, resolve_core_index

log = logging.getLogger("akq.backtest.compare")


def _open_trade_dates(start: str, end: str) -> list[str]:
    engine = get_engine()
    d0 = dt.datetime.strptime(start, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end, "%Y%m%d").date()
    q = f"""
    SELECT trade_date FROM {dim_calendar.name}
    WHERE is_open = 1 AND trade_date >= :d0 AND trade_date <= :d1
    ORDER BY trade_date
    """
    df = db_read_sql(q, engine, params={"d0": d0, "d1": d1})
    if df.empty:
        return []
    return [pd.to_datetime(x).strftime("%Y%m%d") for x in df["trade_date"]]


def generate_signals_for_range(
    start_date: str,
    end_date: str,
    strategy_ids: Iterable[str],
    step: int = 5,
    batch_size: int = 20,
    init_cash: Optional[float] = None,
    force_regen: bool = False,
) -> None:
    """
    为回测区间批量生成信号。step=5 表示每 5 个交易日调仓一次（加速回测）。
    仅补缺失日，带重试与分批 checkpoint。
    """
    from akq.backtest.signal_batch import pick_signal_dates, purge_strategy_signals, run_signal_batch
    from akq.config import get_settings

    dates = _open_trade_dates(start_date, end_date)
    if not dates:
        raise RuntimeError("交易日历为空，请先 update_data。")

    pick_dates = pick_signal_dates(start_date, end_date, step)
    s = get_settings()
    sig_cash = init_cash if init_cash is not None and init_cash != s.init_cash else None

    for sid in strategy_ids:
        if force_regen:
            purge_strategy_signals(sid, start_date, end_date)
        log.info("批量生成信号 strategy=%s，调仓日 %s 个", sid, len(pick_dates))
        while True:
            result = run_signal_batch(
                start=start_date,
                end=end_date,
                strategy_id=sid,
                signal_step=step,
                batch_size=batch_size,
                check_news=False,
                init_cash=sig_cash,
            )
            if result.get("remaining_count", 0) <= 0:
                break
            log.info("  策略 %s 剩余 %s 天，继续下一批", sid, result["remaining_count"])


def run_comparison(
    start_date: str,
    end_date: str,
    strategy_ids: Optional[Iterable[str]] = None,
    generate_signals: bool = True,
    signal_step: int = 5,
    init_cash: Optional[float] = None,
    force_regen: bool = False,
) -> str:
    """
    对比多策略与沪深300 / 同核心买入持有，输出 reports/backtest_compare_*.json 与 .md。
    指标含：绝对年化、相对 HS300、相对同核心 BH、平均仓位、卫星填充率。
    """
    Path("reports").mkdir(parents=True, exist_ok=True)
    ids = list(strategy_ids or ["v5", "v6"])
    s = get_settings()
    cash = float(init_cash if init_cash is not None else s.init_cash)

    if generate_signals:
        generate_signals_for_range(
            start_date,
            end_date,
            ids,
            step=signal_step,
            init_cash=cash,
            force_regen=force_regen,
        )

    bench = benchmark_csi300_nav(start_date, end_date, init_cash=cash)
    bench_metrics = compute_metrics(bench, label="沪深300买入持有")
    bench_metrics["strategy_id"] = "benchmark"

    core_bh_cache: dict[str, dict] = {}

    def _core_bh_metrics(core_idx: str) -> Optional[dict]:
        if core_idx in core_bh_cache:
            return core_bh_cache[core_idx]
        try:
            nav = benchmark_index_nav(start_date, end_date, core_idx, init_cash=cash)
            m = compute_metrics(nav, label=f"{index_display_label(core_idx)}买入持有")
            m["strategy_id"] = f"core_bh_{core_idx}"
            m["core_index"] = core_idx
            core_bh_cache[core_idx] = m
            return m
        except Exception as e:
            log.warning("同核心买入持有失败 %s: %s", core_idx, e)
            core_bh_cache[core_idx] = {"error": str(e)}
            return None

    results: list[dict] = []
    nav_paths: dict[str, str] = {}

    for sid in ids:
        bt_id = f"bt_{sid}_{start_date}_{end_date}"
        try:
            path = run_backtest(
                start_date=start_date,
                end_date=end_date,
                bt_id=bt_id,
                strategy_id=sid,
                init_cash=cash,
            )
            nav_df = pd.read_csv(path)
            spec = STRATEGIES[sid]
            m = compute_metrics(nav_df, label=f"{sid} ({spec.label})")
            m["strategy_id"] = sid
            m["nav_path"] = path
            m["timing_mode"] = spec.timing_mode
            m["core_weight"] = spec.core_weight
            core_idx = resolve_core_index(spec, s.timing_index) if spec.core_weight is not None else None
            if core_idx:
                m["core_index"] = core_idx
                core_bh = _core_bh_metrics(core_idx)
                if core_bh and "error" not in core_bh:
                    m.update(relative_metrics(m, bench_hs300=bench_metrics, core_bh=core_bh))
                else:
                    m.update(relative_metrics(m, bench_hs300=bench_metrics))
            else:
                m.update(relative_metrics(m, bench_hs300=bench_metrics))
            fill = satellite_fill_stats(sid, start_date, end_date)
            m.update(fill)
            results.append(m)
            nav_paths[sid] = path
        except Exception as e:
            log.warning("回测失败 %s: %s", sid, e)
            results.append({"strategy_id": sid, "label": sid, "error": str(e)})

    results.append(bench_metrics)
    for core_idx, bh in core_bh_cache.items():
        if bh and "error" not in bh:
            results.append(bh)

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = Path("reports") / f"backtest_compare_{start_date}_{end_date}_{ts}.json"
    md_path = Path("reports") / f"backtest_compare_{start_date}_{end_date}_{ts}.md"

    payload = {
        "start_date": start_date,
        "end_date": end_date,
        "signal_step": signal_step,
        "init_cash": cash,
        "trial_mode": s.trial_mode,
        "trial_core_only": s.trial_core_only,
        "stamp_tax_rate": s.stamp_tax_rate,
        "eval_ref_cash": EVAL_INIT_CASH,
        "results": results,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 回测对比报告 ({start_date} ~ {end_date})",
        "",
        f"- 调仓频率：每 {signal_step} 个交易日",
        f"- 初始资金：{cash:,.0f} 元",
        f"- 印花税（卖出）：{s.stamp_tax_rate:.4%}",
        f"- 试运行模式：{'是' if s.trial_mode else '否'}"
        + (f"（{'仅核心 ETF' if s.trial_core_only else '整手约束'}）" if s.trial_mode else ""),
        "",
        "| 策略 | 年化 | 最大回撤 | 夏普 | 均仓 | vs300 | vs核心BH | 卫星填充 | 期末净值 |",
        "|------|------|---------|------|------|-------|----------|----------|---------|",
    ]
    for r in results:
        if "error" in r:
            lines.append(f"| {r.get('label', r.get('strategy_id'))} | - | - | - | - | - | - | - | {r['error']} |")
            continue
        sid = r.get("strategy_id", "")
        if str(sid).startswith("core_bh_"):
            continue  # 核心 BH 单独段落展示时可保留在 JSON；主表只放策略+沪深300
        avg_exp = f"{r['avg_exposure']:.1%}" if r.get("avg_exposure") is not None else "-"
        vs300 = f"{r['excess_vs_hs300']:+.2%}" if r.get("excess_vs_hs300") is not None else "-"
        vs_core = f"{r['excess_vs_core_bh']:+.2%}" if r.get("excess_vs_core_bh") is not None else "-"
        fill = f"{r['satellite_fill_rate']:.0%}" if r.get("satellite_fill_rate") is not None else "-"
        if sid == "benchmark":
            fill = "-"
            avg_exp = "-"
        lines.append(
            f"| {r['label']} | {r['annual_return']:.2%} | {r['max_drawdown']:.2%} | "
            f"{r['sharpe']:.2f} | {avg_exp} | {vs300} | {vs_core} | {fill} | {r['final_nav']:,.0f} |"
        )

    if core_bh_cache:
        lines.extend(["", "## 同核心买入持有对照", ""])
        lines.append("| 核心 | 年化 | 最大回撤 | 期末净值 |")
        lines.append("|------|------|---------|---------|")
        for core_idx, bh in core_bh_cache.items():
            if not bh or "error" in bh:
                continue
            lines.append(
                f"| {bh.get('label', core_idx)} | {bh['annual_return']:.2%} | "
                f"{bh['max_drawdown']:.2%} | {bh['final_nav']:,.0f} |"
            )

    lines.extend(
        [
            "",
            "## 策略说明",
            "- **v1**：动量选股 + MA200 单层闸门",
            "- **v2**：多层闸门 + 涨停妖股避雷",
            "- **v4**：v2 闸门 + 温和反转选股权重",
            "- **v5**：v2 闸门 + 70% 中证500核心 + 30% Top10",
            "- **v6**：v2 闸门 + 90% 中证500核心 + 10% Top3",
            "- **v7**：中证红利 100% + v2_floor 闸门（盈利研究底座，卫星=0）",
            "- **v7f**：同红利核心 + 原版可清零 v2（闸门对照）",
            "- **v8**：红利核心 95% + 5% 低波短反转卫星（实验仓；IC 正但组合层未稳定正收益）",
            "- **benchmark**：沪深300 买入持有",
            "",
            "## 读法",
            "- **均仓**：净值序列平均敞口（有则显示）",
            "- **vs300 / vs核心BH**：年化超额；卫星填充率=有正权卫星的信号日占比",
            "- 主策略成功线：绝对年化 > 0，尽量年化 ≥ 沪深300 + 2pp",
            "- **实盘推荐**：v7（纯红利核心）；v8 仅作实验，未过组合层验收前不上主仓",
            "",
            "## 风险提示",
            "历史回测不代表未来表现；新闻避雷在批量回测中未启用（仅实盘日频可开）。",
            f"试运行阶段默认初始资金 {cash:,.0f} 元。",
        ]
    )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    log.info("对比报告：%s", md_path)
    return str(md_path)


def _db_has_price_data() -> bool:
    try:
        engine = get_engine()
        with engine.connect() as conn:
            from sqlalchemy import text

            n = conn.execute(text("SELECT COUNT(*) FROM fact_price_daily")).scalar()
            return int(n or 0) > 1000
    except Exception:
        return False


def run_comparison_with_fallback(
    start_date: str,
    end_date: str,
    strategy_ids: Optional[Iterable[str]] = None,
    generate_signals: bool = True,
    signal_step: int = 5,
    init_cash: Optional[float] = None,
    force_regen: bool = False,
    offline_only: bool = False,
) -> str:
    """优先全量回测；数据库不可用时降级为择时层离线对比。"""
    if offline_only or not _db_has_price_data():
        if not offline_only:
            log.warning("行情数据不足或数据库不可用，降级为择时层离线对比")
        return run_timing_comparison(
            start_date=start_date,
            end_date=end_date,
            rebalance_step=signal_step,
        )
    try:
        get_engine().connect().close()
        return run_comparison(
            start_date=start_date,
            end_date=end_date,
            strategy_ids=strategy_ids,
            generate_signals=generate_signals,
            signal_step=signal_step,
            init_cash=init_cash,
            force_regen=force_regen,
        )
    except Exception as e:
        log.warning("全量回测不可用（%s），降级为择时层离线对比", e)
        return run_timing_comparison(
            start_date=start_date,
            end_date=end_date,
            rebalance_step=signal_step,
        )
