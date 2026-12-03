"""Reads the backend's public interfaces with `inspect` and saves them as JSON for the object design (DOC-04).

The backend needs its own dependencies (FastAPI, pydantic, ...), which the documentation tools do not install, so this
script is not in generators.txt. It is run by hand with the backend's Python, from `backend/`, with no network and no
.env, and its output, `docs/submission/04-object-design/source/interfaces.json`, is committed as a source file.
gen_04_modules.py then turns that JSON into tables and class diagrams.

For each module it records the public names (the package's `__all__`, or, for a module with none, the classes and
functions defined in it), each with its kind, defining file and line, signature, first docstring line, the exceptions
its body raises (`raise X`, read with `ast`), and, for a class, its bases, fields and public methods. It also records
the HTTP routes of the FastAPI app and the module of every class in the contracts package.

Run (from backend/): PYTHONUTF8=1 python ../docs/submission/tools/gen_04_inspect.py [--out FILE]
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import enum
import importlib
import inspect
import json
import re
import sys
import textwrap
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, cast

# (heading in the document, module to import). The order is the document's.
MODULES: tuple[tuple[str, str], ...] = (
    ("api", "app.api"),
    ("auth", "app.auth"),
    ("intake", "app.intake"),
    ("criteria", "app.criteria"),
    ("interview", "app.interview"),
    ("research", "app.research"),
    ("extract", "app.extract"),
    ("match", "app.entities"),
    ("verify", "app.verify"),
    ("enrich", "app.enrich"),
    ("decide", "app.decide"),
    ("explain", "app.explain"),
    ("commerce", "app.commerce"),
    ("memory", "app.memory"),
    ("promo", "app.promo"),
    ("cache", "app.cache"),
    ("early search", "app.early_search"),
    ("db", "app.db"),
    ("llm", "app.llm"),
    ("pipeline", "app.pipeline"),
    ("presearch", "app.presearch"),
)
CONTRACTS = "app.contracts"
APP = "app.main"
MAX_DEFAULT = 40
_ADDRESS = re.compile(r" at 0x[0-9A-Fa-f]+")


def repo_root() -> Path:
    """The repository's top folder: three levels above this file's folder (docs/submission/tools/)."""
    return Path(__file__).resolve().parents[3]


def first_line(doc: str | None) -> str:
    """The first paragraph of a docstring, on one line, or "" when there is none."""
    if not doc:
        return ""
    para = inspect.cleandoc(doc).split("\n\n", 1)[0]
    return " ".join(para.split())


def own_doc(obj: object) -> str:
    """The object's own docstring's first paragraph: never one inherited, and never a dataclass's made-up one."""
    doc = obj.__dict__.get("__doc__") if inspect.isclass(obj) else getattr(obj, "__doc__", None)
    if inspect.isclass(obj) and dataclasses.is_dataclass(obj) and (doc or "").startswith(obj.__name__ + "("):
        return ""
    return first_line(doc if isinstance(doc, str) else None)


def annotation_text(annotation: object) -> str:
    """An annotation as the code writes it (a string under `from __future__ import annotations`)."""
    if isinstance(annotation, str):
        return annotation
    return inspect.formatannotation(annotation)


def default_text(value: object) -> str:
    """A default value, short and the same on every run (no memory addresses)."""
    if callable(value) and hasattr(value, "__qualname__"):
        text = str(value.__qualname__)
    else:
        text = _ADDRESS.sub("", repr(value))
    return text if len(text) <= MAX_DEFAULT else text[: MAX_DEFAULT - 3] + "..."


def signature_text(obj: Callable[..., Any], *, drop_self: bool = False) -> str:
    """The signature, with annotations as written and defaults kept short; "" when it cannot be read."""
    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return ""
    parts: list[str] = []
    star_done = False
    params = list(sig.parameters.values())
    if drop_self and params and params[0].name in ("self", "cls"):
        params = params[1:]
    for p in params:
        if p.kind is p.KEYWORD_ONLY and not star_done:
            parts.append("*")
            star_done = True
        stars: dict[object, str] = {p.VAR_POSITIONAL: "*", p.VAR_KEYWORD: "**"}
        name = stars.get(p.kind, "") + p.name
        if p.kind is p.VAR_POSITIONAL:
            star_done = True
        if p.annotation is not p.empty:
            name += ": " + annotation_text(p.annotation)
        if p.default is not p.empty:
            name += " = " + default_text(p.default)
        parts.append(name)
    positional_only = sum(1 for p in params if p.kind is p.POSITIONAL_ONLY)
    if positional_only:
        parts.insert(positional_only, "/")
    text = "(" + ", ".join(parts) + ")"
    if sig.return_annotation is not sig.empty:
        text += " -> " + annotation_text(sig.return_annotation)
    return text


