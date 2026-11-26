"""Randomly initialized, document-window boundary encoder (optional CPU PyTorch backend)."""
from collections import Counter

import torch
from torch import nn


VOCAB_SIZE = 8192
WINDOW = 256
OVERLAP = 64
# 0 padding, 1 source unit marker, 2..257 UTF-8 bytes, then corpus characters.
FIRST_CHAR = 258


def vocabulary(records):
    counts = Counter(c for record in records for c in record["source"]["text"])
    chars = sorted(counts, key=lambda c: (-counts[c], c))[:VOCAB_SIZE - FIRST_CHAR]
    return {c: i + FIRST_CHAR for i, c in enumerate(chars)}


def windows(source, vocab):
    ids, starts = [], {}
    for u, unit in enumerate(source["units"], 1):
        starts[len(ids)] = u
        ids.append(1)
        for c in source["text"][unit["start"]:unit["end"]]:
            if c in vocab:
                ids.append(vocab[c])
            else:
                ids.extend(b + 2 for b in c.encode("utf-8"))
    stride = WINDOW - OVERLAP
    for core in range(0, len(ids), stride):
        lo = max(0, core - OVERLAP // 2)
        hi = min(len(ids), core + stride + OVERLAP // 2)
        marked = [(i - lo, starts[i]) for i in range(core, min(core + stride, len(ids)))
                  if i in starts and starts[i] > 1]
        if marked:
            yield ids[lo:hi], marked


class BoundaryEncoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.chars = nn.Embedding(VOCAB_SIZE, 128, padding_idx=0)
        self.positions = nn.Embedding(WINDOW, 128)
        self.layers = nn.ModuleList([nn.TransformerEncoderLayer(
            128, 2, dim_feedforward=512, dropout=0.1, activation="gelu", batch_first=True)
            for _ in range(2)])
        self.output = nn.Linear(128, 1)

    def forward(self, tokens):
        h = self.chars(tokens) + self.positions(torch.arange(tokens.shape[1], device=tokens.device))
        for layer in self.layers:
            h = layer(h, src_key_padding_mask=tokens.eq(0))
        return self.output(h).squeeze(-1)


def fit(records, epochs, seed, device, threads, batch_size, *, on_epoch=None):
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA is unavailable in this environment; select --device cpu or install a compatible GPU build")
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    vocab = vocabulary(records)
    examples = []
    for rec in records:
        starts = {n["start"] for n in rec["graph"]["nodes"]}
        for ids, marks in windows(rec["source"], vocab):
            targets = [(p, int(u in starts)) for p, u in marks]
            examples.append((ids, targets))
    if not examples:
        raise ValueError("Tiny needs reviewed documents with at least two candidate units")
    model = BoundaryEncoder().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    n_targets = sum(len(labels) for _, labels in examples)
    positives = sum(y for _, labels in examples for _, y in labels)
    scale = min(8, max(0.25, (n_targets - positives) / max(1, positives)))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(scale, device=device))
    losses = []
    for _ in range(epochs):
        model.train()
        order = torch.randperm(len(examples)).tolist()
        loss_sum = 0.0
        for begin in range(0, len(order), batch_size):
            batch = [examples[i] for i in order[begin:begin + batch_size]]
            tokens = torch.zeros((len(batch), max(len(i) for i, _ in batch)), dtype=torch.long)
            rows, positions, gold = [], [], []
            for row, (ids, labels) in enumerate(batch):
                tokens[row, :len(ids)] = torch.tensor(ids)
                for pos, label in labels:
                    rows.append(row)
                    positions.append(pos)
                    gold.append(label)
            optimizer.zero_grad(set_to_none=True)
            logits = model(tokens.to(device))[rows, positions]
            loss = loss_fn(logits, torch.tensor(gold, dtype=torch.float32, device=device))
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            loss_sum += float(loss.detach()) * len(gold)
        losses.append(round(loss_sum / n_targets, 6))
        if on_epoch is not None:
            on_epoch(len(losses), losses[-1])
    return model.cpu().eval(), vocab, losses


@torch.inference_mode()
def predict_starts(source, model, vocab, cutoff=0.0):
    result = []
    for ids, marks in windows(source, vocab):
        scores = model(torch.tensor([ids]))[0].tolist()
        result.extend(u for pos, u in marks if scores[pos] >= cutoff)
    return result
