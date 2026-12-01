"""The 384-dimension sentence embeddings for US-36 (S6-17 DECIDED 2), from the very model the app loads for memory.

The model is the one backend/config/memory.yaml pins (all-MiniLM-L6-v2 at an exact revision, the ONNX file and
tokenizer.json with their SHA-256), read from the app's own cache (backend/.cache/memory/, git-ignored) and computed
the way backend/app/memory/embedder.py computes them: mean pooling under the attention mask, then length 1. The
backend is never imported here (ml/ is checked on its own), so before any use the vectors for the six reference
sentences in backend/config/memory_reference.json must agree with the full model's at a cosine of 0.9999 or more, or
nothing is embedded. No model is added to the server: the app reuses the embedder memory already loads.

Embeddings are kept in ml/data/interim/ (git-ignored), by the SHA-256 of each text, so a rerun embeds nothing twice.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs; the CI ml job installs it with backend[dev]

ROOT = Path(__file__).resolve().parents[2]
MEMORY_CONFIG = ROOT / "backend" / "config" / "memory.yaml"
REFERENCE = ROOT / "backend" / "config" / "memory_reference.json"
CACHE_DIR = ROOT / "backend" / ".cache" / "memory"
STORE = ROOT / "ml" / "data" / "interim" / "promo_embeddings.npz"
DIMENSIONS = 384
MIN_REFERENCE_COSINE = 0.9999
BATCH = 32
_FEED = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}

Matrix = np.ndarray[Any, np.dtype[np.float64]]


class Embed(Protocol):
    def __call__(self, texts: Sequence[str]) -> Matrix: ...


class EmbeddingUnavailable(Exception):
    """The pinned model can't be used here."""


def memory_settings(path: Path = MEMORY_CONFIG) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise EmbeddingUnavailable(f"{path.name} is not a mapping")
    return data


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pinned_file(settings: dict[str, Any], name: str, sha_key: str, cache_dir: Path = CACHE_DIR) -> Path:
    """The pinned file from the app's cache, at the pinned revision, with the pinned SHA-256."""
    repo = "models--" + str(settings["repo"]).replace("/", "--")
    path = cache_dir / repo / "snapshots" / str(settings["revision"]) / str(settings[name])
    if not path.exists():
        raise EmbeddingUnavailable(f"{path} is missing: run the app's memory once, or python -m evals.memory_probe")
    if sha256_of(path) != str(settings[sha_key]).lower():
        raise EmbeddingUnavailable(f"{path.name} is not the pinned file (its SHA-256 differs)")
    return path


def mean_pool(hidden: Matrix, mask: Matrix) -> Matrix:
    """The embedder's pooling: the mean of the token vectors under the attention mask, scaled to length 1."""
    weights = mask[:, :, None]
    pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
    norms = np.linalg.norm(pooled, axis=1, keepdims=True)
    return np.asarray(pooled / np.clip(norms, 1e-12, None), dtype=np.float64)


def onnx_embedder(settings: dict[str, Any], cache_dir: Path = CACHE_DIR) -> Embed:
    import onnxruntime as ort
    from tokenizers import Tokenizer

    model = pinned_file(settings, "model_file", "model_sha256", cache_dir)
    tokenizer = Tokenizer.from_file(str(pinned_file(settings, "tokenizer_file", "tokenizer_sha256", cache_dir)))
    tokenizer.enable_truncation(max_length=int(settings["max_length"]))
    pad = tokenizer.token_to_id("[PAD]")
    tokenizer.enable_padding(pad_id=pad if pad is not None else 0, pad_token="[PAD]")
    options = ort.SessionOptions()
    options.log_severity_level = 3
    session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    inputs = {i.name for i in session.get_inputs()}

    def embed(texts: Sequence[str]) -> Matrix:
        out = []
        for start in range(0, len(texts), BATCH):
            encoded = tokenizer.encode_batch(list(texts[start : start + BATCH]))
            feed = {
                name: np.array([getattr(e, field) for e in encoded], dtype=np.int64)
                for name, field in _FEED.items()
                if name in inputs
            }
            hidden = np.asarray(session.run(None, feed)[0], dtype=np.float64)
            mask = np.array([e.attention_mask for e in encoded], dtype=np.float64)
            out.append(mean_pool(hidden, mask))
        return np.vstack(out) if out else np.zeros((0, DIMENSIONS))

    return embed


def check_reference(embed: Embed, reference: Path = REFERENCE) -> float:
    """The lowest cosine with the full model's vectors for the reference sentences. Raises under the minimum."""
    data = json.loads(reference.read_text(encoding="utf-8"))
    texts = [str(s["text"]) for s in data["sentences"]]
    theirs = np.array([[float(x) for x in s["vector"]] for s in data["sentences"]], dtype=np.float64)
    theirs /= np.linalg.norm(theirs, axis=1, keepdims=True)
    lowest = float((embed(texts) * theirs).sum(axis=1).min())
    if not lowest >= MIN_REFERENCE_COSINE:
        raise EmbeddingUnavailable(f"the vectors differ from the full model's (lowest cosine {lowest:.6f})")
    return lowest


def text_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed_all(texts: Sequence[str], embed: Embed, store: Path = STORE, log: Callable[[str], None] = print) -> Matrix:
    """Every text's vector, from the store when it was embedded before, else embedded now and added to it."""
    known: dict[str, Matrix] = {}
    if store.exists():
        with np.load(store) as saved:
            known = dict(zip(saved["keys"].tolist(), saved["vectors"], strict=True))
    keys = [text_key(t) for t in texts]
    todo = sorted({k: t for k, t in zip(keys, texts, strict=True) if k not in known}.items())
    if todo:
        log(f"embedding {len(todo)} texts")
        vectors = embed([t for _, t in todo])
        known.update({k: v for (k, _), v in zip(todo, vectors, strict=True)})
        store.parent.mkdir(parents=True, exist_ok=True)
        np.savez(store, keys=np.array(sorted(known)), vectors=np.array([known[k] for k in sorted(known)]))
    return np.array([known[k] for k in keys], dtype=np.float64).reshape(len(texts), DIMENSIONS)