def raised_names(obj: object) -> list[str]:
    """The exception names a function's own body raises (`raise X(...)`, `raise X`), sorted; [] when unknown."""
    try:
        source = textwrap.dedent(inspect.getsource(obj))  # type: ignore[arg-type]
        tree = ast.parse(source)
    except (OSError, TypeError, SyntaxError):
        return []
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if isinstance(exc, ast.Name):
                found.add(exc.id)
            elif isinstance(exc, ast.Attribute):
                found.add(exc.attr)
    return sorted(found)


def where(obj: object, root: Path) -> tuple[str, int]:
    """The defining file (repository-relative, with / separators) and line, or ("", 0) when unknown."""
    try:
        path = Path(inspect.getsourcefile(obj) or "")  # type: ignore[arg-type]
        line = inspect.getsourcelines(obj)[1]  # type: ignore[arg-type]
    except (OSError, TypeError):
        return "", 0
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return path.name, line
    return rel.as_posix(), line


def class_kind(cls: type) -> str:
    """protocol, exception, enum, model (pydantic), dataclass or class."""
    if getattr(cls, "_is_protocol", False):
        return "protocol"
    if issubclass(cls, BaseException):
        return "exception"
    if issubclass(cls, enum.Enum):
        return "enum"
    if isinstance(getattr(cls, "model_fields", None), dict):
        return "model"
    if dataclasses.is_dataclass(cls):
        return "dataclass"
    return "class"


def class_fields(cls: type, kind: str) -> list[str]:
    """Field names: a model's or dataclass's fields, an enum's members, or a protocol's declared attributes."""
    if kind == "model":
        return list(cls.model_fields)  # type: ignore[attr-defined]
    if kind == "dataclass":
        return [f.name for f in dataclasses.fields(cls)]
    if kind == "enum":
        return [m.name for m in cast("type[enum.Enum]", cls)]
    if kind == "protocol":
        return [n for n in inspect.get_annotations(cls) if not n.startswith("_")]
    return []


def methods_of(cls: type, root: Path) -> list[dict[str, Any]]:
    """The class's own public methods and properties (inherited ones are listed on their own class), and __init__."""
    out: list[dict[str, Any]] = []
    for name, raw in cls.__dict__.items():
        if name.startswith("_") and name != "__init__":
            continue
        if isinstance(raw, property):
            func, kind = cast("Callable[..., Any]", raw.fget), "property"
        elif isinstance(raw, classmethod | staticmethod):
            func, kind = raw.__func__, type(raw).__name__
        elif inspect.isfunction(raw):
            func, kind = raw, "method"
        else:
            continue
        out.append(
            {
                "name": name,
                "kind": kind,
                "signature": signature_text(func, drop_self=kind != "staticmethod"),
                "doc": own_doc(func),
                "raises": raised_names(func),
                "line": where(func, root)[1],
            }
        )
    return out


def describe(name: str, obj: object, root: Path) -> dict[str, Any]:
    """One public name: its kind, place, signature, docstring and, for a class, its parts."""
    file, line = where(obj, root)
    entry: dict[str, Any] = {"name": name, "file": file, "line": line}
    if inspect.isclass(obj):
        kind = class_kind(obj)
        entry.update(
            kind=kind,
            doc=own_doc(obj),
            bases=[b.__name__ for b in obj.__bases__ if b is not object],
            fields=class_fields(obj, kind),
            methods=[] if kind in ("model", "enum") else methods_of(obj, root),
        )
    elif inspect.isfunction(obj) or inspect.isbuiltin(obj) or hasattr(obj, "__wrapped__"):
        entry.update(kind="function", doc=own_doc(obj), signature=signature_text(obj), raises=raised_names(obj))  # type: ignore[arg-type]
    elif inspect.ismodule(obj):
        entry.update(kind="module", doc=first_line(obj.__doc__), file=module_file(obj, root))
    else:
        entry.update(kind="constant", doc="", value=default_text(obj), type=type(obj).__name__)
    return entry


