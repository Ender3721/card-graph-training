"""From-scratch sparse students and the directed, extractive graph decoder."""
from collections import Counter, defaultdict
import math
import random
import re
import zlib

from .data import span_text, unit_text


def words(text):
    """Lexical search units that work without a dictionary for Chinese."""
    parts = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+|[^\W\d_]", text.casefold())
    result = []
    for part in parts:
        if "\u3400" <= part[0] <= "\u9fff":
            result.extend(part)
            result.extend(part[i:i + 2] for i in range(len(part) - 1))
        else:
            result.append(part)
    return result


def cues(text):
    return sorted(set(words(text[:14]) + words(text[-8:])))


def role(text):
    text = text.lstrip()
    for name, markers in (("conditional", ("如果", "若", "一旦", "遇到")),
                          ("scope", ("只有", "仅", "除了", "除非")),
                          ("followup", ("随后", "然后", "重新", "处理后", "修正后", "补齐", "移除"))):
        if text.startswith(markers):
            return name
    return "statement"


def features(items):
    return tuple(sorted({str(zlib.crc32(item.encode("utf-8")) % (1 << 18)) for item in items}))


def boundary_features(source, number):
    left, right = source["units"][number - 2:number]
    a, b = unit_text(source, number - 1), unit_text(source, number)
    return features([f"k:{left['kind']}/{right['kind']}", f"section:{left['section'] == right['section']}",
                     "role:" + role(b), "transition:" + role(a) + "/" + role(b),
                     "first:" + b.strip()[:2], "end:" + a.strip()[-1:],
                     *("l:" + w for w in cues(a)), *("r:" + w for w in cues(b))])


def logit(model, xs):
    return model["bias"] + sum(model["weights"].get(x, 0.0) for x in xs)


def learn(rows, epochs, seed):
    rng = random.Random(seed)
    rows = list(rows)
    positives = sum(y for _, y in rows)
    if positives in (0, len(rows)):
        return {"bias": 8.0 if positives else -8.0, "weights": {}}
    weights = {}
    bias = 0.0
    pos_scale = min(5.0, (len(rows) - positives) / positives)
    for epoch in range(epochs):
        rng.shuffle(rows)
        for xs, y in rows:
            value = bias + sum(weights.get(i, 0.0) for i in xs)
            p = 1 / (1 + math.exp(-max(-35.0, min(35.0, value))))
            change = (y - p) * (pos_scale if y else 1.0) * 0.45 / math.sqrt(1 + epoch)
            bias += change
            update = change / math.sqrt(max(1, len(xs)))
            for idx in xs:
                weights[idx] = weights.get(idx, 0.0) + update
    return {"bias": bias, "weights": weights}


def nodes_from_starts(source, starts):
    stops = sorted({1, *starts, len(source["units"]) + 1})
    return [{"id": f"u{a}-{b - 1}", "start": a, "end": b - 1} for a, b in zip(stops, stops[1:])]


def candidates(source, nodes):
    """Visit nearby nodes, chapter entry points and explicitly referenced units in either direction."""
    owner = {u: n for n, node in enumerate(nodes) for u in range(node["start"], node["end"] + 1)}
    first, pairs = {}, set()
    for i, node in enumerate(nodes):
        neighbors = set(range(max(0, i - 2), min(len(nodes), i + 3)))
        for unit in source["units"][node["start"] - 1:node["end"]]:
            if unit["section"]:
                neighbors.add(first.setdefault(unit["section"], i))
            neighbors.update(owner[u] for u in unit.get("refs", []))
        for j in neighbors - {i}:
            pairs.add((i, j))
            pairs.add((j, i))
    return sorted(pairs)


