"""The citation check's model, served on its own (US-22, D-93, P-49): cross-encoder/nli-deberta-v3-xsmall through
onnxruntime, exactly as the backend runs it on a laptop (backend/app/explain/nli.py).

- The ONNX file and tokenizer.json come from Hugging Face at the exact revision in model.yaml and nowhere else, into
  NLI_CACHE_DIR (by default .model-cache/ here, git-ignored). A public model needs no key, so no token is ever sent.
  Both files must have the sha256 model.yaml records, or they are not used. Render's build runs `python model.py`,
  which downloads them once into the build, so a cold start reads them from disk (a free host's disk is otherwise
  wiped on each restart).
- onnxruntime's memory arena and memory pattern are off: S5-4b measured the model at 363.5 MB that way, within a free
  host's 512 MB (P-10). A model call's working memory grows with its padded tokens (pairs x the longest), its
  relative-position attention reaching 512 positions whatever a pair's length. So the pairs go in groups of similar
  length of at most TOKEN_BUDGET tokens: a 512-token pair alone, 17 pairs of 30. S5-4c measured 937 MB for 64 pairs
  of 512 tokens in groups of 16, and 484 MB for 64 short pairs in one call; one pair of 512 tokens, 442 MB. With
  this budget, 16 pairs of 512 tokens (the service's largest batch) peaked at 440.3 to 442.7 MB over four runs.
- Before it is used, the model reads the reference pairs and must give the full model's entailment within
  reference_tolerance on this machine.
- The model gives three probabilities per pair: the softmax of its logits, in the labels' order (0 contradiction,
  1 entailment, 2 neutral). The backend reads the entailment one.

Nothing here keeps or logs a premise or a hypothesis: an error says only its type.
"""

from __future__ import annotations

import hashlib
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field

CONFIG_PATH = Path(__file__).resolve().parent / "model.yaml"
DEFAULT_CACHE = Path(__file__).resolve().parent / ".model-cache"
TOKEN_BUDGET = 512  # pairs x their longest tokens in one model call: one full-length pair's worth
LABELS = ("contradiction", "entailment", "neutral")
_FEED = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}

Pair = tuple[str, str]


class ModelUnavailable(Exception):
    """The model can't be used. The message is plain words, never a premise's or a hypothesis's text."""


