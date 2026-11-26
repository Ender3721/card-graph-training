"""Held-out evaluation and independently completed human and task score sheets."""
from pathlib import Path
import tempfile

from .data import fingerprint, integer, read_json, require, string, write_json
from .model import text_key
from .retrieval import CardIndex, covered, sufficient
from .teacher import InvalidReply, request_json


def ratio(hits, n):
    return {"passed": hits, "assessed": n, "rate": round(hits / n, 4) if n else None}


def graph_items(src, graph):
    spans = {n["id"]: (n["start"], n["end"]) for n in graph["nodes"]}
    splits = {(src["id"], n["start"]) for n in graph["nodes"] if n["start"] != 1}
    edges = {(src["id"], spans[e["from"]], spans[e["to"]], e["type"]) for e in graph["edges"]}
    return splits, edges


def diagnostics(found, expected):
    matched = len(found & expected)
    return {"correct": matched, "predicted": len(found), "reference": len(expected),
            "precision": matched / len(found) if found else None,
            "recall": matched / len(expected) if expected else None}


def evaluate(student, records, tasks, output, split, budget, seeds, hops, probes=None):
    selected = [r for r in records if r["source"]["split"] == split]
    require(split in {"dev", "test"} and selected, "select a nonempty dev/test split")
    require(isinstance(tasks, list) and all(isinstance(t, dict) and string(t.get("id"))
            and t.get("split") in {"dev", "test"} for t in tasks), "invalid task definitions")
    require(len({t["id"] for t in tasks}) == len(tasks), "duplicate task id")
    graphs, documents = {}, []
    predicted, reference = [set(), set()], [set(), set()]
    split_anchors = set()
    for record in selected:
        src = record["source"]
        require(src["family"] not in student.meta["families"] and text_key(src) not in student.meta["training_texts"],
                f"evaluation source overlaps training: {src['id']}")
        pred = student.predict(src)
        graphs[src["id"]] = pred
        documents.append((src, pred))
        split_anchors.update(f"{src['id']}#{i}" for i in range(1, len(src["units"]) + 1))
        for goal, graph in ((predicted, pred), (reference, record["graph"])):
            for store, values in zip(goal, graph_items(src, graph)):
                store.update(values)
    index = CardIndex(documents)
    anchors_to_cards = {}
    for k, card in index.cards.items():
        card["relations"] = [label for _, label in index.adj[k]]
        card["probes"] = []
        for anchor in covered(index.cards, [k]):
            anchors_to_cards[anchor] = k
    for probe in probes or []:
        require(string(probe.get("anchor")) and string(probe.get("question")), "invalid transfer question")
        if probe["anchor"] in anchors_to_cards:
            index.cards[anchors_to_cards[probe["anchor"]]]["probes"].append(probe["question"])
    packets = {}
    for t in tasks:
        if t["split"] != split:
            continue
        q, alternatives = t.get("question"), t.get("evidence_sets")
        require(string(q) and isinstance(alternatives, list), f"bad task {t['id']}")
        for group in alternatives:
            require(isinstance(group, list) and group and all(isinstance(a, str) and a in split_anchors for a in group),
                    f"invalid or out-of-split evidence for {t['id']}")
        result = index.retrieve(q, budget, seeds, hops)
        available = covered(index.cards, [x["card"] for x in result["trace"]])
        packets[t["id"]] = {**result, "question": q, "evidence_sets": alternatives,
                             "sufficient_evidence": sufficient(alternatives, available) if alternatives else None}
    require(packets, f"no {split} tasks")
    experiment = {"backend": student.meta["backend"], "model_id": student.model_id, "thresholds": student.thresholds,
                  "split": split, "context_budget": budget,
                  "tokenizer": "cl100k_base", "seeds": seeds, "hops": hops, "cards": index.cards,
                  "graphs": graphs, "tasks": packets, "diagnostics": {
                      k: diagnostics(p, r) for k, p, r in zip(("boundaries", "directed_edges"), predicted, reference)}}
    run_id = fingerprint(experiment)
    experiment["run_id"] = run_id
    readers = {"run_id": run_id, "cards": {k: {"text": c["text"], "section": c["section"],
               "relations": c["relations"], "reader": "", "retelling": "",
               "readable": None, "transfer_question": "\n".join(c["probes"]), "transfer_answer": "", "learnable": None,
               "boundary_edit": ""} for k, c in index.cards.items()}}
    outcomes = {"run_id": run_id, "tasks": {k: {"question": p["question"], "context": p["context"],
                "answer": "", "citations": [], "assessor": "", "completed": None, "abstained": None,
                "usage": None} for k, p in packets.items()}}
    output = Path(output)
    require(not output.exists(), f"evaluation directory exists; choose a new one to preserve reviews: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as parent:
        stage = Path(parent) / "result"
        write_json(stage / "experiment.json", experiment)
        write_json(stage / "reader-sheet.json", readers)
        write_json(stage / "task-sheet.json", outcomes)
        summary = score(stage)
        stage.rename(output)
    return summary


def optional_bool(value, field):
    require(value is None or isinstance(value, bool), f"{field} must be true, false or null")


def answer_tasks(directory):
    root = Path(directory)
    score(root)  # Validate run identities and previously completed rows before making requests.
    sheet = read_json(root / "task-sheet.json")
    experiment = read_json(root / "experiment.json")
    answered = 0
    for key, row in sheet["tasks"].items():
        if row["answer"] or row["completed"] is not None:
            continue
        messages = [{"role": "system", "content": '只依据提供的卡片完成任务。输出 JSON 包含 answer（文字）、citations（引用的完整卡号数组）和 abstained（材料不足时为 true）。'},
                    {"role": "user", "content": row["context"]}]
        provider = None
        try:
            answer, provider = request_json("ANSWER", messages)
            require(isinstance(answer, dict) and string(answer.get("answer")) and isinstance(answer.get("abstained"), bool),
                    f"{key}: invalid answer payload")
            visible = {s["card"] for s in experiment["tasks"][key]["trace"]}
            cites = answer.get("citations")
            require(isinstance(cites, list) and all(isinstance(c, str) and c in visible for c in cites),
                    f"{key}: answer cites unknown cards")
        except (ValueError, OSError) as exc:
            if isinstance(exc, InvalidReply):
                provider = exc.provider
            if provider is not None or isinstance(exc, OSError):
                record_usage(row, provider or {"model": "unknown", "usage": None}, False)
                write_json(root / "task-sheet.json", sheet)
            raise
        record_usage(row, provider, True)
        row.update(answer=answer["answer"], citations=cites, abstained=answer["abstained"], answer_model=provider["model"])
        write_json(root / "task-sheet.json", sheet)
        answered += 1
    return {"answers_added": answered, "tasks": len(sheet["tasks"])}


def record_usage(row, provider, accepted):
    attempts = row.setdefault("attempts", [])
    attempts.append({"model": provider["model"], "usage": provider["usage"], "accepted": accepted})
    usages = [attempt["usage"] for attempt in attempts]
    fields = ("prompt_tokens", "completion_tokens")
    if all(isinstance(u, dict) and all(integer(u.get(k)) and u[k] >= 0 for k in fields) for u in usages):
        row["usage"] = {"input_tokens": sum(u["prompt_tokens"] for u in usages),
                        "output_tokens": sum(u["completion_tokens"] for u in usages)}
    else:
        row["usage"] = None


def score(directory):
    root = Path(directory)
    exp = read_json(root / "experiment.json")
    readers = read_json(root / "reader-sheet.json")
    outcomes = read_json(root / "task-sheet.json")
    expected = fingerprint({k: v for k, v in exp.items() if k != "run_id"})
    require(exp["run_id"] == readers["run_id"] == outcomes["run_id"] == expected, "mismatched or changed experiment")
    require(readers["cards"].keys() == exp["cards"].keys() and outcomes["tasks"].keys() == exp["tasks"].keys(),
            "review sheet is missing items or contains unknown items")
    readable, learnable = [], []
    for key, row in readers["cards"].items():
        card = exp["cards"][key]
        require(all(row.get(f) == card[f] for f in ("text", "section", "relations")),
                f"{key}: the displayed card was changed")
        if card["probes"]:
            require(row["transfer_question"] == "\n".join(card["probes"]), f"{key}: assigned transfer question changed")
        for metric in ("readable", "learnable"):
            optional_bool(row[metric], metric)
        if row["readable"] is not None:
            require(string(row["reader"]) and string(row["retelling"]), f"{key}: provide reader and retelling")
            readable.append(row["readable"])
        if row["learnable"] is not None:
            require(string(row["reader"]) and string(row["transfer_question"]) and string(row["transfer_answer"]),
                    f"{key}: record the reader's response to a new case")
            learnable.append(row["learnable"])
    verdicts, sufficient_cases, full_costs = [], [], []
    for key, packet in exp["tasks"].items():
        row = outcomes["tasks"][key]
        require(all(row.get(f) == packet[f] for f in ("question", "context")), f"{key}: task context changed")
        if packet["sufficient_evidence"] is not None:
            sufficient_cases.append(packet["sufficient_evidence"])
        decision = row["completed"]
        optional_bool(decision, "completed")
        optional_bool(row["abstained"], "abstained")
        if decision is not None:
            require(string(row["assessor"]) and string(row["answer"]), f"{key}: missing answer or assessor")
            require(isinstance(row["abstained"], bool), f"{key}: mark whether the answer abstained")
            cites = row["citations"]
            visible = {step["card"] for step in packet["trace"]}
            require(isinstance(cites, list) and all(isinstance(c, str) and c in visible for c in cites),
                    f"{key}: cite only retrieved card IDs")
            if packet["evidence_sets"]:
                grounded = not row["abstained"] and sufficient(packet["evidence_sets"], covered(exp["cards"], cites))
            else:
                grounded = row["abstained"]
            verdicts.append(bool(decision and grounded))
        if row["usage"] is not None:
            usage = row["usage"]
            require(isinstance(usage, dict) and all(integer(usage.get(k)) and usage[k] >= 0
                    for k in ("input_tokens", "output_tokens")), f"{key}: incomplete observed usage")
            full_costs.append(usage["input_tokens"] + usage["output_tokens"])
    n = len(exp["tasks"])
    summary = {"run_id": expected, "tasks": n, "cards": len(exp["cards"]),
               "retrieval_evidence": ratio(sum(sufficient_cases), len(sufficient_cases)),
               "grounded_task_completion": ratio(sum(verdicts), len(verdicts)),
               "readability": ratio(sum(readable), len(readable)), "learnability": ratio(sum(learnable), len(learnable)),
               "context_tokens": sum(t["tokens"] for t in exp["tasks"].values()), "tokenizer": exp["tokenizer"],
               "observed_tokens_per_success": (sum(full_costs) / sum(verdicts)
                   if len(full_costs) == n and len(verdicts) == n and sum(verdicts) else None),
               "diagnostics": exp["diagnostics"]}
    write_json(root / "metrics.json", summary)
    return summary
