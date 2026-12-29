"""今日待办勾选与体重记录：本地 JSON，仪表盘读写，可 scp 到服务器。"""

from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Optional

from akq.portfolio.profile import running_on_server

log = logging.getLogger("akq.planner.store")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_PATH = _PROJECT_ROOT / "data" / "daily-log.json"
REMOTE_LOG = "akq:/opt/akq/data/daily-log.json"


def empty_log() -> dict[str, Any]:
    return {
        "updated_at": None,
        "once_done": [],
        "days": {},
        "weight_logs": [],
    }


def load_log(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or LOG_PATH
    base = empty_log()
    if not p.exists():
        return base
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("daily-log.json 根节点必须是对象")
    base.update(data)
    if not isinstance(base.get("once_done"), list):
        base["once_done"] = []
    if not isinstance(base.get("days"), dict):
        base["days"] = {}
    if not isinstance(base.get("weight_logs"), list):
        base["weight_logs"] = []
    return base


def _clean_log(raw: dict[str, Any]) -> dict[str, Any]:
    once = []
    seen: set[str] = set()
    for x in raw.get("once_done") or []:
        s = str(x).strip()
        if s and s not in seen:
            once.append(s)
            seen.add(s)
    days: dict[str, Any] = {}
    for k, v in (raw.get("days") or {}).items():
        if not isinstance(v, dict):
            continue
        done = []
        dseen: set[str] = set()
        for x in v.get("done") or []:
            s = str(x).strip()
            if s and s not in dseen:
                done.append(s)
                dseen.add(s)
        days[str(k)] = {"done": done}
    weights: list[dict[str, Any]] = []
    for row in raw.get("weight_logs") or []:
        if not isinstance(row, dict):
            continue
        date_s = str(row.get("date") or "").strip()
        if not date_s:
            continue
        try:
            jin = float(row.get("jin"))
        except (TypeError, ValueError):
            continue
        item: dict[str, Any] = {"date": date_s, "jin": round(jin, 2)}
        waist = row.get("waist_cm")
        if waist is not None and waist != "":
            try:
                item["waist_cm"] = round(float(waist), 1)
            except (TypeError, ValueError):
                pass
        weights.append(item)
    weights.sort(key=lambda r: r["date"])
    return {
        "updated_at": raw.get("updated_at"),
        "once_done": once,
        "days": days,
        "weight_logs": weights,
    }


def save_log(
    data: dict[str, Any],
    path: Optional[Path] = None,
    *,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    cleaned = _clean_log(data)
    cleaned["updated_at"] = (now or dt.datetime.now()).isoformat(timespec="seconds")
    p = path or LOG_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("已保存今日待办：%s", p)
    return cleaned


def day_done(data: dict[str, Any], day_iso: str) -> set[str]:
    rec = (data.get("days") or {}).get(day_iso) or {}
    return {str(x) for x in rec.get("done") or []}


def once_done(data: dict[str, Any]) -> set[str]:
    return {str(x) for x in data.get("once_done") or []}


def set_task(
    data: dict[str, Any],
    *,
    day_iso: str,
    task_id: str,
    checked: bool,
    once: bool = False,
) -> dict[str, Any]:
    out = dict(data)
    if once:
        s = set(once_done(out))
        if checked:
            s.add(task_id)
        else:
            s.discard(task_id)
        out["once_done"] = sorted(s)
        return out
    days = dict(out.get("days") or {})
    rec = dict(days.get(day_iso) or {"done": []})
    done = set(rec.get("done") or [])
    if checked:
        done.add(task_id)
    else:
        done.discard(task_id)
    rec["done"] = sorted(done)
    days[day_iso] = rec
    out["days"] = days
    return out


def upsert_weight(
    data: dict[str, Any],
    *,
    day_iso: str,
    jin: float,
    waist_cm: Optional[float] = None,
) -> dict[str, Any]:
    out = dict(data)
    rows = [r for r in (out.get("weight_logs") or []) if str(r.get("date")) != day_iso]
    item: dict[str, Any] = {"date": day_iso, "jin": round(float(jin), 2)}
    if waist_cm is not None and float(waist_cm) > 0:
        item["waist_cm"] = round(float(waist_cm), 1)
    rows.append(item)
    rows.sort(key=lambda r: str(r.get("date")))
    out["weight_logs"] = rows
    return out


def recent_weight_avg(data: dict[str, Any], *, n: int = 7) -> Optional[float]:
    rows = list(data.get("weight_logs") or [])
    if not rows:
        return None
    last = rows[-n:]
    vals = [float(r["jin"]) for r in last if r.get("jin") is not None]
    if not vals:
        return None
    return round(sum(vals) / len(vals), 2)


def sync_log_to_server(
    *,
    local_path: Optional[Path] = None,
    remote: str = REMOTE_LOG,
    timeout: float = 60,
) -> tuple[bool, str]:
    if running_on_server():
        return True, "已在服务器上，无需 scp"
    src = local_path or LOG_PATH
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
