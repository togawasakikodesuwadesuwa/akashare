from __future__ import annotations

import datetime as dt
import logging
import traceback
from typing import Optional, Union

from akq.notify.pushplus import send_pushplus

log = logging.getLogger("akq.notify.job_failure")


def notify_job_failure(
    job: str,
    error: Union[BaseException, str],
    *,
    extra: Optional[str] = None,
) -> bool:
    """推送任务失败告警。失败只记日志，不抛出。"""
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(error, BaseException):
        err_s = f"{type(error).__name__}: {error}"
        tb = "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )
        # 截断，避免 PushPlus 过长
        tb_s = tb[-1500:] if len(tb) > 1500 else tb
    else:
        err_s = str(error)
        tb_s = ""

    title = f"AkQ 任务失败｜{job}"
    lines = [
        f"任务：{job}",
        f"时间：{now}",
        f"错误：{err_s}",
    ]
    if extra:
        lines.append(f"补充：{extra}")
    if tb_s:
        lines.append("")
        lines.append("Traceback（尾部）：")
        lines.append(tb_s)

    try:
        return send_pushplus(title, "\n".join(lines), template="txt")
    except Exception as e:
        log.warning("失败告警自身发送失败：%s", e)
        return False
