"""Lexical seed retrieval and budgeted traversal in both directions."""
from collections import Counter, defaultdict
import math

from .data import require, span_text
from .metrics import count_tokens
from .student import words


class CardIndex:
    def __init__(self, inputs):
        self.cards, self.adj = {}, defaultdict(list)
        self.postings = defaultdict(dict)
        for source, graph in inputs:
            prefix = source["id"] + "#"
            for n in graph["nodes"]:
                key = prefix + n["id"]
                text = span_text(source, n["start"], n["end"])
                section = source["units"][n["start"] - 1]["section"]
                self.cards[key] = {"text": text, "section": section, "source": source["id"],
                                   "start": n["start"], "end": n["end"]}
                for word, freq in Counter(words(section + " " + text)).items():
                    self.postings[word][key] = freq
            for e in graph["edges"]:
                a, b = prefix + e["from"], prefix + e["to"]
                label = f"{a} → {b} [{e['type']}] {e['description']}"
                self.adj[a].append((b, label))
                self.adj[b].append((a, label))

    def retrieve(self, question, budget, seeds=1, hops=2):
        require(budget > 0 and seeds > 0 and hops >= 0, "invalid retrieval budget, seeds or hops")
        qwords = set(words(question))
        scores = Counter()
        for word in sorted(qwords):
            posting = self.postings.get(word, {})
            weight = math.log1p(len(self.cards) / (1 + len(posting)))
            for key, tf in posting.items():
                scores[key] += weight * (1 + math.log(tf))
        ranking = sorted(scores, key=lambda k: (-scores[k], k))
        context = "任务\n" + question
        remaining = budget - count_tokens(context)
        require(remaining >= 0, "question alone exceeds the context token budget")
        selected, trace = set(), []

        def add(key, via=""):
            nonlocal context
            if key in selected:
                return False
            c = self.cards[key]
            item = f"\n[{key}] {c['section']}\n{c['text']}"
            proposal = context + ("\n依据 " + via if via else "") + item
            if count_tokens(proposal) > budget:
                return False
            context = proposal
            selected.add(key)
            trace.append({"card": key, "via": via or None})
            return True

        frontier = []
        for key in ranking:
            if add(key):
                frontier.append(key)
            if len(frontier) >= seeds:
                break
        for _ in range(hops):
            allowed = {}
            for key in frontier:
                for target, label in self.adj[key]:
                    if target in selected:
                        continue
                    relevance = len(qwords.intersection(words(label))) + scores.get(target, 0)
                    if target not in allowed or relevance > allowed[target][0]:
                        allowed[target] = (relevance, label)
            frontier = []
            for key in sorted(allowed, key=lambda k: (-allowed[k][0], k)):
                if add(key, allowed[key][1]):
                    frontier.append(key)
                if len(frontier) >= 2 * seeds:
                    break
            if not frontier:
                break
        for key in ranking:
            add(key)
        return {"context": context, "tokens": count_tokens(context), "trace": trace}


def covered(cards, selected):
    return {f"{c['source']}#{u}" for key in selected for c in [cards[key]]
            for u in range(c["start"], c["end"] + 1)}


def sufficient(alternatives, anchors):
    return any(set(group) <= anchors for group in alternatives)
