from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Any, Optional

from sqlalchemy.exc import OperationalError

from akq.backtest.compare import _open_trade_dates
from akq.pipeline.checkpoint import (
    save_json,
    signal_batch_progress_path,
    update_pipeline_state,
)

log = logging.getLogger("akq.backtest.signal_batch")

RETRY_DELAYS = (5, 15, 30, 60, 90)
MAX_RETRIES = 5


def pick_signal_dates(start: str, end: str, step: int) -> list[str]:
    dates = _open_trade_dates(start, end)
    if not dates:
        return []
    pick = list(dates[:: max(1, int(step))])
    if dates[-1] not in pick:
        pick.append(dates[-1])
    return pick


def purge_strategy_signals(strategy_id: str, start: str, end: str) -> int:
    """删除区间内某策略的全部 sig_targets（用于核心切换后重算）。"""
    from akq.db.engine import get_engine
    from sqlalchemy import text

    d0 = dt.datetime.strptime(start, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end, "%Y%m%d").date()
    with get_engine().connect() as conn:
        r = conn.execute(
            text(
                "DELETE FROM sig_targets "
                "WHERE strategy_id = :sid AND trade_date >= :d0 AND trade_date <= :d1"
            ),
            {"sid": strategy_id, "d0": d0, "d1": d1},
        )
        conn.commit()
        n = int(r.rowcount or 0)
    log.info("已清除 sig_targets %s：%s 行（%s ~ %s）", strategy_id, n, start, end)
    return n


def missing_signal_dates(
    start: str,
    end: str,
    step: int,
    strategy_id: str,
) -> list[str]:
    from akq.db.engine import get_engine
    from sqlalchemy import text

    pick = pick_signal_dates(start, end, step)
    if not pick:
        return []

    d0 = dt.datetime.strptime(start, "%Y%m%d").date()
    d1 = dt.datetime.strptime(end, "%Y%m%d").date()
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT DISTINCT trade_date FROM sig_targets "
                "WHERE strategy_id = :sid AND trade_date >= :d0 AND trade_date <= :d1"
            ),
            {"sid": strategy_id, "d0": d0, "d1": d1},
        ).fetchall()

    existing = {
        r[0] if isinstance(r[0], dt.date) else dt.datetime.strptime(str(r[0])[:10], "%Y-%m-%d").date()
        for r in rows
    }
    return [d for d in pick if dt.datetime.strptime(d, "%Y%m%d").date() not in existing]


def load_progress(strategy_id: str = "v6") -> dict[str, Any]:
    from akq.pipeline.checkpoint import load_json

    path = signal_batch_progress_path(strategy_id)
    data = load_json(path)
    if data:
        return data
    # 迁移：旧版单文件 checkpoint
    from akq.pipeline.checkpoint import SIGNAL_BATCH_PROGRESS_PATH

    legacy = load_json(SIGNAL_BATCH_PROGRESS_PATH)
    if legacy and legacy.get("strategy_id", strategy_id) == strategy_id:
        return legacy
    return {}


