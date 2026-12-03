"""gen_04_inspect, tested on a made-up package: the documentation tools do not install the backend's dependencies."""

from __future__ import annotations

import json
import runpy
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from conftest import TOOLS

import gen_04_inspect as gen

PACKAGE = '''\
"""A made-up package.

Second paragraph.
"""
from __future__ import annotations

import dataclasses
import enum
import functools
from typing import Protocol

from .extra import helper

__all__ = ["Port", "Boom", "Colour", "Model", "Row", "Thing", "run", "cached", "extra", "LIMIT"]
LIMIT = 3


class Port(Protocol):
    """An interface."""

    name: str
    _hidden: str

    def send(self, text: str) -> None: ...


class Boom(Exception):
    pass


class Colour(enum.Enum):
    RED = 1


class Model:
    """Looks like a pydantic model."""

    model_fields = {"a": None}


@dataclasses.dataclass
class Row:
    x: int = 0


class Thing(Row):
    """A class."""

    other = 5

    def __init__(self, a: int = 1) -> None:
        self.a = a

    def _private(self) -> None: ...

    @property
    def size(self) -> int:
        return 1

    @classmethod
    def make(cls) -> Thing:
        raise Boom("no")

    @staticmethod
    def twice(v: int) -> int:
        return v * 2


def run(a, /, b: int = 2, *args: str, c: str = "x" * 60, **kw) -> None:
    """Runs."""
    try:
        raise errors.Missing()
    except Exception:
        raise


@functools.lru_cache
def cached() -> int:
    return 1
'''


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    pkg = tmp_path / "fake04pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(PACKAGE, encoding="utf-8")
    (pkg / "extra.py").write_text("def helper() -> None: ...\nclass _P: ...\nclass Seen: ...\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in [m for m in sys.modules if m.startswith("fake04pkg")]:
        monkeypatch.delitem(sys.modules, name)
    return tmp_path


def test_repo_root_holds_the_tools() -> None:
    assert (gen.repo_root() / "docs" / "submission" / "tools") == TOOLS


def test_inspect_module_describes_every_kind(fake: Path) -> None:
    out = gen.inspect_module("fake", "fake04pkg", fake)
    assert out["public_from"] == "__all__"
    assert out["doc"] == "A made-up package."
    assert out["path"] == "fake04pkg/"
    by = {e["name"]: e for e in out["names"]}
    assert [by[n]["kind"] for n in ("Port", "Boom", "Colour", "Model", "Row", "Thing")] == [
        "protocol",
        "exception",
        "enum",
        "model",
        "dataclass",
        "dataclass",
    ]
    assert by["Port"]["fields"] == ["name"]
    assert by["Colour"]["fields"] == ["RED"] and by["Colour"]["methods"] == []
    assert by["Model"]["fields"] == ["a"]
    assert by["Row"]["doc"] == ""  # a dataclass's made-up docstring is not the code's
    assert by["Boom"]["fields"] == [] and by["Boom"]["doc"] == ""
    methods = {m["name"]: m for m in by["Thing"]["methods"]}
    assert list(methods) == ["__init__", "size", "make", "twice"]
    assert methods["size"]["kind"] == "property"
    assert methods["make"]["raises"] == ["Boom"] and methods["make"]["signature"] == "() -> Thing"
    assert methods["twice"]["signature"] == "(v: int) -> int"
    run = by["run"]
    assert run["raises"] == ["Missing"]
    assert run["signature"].startswith("(a, /, b: int = 2, *args: str, c: str = 'xxx")
    assert run["signature"].endswith("..., **kw) -> None")
    assert by["cached"]["kind"] == "function"
    assert (by["extra"]["kind"], by["extra"]["file"]) == ("module", "fake04pkg/extra.py")
    assert by["LIMIT"]["value"] == "3" and by["LIMIT"]["type"] == "int"


def test_a_module_without_all_gives_what_it_defines(fake: Path) -> None:
    out = gen.inspect_module("extra", "fake04pkg.extra", fake)
    assert out["public_from"] == "defined here"
    assert [e["name"] for e in out["names"]] == ["helper", "Seen"]


def test_text_helpers() -> None:
    assert gen.first_line(None) == ""
    assert gen.annotation_text(int) == "int"
    assert gen.default_text(len) == "len"
    assert "0x" not in gen.default_text(object())
    assert gen.signature_text(5) == ""  # type: ignore[arg-type]

    def keyword_only(*, a: int, b: int) -> None: ...

    def untyped(self, x):  # type: ignore[no-untyped-def]
        return x

    assert gen.signature_text(keyword_only) == "(*, a: int, b: int) -> None"
    assert gen.signature_text(untyped, drop_self=True) == "(x)"
    assert gen.raised_names(len) == []

    def odd(errors: list[Exception]) -> None:
        raise errors[0]

    assert gen.raised_names(odd) == []


def test_places_outside_the_root(fake: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    mod = __import__("fake04pkg")
    assert gen.where(mod.Thing, elsewhere)[0] == "__init__.py"
    assert gen.where(len, fake) == ("", 0)
    assert gen.module_file(mod, elsewhere) == "fake04pkg"


class _Route:
    def __init__(self, path: str, endpoint: Any, methods: set[str] | None, **extra: Any) -> None:
        self.path, self.endpoint, self.methods = path, endpoint, methods
        self.__dict__.update(extra)


def _endpoint(module: str) -> Any:
    def handler() -> None:
        """Handles."""

    handler.__module__ = module
    return handler


def test_routes_look_inside_routers_and_keep_the_apps_own(fake: Path) -> None:
    ours = _Route("/b", _endpoint("app.api.x"), {"POST", "HEAD"}, status_code=202, response_model=int)
    inner = types.SimpleNamespace(original_router=types.SimpleNamespace(routes=[ours]))
    app = types.SimpleNamespace(
        routes=[
            inner,
            _Route("/a", _endpoint("app.main"), {"GET"}),
            _Route("/docs", _endpoint("fastapi.docs"), {"GET"}),
            _Route("/static", None, {"GET"}),
            _Route("/ws", _endpoint("app.main"), None),
        ]
    )
    out = gen.routes_of(app, fake)
    assert [(r["method"], r["path"], r["status"], r["response"]) for r in out] == [
        ("GET", "/a", None, None),
        ("POST", "/b", 202, "int"),
    ]
    assert out[0]["doc"] == "Handles."


def test_collect_and_main(fake: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    app = types.ModuleType("fake04app")
    app.app = types.SimpleNamespace(routes=[])  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fake04app", app)
    monkeypatch.setattr(gen, "MODULES", (("extra", "fake04pkg.extra"),))
    monkeypatch.setattr(gen, "CONTRACTS", "fake04pkg")
    monkeypatch.setattr(gen, "APP", "fake04app")
    monkeypatch.setattr(sys, "path", list(sys.path))
    out = fake / "out" / "interfaces.json"
    assert gen.main(["--out", str(out), "--backend", str(fake), "--commit", "c1"]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["commit"] == "c1" and data["routes"] == []
    assert data["contracts"]["Row"] == {"module": "fake04pkg", "kind": "dataclass"}
    assert "LIMIT" not in data["contracts"]
    assert "wrote" in capsys.readouterr().out
    assert gen.collect([], "fake04pkg", None, fake, commit="c")["modules"] == []


def test_runs_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_04_inspect.py", "--help"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_04_inspect.py"), run_name="__main__")
    assert exit_info.value.code == 0
