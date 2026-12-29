from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.run_backtest")


@app.command()
def main(
    start: str = typer.Option(..., help="开始日期YYYYMMDD"),
    end: str = typer.Option(..., help="结束日期YYYYMMDD"),
    strategy: str = typer.Option("v6", help="策略ID：v1|v2|v4|v5|v6"),
    bt_id: str = typer.Option("", help="回测ID，留空则自动生成"),
) -> None:
    """日频回测（T日信号，T+1按开盘成交）。"""
    setup_logging()
    from akq.backtest.engine import run_backtest
    from akq.config import get_settings

    s = get_settings()
    log.info("开始回测 %s ~ %s strategy=%s init_cash=%.0f", start, end, strategy, s.init_cash)
    out = run_backtest(
        start_date=start,
        end_date=end,
        strategy_id=strategy,
        bt_id=bt_id or None,
        init_cash=s.init_cash,
    )
    log.info("回测完成，输出：%s", out)


if __name__ == "__main__":
    app()
