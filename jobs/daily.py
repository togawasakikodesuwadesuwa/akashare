from __future__ import annotations

import datetime as dt
import logging

import typer
from typing import Optional

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.daily")


def _is_open_trade_date(trade_date: str) -> bool | None:
    """查 dim_calendar；库无该日记录时返回 None。"""
    from sqlalchemy import text

    from akq.db.engine import get_engine

    d = dt.datetime.strptime(trade_date, "%Y%m%d").date()
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT is_open FROM dim_calendar WHERE trade_date = :d"),
            {"d": d},
        ).fetchone()
    if row is None:
        return None
    return int(row[0]) == 1


def _notify_after_signal(
    strategy: str, date: str, *, dry_run_notify: bool = False
) -> None:
    """推送失败不影响 daily 退出码。"""
    try:
        from akq.notify.daily_summary import notify_eod_summary
        from akq.notify.portfolio_delta import notify_portfolio_delta
        from akq.notify.price_alerts import notify_price_alerts

        if dry_run_notify:
            from akq.notify.daily_summary import build_eod_summary
            from akq.notify.portfolio_delta import build_portfolio_delta

            # dry-run 仍生成观察池文案，但不落盘状态，避免污染粘性
            t, c = build_eod_summary(strategy, date, persist_watchlist=False)
            log.info("收盘摘要 dry-run：%s\n%s", t, c)
            t2, c2 = build_portfolio_delta(strategy, date)
            log.info("差额 dry-run：%s\n%s", t2, c2)
            fired = notify_price_alerts(dry_run=True)
            log.info("价格告警 dry-run：触发 %d 条", len(fired))
            return

        ok = notify_eod_summary(strategy, date)
        log.info("收盘摘要推送：%s", "成功" if ok else "跳过/失败")
        ok_d = notify_portfolio_delta(strategy, date)
        log.info("差额推送：%s", "成功" if ok_d else "跳过/失败")
        fired = notify_price_alerts()
        log.info("价格告警：触发 %d 条", len(fired))
    except Exception as e:
        log.warning("通知步骤异常（已忽略）：%s", e)


@app.command()
def main(
    days: int = typer.Option(30, help="增量更新回看自然日天数"),
    date: str = typer.Option(dt.date.today().strftime("%Y%m%d"), help="信号日期YYYYMMDD"),
    strategy: str = typer.Option(
        "v6", help="策略ID：v1|v2|v4|v5|v6|v7|v7f|v8（日频默认 v6）"
    ),
    limit: "Optional[int]" = typer.Option(None, help="仅跑前N只股票（快速验证）"),
    check_news: bool = typer.Option(True, help="是否启用负面新闻避雷"),
    notify: bool = typer.Option(True, help="是否 PushPlus 推送收盘摘要与价格告警"),
    dry_run_notify: bool = typer.Option(
        False, "--dry-run-notify", help="只打印通知文案不推送（仍会跑数据/信号）"
    ),
    notify_only: bool = typer.Option(
        False,
        "--notify-only",
        help="跳过 update_data/run_signal，仅推送（或 dry-run）已有报告",
    ),
) -> None:
    """一键跑：update_data + run_signal。适合 systemd timer / 任务计划。"""
    setup_logging()

    try:
        if not notify_only:
            from akq.data.ingest import update_all
            from akq.signals.pipeline import run_signal_for_date

            today = dt.date.today()
            start = (today - dt.timedelta(days=days)).strftime("%Y%m%d")
            end = today.strftime("%Y%m%d")

            log.info("daily 开始：update_data(days=%s, limit=%s)", days, limit)
            update_all(start_date=start, end_date=end, symbols=None, limit=limit)

            open_flag = _is_open_trade_date(date)
            if open_flag is False:
                log.info("daily 跳过信号：%s 非交易日（dim_calendar.is_open=0）", date)
                return
            if open_flag is None:
                log.warning("daily：dim_calendar 无 %s，仍尝试生成信号", date)

            log.info("daily 开始：run_signal(date=%s, strategy=%s)", date, strategy)
            run_signal_for_date(
                trade_date=date, strategy_id=strategy, check_news=check_news
            )

        if notify or dry_run_notify:
            _notify_after_signal(
                strategy, date, dry_run_notify=dry_run_notify
            )
    except Exception as e:
        log.exception("daily 失败：%s", e)
        if not dry_run_notify:
            try:
                from akq.notify.job_failure import notify_job_failure

                notify_job_failure("daily", e)
            except Exception:
                pass
        raise SystemExit(1) from e


if __name__ == "__main__":
    app()
