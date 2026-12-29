from __future__ import annotations



import logging



import typer



from akq.log import setup_logging



app = typer.Typer(add_completion=False)

log = logging.getLogger("jobs.run_signal_batch")





@app.command()

def main(

    start: str = typer.Option("20210104", help="回测开始 YYYYMMDD"),

    end: str = typer.Option("20260707", help="回测结束 YYYYMMDD"),

    strategy: str = typer.Option("v6", help="策略 ID"),

    signal_step: int = typer.Option(5, help="调仓步长（交易日）"),

    batch_size: int = typer.Option(10, help="每批最多处理调仓日数（网络不稳宜 5~10）"),

    loop: bool = typer.Option(False, help="连续多批直到 remaining=0 或达到 max_batches"),

    max_batches: int = typer.Option(50, help="--loop 时最多批次数"),

) -> None:

    """分批补全缺失 sig_targets；每成功 1 天写入 checkpoint，可反复执行续跑。"""

    setup_logging()

    from akq.backtest.signal_batch import run_signal_batch, run_signal_batches_until_done



    if loop:

        result = run_signal_batches_until_done(

            start=start,

            end=end,

            strategy_id=strategy,

            signal_step=signal_step,

            batch_size=batch_size,

            max_batches=max_batches,

        )

    else:

        result = run_signal_batch(

            start=start,

            end=end,

            strategy_id=strategy,

            signal_step=signal_step,

            batch_size=batch_size,

            check_news=False,

        )

    if result.get("remaining_count", 0) > 0:

        sid = result.get("strategy_id", strategy)
        log.info(
            "仍有 %s 天待补。断点文件：reports/signal_batch_progress_%s.json",
            result["remaining_count"],
            sid,
        )

        log.info("续跑：python -m jobs.run_signal_batch --start %s --end %s", start, end)

    else:

        log.info("全部调仓日信号已就绪，可运行：")

        log.info(

            "python -m jobs.run_backtest_compare --start %s --end %s --strategies %s "

            "--signal-step %s --skip-signals",

            start,

            end,

            strategy,

            signal_step,

        )





if __name__ == "__main__":

    app()

