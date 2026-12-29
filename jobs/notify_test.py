"""PushPlus 连通性测试（不跑日频）。

用法：
  python -m jobs.notify_test
  python -m jobs.notify_test --title "标题" --content "正文"
"""
from __future__ import annotations

import logging

import typer

from akq.log import setup_logging

app = typer.Typer(add_completion=False)
log = logging.getLogger("jobs.notify_test")


@app.command()
def main(
    title: str = typer.Option("AkQ PushPlus 测试", help="消息标题"),
    content: str = typer.Option(
        "若你收到本条，说明 token 与实名配置正常。",
        help="消息正文",
    ),
    force: bool = typer.Option(
        True,
        help="忽略 AKQ_PUSHPLUS_ENABLED，只要有 token 就发送",
    ),
) -> None:
    setup_logging()
    from akq.config import get_settings
    from akq.notify.pushplus import send_pushplus

    s = get_settings()
    if not (s.pushplus_token or "").strip():
        raise SystemExit(
            "未配置 AKQ_PUSHPLUS_TOKEN。请到 https://www.pushplus.plus 获取 token，"
            "写入本机或服务器 .env 后重试。"
        )
    ok = send_pushplus(title, content, template="txt", force=force)
    if not ok:
        raise SystemExit("发送失败，请查看日志（实名/额度/token）")
    log.info("已发送")


if __name__ == "__main__":
    app()
