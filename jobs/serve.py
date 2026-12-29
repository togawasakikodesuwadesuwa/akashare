from __future__ import annotations

import logging
import subprocess
import sys

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.serve")


@app.command()
def main(
    launch: bool = typer.Option(True, help="是否直接启动 Streamlit 仪表盘"),
) -> None:
    """启动或打印可视化仪表盘说明（等价于 jobs.dashboard）。"""
    setup_logging()
    if not launch:
        print(
            """
AkShare 量化可视化仪表盘（Streamlit）
====================================

一条命令启动：

  python -m jobs.dashboard
  # 或
  python -m jobs.serve

浏览器打开：http://localhost:8501

说明：
  - 回测页读取 reports/ 下 JSON/CSV，无需数据库
  - 首页信号与择时需要 MySQL，请先配置 .env 并运行 python -m jobs.daily --strategy v6
  - 本服务仅用于本地，请勿暴露到公网
"""
        )
        return

    log.info("正在启动 Streamlit 仪表盘…")
    raise SystemExit(
        subprocess.call([sys.executable, "-m", "jobs.dashboard"])
    )


if __name__ == "__main__":
    app()
