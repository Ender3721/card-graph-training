import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from cardgraph.data import fingerprint, make_source, validate_graph, write_json
from cardgraph.teacher import INSTRUCTIONS, InvalidReply, annotate, decode_completion, request_json
from cardgraph.teacher_config import TeacherConfig, config_file, read_config
from cardgraph.web_workspace import Workspace


def source(size):
    return make_source("\n".join(f"操作 {i}。" for i in range(1, size+1)), "专业手册", "测试", "train")


def simulate(size, limit, decide):
    packets = []
    def call(service, messages, *, config):
        assert service == "TEACHER" and [m["role"] for m in messages] == ["system", "user"]
        packet = json.loads(messages[1]["content"])
        assert 1 <= len(packet["units"]) + len(packet["prior"]) <= limit
        packets.append(packet)
        return decide(packet), {"model": config.model, "usage": {"total_tokens": 10}}
    src = source(size)
    with patch("cardgraph.teacher.request_json", side_effect=call):
        rec = annotate(src, config=TeacherConfig("http://localhost/test", "fake", "", limit))
    validate_graph(src, rec["graph"])
    return packets, rec


class TeacherBatchTests(unittest.TestCase):
    def wait_for(self, ws, key, status):
        stop = time.monotonic() + 5
        while time.monotonic() < stop:
            info = ws.teachers.info(key)
            if info["status"] == status:
                return info
            time.sleep(.015)
        self.fail(f"teacher job did not reach {status}")

    def test_deepseek_json_mode_and_output_budget(self):
        example, _ = json.JSONDecoder().raw_decode(INSTRUCTIONS[INSTRUCTIONS.index('{'):])
        self.assertEqual(set(example), {"ends", "edges"})
        self.assertIn("json", INSTRUCTIONS)
        for custom, expected in [(None, 32768), (2048, 2048)]:
            cfg = TeacherConfig("https://api.deepseek.com/v1/chat/completions", "deepseek-flash", "", max_tokens=custom)
            with patch("cardgraph.teacher.build_opener") as open_mock:
                open_mock.return_value.open.return_value = BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')
                request_json("TEACHER", [{"role": "system", "content": INSTRUCTIONS}], config=cfg)
                body = json.loads(open_mock.return_value.open.call_args.args[0].data)
            self.assertEqual(body["response_format"], {"type":"json_object"})
            self.assertEqual(body["max_tokens"], expected)

    def test_distinguishes_blank_cutoff_and_json_syntax_without_echoing_content(self):
        for content, reason, message, retryable in [
            ("   \n  ", "stop", "空白正文", True), (None, "stop", "空白正文", True),
            ('{"ends":[3],"edges":[]}', "length", "被截断", True),
            ('{"private-fragment": unquoted}', "stop", "语法", True),
            (None, "content_filter", "过滤", False),
        ]:
            with self.subTest(reason=reason, content=content):
                msg = {"content": content, "reasoning_content": "private-fragment"}
                with self.assertRaisesRegex(InvalidReply, message) as ctx:
                    decode_completion({"choices":[{"finish_reason":reason,"message":msg}],
                                       "usage":{"total_tokens":7}}, "test")
                self.assertEqual(ctx.exception.retryable, retryable)
                self.assertEqual(ctx.exception.provider["usage"]["total_tokens"], 7)
                self.assertNotIn("private-fragment", str(ctx.exception))
        good, _ = decode_completion({"choices":[{"message":{"content":'\ufeff```JSON\n{"ends":[1],"edges":[]}\n```'}}]}, "t")
        self.assertEqual(good, {"ends":[1], "edges":[]})

    def test_blank_reply_shrinks_the_real_last_window_and_preserves_usage(self):
        calls, commits = [], []
        def answer(service, messages, *, config):
            packet = json.loads(messages[1]["content"])
            calls.append(packet["range"])
            content = "  " if len(calls) == 1 else json.dumps({"ends":[packet["range"][1]], "edges":[]})
            return decode_completion({"choices":[{"finish_reason":"stop","message":{"content":content}}],
                                      "usage":{"total_tokens":5}}, config.model)
        with patch("cardgraph.teacher.request_json", side_effect=answer):
            rec = annotate(source(6), config=TeacherConfig("http://localhost/api", "test", ""), on_commit=commits.append)
        self.assertEqual(calls, [[1,6],[1,3],[4,6]])
        self.assertEqual((commits[0]["cursor"], commits[0]["ends"], commits[0]["window_limit"]), (1,[],3))
        self.assertEqual(rec["teacher"], {"model":"test","batches":2,"usage":{"total_tokens":15}})

    def test_resume_legacy_json_failure_from_accepted_prefix(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            ws = Workspace(root)
            doc = ws.import_source({"title":"续标", "family":"测试", "split":"train", "text":source(19)["text"]})
            config_file(root).write_text('API_URL="http://localhost/api"\nMODEL="fixture"\nBATCH_UNITS=8\n', encoding="utf-8")
            src, key = doc["source"], doc["key"]
            digest = fingerprint(src)
            signature = fingerprint([1, digest, "http://localhost/api", "fixture", 8])
            state = {"cursor":9,"read_to":11,"ends":[4,8],"edges":[[6,2,"依赖","先校准",[2,6]]],"batches":2,"usage":{}}
            write_json(ws.teachers.path(key), {"status":"failed","total":19,"source_hash":digest,"signature":signature,
                       "model":"fixture","limit":8,"checkpoint":state,"error":"TEACHER returned an invalid JSON completion"})
            calls = []
            def answer(service, messages, *, config):
                bounds = json.loads(messages[1]["content"])["range"]
                calls.append(bounds)
                return {"ends":[bounds[1]],"edges":[]}, {"usage":{}}
            with patch("cardgraph.teacher.request_json", side_effect=answer):
                ws.teachers.start(doc)
                self.wait_for(ws, key, "done")
            self.assertEqual(calls, [[9,12],[13,16],[17,19]])
            complete = ws.teachers.state(key)["checkpoint"]
            self.assertEqual(complete["ends"], [4,8,12,16,19])
            self.assertEqual(complete["edges"], state["edges"])
            self.assertEqual(ws.detail(key)["revision"], doc["revision"])

    def test_1847_units_carry_only_unfinished_cards_and_fit_the_window(self):
        def answer(p):
            lo, hi = p["range"]
            ends = [u for u in range(lo, hi+1) if u % 23 == 0]
            if p["final"] and hi not in ends:
                ends.append(hi)
            return {"ends": ends, "edges": []}
        packets, rec = simulate(1847, 512, answer)
        self.assertEqual(packets[0]["range"], [1, 512])
        self.assertEqual(packets[1]["range"][0], 507)
        self.assertEqual(packets[1]["units"][:6], packets[0]["units"][-6:])
        self.assertEqual([node["end"] for node in rec["graph"]["nodes"]], [*range(23, 1847, 23), 1847])
        self.assertEqual(rec["teacher"]["usage"]["total_tokens"], 10 * len(packets))

    def test_boundary_sized_docs_and_oversized_open_card(self):
        def answer(p):
            return {"ends": [p["range"][1]] if p["final"] else [], "edges": []}
        for size, limit in ((1, 1), (512, 512), (513, 512), (1333, 512), (5, 1)):
            with self.subTest(size=size, limit=limit):
                packets, rec = simulate(size, limit, answer)
                self.assertTrue(all(p["open_from"] == 1 for p in packets))
                self.assertEqual({i for p in packets for i, _ in p["units"]}, set(range(1, size+1)))
                self.assertEqual(len(rec["graph"]["nodes"]), 1)
                self.assertEqual(rec["graph"]["nodes"][0]["end"], size)

    def test_deferred_edges_get_real_endpoints_and_provisional_tail_edges_are_dropped(self):
        def answer(p):
            if not p["final"]:
                return {"ends": [2], "edges": [[3, 2, "依赖", "需先校准。", [2, 3]],
                                               [3, 4, "补充", "暂定的尾部关系", [4]]]}
            return {"ends": [3, 6], "edges": [[4, 3, "限定", "仅在校准后读取。", [4]]]}
        packets, rec = simulate(6, 4, answer)
        self.assertEqual([p["range"] for p in packets], [[1, 4], [3, 6]])
        self.assertEqual([(e["from"], e["to"], e["type"]) for e in rec["graph"]["edges"]],
                         [("u3-3", "u1-2", "依赖"), ("u4-6", "u3-3", "限定")])

    def test_reject_bad_replies_before_checkpoint(self):
        for answer in ({"ends":[1], "edges":[]}, {"ends":[3, 2], "edges":[]},
                       {"ends":[3], "edges":[[1, 7, "依赖", "缺证据", [2]]]}):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                simulate(3, 512, lambda _: answer)

    def test_refresh_configuration_and_resume_completed_batches_across_restart(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            ws = Workspace(root)
            doc = ws.import_source({"title": "试标", "family": "样例", "split": "train", "text": source(9)["text"]})
            key = doc["key"]
            config_file(root).write_text('API_URL="http://localhost/test"\nMODEL="local"\nAPI_KEY="fixture-only"\nBATCH_UNITS=4\n',
                                         encoding="utf-8")
            calls = []
            def answer(service, messages, *, config):
                packet = json.loads(messages[1]["content"])
                calls.append(packet["range"])
                if 2 <= len(calls) <= 4:
                    return {"ends":[99], "edges":[]}, {"usage":{}}
                return {"ends":[packet["range"][1]], "edges":[]}, {"usage":{}}
            with patch("cardgraph.teacher.request_json", side_effect=answer):
                ws.teachers.start(doc)
                info = self.wait_for(ws, key, "failed")
                self.assertEqual(info["completed"], 4)
                self.assertEqual((info["retries"], info["job_limit"]), (2, 1))
                restarted = Workspace(root)
                restarted.teachers.start(doc)
                done = self.wait_for(restarted, key, "done")
                self.assertEqual(done["batches"], 6)
                self.assertEqual(calls, [[1,4],[5,8],[5,6],[5,5],[5,5],[6,6],[7,7],[8,8],[9,9]])
                self.assertNotIn("fixture-only", json.dumps(done))
                self.assertEqual(restarted.detail(key)["revision"], doc["revision"])
                validate_graph(doc["source"], restarted.teachers.result(doc)["graph"])
            config_file(root).write_text('BATCH_UNITS=513\nAPI_URL="http://localhost"\nMODEL="test"\n',encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "512"):
                read_config(root).validate()
