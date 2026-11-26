"""Server-side, per-workspace teacher configuration. Never serialize credentials to the UI."""
import ast
from dataclasses import dataclass, field
import os
from pathlib import Path
from urllib.parse import urlparse

from .data import integer, require


ROOT = Path(__file__).resolve().parents[1]
FIELDS = {"API_URL", "MODEL", "API_KEY", "BATCH_UNITS", "MAX_TOKENS"}


@dataclass(frozen=True)
class TeacherConfig:
    url: str
    model: str
    key: str = field(repr=False)
    limit: int = 512
    max_tokens: int | None = None

    def validate(self):
        require(self.url and self.model, "请先在 private/teacher_api.py 填写 API_URL 和 MODEL")
        address = urlparse(self.url)
        local = address.scheme == "http" and address.hostname in {"127.0.0.1", "localhost", "::1"}
        require((address.scheme == "https" or local) and address.hostname and
                not address.username and not address.password, "教师端点需使用 HTTPS 或本机 HTTP")
        require(integer(self.limit) and 1 <= self.limit <= 512, "BATCH_UNITS 应为 1 到 512 之间的整数")
        require(self.max_tokens is None or (integer(self.max_tokens) and self.max_tokens >= 1),
                "MAX_TOKENS 应为正整数或 None")


def config_file(root):
    return Path(root) / "private" / "teacher_api.py"


def prepare_config(root):
    path = config_file(root)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        template = (ROOT / "teacher_api.example.py").read_bytes()
        try:
            with path.open("xb") as dest:
                dest.write(template)
        except FileExistsError:
            pass


def read_config(root=ROOT):
    values = {}
    path = config_file(root)
    if path.is_file():
        try:
            for stmt in ast.parse(path.read_text(encoding="utf-8-sig")).body:
                if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                    raise ValueError
                name = stmt.targets[0].id
                if name not in FIELDS:
                    raise ValueError
                values[name] = ast.literal_eval(stmt.value)
        except (SyntaxError, ValueError, TypeError, OSError):
            raise ValueError("无法读取 private/teacher_api.py，请按示例填写配置常量") from None
    def setting(key, environment):
        value = values.get(key, "") or os.environ.get("CARDGRAPH_TEACHER_" + environment, "")
        require(isinstance(value, str), f"{key} 应为字符串")
        return value.strip()
    return TeacherConfig(setting("API_URL", "URL"), setting("MODEL", "MODEL"), setting("API_KEY", "KEY"),
                         values.get("BATCH_UNITS", 512), values.get("MAX_TOKENS"))
