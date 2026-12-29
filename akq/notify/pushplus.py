from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any, Optional

from akq.config import get_settings

log = logging.getLogger("akq.notify.pushplus")

PUSHPLUS_URL = "https://www.pushplus.plus/send"


def send_pushplus(
    title: str,
    content: str,
    *,
    template: str = "txt",
    topic: Optional[str] = None,
    force: bool = False,
) -> bool:
    """发送 PushPlus 消息。未启用或无 token 时跳过并返回 False。"""
    s = get_settings()
    if not force and not s.pushplus_enabled:
        log.info("PushPlus 未启用（AKQ_PUSHPLUS_ENABLED=0），跳过：%s", title)
        return False
    token = (s.pushplus_token or "").strip()
    if not token:
        log.warning("PushPlus token 为空（AKQ_PUSHPLUS_TOKEN），跳过：%s", title)
        return False

    payload: dict[str, Any] = {
        "token": token,
        "title": title[:100],
        "content": content,
        "template": template,
    }
    use_topic = topic if topic is not None else s.pushplus_topic
    if use_topic:
        payload["topic"] = use_topic

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        PUSHPLUS_URL,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw) if raw else {}
        code = data.get("code")
        if code == 200:
            log.info("PushPlus 发送成功：%s", title)
            return True
        log.warning("PushPlus 返回异常：%s | %s", data, title)
        return False
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace") if e.fp else ""
        log.warning("PushPlus HTTP %s：%s | %s", e.code, detail[:300], title)
        return False
    except Exception as e:
        log.warning("PushPlus 发送失败：%s | %s", e, title)
        return False
