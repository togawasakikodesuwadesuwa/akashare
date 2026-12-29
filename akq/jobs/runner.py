from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import datetime as dt
from pathlib import Path
from typing import Any, Optional

from akq.pipeline.checkpoint import (
    ACTIVE_JOB_PATH,
    REPORTS_DIR,
    load_json,
    save_json,
)

log = logging.getLogger("akq.jobs.runner")

JOB_LOG_PATH = Path("logs/job_stdout.log")
CONDA_PYTHON = Path(r"D:\conda\python.exe")


def resolve_python() -> str:
    env = os.environ.get("AKQ_PYTHON", "").strip()
    if env and Path(env).exists():
        return env
    venv_py = Path.cwd() / ".venv" / "bin" / "python"
    if venv_py.exists():
        return str(venv_py)
    if CONDA_PYTHON.exists():
        return str(CONDA_PYTHON)
    return sys.executable


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _save_active_job(payload: dict[str, Any]) -> None:
    save_json(ACTIVE_JOB_PATH, payload)


def get_active_job() -> dict[str, Any]:
    job = load_json(ACTIVE_JOB_PATH)
    if not job:
        return {}
    pid = int(job.get("pid") or 0)
    if job.get("status") == "running" and pid and not pid_alive(pid):
        job["status"] = "finished"
        job["finished_at"] = job.get("updated_at")
        _save_active_job(job)
    return job


def is_job_running() -> bool:
    job = get_active_job()
    return job.get("status") == "running" and pid_alive(int(job.get("pid") or 0))


def _build_pipeline_command(params: dict[str, Any]) -> list[str]:
    py = resolve_python()
    cmd = [
        py,
        "-m",
        "jobs.resume_pipeline",
        "--start",
        str(params.get("start", "20210104")),
        "--end",
        str(params.get("end", "20260707")),
        "--strategy",
        str(params.get("strategy", "v6")),
        "--signal-step",
        str(params.get("signal_step", 5)),
        "--factor-batch-size",
        str(params.get("factor_batch_size", 5)),
        "--signal-batch-size",
        str(params.get("signal_batch_size", 10)),
        "--max-batches",
        str(params.get("max_batches", 30)),
    ]
    if params.get("skip_factors", True):
        cmd.append("--skip-factors")
    if params.get("skip_backtest"):
        cmd.append("--skip-backtest")
    if params.get("force_backtest"):
        cmd.append("--force-backtest")
    return cmd


def _build_update_data_command(params: dict[str, Any]) -> list[str]:
    py = resolve_python()
    cmd = [py, "-m", "jobs.update_data"]
    if params.get("start") and params.get("end"):
        cmd.extend(["--start", str(params["start"]), "--end", str(params["end"])])
    else:
        cmd.extend(["--days", str(params.get("days", 30))])
    if params.get("force_index"):
        cmd.append("--force-index")
    return cmd


def start_job(job_type: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """启动后台子进程任务；若已有存活任务则抛出 RuntimeError。

    按项目约定：重计算必须在服务器执行。本机仪表盘禁止直接拉起 pipeline/update_data。
    设置环境变量 AKQ_ALLOW_LOCAL_JOBS=1 可临时解除（仅调试）。
    """
    allow_local = os.environ.get("AKQ_ALLOW_LOCAL_JOBS", "").strip() in ("1", "true", "TRUE")
    if not allow_local and job_type in ("pipeline", "update_data"):
        raise RuntimeError(
            "本机禁止启动重计算任务（pipeline/update_data）。"
            "请在服务器执行：python scripts/remote_exec.py "
            f"{'factors' if job_type == 'pipeline' else 'daily'} "
            "（或 status / pull-reports 仅查看）。"
            "调试可设 AKQ_ALLOW_LOCAL_JOBS=1。"
        )

    if is_job_running():
        job = get_active_job()
        raise RuntimeError(
            f"已有任务运行中：{job.get('job_type')} PID={job.get('pid')}"
        )

    params = dict(params or {})
    if job_type == "pipeline":
        cmd = _build_pipeline_command(params)
    elif job_type == "update_data":
        cmd = _build_update_data_command(params)
    else:
        raise ValueError(f"未知任务类型：{job_type}")

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    JOB_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(JOB_LOG_PATH, "a", encoding="utf-8")
    log_file.write(f"\n--- job start {dt.datetime.now().isoformat()} {job_type} ---\n")
    log_file.flush()

    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]

    proc = subprocess.Popen(
        cmd,
        cwd=str(Path.cwd()),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )

    payload = {
        "job_type": job_type,
        "pid": proc.pid,
        "command": cmd,
        "params": params,
        "status": "running",
        "started_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    _save_active_job(payload)
    log.info("已启动任务 %s PID=%s", job_type, proc.pid)
    return payload


def tail_log(path: str = "logs/app.log", lines: int = 30) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    rows = text.splitlines()
    return "\n".join(rows[-lines:])
