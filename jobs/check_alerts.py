"""手工检查价格告警（不跑取数/信号）。

用法：
  python -m jobs.check_alerts
  python -m jobs.check_alerts --dry-run
"""
from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.check_alerts")


@app.command()
def main(
    dry_run: bool = typer.Option(
        False, "--dry-run", help="只评估不推送、不写状态"
    ),
) -> None:
    setup_logging()
    from akq.notify.price_alerts import notify_price_alerts

    fired = notify_price_alerts(dry_run=dry_run)
    if not fired:
        log.info("无触发")
        return
    for item in fired:
        log.info(
            "触发 %s %s=%s %s%s → %s",
            item["id"],
            item["name"],
            item["price"],
            item["op"],
            item["threshold"],
            item.get("action") or "",
        )


if __name__ == "__main__":
    app()
