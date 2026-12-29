"""通知通道：PushPlus 等。失败只记日志，不拖垮业务任务。"""

from akq.notify.pushplus import send_pushplus

__all__ = ["send_pushplus"]
