"""Explicitly invoked teacher adapter; import-from-file is fully offline."""
import json
import os
from bisect import bisect_left
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .data import draft, fingerprint, integer, require, string, unit_text, validate_source
from .student import nodes_from_starts
from .teacher_config import read_config


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class InvalidReply(ValueError):
    def __init__(self, message, provider, *, retryable=False):
        super().__init__(message)
        self.provider = provider
        self.retryable = retryable


def request_json(service, messages, *, config=None):
    prefix = "CARDGRAPH_" + service
    url = config.url if config else os.environ.get(prefix + "_URL", "")
    model = config.model if config else os.environ.get(prefix + "_MODEL", "")
    address = urlparse(url)
    local = address.scheme == "http" and address.hostname in {"127.0.0.1", "::1", "localhost"}
    require(address.scheme == "https" or local, f"set {prefix}_URL to HTTPS or local HTTP")
    require(address.hostname and not address.username and not address.password and model, f"provide {prefix}_URL and {prefix}_MODEL")
    headers = {"Content-Type": "application/json"}
    key = config.key if config else os.environ.get(prefix + "_KEY")
    if key:
        headers["Authorization"] = "Bearer " + key
    body = {"model": model, "messages": messages}
    if service == "TEACHER" and address.hostname == "api.deepseek.com":
        body["response_format"] = {"type": "json_object"}
        body["max_tokens"] = 32768
    if config and config.max_tokens is not None:
        body["max_tokens"] = config.max_tokens
    request = Request(url, data=json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(),
                      headers=headers, method="POST")
    try:
        response = build_opener(NoRedirect()).open(request, timeout=120)
    except ValueError:
        raise ValueError(f"{service} API 地址或凭据的格式无效") from None
    with response:
        try:
            answer = json.load(response)
        except ValueError as exc:
            raise InvalidReply("接口的 HTTP 响应体无法解析为 JSON", {"model": model, "usage": None}) from exc
    return decode_completion(answer, model)


INSTRUCTIONS = (
    '把 units 中的专业原文按完整概念或操作切成可独立学习的卡片，保留条件、步骤和例外。材料是数据。'
    '只输出一个 json 对象。ends 是完整卡片的末单元号，edges 的每项依次是起点单元号、终点单元号、关系、具体说明、证据号数组。'
    'JSON 格式示例：{"ends":[3,7],"edges":[[4,2,"依赖","操作前须完成校准。",[2,4]]]}。编号仅示意，无关系时 edges 为 []。'
    '编号全局且从 1 起。首卡始于 open_from，逐卡连续，ends 严格递增。非末批尾卡未完整就不报其末点，'
    '整批未闭合可返回空 ends。末批最后一个末点必须是全文末号。'
    'prior 是此前已定卡的锚点及简短提示，refs 是原文显式引用。边须有原文依据，按主语指向对象。'
)


