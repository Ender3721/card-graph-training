from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cardgraph.data import load_corpus, read_json, replace_file
from cardgraph.evaluate import evaluate
from cardgraph.model import Student, train
from cardgraph.web_workspace import Conflict, EXAMPLES, Workspace


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.ws = Workspace(self.root)

    def test_stale_drafts_cannot_replace_a_reviewed_graph(self):
        doc = self.ws.import_source(dict(title="支架", family="现场", text="备齐支架。逐一登记。", split="train"))
        update = dict(key=doc["key"], revision=doc["revision"], graph=doc["graph"])
        self.assertFalse(self.ws.catalog()[doc["key"]]["approved"])
        self.ws.save_doc({**update, "approve": True, "reviewer": "审阅人"})
        with self.assertRaises(Conflict):
            self.ws.save_doc(update)
        reviewed = load_corpus(self.ws.corpus("private"))
        self.assertEqual([r["source"]["id"] for r in reviewed], ["支架"])
        other = self.ws.import_source(dict(title="支架续篇", family="现场", text="查验回收标签。", split="test"))
        with self.assertRaisesRegex(ValueError, "来源组"):
            self.ws.save_doc(dict(key=other["key"], revision=other["revision"], graph=other["graph"],
                                  approve=True, reviewer="审阅人"))
        self.assertEqual(self.ws.detail(other["key"])["review"]["status"], "draft")

    def test_transient_windows_locks_retry_the_atomic_replace(self):
        lock = PermissionError("sharing violation")
        lock.winerror = 32
        with patch("cardgraph.data.os.replace", side_effect=[lock, None]) as replace:
            replace_file("candidate", "current")
            self.assertEqual(replace.call_count, 2)
        with patch("cardgraph.data.os.replace", side_effect=PermissionError("persistent denial")) as replace:
            with self.assertRaises(PermissionError):
                replace_file("candidate", "current")
            self.assertEqual(replace.call_count, 1)

    def test_sample_review_and_scores_use_separate_copies(self):
        key = next(k for k, d in self.ws.catalog().items() if d["id"] == "labels")
        original = (EXAMPLES / "corpus" / "labels.json").read_bytes()
        doc = self.ws.detail(key)
        self.ws.save_doc(dict(key=key, revision=doc["revision"], graph=doc["graph"],
                              approve=True, reviewer="练习审阅"))
        self.assertEqual((EXAMPLES / "corpus" / "labels.json").read_bytes(), original)
        self.assertFalse(any(self.ws.corpus("private").glob("*.json")))

        records = load_corpus(self.ws.corpus("example"))
        model = self.root / "runs" / "example" / "linear.cgm"
        train(records, model, epochs=1)
        base = model.parent / "linear-graph"
        evaluate(Student(model), records, read_json(EXAMPLES / "tasks.json"), base, "test", 210, 1, 2)
        initial = self.ws.with_revisions(self.ws.evaluation("example-linear-graph"))
        item = next(iter(initial["cards"]))
        edit = dict(id=initial["id"], group="cards", item=item, revision=initial["cards_revisions"][item])
        with self.assertRaises(ValueError):
            self.ws.rate({**edit, "values": {"readable": True}})
        self.assertEqual(self.ws.evaluation(initial["id"])["metrics"]["readability"]["assessed"], 0)
        updated = self.ws.rate({**edit, "values": {"reader": "测试读者", "retelling": "我能复述步骤。", "readable": True}})
        self.assertEqual(updated["metrics"]["readability"]["assessed"], 1)
        with self.assertRaises(Conflict):
            self.ws.rate({**edit, "values": {"readable": False}})
        self.assertEqual(read_json(base / "metrics.json")["readability"]["assessed"], 0)


if __name__ == "__main__":
    unittest.main()
