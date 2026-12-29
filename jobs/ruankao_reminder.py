"""软考报名事项微信提醒（每天 10:00 systemd timer）。

用法：
  python -m jobs.ruankao_reminder
  python -m jobs.ruankao_reminder --dry-run
  python -m jobs.ruankao_reminder --force
"""
from __future__ import annotations

import json
import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.ruankao_reminder")


@app.command()
def main(
    dry_run: bool = typer.Option(False, "--dry-run", help="只打印文案，不推送、不写状态"),
    force: bool = typer.Option(False, "--force", help="忽略同日已推送 / enabled=false"),
    no_push: bool = typer.Option(False, "--no-push", help="不推送但仍写状态"),
) -> None:
    setup_logging()
    from akq.notify.ruankao import send_ruankao_reminder

    try:
        result = send_ruankao_reminder(
            dry_run=dry_run,
            force=force,
            push=not no_push and not dry_run,
        )
        log.info("结果：%s", json.dumps(result, ensure_ascii=False))
        if not result.get("ok", False):
            raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as e:
        log.exception("软考提醒失败：%s", e)
        if not dry_run:
            try:
                from akq.notify.job_failure import notify_job_failure

                notify_job_failure("ruankao_reminder", e)
            except Exception:
                pass
        raise SystemExit(1) from e


if __name__ == "__main__":
    app()
