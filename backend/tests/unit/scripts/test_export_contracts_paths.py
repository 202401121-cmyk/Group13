"""The contract export (scripts/export_contracts.py): only models and lists of them are exported, and running the
module writes to shared/contracts after --help would have answered."""

from __future__ import annotations

import io
import runpy
import sys
from pathlib import Path

import pytest

import scripts.export_contracts as export
from app.contracts import examples


def test_anything_but_a_model_or_a_list_of_them_is_refused() -> None:
    assert export._dump([examples.intent()]) == [examples.intent().model_dump(mode="json")]
    with pytest.raises(TypeError, match="cannot export <class 'dict'>"):
        export._dump({"not": "a model"})


def test_running_the_module_answers_help_before_writing(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.export_contracts", "--help"])
    monkeypatch.delitem(sys.modules, "scripts.export_contracts", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.export_contracts", run_name="__main__")
    assert stop.value.code == 0
    assert "Write the contracts' JSON schemas and examples to shared/contracts." in stream.getvalue()


def test_running_the_module_exports_to_shared_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The module's own run, with every file write caught here: nothing on disk is touched."""
    written: list[Path] = []

    def catch(self: Path, data: bytes) -> int:
        written.append(self)
        return len(data)

    monkeypatch.setattr(Path, "write_bytes", catch)
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "argv", ["scripts.export_contracts"])
    monkeypatch.delitem(sys.modules, "scripts.export_contracts", raising=False)
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("scripts.export_contracts", run_name="__main__")
    assert stop.value.code == 0
    assert all(export.OUT in path.parents for path in written)
    assert stream.getvalue() == (
        f"wrote {len(_contracts())} schemas and {len(examples.ALL_EXAMPLES)} examples to {export.OUT}\n"
    )


def _contracts() -> list[type]:
    import app.contracts as C

    return [v for v in vars(C).values() if isinstance(v, type) and issubclass(v, C.Contract) and v is not C.Contract]
