from __future__ import annotations

import unittest

import pandas as pd

from akq.dashboard.formatters import fmt_amount, fmt_pct


class FormattersTests(unittest.TestCase):
    def test_fmt_pct(self) -> None:
        self.assertEqual(fmt_pct(0.0523), "5.23%")
        self.assertEqual(fmt_pct(None), "-")

    def test_fmt_amount_yi(self) -> None:
        self.assertEqual(fmt_amount(1.5e8), "1.50亿")


class MarketBreadthLogicTests(unittest.TestCase):
    def test_breadth_from_snapshot(self) -> None:
        df = pd.DataFrame(
            {
                "pct_chg": [0.02, -0.01, 0.0, 0.10, -0.11],
                "amount": [1e8, 2e8, 3e8, 4e8, 5e8],
            }
        )
        pct = df["pct_chg"].astype(float)
        up = int((pct > 0).sum())
        down = int((pct < 0).sum())
        flat = int((pct == 0).sum())
        self.assertEqual(up, 2)
        self.assertEqual(down, 2)
        self.assertEqual(flat, 1)
        self.assertEqual(int((pct >= 0.099).sum()), 1)
        self.assertEqual(int((pct <= -0.099).sum()), 1)


class RankingsSortTests(unittest.TestCase):
    def test_sort_pct_desc(self) -> None:
        df = pd.DataFrame({"symbol": ["a", "b", "c"], "pct_chg": [0.01, 0.05, -0.02]})
        out = df.sort_values("pct_chg", ascending=False).head(2)
        self.assertEqual(out.iloc[0]["symbol"], "b")
        self.assertEqual(out.iloc[1]["symbol"], "a")


if __name__ == "__main__":
    unittest.main()
