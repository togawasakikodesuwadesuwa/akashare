from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from akq.notify.ruankao import set_user_flags
from akq.planner.exam_days import EXAM_DAYS, exam_for
from akq.planner.schedule import (
    ONCE_SLEEP_OBSERVE,
    build_day,
    progress,
    visible_tasks,
)
from akq.planner.store import (
    empty_log,
    load_log,
    save_log,
    set_task,
    upsert_weight,
)

CFG_UNPAID = {
    "enabled": True,
    "region": "浙江",
    "subject": "系统架构设计师",
    "registered": True,
    "paid": False,
}
CFG_PAID = {**CFG_UNPAID, "paid": True}


def _plan(day: dt.date, **kwargs):
    kwargs.setdefault("log", empty_log())
    kwargs.setdefault("portfolio_stale", False)
    kwargs.setdefault("ruankao_cfg", CFG_PAID)
    kwargs.setdefault("now", dt.datetime.combine(day, dt.time(9, 0)))
    if "trading" not in kwargs:
        kwargs["trading"] = day.weekday() < 5
    return build_day(day, **kwargs)


class DailyPlanTests(unittest.TestCase):
    def test_exam_calendar_covers_warmup_to_stop(self) -> None:
        self.assertEqual(exam_for("2026-08-15").subject, "预热")
        self.assertEqual(exam_for("2026-08-17").subject, "综合")
        self.assertEqual(exam_for("2026-10-23").subject, "停笔")
        self.assertGreaterEqual(len(EXAM_DAYS), 70)

    def test_saturday_before_fat_start(self) -> None:
        d = dt.date(2026, 8, 15)
        plan = _plan(d, trading=False, ruankao_cfg=CFG_UNPAID)
        ids = [t.id for t in plan.tasks]
        self.assertIn("exam-pay", ids)
        self.assertIn("exam-study-2026-08-15", ids)
        self.assertIn(ONCE_SLEEP_OBSERVE, ids)
        self.assertIn("once-sleep-booking", ids)
        self.assertNotIn("fat-breakfast", ids)
        self.assertNotIn("stock-morning", ids)
        self.assertFalse(plan.trading)
        self.assertIsNone(plan.fat_day_no)

    def test_monday_has_meals_stock_exam_no_strength(self) -> None:
        d = dt.date(2026, 8, 17)
        plan = _plan(d, trading=True)
        ids = [t.id for t in plan.tasks]
        for need in (
            "fat-weigh",
            "fat-breakfast",
            "fat-lunch",
            "fat-dinner",
            "fat-walk",
            "fat-mint",
            "stock-morning",
            "stock-tail",
            "stock-close",
            "exam-study-2026-08-17",
        ):
            self.assertIn(need, ids)
        self.assertNotIn("fat-strength", ids)
        self.assertEqual(plan.fat_day_no, 2)
        self.assertNotIn("exam-pay", ids)

    def test_tuesday_strength_and_stale_holding(self) -> None:
        d = dt.date(2026, 8, 18)
        plan = _plan(d, trading=True, portfolio_stale=True)
        ids = [t.id for t in plan.tasks]
        self.assertIn("fat-strength", ids)
        self.assertIn("stock-stale", ids)

    def test_mint_stops_after_14_days(self) -> None:
        d = dt.date(2026, 8, 30)
        plan = _plan(d, trading=False)
        ids = [t.id for t in plan.tasks]
        self.assertNotIn("fat-mint", ids)
        self.assertIn("fat-breakfast", ids)

    def test_once_done_hides_sleep_observe(self) -> None:
        d = dt.date(2026, 8, 16)
        log = empty_log()
        log["once_done"] = [ONCE_SLEEP_OBSERVE]
        plan = _plan(d, log=log, trading=False)
        vis = visible_tasks(plan, log)
        self.assertNotIn(ONCE_SLEEP_OBSERVE, [t.id for t in vis])

    def test_progress_and_persist(self) -> None:
        d = dt.date(2026, 8, 17)
        log = empty_log()
        plan = _plan(d, log=log, trading=True)
        n0, total = progress(plan, log)
        self.assertEqual(n0, 0)
        self.assertGreater(total, 5)
        log = set_task(log, day_iso=d.isoformat(), task_id="fat-breakfast", checked=True)
        n1, _ = progress(plan, log)
        self.assertEqual(n1, 1)

    def test_save_roundtrip_weight(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "daily-log.json"
            data = upsert_weight(empty_log(), day_iso="2026-08-16", jin=149.6, waist_cm=97.5)
            saved = save_log(data, path, now=dt.datetime(2026, 8, 16, 7, 0, 0))
            loaded = load_log(path)
            self.assertEqual(loaded["weight_logs"][0]["jin"], 149.6)
            self.assertEqual(loaded["weight_logs"][0]["waist_cm"], 97.5)
            self.assertTrue(saved["updated_at"])
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["days"], {})

    def test_set_paid_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "rk.json"
            path.write_text(
                json.dumps({**CFG_UNPAID, "_comment": "keep"}, ensure_ascii=False),
                encoding="utf-8",
            )
            out = set_user_flags(paid=True, path=path)
            self.assertTrue(out["paid"])
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["_comment"], "keep")
            self.assertTrue(raw["paid"])


if __name__ == "__main__":
    unittest.main()