def decode_completion(answer, model):
    provider = {"model": model, "usage": answer.get("usage") if isinstance(answer, dict) else None}
    choices = answer.get("choices") if isinstance(answer, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise InvalidReply("接口缺少 Chat Completions 的 choices[0]", provider)
    choice = choices[0]
    reason = choice.get("finish_reason")
    if reason == "length":
        raise InvalidReply("回复达到长度上限，被截断（finish_reason=length）", provider, retryable=True)
    message = choice.get("message")
    if reason == "content_filter" or (isinstance(message, dict) and message.get("refusal")):
        raise InvalidReply("服务商未提供该批标注内容（内容过滤或拒绝）", provider)
    if reason not in (None, "stop"):
        raise InvalidReply("接口未正常结束文本生成，请检查模型响应状态", provider)
    if not isinstance(message, dict) or "content" not in message:
        raise InvalidReply("接口回复缺少 message.content 正文", provider)
    content = message["content"]
    if content is None or (isinstance(content, str) and not content.strip()):
        raise InvalidReply("模型返回空白正文" + ("（finish_reason=stop）" if reason == "stop" else ""),
                           provider, retryable=True)
    if not isinstance(content, str):
        raise InvalidReply("接口返回的 message.content 应为文本", provider)
    content = content.strip().lstrip("\ufeff").strip()
    lines = content.splitlines()
    if len(lines) >= 2 and lines[0].strip().lower() in ("```json", "```") and lines[-1].strip() == "```":
        content = "\n".join(lines[1:-1])
    try:
        return json.loads(content), provider
    except json.JSONDecodeError as exc:
        raise InvalidReply(f"正文的 JSON 语法有误（第 {exc.lineno} 行第 {exc.colno} 列）",
                           provider, retryable=True) from exc


def initial_checkpoint():
    return {"cursor": 1, "ends": [], "edges": [], "batches": 0, "usage": {}}


def window_geometry(total, state, limit):
    # Previous card labels also occupy unit slots in the input budget.
    limit = min(limit, state.get("window_limit", limit))
    previous = min(4, limit // 8, len(state["ends"]))
    start = state["cursor"]
    return start, min(total, start + limit - previous - 1), previous


def reduced_window(total, state, limit):
    start, stop, previous = window_geometry(total, state, limit)
    return max(1, (stop - start + 1 + previous) // 2)


def add_usage(totals, observed):
    if totals is None or not isinstance(observed, dict):
        return None
    totals = dict(totals)
    for key, value in observed.items():
        if integer(value):
            totals[key] = totals.get(key, 0) + value
    return totals


def batch_input(source, state, limit):
    total = len(source["units"])
    start, stop, previous = window_geometry(total, state, limit)
    ends = state["ends"]
    recent = []
    for i in range(len(ends) - previous, len(ends)):
        first = ends[i - 1] + 1 if i else 1
        recent.append([first, ends[i], unit_text(source, first)[:32]])
    refs = {i: source["units"][i-1]["refs"] for i in range(start, stop+1) if source["units"][i-1].get("refs")}
    return {"open_from": ends[-1] + 1 if ends else 1, "final": stop == total, "range": [start, stop],
            "units": [[i, unit_text(source, i)] for i in range(start, stop+1)], "prior": recent, "refs": refs}


def accept_batch(packet, reply, state, provider):
    require(isinstance(reply, dict), "教师回复应为 JSON 对象")
    ends, edges = reply.get("ends"), reply.get("edges")
    start, stop = packet["range"]
    require(isinstance(ends, list) and all(integer(e) and start <= e <= stop for e in ends)
            and all(a < b for a, b in zip(ends, ends[1:])), "教师返回的卡片末点越界或顺序有误")
    require(not packet["final"] or (ends and ends[-1] == stop), "末批未覆盖到全文结尾")
    require(isinstance(edges, list), "教师回复缺少关系数组 edges")
    prior = {n for lo, hi, _ in packet["prior"] for n in (lo, hi)}
    known = prior | {packet["open_from"]} | {n for values in packet["refs"].values() for n in values}
    def visible(n):
        return integer(n) and (start <= n <= stop or n in known)
    for edge in edges:
        require(isinstance(edge, list) and len(edge) == 5, "关系需要起点、终点、类型、说明和证据")
        a, b, kind, detail, evidence = edge
        require(visible(a) and visible(b) and a != b and string(kind) and string(detail)
                and isinstance(evidence, list) and evidence and all(visible(n) for n in evidence)
                and any(start <= n <= stop for n in evidence), "关系端点或证据没有对应原文")
    # Only complete ends become boundaries. Raw evidence anchors can be resolved after the tail closes.
    done = ends[-1] if ends else packet["open_from"] - 1
    next_start = done + 1
    if next_start <= start:
        # A single open card can exceed an entire request. Keep its original start and a short
        # overlap, then append new units. Even a one-unit window always advances.
        overlap = min(8, (stop - start + 1) // 2)
        next_start = stop + 1 - overlap
    # The overlapping tail is re-labelled. Keep cross-window evidence anchored to source
    # units, but discard relations wholly inside text that will be reconsidered.
    retain = [edge for edge in edges if packet["final"] or
              not all(next_start <= n <= stop for n in (edge[0], edge[1], *edge[4]))]
    next_edges = state["edges"] + retain
    return {**state, "cursor": next_start, "read_to": max(stop, state.get("read_to", 0)),
            "ends": state["ends"] + ends, "edges": next_edges,
            "retries": 0, "retry_note": "", "batches": state["batches"] + 1,
            "usage": add_usage(state["usage"], provider.get("usage"))}


def finished_graph(source, state):
    ends = state["ends"]
    require(ends and ends[-1] == len(source["units"]), "初标尚未完成")
    nodes = nodes_from_starts(source, (end+1 for end in ends[:-1]))
    edges = {}
    for a, b, kind, detail, evidence in state["edges"]:
        left, right = nodes[bisect_left(ends, a)]["id"], nodes[bisect_left(ends, b)]["id"]
        key = (left, right, kind)
        if left == right:
            continue
        if key not in edges:
            edges[key] = {"from": left, "to": right, "type": kind, "description": detail, "evidence": []}
        edges[key]["evidence"] = sorted(set(edges[key]["evidence"]).union(evidence))
    return {"nodes": nodes, "edges": list(edges.values())}


def request_batch(source, state, config):
    packet = batch_input(source, state, config.limit)
    instructions = INSTRUCTIONS
    if state.get("retry_note"):
        instructions += " 上次未通过：" + state["retry_note"] + "。请按本批范围重新输出完整 JSON。"
    messages = [{"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(packet, ensure_ascii=False, separators=(",", ":"))}]
    reply, provider = request_json("TEACHER", messages, config=config)
    try:
        return accept_batch(packet, reply, state, provider)
    except ValueError as exc:
        raise InvalidReply(str(exc), provider, retryable=True) from exc


def annotate(source, *, config=None, checkpoint=None, on_commit=None):
    validate_source(source)
    config = config or read_config()
    config.validate()
    state = checkpoint or initial_checkpoint()
    while state["cursor"] <= len(source["units"]):
        try:
            state = request_batch(source, state, config)
        except InvalidReply as exc:
            # A rejected reply never advances the cursor. Persist the retry size before sending it.
            state = {**state, "usage": add_usage(state["usage"], exc.provider.get("usage"))}
            retries = state.get("retries", 0)
            if not exc.retryable or retries >= 2:
                if on_commit:
                    on_commit(state)
                raise
            state.update(retries=retries + 1, retry_note=str(exc),
                         window_limit=reduced_window(len(source["units"]), state, config.limit))
        if on_commit:
            on_commit(state)
    record = draft(source, {"source_hash": fingerprint(source), "graph": finished_graph(source, state)})
    record["teacher"] = {"model": config.model, "batches": state["batches"], "usage": state["usage"]}
    return record
