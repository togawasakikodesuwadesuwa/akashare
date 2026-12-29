"""软考架构师错题本：本地 JSON，仪表盘读写，可 scp 到服务器。"""

from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
import uuid
from pathlib import Path
from typing import Any, Optional

from akq.portfolio.profile import running_on_server

log = logging.getLogger("akq.exam.notebook")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
NOTEBOOK_PATH = _PROJECT_ROOT / "data" / "exam-error-notebook.json"
REMOTE_NOTEBOOK = "akq:/opt/akq/data/exam-error-notebook.json"

SUBJECTS = ("综合", "案例", "论文")
STATUSES = ("未掌握", "复习中", "已会")
EXAM_NAME = "系统架构设计师"


def empty_notebook() -> dict[str, Any]:
    return {
        "exam": EXAM_NAME,
        "updated_at": None,
        "items": [],
    }


def load_notebook(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or NOTEBOOK_PATH
    if not p.exists():
        return empty_notebook()
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("exam-error-notebook.json 根节点必须是对象")
    items = data.get("items")
    if items is None:
        data["items"] = []
    elif not isinstance(items, list):
        raise ValueError("items 必须是数组")
    data.setdefault("exam", EXAM_NAME)
    return data


def new_item(
    *,
    question_no: str,
    topic: str,
    reason: str,
    subject: str = "综合",
    source: str = "",
    status: str = "未掌握",
    note: str = "",
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    q = str(question_no or "").strip()
    t = str(topic or "").strip()
    r = str(reason or "").strip()
    if not q:
        raise ValueError("题号不能为空")
    if not t:
        raise ValueError("考点不能为空")
    if not r:
        raise ValueError("一句话原因不能为空")
    subj = str(subject or "综合").strip()
    if subj not in SUBJECTS:
        raise ValueError(f"科目必须是 {' / '.join(SUBJECTS)}")
    st = str(status or "未掌握").strip()
    if st not in STATUSES:
        raise ValueError(f"状态必须是 {' / '.join(STATUSES)}")
    ts = (now or dt.datetime.now()).isoformat(timespec="seconds")
    return {
        "id": uuid.uuid4().hex[:12],
        "created_at": ts,
        "subject": subj,
        "source": str(source or "").strip(),
        "question_no": q,
        "topic": t,
        "reason": r,
        "status": st,
        "note": str(note or "").strip(),
    }


def add_item(notebook: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    data = {
        "exam": notebook.get("exam") or EXAM_NAME,
        "updated_at": notebook.get("updated_at"),
        "items": list(notebook.get("items") or []),
    }
    data["items"].insert(0, item)
    return data


def replace_items(notebook: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    cleaned: list[dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        q = str(raw.get("question_no") or "").strip()
        t = str(raw.get("topic") or "").strip()
        r = str(raw.get("reason") or "").strip()
        if not (q and t and r):
            continue
        subj = str(raw.get("subject") or "综合").strip()
        if subj not in SUBJECTS:
            subj = "综合"
        st = str(raw.get("status") or "未掌握").strip()
        if st not in STATUSES:
            st = "未掌握"
        cleaned.append(
            {
                "id": str(raw.get("id") or uuid.uuid4().hex[:12]),
                "created_at": str(raw.get("created_at") or ""),
                "subject": subj,
                "source": str(raw.get("source") or "").strip(),
                "question_no": q,
                "topic": t,
                "reason": r,
                "status": st,
                "note": str(raw.get("note") or "").strip(),
            }
        )
    return {
        "exam": notebook.get("exam") or EXAM_NAME,
        "updated_at": notebook.get("updated_at"),
        "items": cleaned,
    }


def counts(notebook: dict[str, Any]) -> dict[str, int]:
    items = list(notebook.get("items") or [])
    out = {k: 0 for k in STATUSES}
    out["合计"] = len(items)
    for it in items:
        st = str(it.get("status") or "")
        if st in out:
            out[st] += 1
    return out


def save_notebook(
    notebook: dict[str, Any],
    path: Optional[Path] = None,
    *,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    data = replace_items(notebook, list(notebook.get("items") or []))
    data["updated_at"] = (now or dt.datetime.now()).isoformat(timespec="seconds")
    p = path or NOTEBOOK_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("已保存错题本：%s items=%s", p, len(data["items"]))
    return data


def sync_notebook_to_server(
    *,
    local_path: Optional[Path] = None,
    remote: str = REMOTE_NOTEBOOK,
    timeout: float = 60,
) -> tuple[bool, str]:
    if running_on_server():
        return True, "已在服务器上，无需 scp"
    src = local_path or NOTEBOOK_PATH
    if not src.exists():
        return False, f"本地文件不存在：{src}"
    cmd = ["scp", str(src), remote]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return False, "未找到 scp 命令，请确认 OpenSSH 已安装"
    except subprocess.TimeoutExpired:
        return False, f"scp 超时（>{timeout}s）"
    except Exception as e:
        return False, f"scp 异常：{e}"
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        return False, f"scp 失败 exit={proc.returncode}：{err[:300]}"
    return True, f"已同步到 {remote}"
