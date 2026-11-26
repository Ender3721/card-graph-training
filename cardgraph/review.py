"""Interactive terminal review of spans and directed edges before approval."""
import re

from .data import approve, fingerprint, require, span_text, unit_text, validate_graph, validate_source
from .student import nodes_from_starts


def edge_line(edge):
    evidence = ",".join(map(str, edge["evidence"]))
    return " | ".join([edge["from"], edge["to"], edge["type"], evidence, edge["description"]])


def parse_edge(line):
    values = [value.strip() for value in line.split("|", 4)]
    require(len(values) == 5, "use: from | to | type | evidence units | description")
    a, b, kind, units, description = values
    return {"from": a, "to": b, "type": kind, "evidence": [int(i) for i in re.split(r"[,\s，]+", units)],
            "description": description}


def interactive(record, reviewer, ask=input, show=print):
    src = record["source"]
    validate_source(src)
    require(record.get("source_hash") == fingerprint(src), "annotation source changed")
    graph = record["graph"]
    validate_graph(src, graph)
    for i in range(1, len(src["units"]) + 1):
        show(f"{i:>3}  {unit_text(src, i)}")
    nodes = graph["nodes"]
    show("当前卡片  " + "  ".join(f"{n['id']}=[{n['start']},{n['end']}]" for n in nodes))
    change = ask("输入全部卡片起始编号，回车保留当前划分 > ").strip()
    if change:
        starts = [int(p) for p in re.split(r"[,\s，]+", change)]
        require(starts == sorted(set(starts)) and starts[0] == 1 and starts[-1] <= len(src["units"]),
                "starts must be unique and ascending, beginning at 1")
        previous = {(n["start"], n["end"]): n["id"] for n in nodes}
        reserved, used = set(previous.values()), set()
        nodes = nodes_from_starts(src, starts)
        for n in nodes:
            span = n["start"], n["end"]
            if span in previous:
                n["id"] = previous[span]
            else:
                while n["id"] in reserved | used:
                    n["id"] += "_"
            used.add(n["id"])
    for n in nodes:
        show(f"[{n['id']}] " + span_text(src, n["start"], n["end"]))
    show("连线格式  起点 | 终点 | 类型 | 证据编号(逗号分隔) | 具体关系说明")
    edges = []

    def append(edge):
        validate_graph(src, {"nodes": nodes, "edges": [*edges, edge]})
        edges.append(edge)

    for old in graph["edges"]:
        show(edge_line(old))
        while True:
            reply = ask("回车保留，输入 - 删除，或输入修正后的整条连线 > ").strip()
            if reply == "-":
                break
            try:
                append(parse_edge(reply) if reply else old)
                break
            except ValueError as error:
                show(str(error))
    while True:
        reply = ask("新增一条连线，回车结束 > ").strip()
        if not reply:
            break
        try:
            append(parse_edge(reply))
        except ValueError as error:
            show(str(error))
    require(ask("输入 yes 确认这份人工定稿 > ").strip().lower() == "yes", "review cancelled")
    return approve({**record, "graph": {"nodes": nodes, "edges": edges}}, reviewer)
