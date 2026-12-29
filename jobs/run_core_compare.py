from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.run_core_compare")


@app.command()
def main(
    start: str = typer.Option("20210104", help="开始日期 YYYYMMDD"),
    end: str = typer.Option("20260707", help="结束日期 YYYYMMDD"),
    step: int = typer.Option(5, help="每 N 个交易日调仓一次"),
    init_cash: float = typer.Option(0, help="初始资金（0=读 .env AKQ_INIT_CASH）"),
    skip_fetch: bool = typer.Option(False, help="跳过指数补拉，仅用库内已有数据"),
) -> None:
    """同一 v2 闸门 × 多指数核心对照回测（HS300/500/红利/1000）。"""
    setup_logging()
    from akq.backtest.core_compare import run_core_index_comparison
    from akq.config import get_settings

    s = get_settings()
    cash = init_cash if init_cash > 0 else s.init_cash
    log.info("多指数核心对照 %s ~ %s init_cash=%.0f step=%s", start, end, cash, step)
    out = run_core_index_comparison(
        start_date=start,
        end_date=end,
        rebalance_step=step,
        init_cash=cash,
        ensure_data=not skip_fetch,
    )
    log.info("完成：%s", out)


if __name__ == "__main__":
    app()
