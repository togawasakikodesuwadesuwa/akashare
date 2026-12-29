from __future__ import annotations

import datetime as dt
import logging
from typing import Optional

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.run_signal")


@app.command()
def main(
    date: str = typer.Option(
        dt.date.today().strftime("%Y%m%d"), help="信号日期（收盘后计算）YYYYMMDD"
    ),
    strategy: str = typer.Option("v6", help="策略ID：v1|v2|v4|v5|v6（省心推荐 v6）"),
    top_n: int = typer.Option(0, help="选股数量，0 表示使用策略默认值"),
    check_news: Optional[bool] = typer.Option(
        None,
        help="负面新闻避雷：默认跟随策略（v6 开启）。传 --check-news / --no-check-news 可覆盖",
    ),
) -> None:
    """生成T日收盘后的信号（最早T+1执行）。"""
    setup_logging()
    from akq.signals.pipeline import run_signal_for_date

    kwargs: dict = {"trade_date": date, "strategy_id": strategy, "check_news": check_news}
    if top_n > 0:
        kwargs["top_n"] = top_n

    log.info("开始生成信号 %s strategy=%s", date, strategy)
    out = run_signal_for_date(**kwargs)
    log.info("信号生成完成，输出：%s", out)


if __name__ == "__main__":
    app()
