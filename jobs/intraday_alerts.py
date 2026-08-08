"""盘中告警：P0 限价/止损 + P1 持仓急涨跌。

用法：
  python -m jobs.intraday_alerts
  python -m jobs.intraday_alerts --force --dry-run
  python -m jobs.intraday_alerts --force   # 忽略时段，真实推送
"""
from __future__ import annotations

import json
import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.intraday_alerts")


@app.command()
def main(
    force: bool = typer.Option(
        False, "--force", help="忽略交易日/盘中时段限制（测试用）"
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="只评估不推送、尽量不写状态"
    ),
    no_push: bool = typer.Option(False, "--no-push", help="不推送但仍写状态"),
    force_window: str = typer.Option(
        "",
        "--force-window",
        help="强制计划窗口：morning|afternoon（配合 --force 测试）",
    ),
) -> None:
    setup_logging()
    from akq.notify.intraday import run_intraday_check

    fw = force_window.strip().lower() or None
    if fw and fw not in ("morning", "afternoon"):
        raise typer.BadParameter("force-window 须为 morning 或 afternoon")

    try:
        result = run_intraday_check(
            dry_run=dry_run,
            force=force,
            push=not no_push and not dry_run,
            force_window=fw,
        )
        log.info("结果：%s", json.dumps(result, ensure_ascii=False))
    except Exception as e:
        log.exception("盘中告警失败：%s", e)
        if not dry_run:
            try:
                from akq.notify.job_failure import notify_job_failure

                notify_job_failure("intraday_alerts", e)
            except Exception:
                pass
        raise SystemExit(1) from e


if __name__ == "__main__":
    app()
