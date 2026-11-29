"""The service runs the backend's model and nothing else (D-93, P-49): model.yaml is backend/config/nli.yaml's pin,
field for field, and the requirements are the backend's own versions."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from model import LABELS, load_pinned

HERE = Path(__file__).resolve().parents[1]
BACKEND = HERE.parent / "backend"
SHARED = (
    "repo",
    "revision",
    "model_file",
    "model_sha256",
    "tokenizer_file",
    "tokenizer_sha256",
    "labels",
    "entailment_index",
    "max_length",
    "reference_tolerance",
)


def test_model_yaml_pins_exactly_what_the_backend_pins() -> None:
    backend = yaml.safe_load((BACKEND / "config" / "nli.yaml").read_text(encoding="utf-8"))
    mine = load_pinned().model_dump()
    assert {k: mine[k] for k in SHARED} == {k: backend[k] for k in SHARED}
    assert [r for r in mine["reference"]] == backend["reference"]
    assert LABELS[mine["entailment_index"]] == "entailment"  # config.json's order: 0 contradiction, 1 entailment


def _pins(text: str) -> dict[str, str]:
    found = re.finditer(r'"?([A-Za-z0-9_.-]+)(?:\[[a-z]+\])?==([^"\s,]+)', text)
    return {m[1].lower().replace("_", "-"): m[2] for m in found}


def test_the_requirements_are_pinned_to_the_backends_versions() -> None:
    mine = _pins((HERE / "requirements.txt").read_text(encoding="utf-8"))
    backend = _pins((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    for name in ("fastapi", "onnxruntime", "tokenizers", "huggingface-hub", "numpy"):
        assert mine[name] == backend[name], name
    assert set(mine) >= {"fastapi", "uvicorn", "onnxruntime", "tokenizers", "huggingface-hub", "numpy", "pyyaml"}
    assert {"pydantic", "starlette"} <= set(mine)  # fastapi's own, pinned so a rebuild installs the same
    dev = _pins((HERE / "requirements-dev.txt").read_text(encoding="utf-8"))
    for name in ("httpx", "ruff", "mypy"):  # pinned exactly in the backend too
        assert dev[name] == backend[name], name
    assert "pytest" in dev  # the backend asks for pytest>=8; the service pins one


def test_the_backend_sends_batches_of_the_services_largest_size() -> None:
    from service import MAX_CHARS, MAX_PAIRS

    client = (BACKEND / "app" / "explain" / "nli_remote.py").read_text(encoding="utf-8")
    assert re.search(rf"^MAX_PAIRS = {MAX_PAIRS}(?![0-9])", client, re.M)
    assert re.search(rf"^MAX_CHARS = {MAX_CHARS}(?![0-9])", client, re.M)
