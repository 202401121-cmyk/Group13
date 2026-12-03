"""Readers for the system design's generators (DOC-03): constants from Python and TypeScript source, Markdown tables,
the Supabase migrations and the decision register.

Each reader takes a path in the repository and returns plain data. Nothing is imported from the backend or the
frontend: the documentation tools run without their libraries, so the code is read as text (Python through `ast`).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------------------------- Python constants

_BINOPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
}


def _eval(node: ast.AST) -> Any:
    """A literal, simple arithmetic, a dict keyed by `Enum.MEMBER` (read as the member's lower-case name), a list or
    tuple, or timedelta(...) (read as seconds). Anything else raises ValueError."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval(node.operand)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.Attribute):
        return node.attr.lower()
    if isinstance(node, ast.Dict):
        return {_eval(k): _eval(v) for k, v in zip(node.keys, node.values, strict=True) if k is not None}
    if isinstance(node, ast.List | ast.Tuple):
        return [_eval(e) for e in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "timedelta":
        kwargs = {k.arg: _eval(k.value) for k in node.keywords if k.arg is not None}
        return timedelta(**kwargs).total_seconds()
    raise ValueError(f"not a constant: {ast.dump(node)[:80]}")


def py_constants(path: str | Path) -> dict[str, Any]:
    """Module-level `NAME = value` and `NAME: type = value` assignments whose value can be read as a constant."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Tuple):
            if isinstance(node.value, ast.Tuple):  # A, B = 1.0, 2.0
                for target, item in zip(node.targets[0].elts, node.value.elts, strict=True):
                    if isinstance(target, ast.Name):
                        out[target.id] = _eval(item)
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            name, value = node.target.id, node.value
        else:
            continue
        try:
            out[name] = _eval(value)
        except ValueError:
            continue
    return out


def init_defaults(path: str | Path, class_name: str) -> dict[str, Any]:
    """The default values of a class's __init__ parameters (keyword defaults included)."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    args = item.args.args[len(item.args.args) - len(item.args.defaults) :]
                    out = {a.arg: _eval(d) for a, d in zip(args, item.args.defaults, strict=True)}
                    for a, d in zip(item.args.kwonlyargs, item.args.kw_defaults, strict=True):
                        if d is not None:
                            out[a.arg] = _eval(d)
                    return out
    raise ValueError(f"{path}: no {class_name}.__init__")


def call_argument(path: str | Path, function: str) -> Any:
    """The first argument of the first call to `module.function(...)` or `function(...)` in a file."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args:
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name == function:
                return _eval(node.args[0])
    raise ValueError(f"{path}: no call to {function}")


def enum_comments(path: str | Path, class_name: str) -> dict[str, str]:
    """For a StrEnum class: each member's value and the comment at the end of its line."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    out: dict[str, str] = {}
    inside = False
    for line in lines:
        if line.startswith(f"class {class_name}("):
            inside = True
            continue
        if inside and line and not line.startswith(" "):
            break
        m = re.match(r'\s+[A-Z_]+ = "([a-z_]+)"\s*#\s*(.+)$', line) if inside else None
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


# --------------------------------------------------------------------------------------------- TypeScript constants

_TS_CONST = re.compile(r"^export const ([A-Z_][A-Z0-9_]*) = (.+?)(?: as const)?;", re.MULTILINE)


def _ts_number(text: str) -> float:
    total = 1.0
    for part in text.split("*"):
        total *= float(part.strip().replace("_", ""))
    return total


def ts_constants(path: str | Path) -> dict[str, Any]:
    """`export const NAME = <number>` (products and `_` separators allowed) or `= [<numbers>]` in a TypeScript file."""
    out: dict[str, Any] = {}
    for m in _TS_CONST.finditer(Path(path).read_text(encoding="utf-8")):
        value = m.group(2).strip()
        try:
            if value.startswith("["):
                out[m.group(1)] = [_ts_number(v) for v in value.strip("[]").split(",") if v.strip()]
            else:
                out[m.group(1)] = _ts_number(value)
        except ValueError:
            continue
    return out


# --------------------------------------------------------------------------------------------- Markdown tables


def _cells(line: str) -> list[str]:
    inner = line.strip()[1:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", inner)]


def md_tables(path: str | Path) -> list[list[dict[str, str]]]:
    """Every pipe table in a Markdown file, each as a list of {header: cell} rows."""
    tables: list[list[dict[str, str]]] = []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines) - 1:
        if lines[i].startswith("|") and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            headers = _cells(lines[i])
            rows: list[dict[str, str]] = []
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                cells = _cells(lines[i])
                row = dict(zip(headers, cells, strict=False))
                if len(cells) < len(headers):
                    row["_short"] = "yes"  # a row with fewer cells than the header: its last columns are shifted
                rows.append(row)
                i += 1
            tables.append(rows)
        else:
            i += 1
    return tables


def plain(text: str) -> str:
    """Markdown cell text as plain text: links keep their words, bold and code marks go, `\\|` becomes `|`."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = text.replace("**", "").replace("`", "").replace("\\|", "|")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------------------------- SQL migrations


@dataclass
class Column:
    name: str
    type: str
    not_null: bool = False
    primary: bool = False
    references: str | None = None
    unique: bool = False


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    rls: bool = False
    policies: list[tuple[str, str, str, str]] = field(default_factory=list)  # name, command, role, owner column
    grants: list[str] = field(default_factory=list)  # what `authenticated` is granted
    triggers: list[str] = field(default_factory=list)
    migrations: list[str] = field(default_factory=list)

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(f"{self.name}.{name}")


def _split_top(body: str) -> list[str]:
    """Split a create-table body on the commas at the top level (not inside brackets or quotes)."""
    parts, depth, quoted, start = [], 0, False, 0
    for i, ch in enumerate(body):
        if ch == "'":
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
        elif not quoted and depth == 0 and ch == ",":
            parts.append(body[start:i])
            start = i + 1
    parts.append(body[start:])
    return [p.strip() for p in parts if p.strip()]


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())


_CREATE = re.compile(r"create table (?:if not exists )?(\w+\.\w+) \((.*?)\)\s*;", re.DOTALL)
_ADD_COLUMN = re.compile(r"alter table (\w+\.\w+) add column (?:if not exists )?(\w+) (\S+?);")
_ADD_FK = re.compile(r"alter table (\w+\.\w+)\s+add constraint \w+ foreign key \((\w+)\) references (\w+\.\w+)")
_RLS = re.compile(r"alter table (\w+\.\w+) enable row level security")
_POLICY = re.compile(
    r"create policy (\w+) on (\w+\.\w+)\s+for (\w+) to (\w+) using \((\w+) = \(select auth\.uid\(\)\)\)"
)
_GRANT = re.compile(r"grant ([\w ,()]+?) on table ([\w., ]+?) to authenticated;")
_TRIGGER = re.compile(r"create trigger (\w+)\s+before update of (\w+) on (\w+\.\w+)")
_UNIQUE_INDEX = re.compile(r"create unique index (?:if not exists )?\w+\s+on (\w+\.\w+) \((\w+)\)")


def _column(part: str) -> Column:
    words = part.split()
    low = part.lower()
    ref = re.search(r"references (\w+\.\w+)", low)
    return Column(
        name=words[0],
        type=words[1],
        not_null="not null" in low or "primary key" in low,
        primary="primary key" in low,
        references=ref.group(1) if ref else None,
    )


def read_migrations(folder: str | Path) -> dict[str, Table]:
    """Every table the migrations make, in the order they make it, with columns, row level security, policies,
    grants to `authenticated` and update triggers. Migrations are read in file-name (timestamp) order."""
    tables: dict[str, Table] = {}

    def table(name: str, migration: str) -> Table:
        t = tables.setdefault(name, Table(name))
        if migration not in t.migrations:
            t.migrations.append(migration)
        return t

    for path in sorted(Path(folder).glob("*.sql")):
        mig = path.stem
        sql = _strip_sql_comments(path.read_text(encoding="utf-8"))
        for m in _CREATE.finditer(sql):
            t = table(m.group(1), mig)
            for part in _split_top(m.group(2)):
                key = re.match(r"primary key \(([^)]*)\)", part)
                if key:
                    for name in key.group(1).split(","):
                        t.column(name.strip()).primary = True
                elif not part.startswith("constraint"):
                    t.columns.append(_column(part))
        for m in _ADD_COLUMN.finditer(sql):
            table(m.group(1), mig).columns.append(Column(m.group(2), m.group(3)))
        for m in _ADD_FK.finditer(sql):
            table(m.group(1), mig).column(m.group(2)).references = m.group(3)
        for m in _RLS.finditer(sql):
            table(m.group(1), mig).rls = True
        for m in _POLICY.finditer(sql):
            table(m.group(2), mig).policies.append((m.group(1), m.group(3), m.group(4), m.group(5)))
        for m in _GRANT.finditer(sql):
            for name in m.group(2).split(","):
                table(name.strip(), mig).grants.append(m.group(1).strip())
        for m in _TRIGGER.finditer(sql):
            table(m.group(3), mig).triggers.append(f"{m.group(1)} (before update of {m.group(2)})")
        for m in _UNIQUE_INDEX.finditer(sql):
            table(m.group(1), mig).column(m.group(2)).unique = True
    return tables


# --------------------------------------------------------------------------------------------- decision register

_URL_NOTE = re.compile(r"\s*\((?:[\w ]+:\s*)?https?://[^)]*\)")
_URL = re.compile(r"https?://\S+")


def first_sentences(text: str, limit: int) -> str:
    """The text's first sentences, up to about `limit` characters, cut at a sentence end (or a word, with an
    ellipsis) and without addresses: a link in brackets goes whole."""
    text = _URL.sub("", _URL_NOTE.sub("", plain(text)))
    text = re.sub(r"\s+", " ", text).strip()
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"(])", text):
        if out and len(out) + 1 + len(sentence) > limit:
            break
        out = f"{out} {sentence}".strip()
    if len(out) > limit:
        out = out[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " …"
    return out


def register(path: str | Path) -> dict[str, dict[str, str]]:
    """The decision register's rows by ID: {"D-53": {"Decision": ..., "Why": ..., ...}}."""
    out: dict[str, dict[str, str]] = {}
    for rows in md_tables(path):
        for row in rows:
            ident = row.get("ID", "")
            if re.fullmatch(r"[DP]-\d+[a-z]?", ident):
                out[ident] = row
    return out
