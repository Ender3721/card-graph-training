"""Train and load self-contained, atomically replaced student artifacts."""
import io
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import tempfile
import zipfile

from .data import fingerprint, replace_file, require, validate_graph, validate_source
from .student import boundary_features, logit, nodes_from_starts, predict_edges, train_sparse


def text_key(source):
    return fingerprint("".join(source["text"].split()))


def train(records, output, backend="linear", epochs=8, seed=17, device="cpu", threads=1, batch=4, *, on_epoch=None):
    require(backend in {"linear", "tiny"}, "unknown student")
    require(min(epochs, threads, batch) > 0, "epochs, threads and batch must be positive")
    fit_records = [r for r in records if r["source"]["split"] == "train"]
    require(fit_records, "no training documents")
    metadata = {"format": 1, "backend": backend, "seed": seed, "epochs": epochs,
                "training_records": {r["source"]["id"]: fingerprint([r["source"], r["graph"]]) for r in fit_records},
                "families": sorted({r["source"]["family"] for r in fit_records}),
                "training_texts": sorted(text_key(r["source"]) for r in fit_records),
                "train_documents": len(fit_records),
                "graph_model": train_sparse(fit_records, epochs, seed, boundary=backend == "linear")}
    weights = None
    if backend == "tiny":
        from . import tiny
        net, metadata["vocab"], metadata["training_loss"] = tiny.fit(
            fit_records, epochs, seed, device, threads, batch, on_epoch=on_epoch)
        weights = io.BytesIO()
        tiny.torch.save(net.state_dict(), weights)
        metadata["tiny_settings"] = {"batch": batch, "threads": threads, "device": device}
        metadata["weights_sha256"] = sha256(weights.getbuffer()).hexdigest()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=output.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.writestr("model.json", json.dumps(metadata, ensure_ascii=False, allow_nan=False))
            if weights is not None:
                archive.writestr("weights.pt", weights.getvalue())
        replace_file(name, output)
    finally:
        Path(name).unlink(missing_ok=True)
    return {k: metadata[k] for k in ("backend", "train_documents", "epochs", "seed")}


class Student:
    def __init__(self, path, threads=1, cut_threshold=0.5, edge_threshold=0.5):
        require(threads > 0, "threads must be positive")
        require(0 < cut_threshold < 1 and 0 < edge_threshold < 1, "thresholds must be between 0 and 1")
        self.thresholds = {"cut": cut_threshold, "edge": edge_threshold}
        self.cutoff = math.log(cut_threshold / (1 - cut_threshold))
        self.edge_cutoff = math.log(edge_threshold / (1 - edge_threshold))
        with zipfile.ZipFile(path) as archive:
            self.meta = json.loads(archive.read("model.json"))
            self.model_id = fingerprint(self.meta)
            require(self.meta.get("format") == 1 and self.meta.get("backend") in {"linear", "tiny"},
                    "unsupported student artifact")
            self.net = None
            if self.meta["backend"] == "tiny":
                from . import tiny
                tiny.torch.set_num_threads(threads)
                self.net = tiny.BoundaryEncoder()
                raw = archive.read("weights.pt")
                require(sha256(raw).hexdigest() == self.meta.get("weights_sha256"), "Tiny checkpoint fingerprint mismatch")
                weights = tiny.torch.load(io.BytesIO(raw), map_location="cpu", weights_only=True)
                self.net.load_state_dict(weights)
                self.net.eval()

    def predict(self, source):
        validate_source(source)
        sparse = self.meta["graph_model"]
        if self.net is None:
            starts = [u for u in range(2, len(source["units"]) + 1)
                      if logit(sparse["boundary"], boundary_features(source, u)) >= self.cutoff]
        else:
            from .tiny import predict_starts
            starts = predict_starts(source, self.net, self.meta["vocab"], self.cutoff)
        nodes = nodes_from_starts(source, starts)
        graph = {"nodes": nodes, "edges": predict_edges(source, nodes, sparse, self.edge_cutoff)}
        validate_graph(source, graph)
        return graph