def module_file(mod: Any, root: Path) -> str:
    """A module's file or package folder, repository-relative."""
    path = Path(mod.__file__)
    if path.name == "__init__.py":
        path = path.parent
    try:
        return path.resolve().relative_to(root.resolve()).as_posix() + ("/" if path.is_dir() else "")
    except ValueError:
        return path.name


def public_names(mod: Any) -> list[str]:
    """`__all__`, or, when a module has none, the classes and functions it defines whose names do not start with _."""
    names = getattr(mod, "__all__", None)
    if names is not None:
        return list(names)
    return [
        n
        for n, v in vars(mod).items()
        if not n.startswith("_") and (inspect.isclass(v) or inspect.isfunction(v)) and v.__module__ == mod.__name__
    ]


def inspect_module(title: str, dotted: str, root: Path) -> dict[str, Any]:
    mod = importlib.import_module(dotted)
    has_all = getattr(mod, "__all__", None) is not None
    return {
        "title": title,
        "module": dotted,
        "path": module_file(mod, root),
        "doc": first_line(mod.__doc__),
        "public_from": "__all__" if has_all else "defined here",
        "names": [describe(n, getattr(mod, n), root) for n in public_names(mod)],
    }


def walk_routes(routes: Iterable[Any]) -> Iterable[Any]:
    """Every route, looking inside included routers (FastAPI keeps them as objects with `original_router`)."""
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from walk_routes(inner.routes)
        else:
            yield r


def routes_of(app: Any, root: Path) -> list[dict[str, Any]]:
    """The app's own HTTP routes (not FastAPI's built-in docs pages), sorted by path then method."""
    out: list[dict[str, Any]] = []
    for r in walk_routes(app.routes):
        endpoint = getattr(r, "endpoint", None)
        methods = getattr(r, "methods", None)
        if endpoint is None or not methods or not str(endpoint.__module__).startswith("app."):
            continue
        status = getattr(r, "status_code", None)
        model = getattr(r, "response_model", None)
        for method in sorted(m for m in methods if m != "HEAD"):
            out.append(
                {
                    "method": method,
                    "path": r.path,
                    "endpoint": endpoint.__name__,
                    "module": endpoint.__module__,
                    "file": where(endpoint, root)[0],
                    "status": status,
                    "response": getattr(model, "__name__", None),
                    "doc": own_doc(endpoint),
                }
            )
    return sorted(out, key=lambda e: (e["path"], e["method"]))


def contract_classes(dotted: str) -> dict[str, dict[str, str]]:
    """Every class the contracts package exports: its defining module and kind."""
    mod = importlib.import_module(dotted)
    out: dict[str, dict[str, str]] = {}
    for name in public_names(mod):
        obj = getattr(mod, name)
        if inspect.isclass(obj):
            out[name] = {"module": obj.__module__, "kind": class_kind(obj)}
    return dict(sorted(out.items()))


def collect(
    modules: Sequence[tuple[str, str]], contracts: str, app: str | None, root: Path, *, commit: str
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "commit": commit,
        "python": ".".join(map(str, sys.version_info[:3])),
        "modules": [inspect_module(t, d, root) for t, d in modules],
        "contracts": contract_classes(contracts),
        "routes": routes_of(importlib.import_module(app).app, root) if app else [],
    }
    return data


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    default_out = repo_root() / "docs" / "submission" / "04-object-design" / "source" / "interfaces.json"
    parser.add_argument("--out", type=Path, default=default_out, help="the JSON file to write")
    parser.add_argument("--commit", default="sprint-6 (8cb6d25)", help="the commit the code is at, for the record")
    parser.add_argument("--backend", type=Path, default=None, help="the folder holding the app package")
    args = parser.parse_args(argv)
    root = repo_root()
    # This clone's code, never another copy the Python environment may have installed.
    sys.path.insert(0, str(args.backend or root / "backend"))
    data = collect(MODULES, CONTRACTS, APP, root, commit=args.commit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, ensure_ascii=False, sort_keys=False)
        f.write("\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
