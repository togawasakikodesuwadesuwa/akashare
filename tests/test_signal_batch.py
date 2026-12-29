import unittest
from unittest.mock import patch


class SignalBatchTests(unittest.TestCase):
    def test_pick_signal_dates(self) -> None:
        from akq.backtest.signal_batch import pick_signal_dates

        # 不依赖 MySQL：用固定交易日序列验证步长与末日补齐
        fake_dates = [
            "20210104",
            "20210105",
            "20210106",
            "20210107",
            "20210108",
            "20210111",
            "20210112",
            "20210113",
            "20210114",
            "20210115",
            "20210118",
            "20210119",
            "20210120",
        ]
        with patch("akq.backtest.signal_batch._open_trade_dates", return_value=fake_dates):
            dates = pick_signal_dates("20210104", "20210120", step=5)
        self.assertTrue(dates)
        self.assertEqual(dates[0], "20210104")
        self.assertEqual(dates[-1], "20210120")
        self.assertIn("20210104", dates)
        self.assertIn("20210111", dates)
        self.assertIn("20210118", dates)

    def test_signal_batch_progress_path_per_strategy(self) -> None:
        import tempfile
        from pathlib import Path

        from akq.pipeline import checkpoint as cp

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with patch.object(cp, "REPORTS_DIR", tmp):
                self.assertEqual(
                    cp.signal_batch_progress_path("v5"),
                    tmp / "signal_batch_progress_v5.json",
                )
                self.assertNotEqual(
                    cp.signal_batch_progress_path("v6"),
                    cp.signal_batch_progress_path("v5"),
                )

    def test_progress_roundtrip(self) -> None:
        import tempfile
        from pathlib import Path

        from akq.backtest import signal_batch as sb
        from akq.pipeline import checkpoint as cp

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with patch.object(cp, "REPORTS_DIR", tmp):
                sb.save_progress({"strategy_id": "v6", "remaining_count": 3, "failed": {}})
                loaded = sb.load_progress("v6")
                self.assertEqual(loaded["remaining_count"], 3)
                self.assertIn("updated_at", loaded)


if __name__ == "__main__":
    unittest.main()
