from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.run_factor_ic")


@app.command()
def main(
    start: str = typer.Option("20210104", help="开始日期 YYYYMMDD"),
    end: str = typer.Option("20260707", help="结束日期 YYYYMMDD"),
    forward: int = typer.Option(5, help="远期收益天数"),
    step: int = typer.Option(5, help="调仓步长（交易日）"),
    min_liq: float = typer.Option(1e7, help="流动性门槛"),
) -> None:
    """截面因子 Rank IC + 分层收益 + 分段稳健性。"""
    setup_logging()
    from akq.features.ic import run_factor_ic_report

    log.info("因子 IC %s ~ %s forward=%s step=%s", start, end, forward, step)
    out = run_factor_ic_report(
        start_date=start,
        end_date=end,
        forward_days=forward,
        step=step,
        min_liq_amount_20=min_liq,
    )
    log.info("完成：%s", out)


if __name__ == "__main__":
    app()
