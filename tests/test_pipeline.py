import copy
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from cardgraph.data import (approve, draft, fingerprint, load_corpus, make_source, read_json,
                            span_text, validate_graph, validate_source, write_json)
from cardgraph.evaluate import answer_tasks, evaluate, record_usage, score
from cardgraph.metrics import count_tokens
from cardgraph.model import Student, train
from cardgraph.retrieval import CardIndex
from cardgraph.review import interactive
from cardgraph.student import candidates, nodes_from_starts, predict_edges
from cardgraph.teacher import annotate
from cardgraph.teacher_config import read_config


def fixture(split="test"):
    src = make_source("KAPPA。\r\n  只在工作日上午受理。", "policy", "policy-family", split)
    graph = {"nodes": [{"id": "A", "start": 1, "end": 1}, {"id": "B", "start": 2, "end": 2}],
             "edges": [{"from": "B", "to": "A", "type": "限定", "description": "受理时间限制",
                        "evidence": [2]}]}
    return src, graph


class AnnotationTest(unittest.TestCase):
    def test_held_out_labels_cannot_train_the_student(self):
        src, graph = fixture("train")
        fit = {"source": src, "graph": graph}
        held = copy.deepcopy(fit)
        held["source"].update(id="other", split="test", family="another-family")
        held["graph"]["edges"][0]["type"] = "盲测独有类型"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "student.cgm"
            train([fit, held], path, epochs=2)
            student = Student(path)
            self.assertEqual(student.meta["families"], ["policy-family"])
            self.assertNotIn("盲测独有类型", student.meta["graph_model"]["relations"])
            self.assertEqual(student.meta["train_documents"], 1)
            validate_graph(src, student.predict(src))

    def test_offsets_partition_edges_and_approval(self):
        src, graph = fixture("train")
        self.assertEqual(span_text(src, 1, 2), src["text"])
        wrong = copy.deepcopy(src)
        wrong["units"][1]["start"] += 1
        with self.assertRaises(ValueError):
            validate_source(wrong)
        for change in (lambda g: g["nodes"].pop(), lambda g: g["nodes"][0].update(end=2),
                       lambda g: g["edges"][0].update(to="missing"),
                       lambda g: g["edges"][0].update(evidence=[3]),
                       lambda g: g["edges"][0].update(description=" ")):
            bad = copy.deepcopy(graph)
            change(bad)
            with self.assertRaises(ValueError):
                validate_graph(src, bad)
        with self.assertRaisesRegex(ValueError, "different source"):
            draft(src, {"source_hash": "old", "graph": graph})
        rec = draft(src, {"source_hash": fingerprint(src), "graph": graph})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "first.json"
            write_json(path, rec)
            with self.assertRaisesRegex(ValueError, "approved"):
                load_corpus(d)
            ready = approve(rec, "test reviewer")
            write_json(path, ready)
            self.assertEqual(load_corpus(d)[0], ready)
            changed = copy.deepcopy(ready)
            changed["graph"]["edges"][0]["description"] += "修改"
            write_json(path, changed)
            with self.assertRaisesRegex(ValueError, "edited since approval"):
                load_corpus(d)
            write_json(path, ready)
            second = {**src, "id": "version-two", "split": "test"}
            write_json(Path(d) / "other.json", approve(draft(second, {"source_hash": fingerprint(second),
                       "graph": graph}), "tester"))
            with self.assertRaisesRegex(ValueError, "multiple splits"):
                load_corpus(d)

    def test_interactive_review_requires_resolution_of_changed_endpoints(self):
        src, graph = fixture()
        rec = draft(src, {"source_hash": fingerprint(src), "graph": graph})
        answers = iter(["1", "-", "", "yes"])
        ready = interactive(rec, "reader", lambda _: next(answers), lambda _: None)
        self.assertEqual(len(ready["graph"]["nodes"]), 1)
        self.assertEqual(ready["graph"]["edges"], [])
        answers = iter(["", "A | B | 引用 | 1,2 | 说明具体引用对象", "", "yes"])
        edited = interactive(rec, "reader", lambda _: next(answers), lambda _: None)
        self.assertEqual(edited["graph"]["edges"][0]["from"], "A")

    def test_long_distance_reference_preserves_direction_and_evidence(self):
        src = make_source("\n".join(f"第{i}条说明。" for i in range(8)), "x", "x", "test")
        src["units"][-1]["refs"] = [1]
        nodes = nodes_from_starts(src, range(1, 9))
        self.assertIn((0, 7), candidates(src, nodes))
        edges = predict_edges(src, nodes, {"relations": {}})
        self.assertEqual((edges[0]["from"], edges[0]["to"], edges[0]["evidence"]),
                         ("u8-8", "u1-1", [8, 1]))

    def test_opt_in_teacher_uses_only_configured_endpoint_and_creates_a_draft(self):
        src, _ = fixture()
        payload = {"ends": [1, 2], "edges": [[2, 1, "限定", "受理时间限制", [2]]]}
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                body = json.dumps({"choices": [{"message": {"content": json.dumps(payload)}}],
                                   "usage": {"total_tokens": 18}}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            with patch.dict(os.environ, {"CARDGRAPH_TEACHER_URL": f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                                         "CARDGRAPH_TEACHER_MODEL": "fixture"}):
                with tempfile.TemporaryDirectory() as private_workspace:
                    rec = annotate(src, config=read_config(private_workspace))
            worker.join(timeout=5)
        self.assertEqual(rec["review"]["status"], "draft")
        self.assertEqual(rec["teacher"]["usage"]["total_tokens"], 18)
        packet = json.loads(seen[0]["messages"][1]["content"])
        self.assertEqual(packet["range"], [1, 2])
        self.assertEqual(rec["source_hash"], fingerprint(src))
        self.assertEqual(rec["graph"]["edges"][0]["from"], "u2-2")


class EvaluationTest(unittest.TestCase):
    def test_retry_cost_includes_rejected_replies_and_unknown_usage_stays_unknown(self):
        row = {}
        receipt = {"model": "stub", "usage": {"prompt_tokens": 20, "completion_tokens": 4}}
        record_usage(row, receipt, False)
        record_usage(row, receipt, True)
        self.assertEqual(row["usage"], {"input_tokens": 40, "output_tokens": 8})
        record_usage(row, {"model": "stub", "usage": None}, False)
        self.assertIsNone(row["usage"])

    def test_incoming_edge_budget_human_ratings_and_observed_usage(self):
        src, graph = fixture()
        index = CardIndex([(src, graph)])
        self.assertEqual(len(index.retrieve("KAPPA", 180, hops=0)["trace"]), 1)
        via = index.retrieve("KAPPA", 180, hops=2)
        self.assertEqual(via["trace"][1]["card"], "policy#B")
        self.assertIn("policy#B → policy#A", via["trace"][1]["via"])
        self.assertEqual(via["tokens"], count_tokens(via["context"]))
        tighter = index.retrieve("KAPPA", index.retrieve("KAPPA", 180, hops=0)["tokens"], hops=2)
        self.assertEqual(len(tighter["trace"]), 1)

        class FixedStudent:
            model_id = "test-only-reference"
            meta = {"families": [], "training_texts": [], "backend": "reference-for-test"}
            thresholds = {"cut": 0.5, "edge": 0.5}
            def predict(self, source):
                return graph
        tasks = [{"id": "when", "split": "test", "question": "KAPPA", "evidence_sets": [["policy#2"]]},
                 {"id": "unknown", "split": "test", "question": "XYZZ", "evidence_sets": []}]
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "eval"
            summary = evaluate(FixedStudent(), [{"source": src, "graph": graph}], tasks, out, "test", 180, 1, 2,
                               [{"anchor": "policy#2", "question": "周末可以受理吗？"}])
            self.assertEqual(summary["retrieval_evidence"]["passed"], 1)
            self.assertIsNone(summary["grounded_task_completion"]["rate"])
            self.assertIsNone(summary["learnability"]["rate"])
            with patch("cardgraph.evaluate.request_json", side_effect=[
                ({"answer": "工作日上午", "citations": ["policy#B"], "abstained": False},
                 {"model": "fixture", "usage": {"prompt_tokens": 90, "completion_tokens": 10}}),
                ({"answer": "材料不足", "citations": [], "abstained": True},
                 {"model": "fixture", "usage": {"prompt_tokens": 20, "completion_tokens": 5}})
            ]) as provider:
                self.assertEqual(answer_tasks(out)["answers_added"], 2)
                self.assertEqual(answer_tasks(out)["answers_added"], 0)
                self.assertEqual(provider.call_count, 2)
                self.assertEqual(provider.call_args_list[0].args[1][1]["content"], via["context"])
            self.assertIsNone(score(out)["grounded_task_completion"]["rate"])
            with self.assertRaisesRegex(ValueError, "exists"):
                evaluate(FixedStudent(), [{"source": src, "graph": graph}], tasks, out, "test", 180, 1, 2)
            reviews = read_json(out / "reader-sheet.json")
            row = reviews["cards"]["policy#B"]
            self.assertEqual(row["transfer_question"], "周末可以受理吗？")
            row.update(reader="test", retelling="工作日上午受理。", readable=True,
                       transfer_answer="周末不受理。", learnable=True)
            write_json(out / "reader-sheet.json", reviews)
            outcomes = read_json(out / "task-sheet.json")
            outcomes["tasks"]["when"].update(completed=True, assessor="test", answer="工作日上午", abstained=False,
                        citations=["policy#A"], usage={"input_tokens": 90, "output_tokens": 10})
            outcomes["tasks"]["unknown"].update(completed=True, assessor="test", answer="材料不足", abstained=True,
                        usage={"input_tokens": 20, "output_tokens": 5})
            write_json(out / "task-sheet.json", outcomes)
            summary = score(out)
            self.assertEqual(summary["grounded_task_completion"]["passed"], 1)
            self.assertEqual(summary["observed_tokens_per_success"], 125)
            self.assertEqual(summary["learnability"]["assessed"], 1)
            outcomes["tasks"]["when"]["citations"] = ["policy#B"]
            write_json(out / "task-sheet.json", outcomes)
            self.assertEqual(score(out)["grounded_task_completion"]["passed"], 2)
            row["text"] = "different material"
            write_json(out / "reader-sheet.json", reviews)
            with self.assertRaisesRegex(ValueError, "displayed card"):
                score(out)

    @unittest.skipUnless(importlib.util.find_spec("torch"), "optional Tiny backend")
    def test_tiny_sliding_windows_assign_each_boundary_once(self):
        from cardgraph.tiny import WINDOW, vocabulary, windows
        src = make_source(("甲" * 54 + "。\n") * 31, "long", "long", "train")
        vocab = vocabulary([{"source": src}])
        self.assertNotIn("乙", vocab)
        encoded = list(windows(src, vocab))
        self.assertTrue(all(len(tokens) <= WINDOW for tokens, _ in encoded))
        self.assertEqual([u for _, marks in encoded for _, u in marks], list(range(2, 32)))


if __name__ == "__main__":
    unittest.main()
