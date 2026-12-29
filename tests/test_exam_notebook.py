from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from akq.exam.notebook import (
    add_item,
    counts,
    load_notebook,
    new_item,
    replace_items,
    save_notebook,
)


class ExamNotebookTests(unittest.TestCase):
    def test_new_item_requires_three_fields(self) -> None:
        with self.assertRaises(ValueError):
            new_item(question_no="", topic="质量属性", reason="混了")
        with self.assertRaises(ValueError):
            new_item(question_no="12", topic="", reason="混了")
        with self.assertRaises(ValueError):
            new_item(question_no="12", topic="质量属性", reason="")

    def test_add_and_count(self) -> None:
        nb = {"exam": "系统架构设计师", "items": []}
        item = new_item(question_no="12", topic="质量属性", reason="把可用性当成可靠性")
        nb = add_item(nb, item)
        self.assertEqual(counts(nb)["合计"], 1)
        self.assertEqual(counts(nb)["未掌握"], 1)

    def test_save_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "nb.json"
            self.assertEqual(load_notebook(path)["items"], [])
            item = new_item(
                question_no="3",
                topic="架构风格",
                reason="没认出管道-过滤器",
                subject="案例",
                source="套1",
            )
            saved = save_notebook(add_item(load_notebook(path), item), path)
            loaded = load_notebook(path)
            self.assertEqual(len(loaded["items"]), 1)
            self.assertEqual(loaded["items"][0]["question_no"], "3")
            self.assertEqual(loaded["exam"], "系统架构设计师")
            self.assertTrue(saved["updated_at"])
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["items"][0]["subject"], "案例")

    def test_replace_drops_empty_rows(self) -> None:
        nb = replace_items(
            {},
            [
                {"question_no": "1", "topic": "安全", "reason": "内外网没写网关"},
                {"question_no": "", "topic": "x", "reason": "y"},
            ],
        )
        self.assertEqual(len(nb["items"]), 1)
        self.assertEqual(nb["items"][0]["status"], "未掌握")


if __name__ == "__main__":
    unittest.main()
