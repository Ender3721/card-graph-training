"""Command line interface for the isolated card graph laboratory."""
import argparse
import json
from pathlib import Path
import sys
from urllib.error import URLError
from zipfile import BadZipFile

from .data import (approve, draft, fingerprint, load_corpus, make_source, read_json, require,
                   source_from, span_text, teacher_prompt, write_json)
from .evaluate import answer_tasks, evaluate, score
from .model import Student, train
from .review import interactive
from .teacher import annotate
from .word import WORD_SUFFIXES, extract_word


def parser():
    root = argparse.ArgumentParser(prog="python -m cardgraph", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="prepare numbered source units from Word, UTF-8 text or Markdown")
    ingest.add_argument("text")
    ingest.add_argument("--id", required=True)
    ingest.add_argument("--family", required=True)
    ingest.add_argument("--split", required=True, choices=("train", "dev", "test"))
    for name, help_text in (("prompt", "export a teacher prompt without an API call"),
                            ("teacher", "send one source to the configured teacher and save a draft"),
                            ("import-draft", "import an offline teacher JSON response")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("source")
        cmd.add_argument("--out", required=True)
        if name == "import-draft":
            cmd.add_argument("response")
    ingest.add_argument("--out", required=True)
    for name, hint in (("review", "interactively split, merge, edit or reverse edges and approve"),
                       ("approve", "sign a JSON graph after manual editing")):
        review = commands.add_parser(name, help=hint)
        review.add_argument("draft")
        review.add_argument("--reviewer", required=True)
        review.add_argument("--out", required=True)
    check = commands.add_parser("validate", help="validate approvals, source coverage and corpus splits")
    check.add_argument("corpus")
    fit = commands.add_parser("train", help="train a student from scratch")
    fit.add_argument("corpus")
    fit.add_argument("--backend", choices=("linear", "tiny"), default="linear")
    fit.add_argument("--epochs", type=int, default=8)
    fit.add_argument("--seed", type=int, default=17)
    fit.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    fit.add_argument("--threads", type=int, default=1)
    fit.add_argument("--batch", type=int, default=4)
    fit.add_argument("--out", required=True)
    pred = commands.add_parser("predict", help="produce readable cards and directed evidence-linked descriptions")
    pred.add_argument("model")
    pred.add_argument("source")
    pred.add_argument("--out", required=True)
    ev = commands.add_parser("evaluate", help="retrieve held-out source evidence and create blind review sheets")
    ev.add_argument("model")
    ev.add_argument("corpus")
    ev.add_argument("tasks")
    ev.add_argument("--split", choices=("dev", "test"), default="test")
    ev.add_argument("--budget", type=int, default=400)
    ev.add_argument("--seeds", type=int, default=1)
    ev.add_argument("--hops", type=int, default=2)
    ev.add_argument("--probes", help="optional transfer questions tied to original source anchors")
    ev.add_argument("--out", required=True)
    for cmd in (pred, ev):
        cmd.add_argument("--cut-threshold", type=float, default=0.5)
        cmd.add_argument("--edge-threshold", type=float, default=0.5)
    grade = commands.add_parser("score", help="recalculate metrics after completing the review sheets")
    grade.add_argument("run")
    answer = commands.add_parser("answer", help="send retrieved contexts to a configured answering model")
    answer.add_argument("run")
    return root


def dispatch(a):
    if a.command == "ingest":
        path = Path(a.text)
        suffix = path.suffix.lower()
        with path.open("rb") as stream:
            text = (extract_word(stream, suffix)["text"] if suffix in WORD_SUFFIXES
                    else stream.read().decode("utf-8-sig"))
        src = make_source(text, a.id, a.family, a.split)
        write_json(a.out, src)
        return {"source": a.id, "units": len(src["units"])}
    if a.command in {"teacher", "prompt", "import-draft"}:
        src = source_from(a.source)
        if a.command == "prompt":
            path = Path(a.out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(teacher_prompt(src), encoding="utf-8")
        else:
            rec = annotate(src) if a.command == "teacher" else draft(src, read_json(a.response))
            write_json(a.out, rec)
        return {"output": a.out}
    if a.command in {"approve", "review"}:
        rec = (interactive if a.command == "review" else approve)(read_json(a.draft), a.reviewer)
        write_json(a.out, rec)
        return {"source": rec["source"]["id"], "review": rec["review"]["status"]}
    if a.command == "validate":
        records = load_corpus(a.corpus)
        return {split: sum(r["source"]["split"] == split for r in records) for split in ("train", "dev", "test")}
    if a.command == "train":
        require(a.device == "cpu" or a.backend == "tiny", "the linear student uses CPU")
        return train(load_corpus(a.corpus), a.out, a.backend, a.epochs, a.seed, a.device, a.threads, a.batch)
    if a.command == "predict":
        src = source_from(a.source)
        graph = Student(a.model, cut_threshold=a.cut_threshold, edge_threshold=a.edge_threshold).predict(src)
        for node in graph["nodes"]:
            node["text"] = span_text(src, node["start"], node["end"])
            node["char_start"] = src["units"][node["start"] - 1]["start"]
            node["char_end"] = src["units"][node["end"] - 1]["end"]
            node["section"] = src["units"][node["start"] - 1]["section"]
        write_json(a.out, {"source_id": src["id"], "source_hash": fingerprint(src), **graph})
        return {"nodes": len(graph["nodes"]), "edges": len(graph["edges"]), "output": a.out}
    if a.command == "evaluate":
        return evaluate(Student(a.model, cut_threshold=a.cut_threshold, edge_threshold=a.edge_threshold),
                        load_corpus(a.corpus), read_json(a.tasks), a.out,
                        a.split, a.budget, a.seeds, a.hops, read_json(a.probes) if a.probes else None)
    return answer_tasks(a.run) if a.command == "answer" else score(a.run)


def main():
    args = parser().parse_args()
    try:
        print(json.dumps(dispatch(args), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, ImportError, BadZipFile, URLError) as exc:
        print(f"cardgraph: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
