"""Resumable teacher jobs with an explicit handoff to the reviewer's working graph."""
from threading import RLock, Thread
from urllib.error import HTTPError, URLError

from .data import fingerprint, read_json, require, validate_graph, write_json
from .teacher import annotate, finished_graph, initial_checkpoint, reduced_window, window_geometry
from .teacher_config import prepare_config, read_config


LEGACY_JSON_ERROR = "TEACHER returned an invalid JSON completion"


class TeacherRuns:
    def __init__(self, root):
        self.root = root
        self.directory = root / "private" / "web" / "teacher-runs"
        self.lock = RLock()
        self.running = set()
        prepare_config(root)

    def path(self, key):
        # Callers resolve the key through Workspace.catalog before accessing this directory.
        return self.directory / (key + ".json")

    def state(self, key):
        path = self.path(key)
        return read_json(path) if path.is_file() else None

    def info(self, key):
        with self.lock:
            job = self.state(key)
            info = {"status": "idle", "limit": 512, "configured": False}
            try:
                config = read_config(self.root)
                config.validate()
                info.update(configured=True, limit=config.limit, model=config.model)
            except ValueError as exc:
                info["config_error"] = str(exc)
            if job:
                state = job["checkpoint"]
                status = job["status"]
                if status == "running" and key not in self.running:
                    status = "interrupted"
                error = job.get("error", "")
                if error == LEGACY_JSON_ERROR:
                    error = "上一批回复无法解析为 JSON，继续时将从保存位置缩小批次重试。"
                start, stop, _ = window_geometry(job["total"], state, job["limit"])
                info.update(status=status, total=job["total"], completed=state["ends"][-1] if state["ends"] else 0,
                            batches=state["batches"], units_read=min(job["total"], state.get("read_to", 0)),
                            current_range=[start, stop] if start <= stop else [], cards=len(state["ends"]),
                            job_model=job["model"], job_limit=state.get("window_limit", job["limit"]),
                            retries=state.get("retries", 0), retry_note=state.get("retry_note", ""), error=error)
            return info

    def start(self, doc, restart=False):
        key, source = doc["key"], doc["source"]
        with self.lock:
            if key in self.running:
                return self.info(key)
            config = read_config(self.root)
            config.validate()
            digest = fingerprint(source)
            signature = fingerprint([1, digest, config.url, config.model, config.limit])
            old = self.state(key)
            if old and old["signature"] == signature and not restart:
                if old["status"] == "done":
                    return self.info(key)
                state = dict(old["checkpoint"])
                if old.get("error") == LEGACY_JSON_ERROR:
                    state.update(window_limit=reduced_window(len(source["units"]), state, config.limit),
                                 retry_note="上一批回复无法解析为 JSON")
                if old["status"] == "failed":
                    state["retries"] = 0
            else:
                state = initial_checkpoint()
            job = dict(status="running", total=len(source["units"]), limit=config.limit, model=config.model,
                       source_hash=digest, signature=signature, checkpoint=state)
            write_json(self.path(key), job)
            self.running.add(key)
            Thread(target=self._run, args=(key, source, config, job), daemon=True).start()
            return self.info(key)

    def _run(self, key, source, config, job):
        def commit(state):
            with self.lock:
                write_json(self.path(key), {**job, "checkpoint": state})
                job["checkpoint"] = state
        try:
            annotate(source, config=config, checkpoint=job["checkpoint"], on_commit=commit)
            job["status"] = "done"
        except HTTPError as exc:
            job.update(status="failed", error=f"教师 API 返回 HTTP {exc.code}，请核对配置或稍后重试")
        except (URLError, TimeoutError, ConnectionError):
            job.update(status="failed", error="教师 API 连接失败或超时，可从已完成的批次继续")
        except ValueError as exc:
            job.update(status="failed", error=str(exc))
        except Exception:
            job.update(status="failed", error="教师初标中断，请检查本地配置后重试")
        finally:
            with self.lock:
                try:
                    write_json(self.path(key), job)
                finally:
                    self.running.discard(key)

    def result(self, doc):
        with self.lock:
            job = self.state(doc["key"])
            require(job and job["status"] == "done", "教师初标尚未完成")
            source = doc["source"]
            require(job["source_hash"] == fingerprint(source), "原文版本已变化，请重新初标")
            graph = finished_graph(source, job["checkpoint"])
            validate_graph(source, graph)
            return {"graph": graph, "batches": job["checkpoint"]["batches"]}
