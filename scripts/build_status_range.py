"""补建 fact_status（数据拉取中断时可能未写入）。"""
from __future__ import annotations

import logging

from akq.data.tushare_ingest import open_trade_dates_in_range
from akq.log import setup_logging
from akq.tradability import build_status_for_dates

log = logging.getLogger("scripts.build_status_range")


def main(start: str = "20200101", end: str = "20260708") -> None:
    setup_logging()
    dates = open_trade_dates_in_range(start, end)
    log.info("补建 fact_status：%s 个交易日（%s ~ %s）", len(dates), start, end)
    n = build_status_for_dates(dates)
    log.info("完成，upsert %s 行", n)


if __name__ == "__main__":
    main()
