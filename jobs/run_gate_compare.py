from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.run_gate_compare")


@app.command()
def main(
    start: str = typer.Option("20210104", help="开始日期 YYYYMMDD"),
    end: str = typer.Option("20260707", help="结束日期 YYYYMMDD"),
    step: int = typer.Option(5, help="每 N 个交易日调仓一次"),
    init_cash: float = typer.Option(1_500_000, help="初始资金"),
    skip_fetch: bool = typer.Option(False, help="跳过指数补拉"),
) -> None:
    """闸门 A/B：v1 / v2 / v2_floor × 中证500/红利/沪深300。"""
    setup_logging()
    from akq.backtest.gate_compare import run_gate_comparison

    log.info("闸门对照 %s ~ %s cash=%.0f", start, end, init_cash)
    out = run_gate_comparison(
        start_date=start,
        end_date=end,
        rebalance_step=step,
        init_cash=init_cash,
        ensure_data=not skip_fetch,
    )
    log.info("完成：%s", out)


if __name__ == "__main__":
    app()
