"""Local workbench storage. The CLI and the browser share the same lab formats."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock, Thread
from uuid import uuid4

from .data import (approve, draft, fingerprint, integer, load_corpus, make_source, read_json,
                   require, string, teacher_prompt, unit_text, write_json)
from .evaluate import evaluate, score
from .model import Student, train
from .teacher_runs import TeacherRuns


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
TITLES = {"labels": "设备标签清单", "archive": "纸质档案转架", "stock": "仓库盘点交接",
          "audio": "访谈录音归档", "photos": "照片目录登记", "proof": "出版校样核对", "tables": "数据表提交"}
REVIEW_FIELDS = {
    "cards": ("reader", "retelling", "readable", "transfer_question", "transfer_answer", "learnable", "boundary_edit"),
    "tasks": ("answer", "citations", "assessor", "completed", "abstained"),
}


class Conflict(ValueError):
    """The caller is editing an older revision."""


def check_revision(actual, incoming):
    if actual != incoming:
        raise Conflict("内容已在另一处更新，请重新打开后再编辑。")


def bounded_int(val, low, high, label):
    require(integer(val) and low <= val <= high, f"{label}应在 {low} 到 {high} 之间")
    return val


class Workspace:
    def __init__(self, root):
        self.root = Path(root)
        self.private = self.root / "private"
        self.web = self.private / "web"
        self.jobs = self.root / "runs" / "web"
        self.lock = RLock()
        self.teachers = TeacherRuns(self.root)
        self.active = None
        self.headers = {}
        for path in sorted((EXAMPLES / "corpus").glob("*.json")):
            dest = self.corpus("example") / path.name
            if not dest.exists():
                write_json(dest, read_json(path))

    def corpus(self, dataset):
        require(dataset in ("example", "private"), "未知语料集")
        return self.web / "example-corpus" if dataset == "example" else self.private / "corpus"

    def drafts(self, dataset):
        return self.web / ("drafts-" + dataset)

    def source_header(self, path):
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self.headers.get(path)
        if cached is None or cached[0] != stamp:
            source = read_json(path)["source"]
            cached = (stamp, {field: source[field] for field in ("id", "family", "split")})
            self.headers[path] = cached
        return cached[1]

    def catalog(self):
        docs = {}
        for dataset in ("example", "private"):
            for stage, folder in (("approved", self.corpus(dataset)), ("draft", self.drafts(dataset))):
                for path in sorted(folder.glob("*.json")):
                    src = self.source_header(path)
                    key = dataset + "-" + fingerprint(src["id"])[:24]
                    if key not in docs:
                        title = TITLES.get(src["id"], src["id"]) if dataset == "example" else src["id"]
                        docs[key] = dict(key=key, id=src["id"], title=title, dataset=dataset,
                                         split=src["split"], family=src["family"], approved=None, draft=None)
                    docs[key].update({stage: path, "status": stage})
        return docs

    def detail(self, key):
        item = self.catalog().get(key)
        require(item is not None, "未找到材料")
        rec = read_json(item["draft"] or item["approved"])
        src = rec["source"]
        return dict(key=key, title=item["title"], dataset=item["dataset"], review=rec["review"],
                    source=src, graph=rec["graph"], revision=fingerprint(rec),
                    lines=[unit_text(src, i) for i in range(1, len(src["units"]) + 1)])

    def import_source(self, body):
        title, family, text = (body.get(f) for f in ("title", "family", "text"))
        require(string(title) and len(title) <= 160 and string(family) and len(family) <= 160,
                "填写材料名称与来源组，每项最多 160 字")
        require(string(text), "请提供原文")
        src = make_source(text, title.strip(), family.strip(), body.get("split"))
        key = "private-" + fingerprint(src["id"])[:24]
        require(key not in self.catalog(), "此名称的材料已存在，请使用可区分的名称")
        graph = {"nodes": [{"id": "n1", "start": 1, "end": len(src["units"])}], "edges": []}
        write_json(self.drafts("private") / (key + ".json"), draft(src, {"source_hash": fingerprint(src), "graph": graph}))
        return self.detail(key)

    def save_doc(self, body):
        key = body.get("key")
        item = self.catalog().get(key)
        require(item is not None, "未找到材料")
        current = read_json(item["draft"] or item["approved"])
        check_revision(fingerprint(current), body.get("revision"))
        src = current["source"]
        rec = draft(src, {"source_hash": current["source_hash"], "graph": body.get("graph")})
        path = self.drafts(item["dataset"]) / (key + ".json")
        if body.get("approve") is True:
            rec = approve(rec, body.get("reviewer"))
            folder = self.corpus(item["dataset"])
            for other in folder.glob("*.json"):
                if other == item["approved"]:
                    continue
                existing = read_json(other)["source"]
                if existing["split"] != src["split"]:
                    require(existing["family"] != src["family"] and
                            "".join(existing["text"].split()) != "".join(src["text"].split()),
                            "相同来源组或相同原文已经存在于其他数据划分")
            write_json(item["approved"] or folder / (key + ".json"), rec)
            path.unlink(missing_ok=True)
        else:
            write_json(path, rec)
        return self.detail(key)

    def proposal(self, body):
        doc = self.detail(body.get("key"))
        source = doc["source"]
        if body.get("mode") == "prompt":
            return {"prompt": teacher_prompt(source)}
        if body.get("mode") == "teacher":
            response = body.get("response")
            require(isinstance(response, dict), "教师回复应为 JSON 对象")
            graph = draft(source, response)["graph"]
        elif body.get("mode") == "student":
            graph = Student(self.model_path(body.get("model")), threads=1).predict(source)
        else:
            raise ValueError("未知初标方式")
        return {"graph": graph}

    def job_dirs(self):
        return {p.parent.name: p.parent for p in self.jobs.glob("*/job.json")}

    def job_list(self):
        result = []
        for key, folder in sorted(self.job_dirs().items(), reverse=True):
            job = read_json(folder / "job.json")
            if job["status"] in ("running", "queued") and key != self.active:
                job.update(status="interrupted", stage="服务已重启")
            job["has_model"] = (folder / "student.cgm").is_file()
            result.append(job)
        return result

    def models(self):
        options = {k: (f"示例 · {k.title()}", self.root / "runs" / "example" / (k + ".cgm"))
                   for k in ("linear", "tiny")}
        for job in self.job_list():
            options[job["id"]] = (self.job_title(job), self.jobs / job["id"] / "student.cgm")
        return {k: (title, path) for k, (title, path) in options.items() if path.is_file()}

    @staticmethod
    def job_title(job):
        return f"{job['backend'].title()} · {job['created']} · {'我的语料' if job['dataset'] == 'private' else '合成示例'}"

    def model_path(self, key):
        entry = self.models().get(key)
        require(entry is not None, "模型尚不可用")
        return entry[1]

    def eval_dirs(self):
        entries = {}
        for kind in ("linear", "tiny"):
            for mode in ("graph", "flat"):
                name = f"{kind}-{mode}"
                path = self.root / "runs" / "example" / name
                if (path / "metrics.json").is_file():
                    run_id = read_json(path / "metrics.json")["run_id"]
                    overlay = self.root / "runs" / "web-ratings" / (name + "-" + run_id)
                    working = overlay if (overlay / "experiment.json").is_file() else path
                    entries["example-" + name] = (f"示例 · {kind.title()}", mode, working)
        for job in self.job_list():
            for mode in ("graph", "flat"):
                folder = self.jobs / job["id"] / mode
                if (folder / "metrics.json").is_file():
                    entries[job["id"] + "-" + mode] = (self.job_title(job), mode, folder)
        return entries

    def summary(self):
        docs = [{k: v for k, v in item.items() if k not in ("approved", "draft")} |
                {"trainable": item["approved"] is not None} for item in self.catalog().values()]
        return dict(docs=docs, jobs=self.job_list(), models=[{"id": k, "title": v[0]} for k, v in self.models().items()],
                    evaluations=[{"id": k, "title": t, "mode": m} for k, (t, m, _) in self.eval_dirs().items()])

    def definitions(self, dataset):
        self.corpus(dataset)
        root = EXAMPLES if dataset == "example" else self.private
        return {key: read_json(root / file) if (root / file).is_file() else []
                for key, file in (("tasks", "tasks.json"), ("probes", "reader-probes.json"))}

    def save_definitions(self, body):
        current = self.definitions("private")
        check_revision(fingerprint(current), body.get("revision"))
        tasks, probes = body.get("tasks"), body.get("probes")
        require(isinstance(tasks, list) and isinstance(probes, list), "任务和迁移题均应为数组")
        for t in tasks:
            require(isinstance(t, dict) and string(t.get("id")) and string(t.get("question")) and
                    t.get("split") in ("dev", "test") and isinstance(t.get("evidence_sets"), list) and
                    all(isinstance(g, list) and g and all(string(a) for a in g) for g in t["evidence_sets"]),
                    "请检查任务 ID、划分、问题和证据组")
        require(len({t["id"] for t in tasks}) == len(tasks), "任务 ID 重复")
        require(all(isinstance(p, dict) and string(p.get("anchor")) and string(p.get("question"))
                    for p in probes), "迁移题需要原文锚点和问题")
        write_json(self.private / "tasks.json", tasks)
        write_json(self.private / "reader-probes.json", probes)
        return {"ok": True}

    def start(self, body):
        require(self.active is None, "已有训练在运行")
        dataset, backend, split = (body.get(k) for k in ("dataset", "backend", "split"))
        require(backend in ("linear", "tiny") and split in ("none", "dev", "test"), "请选择模型和评估划分")
        epochs = bounded_int(body.get("epochs"), 1, 100, "训练轮数")
        budget = bounded_int(body.get("budget"), 32, 32768, "检索 token 预算")
        records = load_corpus(self.corpus(dataset))
        ntrain = sum(r["source"]["split"] == "train" for r in records)
        require(ntrain > 0, "请至少审阅一份训练集材料")
        defs = self.definitions(dataset)
        if split != "none":
            require(any(r["source"]["split"] == split for r in records) and
                    any(t["split"] == split for t in defs["tasks"]), "此划分需要已审材料和评估任务，可先选择仅训练")
        now = datetime.now()
        key = now.strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:6]
        folder = self.jobs / key
        job = dict(id=key, created=now.strftime("%m-%d %H:%M:%S"), dataset=dataset, backend=backend,
                   split=split, epochs=epochs, budget=budget, train_documents=ntrain, stage="等待训练", status="queued")
        write_json(folder / "job.json", job)
        self.active = key
        Thread(target=self._work, args=(folder, job.copy(), records, defs), daemon=True).start()
        return job

    def _work(self, folder, job, records, defs):
        def progress(status, stage, **values):
            with self.lock:
                job.update(status=status, stage=stage, **values)
                write_json(folder / "job.json", job)
        losses = []

        def epoch_finished(epoch, loss):
            losses.append(loss)
            progress("running", f"训练轮次 {epoch} / {job['epochs']}", losses=losses)

        try:
            progress("running", "训练卡片边界与关系")
            model = folder / "student.cgm"
            train(records, model, backend=job["backend"], epochs=job["epochs"], threads=1, on_epoch=epoch_finished)
            if job["split"] != "none":
                student = Student(model, threads=1)
                for mode, hops in (("flat", 0), ("graph", 2)):
                    progress("running", "评估直接检索" if hops == 0 else "评估沿图补查")
                    evaluate(student, records, defs["tasks"], folder / mode, job["split"],
                             job["budget"], 1, hops, defs["probes"])
            progress("done", "训练与评估完成" if job["split"] != "none" else "训练完成")
        except Exception as exc:
            progress("failed", "运行失败", error=str(exc))
        finally:
            with self.lock:
                self.active = None

    def evaluation(self, key):
        selected = self.eval_dirs().get(key)
        require(selected is not None, "未找到本次评估")
        title, mode, path = selected
        summary_path = path / "metrics.json"
        if path.parent != self.root / "runs" / "example" and any(
                (path / sheet).stat().st_mtime_ns > summary_path.stat().st_mtime_ns
                for sheet in ("reader-sheet.json", "task-sheet.json")):
            score(path)
        return dict(id=key, title=title, mode=mode, experiment=read_json(path / "experiment.json"),
                    metrics=read_json(summary_path), cards=read_json(path / "reader-sheet.json")["cards"],
                    tasks=read_json(path / "task-sheet.json")["tasks"])

    def rate(self, body):
        key, group, item = (body.get(k) for k in ("id", "group", "item"))
        selected = self.eval_dirs().get(key)
        require(selected is not None and group in REVIEW_FIELDS, "未找到评分表")
        path = selected[2]
        file = "reader-sheet.json" if group == "cards" else "task-sheet.json"
        sheet = read_json(path / file)
        require(item in sheet[group], "未找到评分条目")
        row = sheet[group][item]
        check_revision(fingerprint(row), body.get("revision"))
        values = body.get("values")
        require(isinstance(values, dict) and values.keys() <= set(REVIEW_FIELDS[group]), "未知评分字段")
        row.update(values)
        # Validate the complete candidate with the CLI scorer before changing saved ratings.
        target = path
        if key.startswith("example-"):
            target = self.root / "runs" / "web-ratings" / (key.removeprefix("example-") + "-" + sheet["run_id"])
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp) / "review"
            for name in ("experiment.json", "reader-sheet.json", "task-sheet.json"):
                write_json(stage / name, sheet if name == file else read_json(path / name))
            metrics = score(stage)
            if not target.exists():
                stage.rename(target)
            else:
                write_json(target / file, sheet)
                write_json(target / "metrics.json", metrics)
        return self.evaluation(key)

    @staticmethod
    def with_revisions(view):
        for group in REVIEW_FIELDS:
            view[group + "_revisions"] = {key: fingerprint(row) for key, row in view[group].items()}
        return view
