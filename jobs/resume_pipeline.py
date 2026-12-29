from __future__ import annotations

import logging
from typing import Any

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.resume_pipeline")


def _print_status(
    start: str,
    end: str,
    strategy: str,
    signal_step: int,
) -> dict[str, Any]:
    from akq.backtest.signal_batch import missing_signal_dates, pick_signal_dates
    from akq.features.factors import missing_factor_dates
    from akq.backtest.compare import _open_trade_dates
    from akq.pipeline.checkpoint import (
        FACTOR_BATCH_PROGRESS_PATH,
        get_pipeline_state,
        latest_backtest_report,
        load_json,
        signal_batch_progress_path,
    )

    all_dates = _open_trade_dates(start, end)
    pick = pick_signal_dates(start, end, signal_step)
    sig_missing = missing_signal_dates(start, end, signal_step, strategy)
    fac_missing = missing_factor_dates(all_dates)

    report = latest_backtest_report(start, end)
    state = get_pipeline_state()
    sig_prog = load_json(signal_batch_progress_path(strategy))
    fac_prog = load_json(FACTOR_BATCH_PROGRESS_PATH)

    info = {
        "factors": f"{len(all_dates) - len(fac_missing)}/{len(all_dates)}",
        "factor_remaining": len(fac_missing),
        "signals": f"{len(pick) - len(sig_missing)}/{len(pick)}",
        "signal_remaining": len(sig_missing),
        "backtest_report": str(report) if report else None,
        "pipeline_state": state,
        "signal_progress_file": str(signal_batch_progress_path(strategy)),
        "factor_progress_file": str(FACTOR_BATCH_PROGRESS_PATH),
    }

    log.info("=== 断点续跑状态 %s ~ %s ===", start, end)
    log.info("因子：%s（缺 %s）", info["factors"], info["factor_remaining"])
    log.info("信号 %s：%s（缺 %s）", strategy, info["signals"], info["signal_remaining"])
    log.info("回测报告：%s", info["backtest_report"] or "尚未生成")
    if sig_prog.get("last_completed"):
        log.info("上次成功信号日：%s", sig_prog["last_completed"])
    if fac_prog.get("last_completed"):
        log.info("上次成功因子日：%s", fac_prog["last_completed"])
    if sig_prog.get("failed"):
        log.info("信号失败日数：%s", len(sig_prog["failed"]))
    return info


@app.command()
def main(
    start: str = typer.Option("20210104", help="开始 YYYYMMDD"),
    end: str = typer.Option("20260707", help="结束 YYYYMMDD"),
    strategy: str = typer.Option("v6", help="策略 ID"),
    signal_step: int = typer.Option(5, help="调仓步长"),
    factor_batch_size: int = typer.Option(5, help="因子每批天数（网络不稳宜小）"),
    signal_batch_size: int = typer.Option(10, help="信号每批天数"),
    max_batches: int = typer.Option(50, help="每阶段最多连续批次数，0=只跑 1 批"),
    skip_factors: bool = typer.Option(True, help="跳过因子预计算（信号日按需算因子，推荐）"),
    skip_signals: bool = typer.Option(False, help="跳过信号补全"),
    skip_backtest: bool = typer.Option(False, help="跳过回测"),
    force_backtest: bool = typer.Option(False, help="即使已有报告也重新回测"),
    status_only: bool = typer.Option(False, help="仅打印进度，不执行"),
) -> None:
    """
    统一断点续跑：因子 → 信号 → 回测。
    网络中断后重复执行同一命令即可从数据库 + progress 文件续跑。
    """
    setup_logging()
    from akq.backtest.compare import run_comparison_with_fallback
    from akq.backtest.signal_batch import (
        missing_signal_dates,
        run_signal_batch,
        run_signal_batches_until_done,
    )
    from akq.features.factor_batch import run_factor_batch, run_factor_batches_until_done
    from akq.pipeline.checkpoint import latest_backtest_report, update_pipeline_state

    info = _print_status(start, end, strategy, signal_step)
    if status_only:
        return

    update_pipeline_state(
        start=start,
        end=end,
        strategy=strategy,
        signal_step=signal_step,
    )

    batches = 1 if max_batches <= 0 else max_batches

    # Phase A: 因子（可选）
    if not skip_factors and info["factor_remaining"] > 0:
        log.info("Phase A：补因子（batch=%s，最多 %s 批）", factor_batch_size, batches)
        if batches == 1:
            run_factor_batch(start, end, batch_size=factor_batch_size)
        else:
            run_factor_batches_until_done(
                start, end, batch_size=factor_batch_size, max_batches=batches
            )
        info = _print_status(start, end, strategy, signal_step)

    # Phase B: 信号
    if not skip_signals and info["signal_remaining"] > 0:
        log.info("Phase B：补信号（batch=%s，最多 %s 批）", signal_batch_size, batches)
        if batches == 1:
            run_signal_batch(
                start=start,
                end=end,
                strategy_id=strategy,
                signal_step=signal_step,
                batch_size=signal_batch_size,
            )
        else:
            run_signal_batches_until_done(
                start=start,
                end=end,
                strategy_id=strategy,
                signal_step=signal_step,
                batch_size=signal_batch_size,
                max_batches=batches,
            )
        info = _print_status(start, end, strategy, signal_step)

    sig_left = len(missing_signal_dates(start, end, signal_step, strategy))
    if sig_left > 0:
        log.info("信号仍缺 %s 天，请再次运行本命令续跑。", sig_left)
        return

    # Phase C: 回测
    report = latest_backtest_report(start, end)
    if skip_backtest:
        log.info("已跳过回测（--skip-backtest）。")
        return
    if report and not force_backtest:
        log.info("回测报告已存在，跳过：%s（需重跑请加 --force-backtest）", report)
        update_pipeline_state(phase="done", backtest_report=str(report))
        return

    log.info("Phase C：回测 %s strategy=%s", strategy, strategy)
    out = run_comparison_with_fallback(
        start_date=start,
        end_date=end,
        strategy_ids=[strategy],
        generate_signals=False,
        signal_step=signal_step,
    )
    update_pipeline_state(phase="done", backtest_report=str(out))
    log.info("全部完成，报告：%s", out)


if __name__ == "__main__":
    app()
