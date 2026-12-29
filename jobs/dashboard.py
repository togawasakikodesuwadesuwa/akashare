from __future__ import annotations

import logging
import subprocess
import sys

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.dashboard")


@app.command()
def main(
    port: int = typer.Option(8501, help="Streamlit 端口"),
) -> None:
    """启动 Streamlit 可视化仪表盘（单命令）。"""
    setup_logging()
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        "akq/dashboard/app.py",
        "--server.port",
        str(port),
        "--server.address",
        "127.0.0.1",
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    log.info("启动仪表盘：%s", " ".join(cmd))
    raise SystemExit(subprocess.call(cmd))


if __name__ == "__main__":
    app()