def pair_features(source, a, b):
    units = source["units"]
    first, second = units[a["start"] - 1], units[b["start"] - 1]
    linked = any(b["start"] <= u <= b["end"] for item in units[a["start"] - 1:a["end"]]
                 for u in item.get("refs", []))
    first_text = span_text(source, a["start"], a["end"])
    second_text = span_text(source, b["start"], b["end"])
    direction = "forward" if a["start"] < b["start"] else "backward"
    near = min(abs(a["end"] - b["start"]), abs(b["end"] - a["start"])) == 1
    pair = role(first_text) + "/" + role(second_text)
    return features([direction, "roles:" + pair, "directed:" + direction + "/" + pair,
                     "from-role:" + role(first_text), "to-role:" + role(second_text),
                     f"near:{near}/{pair}", f"entry:{b['start'] == 1}/{role(first_text)}",
                     f"section:{first['section'] == second['section']}",
                     f"ref:{linked}", f"k:{first['kind']}/{second['kind']}",
                     *("from:" + x for x in cues(first_text)), *("to:" + x for x in cues(second_text))])


def evidence_options(source, a, b, kind):
    for role, node in (("from", a), ("to", b)):
        for u in range(node["start"], node["end"] + 1):
            yield u, features([role, kind + "/" + role, f"first:{u == node['start']}",
                               *(kind + ":" + x for x in cues(unit_text(source, u)))])


def train_sparse(records, epochs, seed, *, boundary=True):
    kinds = sorted({e["type"] for rec in records for e in rec["graph"]["edges"]})
    boundary_rows, edge_rows, support_rows = [], defaultdict(list), []
    for record in records:
        src, graph = record["source"], record["graph"]
        nodes = graph["nodes"]
        starts = {n["start"] for n in nodes}
        if boundary:
            boundary_rows.extend((boundary_features(src, u), int(u in starts))
                                 for u in range(2, len(src["units"]) + 1))
        where = {node["id"]: i for i, node in enumerate(nodes)}
        labels = defaultdict(dict)
        for e in graph["edges"]:
            labels[where[e["from"]], where[e["to"]]][e["type"]] = e
        for i, j in sorted(set(candidates(src, nodes)) | set(labels)):
            a, b = nodes[i], nodes[j]
            xs = pair_features(src, a, b)
            edges = labels.get((i, j), {})
            for kind in kinds:
                edge_rows[kind].append((xs, int(kind in edges)))
            for kind, edge in edges.items():
                # Among cited endpoint units, learn to select the one closest to the editor's description.
                options = list(evidence_options(src, a, b, kind))
                cited = [u for u, _ in options if u in edge["evidence"]]
                if cited:
                    wording = set(words(edge["description"]))
                    best = max(cited, key=lambda u: len(wording & set(words(unit_text(src, u)))))
                    support_rows.extend((v, int(u == best)) for u, v in options)
    return {"boundary": learn(boundary_rows, epochs, seed) if boundary else None,
            "relations": {k: learn(edge_rows[k], epochs, seed) for k in kinds},
            "evidence": learn(support_rows, epochs, seed)}


def predict_edges(source, nodes, model, cutoff=0.0):
    edges = {}
    owner = {u: n["id"] for n in nodes for u in range(n["start"], n["end"] + 1)}
    for u, unit in enumerate(source["units"], 1):
        for ref in unit.get("refs", []):
            a, b = owner[u], owner[ref]
            if a == b:
                continue
            edge = edges.setdefault((a, b, "引用"), {"from": a, "to": b, "type": "引用",
                "description": "引用：" + unit_text(source, u).strip(), "evidence": [], "origin": "source"})
            edge["evidence"] = list(dict.fromkeys([*edge["evidence"], u, ref]))
    for i, j in candidates(source, nodes):
        a, b = nodes[i], nodes[j]
        xs = pair_features(source, a, b)
        for kind, clf in model["relations"].items():
            key = a["id"], b["id"], kind
            if key in edges or logit(clf, xs) < cutoff:
                continue
            choices = evidence_options(source, a, b, kind)
            u, _ = max(choices, key=lambda pair: logit(model["evidence"], pair[1]))
            edges[key] = {"from": a["id"], "to": b["id"], "type": kind,
                          "description": kind + "：" + unit_text(source, u).strip(), "evidence": [u],
                          "origin": "student"}
    return list(edges.values())
