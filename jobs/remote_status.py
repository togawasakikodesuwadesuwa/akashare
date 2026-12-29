from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.remote_status")


def _signal_summary(start: str, end: str, strategy: str, signal_step: int) -> dict:
    from akq.backtest.signal_batch import missing_signal_dates, pick_signal_dates
    from akq.pipeline.checkpoint import load_json, signal_batch_progress_path

    pick = pick_signal_dates(start, end, signal_step)
    missing = missing_signal_dates(start, end, signal_step, strategy)
    prog = load_json(signal_batch_progress_path(strategy))
    return {
        "strategy_id": strategy,
        "expected": len(pick),
        "existing": len(pick) - len(missing),
        "remaining": len(missing),
        "pct": (len(pick) - len(missing)) / len(pick) if pick else 0.0,
        "last_completed": prog.get("last_completed"),
        "failed_count": len(prog.get("failed") or {}),
        "progress_file": str(signal_batch_progress_path(strategy)),
    }


@app.command()
def main(
    start: str = typer.Option("20210104", help="开始 YYYYMMDD"),
    end: str = typer.Option("20260707", help="结束 YYYYMMDD"),
    strategy: str = typer.Option("", help="单策略 ID（空=全部 v1,v2,v4,v5,v6）"),
    signal_step: int = typer.Option(5, help="调仓步长"),
    brief: bool = typer.Option(False, help="单行摘要"),
) -> None:
    """远程查看信号进度、checkpoint 与最新回测报告（SSH 友好）。"""
    setup_logging()

    from akq.config import get_settings
    from akq.db.engine import get_engine
    from akq.pipeline.checkpoint import get_server_run_status, latest_backtest_report
    from akq.signals.strategies import STRATEGIES

    cfg = get_settings()
    report = latest_backtest_report(start, end)
    server_status = get_server_run_status()

    sids = [strategy.strip()] if strategy.strip() else list(STRATEGIES.keys())

    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        db_ok = True
        db_err = None
    except Exception as e:
        db_ok = False
        db_err = str(e)

    rows = [_signal_summary(start, end, sid, signal_step) for sid in sids]

    if brief:
        parts = [
            f"{r['strategy_id']}:{r['existing']}/{r['expected']}"
            + (f" fail={r['failed_count']}" if r["failed_count"] else "")
            for r in rows
        ]
        typer.echo(" | ".join(parts))
        if report:
            typer.echo(f"report={report.name}")
        return

    typer.echo(f"=== AKQ remote status {start} ~ {end} ===")
    typer.echo(f"MySQL: {'OK' if db_ok else 'FAIL' + (f' ({db_err})' if db_err else '')}")
    typer.echo(f"init_cash(.env): {cfg.init_cash:,.0f}")
    if server_status:
        typer.echo(
            f"server_run: phase={server_status.get('phase')} "
            f"strategy={server_status.get('current_strategy') or '-'} "
            f"updated={server_status.get('updated_at')}"
        )
    typer.echo(f"latest_report: {report or '(none)'}")
    typer.echo("")
    for r in rows:
        typer.echo(
            f"  {r['strategy_id']}: {r['existing']}/{r['expected']} "
            f"({r['pct']:.1%}) remaining={r['remaining']} "
            f"last={r['last_completed'] or '-'} failed={r['failed_count']}"
        )
    typer.echo("")
    typer.echo("Progress files: reports/signal_batch_progress_<strategy>.json")


if __name__ == "__main__":
    app()
