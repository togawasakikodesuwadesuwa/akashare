from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("akq.pipeline.checkpoint")

REPORTS_DIR = Path("reports")
PIPELINE_STATE_PATH = REPORTS_DIR / "pipeline_state.json"
FACTOR_BATCH_PROGRESS_PATH = REPORTS_DIR / "factor_batch_progress.json"
# 兼容旧路径；新代码请用 signal_batch_progress_path(strategy_id)
SIGNAL_BATCH_PROGRESS_PATH = REPORTS_DIR / "signal_batch_progress.json"
SERVER_RUN_STATUS_PATH = REPORTS_DIR / "server_run_status.json"
DATA_UPDATE_PROGRESS_PATH = REPORTS_DIR / "data_update_progress.json"
ACTIVE_JOB_PATH = REPORTS_DIR / "active_job.json"


def signal_batch_progress_path(strategy_id: str = "v6") -> Path:
    """按策略隔离的信号分批 checkpoint，避免 v1–v6 连跑互相覆盖。"""
    sid = (strategy_id or "v6").strip().lower()
    return REPORTS_DIR / f"signal_batch_progress_{sid}.json"


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        log.warning("进度文件损坏，将重建：%s", path)
        return {}


def save_json(path: Path, payload: dict[str, Any]) -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    payload["updated_at"] = _now_iso()
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def update_pipeline_state(**kwargs: Any) -> dict[str, Any]:
    state = load_json(PIPELINE_STATE_PATH)
    state.update(kwargs)
    state["updated_at"] = _now_iso()
    save_json(PIPELINE_STATE_PATH, state)
    return state


def get_pipeline_state() -> dict[str, Any]:
    return load_json(PIPELINE_STATE_PATH)


def latest_backtest_report(start: str, end: str) -> Path | None:
    pattern = f"backtest_compare_{start}_{end}_*.md"
    files = sorted(REPORTS_DIR.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def save_data_update_progress(payload: dict[str, Any]) -> None:
    save_json(DATA_UPDATE_PROGRESS_PATH, payload)


def save_server_run_status(payload: dict[str, Any]) -> None:
    save_json(SERVER_RUN_STATUS_PATH, payload)


def get_server_run_status() -> dict[str, Any]:
    return load_json(SERVER_RUN_STATUS_PATH)


def get_unified_task_status(
    start: str = "20210104",
    end: str = "20260707",
    strategy: str = "v6",
    signal_step: int = 5,
) -> dict[str, Any]:
    """聚合 active_job、checkpoint 文件与 DB 计数，供仪表盘展示。"""
    from akq.backtest.compare import _open_trade_dates
    from akq.backtest.signal_batch import missing_signal_dates, pick_signal_dates
    from akq.features.factors import missing_factor_dates
    from akq.jobs.runner import get_active_job

    all_dates = _open_trade_dates(start, end)
    pick = pick_signal_dates(start, end, signal_step)
    sig_missing = missing_signal_dates(start, end, signal_step, strategy)
    fac_missing = missing_factor_dates(all_dates)
    report = latest_backtest_report(start, end)

    sig_prog = load_json(signal_batch_progress_path(strategy))
    fac_prog = load_json(FACTOR_BATCH_PROGRESS_PATH)
    data_prog = load_json(DATA_UPDATE_PROGRESS_PATH)
    pipeline_state = get_pipeline_state()
    active_job = get_active_job()

    sig_existing = len(pick) - len(sig_missing)
    sig_expected = len(pick)

    return {
        "active_job": active_job,
        "job_running": active_job.get("status") == "running",
        "pipeline": {
            "start": start,
            "end": end,
            "strategy": strategy,
            "signal_step": signal_step,
            "signals_existing": sig_existing,
            "signals_expected": sig_expected,
            "signals_remaining": len(sig_missing),
            "signals_pct": (sig_existing / sig_expected) if sig_expected else 0.0,
            "factors_existing": len(all_dates) - len(fac_missing),
            "factors_expected": len(all_dates),
            "factors_remaining": len(fac_missing),
            "backtest_report": str(report) if report else None,
            "state": pipeline_state,
            "signal_progress": sig_prog,
            "factor_progress": fac_prog,
            "remaining_dates": sig_missing[:20],
        },
        "data_update": data_prog,
    }
