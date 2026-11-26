"""Launch the local card graph training workbench."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import SpooledTemporaryFile
from urllib.parse import parse_qs, urlsplit

from cardgraph.data import fingerprint, require
from cardgraph.web_workspace import Conflict, Workspace
from cardgraph.word import WORD_LIMIT, WORD_SUFFIXES, extract_word


ROOT = Path(__file__).resolve().parent
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"), "/graph.js": ("graph.js", "text/javascript"),
          "/boundaries.js": ("boundaries.js", "text/javascript"), "/proposal.js": ("proposal.js", "text/javascript"),
          "/experiments.js": ("experiments.js", "text/javascript"), "/mark.svg": ("mark.svg", "image/svg+xml")}


class Handler(BaseHTTPRequestHandler):
    def send_body(self, code, kind, payload, **headers):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, code, data):
        self.send_body(code, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode())

    def route(self, method):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts or (method == "POST" and
                self.headers.get("Origin") not in {None, *("http://" + h for h in hosts)}):
            return self.send_json(403, {"error": "仅接受本机工作台请求"})
        addr = urlsplit(self.path)
        path, ws = addr.path, self.server.workspace
        params = {k: v[-1] for k, v in parse_qs(addr.query).items()}
        if method == "GET" and path in ASSETS:
            name, mime = ASSETS[path]
            return self.send_body(200, mime + "; charset=utf-8", (ROOT / "web" / name).read_bytes())
        if method == "POST" and path == "/api/word-preview":
            suffix = params.get("format")
            require(suffix in WORD_SUFFIXES and self.headers.get_content_type() == "application/octet-stream",
                    "请上传 .docx 或 .doc 文件")
            remaining = int(self.headers.get("Content-Length", 0))
            if remaining > WORD_LIMIT:
                return self.send_json(413, {"error": "单份 Word 文件上限为 64 MiB"})
            require(remaining > 0, "Word 文件为空")
            # Parsing a preview neither holds the corpus lock nor creates a draft.
            with SpooledTemporaryFile(max_size=2 * 1024 * 1024) as upload:
                while remaining:
                    chunk = self.rfile.read(min(remaining, 256 * 1024))
                    require(chunk, "Word 文件上传不完整")
                    upload.write(chunk)
                    remaining -= len(chunk)
                preview = extract_word(upload, suffix)
            return self.send_json(200, preview)
        if method == "POST":
            require(self.headers.get_content_type() == "application/json", "需要 JSON 请求")
            size = int(self.headers.get("Content-Length", 0))
            require(0 < size <= 8 * 1024 * 1024, "单次请求应小于 8 MiB")
            values = json.loads(self.rfile.read(size))
            require(isinstance(values, dict), "需要 JSON 对象")
        with ws.lock:
            if method == "GET" and path == "/api/workspace":
                data = ws.summary()
            elif method == "GET" and path == "/api/document":
                data = ws.detail(params.get("key"))
            elif method == "GET" and path == "/api/teacher":
                key = params.get("key")
                require(key in ws.catalog(), "未找到材料")
                data = ws.teachers.info(key)
            elif method == "POST" and path == "/api/teacher/start":
                data = ws.teachers.start(ws.detail(values.get("key")), restart=values.get("restart") is True)
            elif method == "GET" and path == "/api/teacher/result":
                data = ws.teachers.result(ws.detail(params.get("key")))
            elif method == "GET" and path == "/api/evaluation":
                data = ws.with_revisions(ws.evaluation(params.get("id")))
            elif method == "GET" and path == "/api/definitions":
                data = ws.definitions(params.get("dataset"))
                data["revision"] = fingerprint(data)
            elif method == "GET" and path == "/api/download":
                model = ws.model_path(params.get("id")).read_bytes()
                return self.send_body(200, "application/octet-stream", model, Content_Disposition='attachment; filename="student.cgm"')
            elif method == "POST" and path in ("/api/import", "/api/save", "/api/proposal", "/api/train", "/api/definitions"):
                action = {"/api/import": ws.import_source, "/api/save": ws.save_doc, "/api/proposal": ws.proposal,
                          "/api/train": ws.start, "/api/definitions": ws.save_definitions}[path]
                data = action(values)
            elif method == "POST" and path == "/api/rate":
                data = ws.with_revisions(ws.rate(values))
            else:
                return self.send_json(404, {"error": "未找到资源"})
        self.send_json(200, data)

    def dispatch(self, method):
        try:
            self.route(method)
        except Conflict as exc:
            self.send_json(409, {"error": str(exc)})
        except (TypeError, ValueError, KeyError) as exc:
            self.send_json(400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self.log_error("workbench error: %s", type(exc).__name__)
            self.send_json(500, {"error": "工作台读写失败，请检查工作目录和终端日志"})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=7412)
    parser.add_argument("--workspace", type=Path, default=ROOT, help="location for private/ and runs/")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.workspace = Workspace(args.workspace.resolve())
        print(f"卡片图训练工作台  http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    sys.exit(main())
