from __future__ import annotations



import logging



import typer



from akq.log import setup_logging



app = typer.Typer(add_completion=False)

log = logging.getLogger("jobs.run_factors_batch")





@app.command()

def main(

    start: str = typer.Option(..., help="开始日期 YYYYMMDD"),

    end: str = typer.Option(..., help="结束日期 YYYYMMDD"),

    force: bool = typer.Option(False, help="强制重算已存在因子日"),

    min_rows: int = typer.Option(4000, help="判定因子已存在的最少行数"),

    batch_size: int = typer.Option(5, help="每批天数（网络不稳宜小）"),

    loop: bool = typer.Option(False, help="连续多批直到 remaining=0"),

    max_batches: int = typer.Option(50, help="--loop 时最多批次数"),

) -> None:

    """批量预计算区间内缺失的 feat_factors；每成功 1 天写入 checkpoint。"""

    setup_logging()

    from akq.features.factor_batch import run_factor_batch, run_factor_batches_until_done



    if loop:

        result = run_factor_batches_until_done(

            start, end, force=force, min_rows=min_rows, batch_size=batch_size, max_batches=max_batches

        )

    else:

        result = run_factor_batch(

            start, end, force=force, min_rows=min_rows, batch_size=batch_size

        )



    if result.get("remaining_count", 0) > 0:

        log.info("因子仍缺 %s 天。断点：reports/factor_batch_progress.json", result["remaining_count"])

    else:

        log.info("因子区间已全部就绪。")





if __name__ == "__main__":

    app()

