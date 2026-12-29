from __future__ import annotations

import logging
import time
from typing import Any, Optional

from sqlalchemy.exc import OperationalError

from akq.backtest.compare import _open_trade_dates
from akq.features.factors import compute_factors_for_date, missing_factor_dates
from akq.pipeline.checkpoint import FACTOR_BATCH_PROGRESS_PATH, save_json, update_pipeline_state

log = logging.getLogger("akq.features.factor_batch")

RETRY_DELAYS = (5, 15, 30, 60, 90)
MAX_RETRIES = 5


def load_progress() -> dict[str, Any]:
    from akq.pipeline.checkpoint import load_json

    return load_json(FACTOR_BATCH_PROGRESS_PATH)


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return True
    if isinstance(exc, OperationalError):
        return True
    msg = str(exc).lower()
    return any(
        k in msg
        for k in ("connection", "lost connection", "lock wait", "can't connect", "timed out", "2013", "2003")
    )


def compute_factor_with_retry(
    trade_date: str,
    *,
    force: bool = False,
    min_rows: int = 4000,
    max_retries: int = MAX_RETRIES,
) -> int:
    from akq.db.engine import get_engine

    last_err: Optional[BaseException] = None
    for attempt in range(max_retries):
        try:
            get_engine().connect().close()
            return compute_factors_for_date(trade_date, force=force, min_rows=min_rows)
        except Exception as e:
            last_err = e
            if attempt >= max_retries - 1 or not _is_retryable(e):
                raise
            wait = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
            log.warning("因子重试 %s 第%s次，%ss 后：%s", trade_date, attempt + 1, wait, e)
            time.sleep(wait)
    if last_err:
        raise last_err
    return -1


def _remaining_dates(all_dates: list[str], *, force: bool, min_rows: int) -> list[str]:
    if force:
        return list(all_dates)
    return missing_factor_dates(all_dates, min_rows=min_rows)


def _build_progress(
    start: str,
    end: str,
    batch_size: int,
    force: bool,
    min_rows: int,
    remaining: list[str],
    failed: dict[str, str],
    done_this_run: list[str],
    failed_this_run: dict[str, str],
    last_completed: Optional[str] = None,
) -> dict[str, Any]:
    all_dates = _open_trade_dates(start, end)
    if force:
        existing_count = len(all_dates) - len(remaining)
    else:
        existing_count = len(all_dates) - len(remaining)
    return {
        "start": start,
        "end": end,
        "batch_size": batch_size,
        "force": force,
        "min_rows": min_rows,
        "expected_dates": len(all_dates),
        "existing_count": existing_count,
        "remaining_count": len(remaining),
        "remaining": remaining[:100],
        "done_this_run": done_this_run,
        "failed_this_run": failed_this_run,
        "failed": failed,
        "last_completed": last_completed,
        "status": "completed" if len(remaining) == 0 else "in_progress",
    }


def save_progress(payload: dict[str, Any]) -> None:
    save_json(FACTOR_BATCH_PROGRESS_PATH, payload)
    # 只更新因子字段，不改写 phase（避免覆盖 signals/done）
    update_pipeline_state(
        factor_existing=payload.get("existing_count"),
        factor_expected=payload.get("expected_dates"),
        factor_remaining=payload.get("remaining_count"),
        factor_status=payload.get("status"),
    )


def run_factor_batch(
    start: str,
    end: str,
    *,
    force: bool = False,
    min_rows: int = 4000,
    batch_size: int = 5,
) -> dict[str, Any]:
    """分批预计算缺失因子；每成功 1 天即 checkpoint。"""
    all_dates = _open_trade_dates(start, end)
    if not all_dates:
        return {"remaining_count": 0, "expected_dates": 0}

    missing = _remaining_dates(all_dates, force=force, min_rows=min_rows)
    prev = load_progress()
    failed_prev: dict[str, str] = dict(prev.get("failed") or {})
    retry_failed = [d for d in failed_prev if d in missing]
    other = [d for d in missing if d not in retry_failed]
    queue = retry_failed + other
    batch = queue[: max(1, int(batch_size))]

    done_this_run: list[str] = []
    failed_this_run: dict[str, str] = {}
    last_completed: Optional[str] = None

    log.info("因子分批：剩余 %s，本批 %s（%s ~ %s）", len(queue), len(batch), start, end)

    for i, d in enumerate(batch, start=1):
        try:
            rows = compute_factor_with_retry(d, force=force, min_rows=min_rows)
            if rows >= 0:
                done_this_run.append(d)
                failed_prev.pop(d, None)
                last_completed = d
            else:
                err = "upsert returned negative"
                failed_this_run[d] = err
                failed_prev[d] = err
        except Exception as e:
            err = repr(e)
            failed_this_run[d] = err
            failed_prev[d] = err
            log.warning("因子失败 %s: %s", d, e)

        remaining_now = _remaining_dates(all_dates, force=force, min_rows=min_rows)

        partial = _build_progress(
            start,
            end,
            batch_size,
            force,
            min_rows,
            remaining_now,
            failed_prev,
            done_this_run,
            failed_this_run,
            last_completed,
        )
        save_progress(partial)

        if i % 5 == 0 or i == len(batch):
            log.info(
                "  因子本批 %s/%s | 总 %s/%s",
                i,
                len(batch),
                partial["existing_count"],
                partial["expected_dates"],
            )

    remaining = _remaining_dates(all_dates, force=force, min_rows=min_rows)

    payload = _build_progress(
        start,
        end,
        batch_size,
        force,
        min_rows,
        remaining,
        failed_prev,
        done_this_run,
        failed_this_run,
        last_completed,
    )
    save_progress(payload)
    log.info(
        "因子分批完成：已有 %s/%s，剩余 %s",
        payload["existing_count"],
        payload["expected_dates"],
        payload["remaining_count"],
    )
    return payload


def run_factor_batches_until_done(
    start: str,
    end: str,
    *,
    force: bool = False,
    min_rows: int = 4000,
    batch_size: int = 5,
    max_batches: int = 9999,
    pause_sec: float = 2.0,
) -> dict[str, Any]:
    last: dict[str, Any] = {}
    for n in range(1, max_batches + 1):
        last = run_factor_batch(start, end, force=force, min_rows=min_rows, batch_size=batch_size)
        if last.get("remaining_count", 0) <= 0:
            log.info("因子全部完成（共 %s 批）", n)
            break
        log.info("因子第 %s 批结束，剩余 %s", n, last["remaining_count"])
        time.sleep(pause_sec)
    return last
