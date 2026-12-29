from __future__ import annotations

import datetime as dt
import logging

import typer
from typing import Optional

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.update_data")


@app.command()
def main(
    start: "Optional[str]" = typer.Option(None, help="开始日期YYYYMMDD"),
    end: "Optional[str]" = typer.Option(None, help="结束日期YYYYMMDD"),
    days: int = typer.Option(30, help="不指定start/end时，回看自然日天数"),
    symbols: "Optional[str]" = typer.Option(None, help="仅拉取指定股票代码（逗号分隔），用于快速验证"),
    limit: "Optional[int]" = typer.Option(None, help="仅拉取前N只股票，用于快速验证"),
    force_index: bool = typer.Option(False, help="强制刷新指数日线（忽略覆盖率跳过）"),
) -> None:
    """增量拉取交易日历、股票列表、个股日线、指数日线并入库。"""
    setup_logging()

    if start is None or end is None:
        today = dt.date.today()
        start_d = (today - dt.timedelta(days=days)).strftime("%Y%m%d")
        end_d = today.strftime("%Y%m%d")
    else:
        start_d, end_d = start, end

    from akq.data.ingest import update_all

    log.info("开始更新数据区间 %s ~ %s", start_d, end_d)
    sym_list = None
    if symbols:
        sym_list = [x.strip() for x in symbols.split(",") if x.strip()]
    update_all(start_date=start_d, end_date=end_d, symbols=sym_list, limit=limit, force_index=force_index)
    log.info("数据更新完成。")


if __name__ == "__main__":
    app()

