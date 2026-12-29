from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.init_db")


@app.command()
def main() -> None:
    """创建/升级数据库表结构。"""
    setup_logging()
    from akq.db.schema import create_all

    try:
        create_all()
    except Exception:
        log.exception(
            "创建表失败：请检查 MySQL 连接参数（.env）以及数据库是否可访问。"
        )
        raise
    else:
        log.info("数据库表已就绪。")


if __name__ == "__main__":
    app()

