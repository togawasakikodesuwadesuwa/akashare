from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class JobRunnerTests(unittest.TestCase):
    def test_pid_alive_false_for_zero(self) -> None:
        from akq.jobs.runner import pid_alive

        self.assertFalse(pid_alive(0))

    def test_resolve_python_prefers_env(self) -> None:
        import os
        import tempfile

        from akq.jobs.runner import resolve_python

        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "py.exe"
            fake.write_text("", encoding="utf-8")
            old = os.environ.get("AKQ_PYTHON")
            os.environ["AKQ_PYTHON"] = str(fake)
            try:
                self.assertEqual(resolve_python(), str(fake))
            finally:
                if old is None:
                    os.environ.pop("AKQ_PYTHON", None)
                else:
                    os.environ["AKQ_PYTHON"] = old

    def test_start_job_rejects_local_heavy_by_default(self) -> None:
        import os

        from akq.jobs import runner as r

        old = os.environ.pop("AKQ_ALLOW_LOCAL_JOBS", None)
        try:
            with self.assertRaises(RuntimeError) as ctx:
                r.start_job("pipeline", {"start": "20210104", "end": "20260707"})
            self.assertIn("本机禁止", str(ctx.exception))
        finally:
            if old is not None:
                os.environ["AKQ_ALLOW_LOCAL_JOBS"] = old

    def test_start_job_rejects_when_running(self) -> None:
        import os

        from akq.jobs import runner as r

        old = os.environ.get("AKQ_ALLOW_LOCAL_JOBS")
        os.environ["AKQ_ALLOW_LOCAL_JOBS"] = "1"
        try:
            with patch.object(r, "is_job_running", return_value=True):
                with self.assertRaises(RuntimeError):
                    r.start_job("pipeline", {"start": "20210104", "end": "20260707"})
        finally:
            if old is None:
                os.environ.pop("AKQ_ALLOW_LOCAL_JOBS", None)
            else:
                os.environ["AKQ_ALLOW_LOCAL_JOBS"] = old

    def test_get_unified_task_status_mock_db(self) -> None:
        from akq.pipeline import checkpoint as cp

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with patch.object(cp, "REPORTS_DIR", tmp), patch.object(
                cp, "PIPELINE_STATE_PATH", tmp / "pipeline_state.json"
            ), patch.object(
                cp, "FACTOR_BATCH_PROGRESS_PATH", tmp / "factor.json"
            ), patch.object(
                cp, "DATA_UPDATE_PROGRESS_PATH", tmp / "data.json"
            ), patch.object(cp, "ACTIVE_JOB_PATH", tmp / "active.json"), patch(
                "akq.backtest.compare._open_trade_dates",
                lambda s, e: ["20210104", "20210105"],
            ), patch(
                "akq.backtest.signal_batch.pick_signal_dates",
                lambda s, e, step: ["20210104"],
            ), patch(
                "akq.backtest.signal_batch.missing_signal_dates",
                lambda s, e, step, sid: [],
            ), patch(
                "akq.features.factors.missing_factor_dates",
                lambda dates, min_rows=4000: [],
            ), patch("akq.jobs.runner.get_active_job", lambda: {}):
                (tmp / "signal_batch_progress_v6.json").write_text(
                    json.dumps({"last_completed": "20260601", "expected_dates": 268}),
                    encoding="utf-8",
                )
                status = cp.get_unified_task_status()
                self.assertEqual(status["pipeline"]["signals_existing"], 1)
                self.assertEqual(status["pipeline"]["signal_progress"]["last_completed"], "20260601")


if __name__ == "__main__":
    unittest.main()
