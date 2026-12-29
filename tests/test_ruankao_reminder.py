from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from akq.notify.ruankao import (
    H2_WINDOWS,
    build_reminder,
    load_user_config,
    phase_for,
    resolve_user_window,
    window_status,
)


class RuankaoReminderTests(unittest.TestCase):
    def test_phase_signup_admit_exam_done(self) -> None:
        self.assertEqual(phase_for(dt.datetime(2026, 8, 15, 10, 0)), "signup")
        self.assertEqual(phase_for(dt.datetime(2026, 10, 20, 10, 0)), "admit")
        self.assertEqual(phase_for(dt.datetime(2026, 10, 24, 10, 0)), "exam")
        self.assertEqual(phase_for(dt.datetime(2026, 10, 28, 10, 0)), "done")

    def test_zhejiang_open_and_closing_soon(self) -> None:
        now = dt.datetime(2026, 8, 15, 10, 0)
        w = resolve_user_window("浙江省", H2_WINDOWS)
        assert w is not None
        self.assertEqual(window_status(w, now), "open")
        msg = build_reminder(now, config={"enabled": True, "region": "杭州", "subject": "软件设计师"})
        assert msg is not None
        title, content = msg
        self.assertIn("2026-08-15", title)
        self.assertIn("浙江", content)
        self.assertIn("报名中", content)
        self.assertIn("软件设计师", content)
        self.assertIn("即将截止", content)
        self.assertIn("即将开报", content)
        self.assertIn("广东", content)
        self.assertIn("bm.ruankao.org.cn", content)

    def test_jiangsu_upcoming_then_open(self) -> None:
        w = resolve_user_window("江苏", H2_WINDOWS)
        assert w is not None
        self.assertEqual(window_status(w, dt.datetime(2026, 8, 16, 10, 0)), "upcoming")
        self.assertEqual(window_status(w, dt.datetime(2026, 8, 17, 9, 0)), "open")

    def test_disabled_and_done_return_none(self) -> None:
        now = dt.datetime(2026, 8, 15, 10, 0)
        self.assertIsNone(build_reminder(now, config={"enabled": False}))
        self.assertIsNone(build_reminder(dt.datetime(2026, 11, 1, 10, 0), config={"enabled": True}))

    def test_registered_changes_checklist(self) -> None:
        now = dt.datetime(2026, 8, 18, 10, 0)
        _, content = build_reminder(now, config={"enabled": True, "registered": True, "paid": False})  # type: ignore[misc]
        self.assertIn("审核", content)
        self.assertIn("缴费", content)

    def test_load_user_config_partial(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cfg.json"
            p.write_text(json.dumps({"region": "上海"}), encoding="utf-8")
            cfg = load_user_config(p)
            self.assertTrue(cfg["enabled"])
            self.assertEqual(cfg["region"], "上海")
            self.assertFalse(cfg["registered"])


if __name__ == "__main__":
    unittest.main()