def _build_progress_payload(
    start: str,
    end: str,
    strategy_id: str,
    signal_step: int,
    batch_size: int,
    remaining: list[str],
    failed: dict[str, str],
    done_this_run: list[str],
    failed_this_run: dict[str, str],
    last_completed: Optional[str] = None,
) -> dict[str, Any]:
    pick_total = len(pick_signal_dates(start, end, signal_step))
    existing_count = pick_total - len(remaining)
    return {
        "start": start,
        "end": end,
        "strategy_id": strategy_id,
        "signal_step": signal_step,
        "batch_size": batch_size,
        "expected_dates": pick_total,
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
    sid = str(payload.get("strategy_id") or "v6")
    path = signal_batch_progress_path(sid)
    save_json(path, payload)
    remaining = int(payload.get("remaining_count") or 0)
    status = payload.get("status")
    update_pipeline_state(
        phase="done" if remaining == 0 and status == "completed" else "signals",
        strategy_id=sid,
        strategy=sid,
        signal_existing=payload.get("existing_count"),
        signal_expected=payload.get("expected_dates"),
        signal_remaining=payload.get("remaining_count"),
        signal_status=payload.get("status"),
    )


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return True
    if isinstance(exc, OperationalError):
        return True
    msg = str(exc).lower()
    return any(
        k in msg
        for k in (
            "connection",
            "lost connection",
            "lock wait",
            "can't connect",
            "timed out",
            "10051",
            "10053",
            "10060",
            "2013",
            "2003",
        )
    )


def run_signal_with_retry(
    trade_date: str,
    strategy_id: str,
    *,
    check_news: bool = False,
    init_cash: Optional[float] = None,
    max_retries: int = MAX_RETRIES,
) -> None:
    from akq.db.engine import get_engine
    from akq.signals.pipeline import run_signal_for_date

    last_err: Optional[BaseException] = None
    for attempt in range(max_retries):
        try:
            # 长任务前丢弃可能已断开的连接
            get_engine().connect().close()
            run_signal_for_date(
                trade_date=trade_date,
                strategy_id=strategy_id,
                check_news=check_news,
                skip_factors_if_exists=True,
                init_cash=init_cash,
            )
            return
        except Exception as e:
            last_err = e
            if attempt >= max_retries - 1 or not _is_retryable(e):
                raise
            wait = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
            log.warning(
                "信号重试 %s %s 第%s次，%ss 后重试：%s",
                strategy_id,
                trade_date,
                attempt + 1,
                wait,
                e,
            )
            time.sleep(wait)
    if last_err:
        raise last_err


def run_signal_batch(
    start: str,
    end: str,
    strategy_id: str = "v6",
    signal_step: int = 5,
    batch_size: int = 10,
    check_news: bool = False,
    init_cash: Optional[float] = None,
) -> dict[str, Any]:
    """
    分批补全缺失信号；每成功 1 天即写入 checkpoint（断网可续）。
    """
    missing = missing_signal_dates(start, end, signal_step, strategy_id)
    prev = load_progress(strategy_id)
    failed_prev: dict[str, str] = dict(prev.get("failed") or {})

    retry_failed = [d for d in failed_prev if d in missing]
    other = [d for d in missing if d not in retry_failed]
    queue = retry_failed + other

    batch = queue[: max(1, int(batch_size))]
    done_this_run: list[str] = []
    failed_this_run: dict[str, str] = {}
    last_completed: Optional[str] = None

    log.info(
        "信号分批：剩余 %s，本批 %s（strategy=%s step=%s）",
        len(queue),
        len(batch),
        strategy_id,
        signal_step,
    )

    for i, d in enumerate(batch, start=1):
        try:
            run_signal_with_retry(d, strategy_id, check_news=check_news, init_cash=init_cash)
            done_this_run.append(d)
            failed_prev.pop(d, None)
            last_completed = d
        except Exception as e:
            err = repr(e)
            failed_this_run[d] = err
            failed_prev[d] = err
            log.warning("信号失败 %s %s: %s", strategy_id, d, e)

        # 每处理 1 天即落盘，避免整批丢失
        remaining_now = missing_signal_dates(start, end, signal_step, strategy_id)
        partial = _build_progress_payload(
            start,
            end,
            strategy_id,
            signal_step,
            batch_size,
            remaining_now,
            failed_prev,
            done_this_run,
            failed_this_run,
            last_completed=last_completed,
        )
        save_progress(partial)

        if i % 5 == 0 or i == len(batch):
            log.info(
                "  本批进度 %s/%s | 总进度 %s/%s",
                i,
                len(batch),
                partial["existing_count"],
                partial["expected_dates"],
            )

    remaining = missing_signal_dates(start, end, signal_step, strategy_id)
    payload = _build_progress_payload(
        start,
        end,
        strategy_id,
        signal_step,
        batch_size,
        remaining,
        failed_prev,
        done_this_run,
        failed_this_run,
        last_completed=last_completed,
    )
    save_progress(payload)
    log.info(
        "信号分批完成：已有 %s/%s，剩余 %s，checkpoint %s",
        payload["existing_count"],
        payload["expected_dates"],
        payload["remaining_count"],
        signal_batch_progress_path(strategy_id),
    )
    return payload


def run_signal_batches_until_done(
    start: str,
    end: str,
    strategy_id: str = "v6",
    signal_step: int = 5,
    batch_size: int = 10,
    max_batches: int = 9999,
    pause_sec: float = 2.0,
    init_cash: Optional[float] = None,
) -> dict[str, Any]:
    """连续跑多批直到 remaining=0 或达到 max_batches。"""
    last: dict[str, Any] = {}
    for n in range(1, max_batches + 1):
        last = run_signal_batch(
            start=start,
            end=end,
            strategy_id=strategy_id,
            signal_step=signal_step,
            batch_size=batch_size,
            init_cash=init_cash,
        )
        if last.get("remaining_count", 0) <= 0:
            log.info("信号全部完成（共 %s 批）", n)
            break
        log.info("第 %s 批结束，剩余 %s，%ss 后继续…", n, last["remaining_count"], pause_sec)
        time.sleep(pause_sec)
    return last