class ReferencePair(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    premise: str = Field(min_length=1)
    hypothesis: str = Field(min_length=1)
    entailment: float = Field(ge=0.0, le=1.0)


class Pinned(BaseModel):
    """model.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    repo: str = Field(min_length=1)
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")  # an exact commit, never "main"
    model_file: str = Field(min_length=1)
    model_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tokenizer_file: str = Field(min_length=1)
    tokenizer_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    labels: int = Field(ge=2)
    entailment_index: int = Field(ge=0)
    max_length: int = Field(ge=16, le=512)
    reference_tolerance: float = Field(gt=0.0, le=1.0)
    reference: tuple[ReferencePair, ...] = Field(min_length=1)


def load_pinned(path: Path = CONFIG_PATH) -> Pinned:
    return Pinned.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class Session(Protocol):
    def get_inputs(self) -> Sequence[Any]: ...

    def run(self, output_names: list[str] | None, input_feed: dict[str, Any]) -> Sequence[Any]: ...


class PairTokenizer(Protocol):
    def encode_batch(self, input: list[Any]) -> list[Any]: ...


def softmax(logits: Sequence[float]) -> list[float]:
    top = max(logits)
    exps = [math.exp(x - top) for x in logits]
    total = sum(exps)
    return [e / total for e in exps]


class Scorer:
    """Pairs in, three probabilities per pair out, in groups of similar length within the budget (TOKEN_BUDGET)."""

    def __init__(self, session: Session, tokenizer: PairTokenizer, pinned: Pinned, budget: int = TOKEN_BUDGET) -> None:
        self.session = session
        self.tokenizer = tokenizer
        self.pinned = pinned
        self.budget = budget
        self._inputs = {i.name for i in session.get_inputs()}

    def probabilities(self, pairs: Sequence[Pair]) -> list[list[float]]:
        """In the order given. A pair's probabilities don't depend on its group: padding is masked."""
        if not pairs:
            return []
        lengths = [sum(e.attention_mask) for e in self.tokenizer.encode_batch(list(pairs))]
        out: list[list[float]] = [[] for _ in pairs]
        group: list[int] = []
        for i in sorted(range(len(pairs)), key=lambda i: lengths[i]):  # shortest first: each new one is the longest
            if group and (len(group) + 1) * lengths[i] > self.budget:
                self._place(group, pairs, out)
                group = []
            group.append(i)
        self._place(group, pairs, out)
        return out

    def _place(self, group: Sequence[int], pairs: Sequence[Pair], out: list[list[float]]) -> None:
        for i, found in zip(group, self._score([pairs[i] for i in group]), strict=True):
            out[i] = found

    def _score(self, pairs: Sequence[Pair]) -> list[list[float]]:
        import numpy as np

        encoded = self.tokenizer.encode_batch([(premise, hypothesis) for premise, hypothesis in pairs])
        feed = {
            name: np.array([getattr(e, field) for e in encoded], dtype=np.int64)
            for name, field in _FEED.items()
            if name in self._inputs
        }
        logits = np.asarray(self.session.run(None, feed)[0], dtype=np.float64)
        if logits.shape != (len(pairs), self.pinned.labels):
            raise ModelUnavailable(f"the model gave logits of shape {logits.shape}, not {self.pinned.labels} per pair")
        return [softmax(row.tolist()) for row in logits]


Download = Callable[..., str]


def load_scorer(
    cache_dir: Path,
    pinned: Pinned | None = None,
    *,
    download: Download | None = None,
    open_session: Callable[[Path], Session] | None = None,
    open_tokenizer: Callable[[Path, int], PairTokenizer] | None = None,
) -> Scorer:
    """The scorer, from the cache or, the first time, from Hugging Face. Raises ModelUnavailable."""
    pinned = pinned if pinned is not None else load_pinned()
    model_path, tokenizer_path = pinned_files(cache_dir, pinned, download=download)
    try:
        scorer = Scorer(
            (open_session or onnx_session)(model_path),
            (open_tokenizer or pair_tokenizer)(tokenizer_path, pinned.max_length),
            pinned,
        )
    except Exception as exc:
        raise ModelUnavailable(f"the model could not be loaded ({type(exc).__name__})") from exc
    check_reference(scorer)
    return scorer


def pinned_files(cache_dir: Path, pinned: Pinned, *, download: Download | None = None) -> tuple[Path, Path]:
    """The model file and tokenizer.json at the pinned revision, both sha256 checked. Raises ModelUnavailable."""
    fetch = download if download is not None else _hf_download
    try:
        model_path = _fetch(fetch, pinned, pinned.model_file, cache_dir)
        tokenizer_path = _fetch(fetch, pinned, pinned.tokenizer_file, cache_dir)
    except Exception as exc:
        raise ModelUnavailable(f"the download failed ({type(exc).__name__})") from exc
    if sha256_of(model_path) != pinned.model_sha256:
        raise ModelUnavailable("the downloaded model is not the pinned one (its sha256 differs)")
    if sha256_of(tokenizer_path) != pinned.tokenizer_sha256:
        raise ModelUnavailable("the downloaded tokenizer is not the pinned one (its sha256 differs)")
    return model_path, tokenizer_path


def cache_dir_from(env: Mapping[str, str]) -> Path:
    return Path(env.get("NLI_CACHE_DIR", "").strip() or DEFAULT_CACHE)


def main(env: Mapping[str, str] | None = None, *, download: Download | None = None) -> int:
    """Render's build step: the two pinned files into the cache, checked. 0 when both are there; 1, and why, if not."""
    cache = cache_dir_from(os.environ if env is None else env)
    try:
        pinned_files(cache, load_pinned(), download=download)
    except ModelUnavailable as exc:
        print(f"The model could not be fetched: {exc}", file=sys.stderr)
        return 1
    print(f"The pinned model and tokenizer are in {cache}")
    return 0


def check_reference(scorer: Scorer) -> float:
    """The largest difference from the full model's entailment on the reference pairs; over tolerance, unusable."""
    pinned = scorer.pinned
    try:
        found = scorer.probabilities([(r.premise, r.hypothesis) for r in pinned.reference])
        worst = max(
            abs(row[pinned.entailment_index] - r.entailment) for row, r in zip(found, pinned.reference, strict=True)
        )
    except ModelUnavailable:
        raise
    except Exception as exc:
        raise ModelUnavailable(f"the model could not read the reference pairs ({type(exc).__name__})") from exc
    if not worst <= pinned.reference_tolerance:
        raise ModelUnavailable(
            f"on this machine the model's probabilities differ from the full model's (by {worst:.4f})"
        )
    return worst


def _fetch(fetch: Download, pinned: Pinned, filename: str, cache_dir: Path) -> Path:
    asked = {
        "repo_id": pinned.repo,
        "filename": filename,
        "revision": pinned.revision,
        "cache_dir": str(cache_dir),
        "token": False,  # a public model: no token is ever sent
    }
    try:
        return Path(fetch(**asked, local_files_only=True))
    except Exception:  # not in the cache yet
        return Path(fetch(**asked, local_files_only=False))


def _hf_download(**kwargs: Any) -> str:
    from huggingface_hub import hf_hub_download

    return str(hf_hub_download(**kwargs))


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def onnx_session(path: Path) -> Session:
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.log_severity_level = 3  # errors only
    options.enable_cpu_mem_arena = False  # S5-4b: 363.5 MB with both off
    options.enable_mem_pattern = False
    options.intra_op_num_threads = 1  # a free host has a tenth of a CPU: more threads only hold more memory
    options.inter_op_num_threads = 1
    session: Session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    return session


def pair_tokenizer(path: Path, max_length: int) -> PairTokenizer:
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(path))
    tokenizer.enable_truncation(max_length=max_length)
    pad = tokenizer.token_to_id("[PAD]")
    tokenizer.enable_padding(pad_id=pad if pad is not None else 0, pad_token="[PAD]")
    return tokenizer


if __name__ == "__main__":
    sys.exit(main())
