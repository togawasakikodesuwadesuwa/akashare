from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.run_backtest_compare")


@app.command()
def main(
    start: str = typer.Option("20220101", help="开始日期YYYYMMDD"),
    end: str = typer.Option("20260414", help="结束日期YYYYMMDD"),
    strategies: str = typer.Option("v5,v6", help="逗号分隔策略列表（省心对比建议 v5,v6）"),
    signal_step: int = typer.Option(5, help="每N个交易日调仓一次（加速回测）"),
    skip_signals: bool = typer.Option(False, help="跳过信号生成，仅回测已有 sig_targets"),
    offline: bool = typer.Option(False, help="仅跑择时层离线对比（不需个股数据库）"),
    init_cash: float = typer.Option(0, help="初始资金（0=读 .env；全策略对比建议 500000）"),
    force_regen: bool = typer.Option(False, help="清除旧信号后全量重算"),
) -> None:
    """多策略 vs 沪深300 回测对比报告。"""
    setup_logging()
    from akq.backtest.compare import run_comparison_with_fallback
    from akq.config import get_settings

    ids = [x.strip() for x in strategies.split(",") if x.strip()]
    s = get_settings()
    cash = init_cash if init_cash > 0 else s.init_cash
    log.info(
        "开始对比回测 %s ~ %s strategies=%s init_cash=%.0f trial=%s force_regen=%s",
        start,
        end,
        ids,
        cash,
        s.trial_mode,
        force_regen,
    )
    out = run_comparison_with_fallback(
        start_date=start,
        end_date=end,
        strategy_ids=ids,
        generate_signals=not skip_signals,
        signal_step=signal_step,
        offline_only=offline,
        init_cash=cash,
        force_regen=force_regen,
    )
    log.info("对比完成，报告：%s", out)


if __name__ == "__main__":
    app()
