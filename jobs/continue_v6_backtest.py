from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.continue_v6_backtest")


@app.command()
def main(
    start: str = typer.Option("20210104", help="回测开始 YYYYMMDD"),
    end: str = typer.Option("20260707", help="回测结束 YYYYMMDD"),
    strategy: str = typer.Option("v6", help="策略 ID"),
    signal_step: int = typer.Option(5, help="调仓步长（交易日）"),
    batch_size: int = typer.Option(10, help="每批最多处理调仓日数"),
    skip_backtest: bool = typer.Option(False, help="仅补信号，不回测"),
    force_regen: bool = typer.Option(False, help="清除旧信号后全量重算（换核心时用）"),
    init_cash: float = typer.Option(0, help="回测初始资金（0=读 .env；v5 建议 150000）"),
) -> None:
    """补全策略信号并（可选）执行回测。"""
    setup_logging()
    from akq.backtest.compare import run_comparison_with_fallback
    from akq.backtest.signal_batch import purge_strategy_signals, run_signal_batches_until_done
    from akq.config import get_settings

    s = get_settings()
    cash = init_cash if init_cash > 0 else s.init_cash
    sig_cash = cash if cash != s.init_cash else None

    if force_regen:
        purge_strategy_signals(strategy, start, end)
    run_signal_batches_until_done(
        start=start,
        end=end,
        strategy_id=strategy,
        signal_step=signal_step,
        batch_size=batch_size,
        max_batches=9999,
        init_cash=sig_cash,
    )

    if skip_backtest:
        log.info("仅补信号完成。")
        return

    log.info("开始回测 %s ~ %s strategy=%s init_cash=%.0f", start, end, strategy, cash)
    out = run_comparison_with_fallback(
        start_date=start,
        end_date=end,
        strategy_ids=[strategy],
        generate_signals=False,
        signal_step=signal_step,
        init_cash=cash,
    )
    log.info("回测完成：%s", out)


if __name__ == "__main__":
    app()
