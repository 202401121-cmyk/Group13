"""The object design's contract tables and class diagrams (DOC-04), from the contracts' JSON Schema export.

Reads shared/contracts/schema/*.json (one file per contract, written by backend/scripts/export_contracts.py),
shared/contracts/VERSION, and the module of each contract class from
docs/submission/04-object-design/source/interfaces.json (gen_04_inspect.py). Writes, in the document's folder:

- generated/contracts-overview.tex: every contract, its module, field count and description;
- generated/contracts-<group>.tex: every field of every contract in one contracts module: type, constraints,
  default and description;
- generated/contracts-enums.tex: every enumeration the contracts use, with its values;
- generated/contract-values.tex: counts and the schema version, for sentences;
- diagrams/contracts-<area>.mmd: class diagrams of the contracts and the contracts their fields refer to.

Run: python docs/submission/tools/gen_04_contracts.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories

GENERATOR = "gen_04_contracts.py"
SCHEMA_DIR = "shared/contracts/schema"
VERSION = "shared/contracts/VERSION"
INTERFACES = "docs/submission/04-object-design/source/interfaces.json"
DOC = "docs/submission/04-object-design"

# The contracts modules, in the order the document describes them (the order a search uses them).
GROUPS: tuple[str, ...] = (
    "common",
    "intake",
    "criteria",
    "interview",
    "rubric",
    "presearch",
    "research",
    "claims",
    "entities",
    "verify",
    "enrich",
    "decide",
    "explain",
    "commerce",
    "pipeline",
    "evidence",
    "memory",
    "account",
    "share",
    "llm",
)
# Class diagrams: a few groups each, so every diagram stays readable.
AREAS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("request", "The request, its criteria and the rubric", ("intake", "criteria", "rubric")),
    ("interview", "The interview and the pre-search API", ("interview", "presearch")),
    ("evidence", "Research, extraction, matching and verification", ("research", "claims", "entities", "verify")),
    ("ranking", "Enrichment, decision, explanation and offers", ("enrich", "decide", "explain", "commerce")),
    ("search", "The search run, its result and evidence", ("pipeline", "common", "evidence")),
    ("account", "Account, memory, sharing and LLM records", ("account", "memory", "share", "llm")),
)
OTHER = "other"
# Values and field names the code spells its own way.
CODE_SPELLINGS = ("cant", "normalized")  # codespell:ignore cant,normalized


def load_schemas(folder: Path) -> dict[str, dict[str, Any]]:
    """Every exported schema, by contract name (its file name), sorted by name."""
    return {p.stem: gh.read_data(p) for p in sorted(folder.glob("*.json"))}


def group_of(name: str, modules: Mapping[str, Mapping[str, str]]) -> str:
    """The contracts module a contract is defined in (app.contracts.intake gives intake), or "other"."""
    module = modules.get(name, {}).get("module", "")
    return module.rsplit(".", 1)[-1] if module.startswith("app.contracts.") else OTHER


def ref_name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def type_text(prop: Mapping[str, Any]) -> str:
    """A property's type in plain words: str, list[Claim], Money or null, map of str to float, one of a, b."""
    if "$ref" in prop:
        return ref_name(prop["$ref"])
    if "anyOf" in prop:
        return " or ".join(type_text(p) for p in prop["anyOf"])
    if "enum" in prop:
        return "one of " + ", ".join(json.dumps(v, ensure_ascii=False) for v in prop["enum"])
    if "const" in prop:
        return "always " + json.dumps(prop["const"], ensure_ascii=False)
    kind = prop.get("type", "any")
    if isinstance(kind, list):
        return " or ".join(kind)
    if kind == "array":
        return f"list[{type_text(prop.get('items', {}))}]"
    if kind == "object":
        inner = prop.get("additionalProperties")
        if isinstance(inner, dict):
            return f"map of str to {type_text(inner)}"
        patterns = prop.get("patternProperties")
        if patterns:
            return "map of str to " + " or ".join(type_text(v) for v in patterns.values())
        return "object"
    fmt = prop.get("format")
    return f"{kind} ({fmt})" if fmt else str(kind)


_LIMITS = (
    ("minLength", "length at least {}"),
    ("maxLength", "length at most {}"),
    ("minimum", "at least {}"),
    ("exclusiveMinimum", "more than {}"),
    ("maximum", "at most {}"),
    ("exclusiveMaximum", "less than {}"),
    ("minItems", "at least {} items"),
    ("maxItems", "at most {} items"),
    ("pattern", "pattern {}"),
)


def constraints(prop: Mapping[str, Any]) -> list[str]:
    """The property's limits (and those of the shapes inside it), in plain words, without repeats."""
    out: list[str] = []
    for key, words in _LIMITS:
        if key in prop:
            out.append(words.format(prop[key]))
    for inner in [*prop.get("anyOf", []), prop.get("items"), prop.get("additionalProperties")]:
        if isinstance(inner, dict):
            out += [c for c in constraints(inner) if c not in out]
    names = prop.get("propertyNames")
    if isinstance(names, dict):
        out += ["key " + c for c in constraints(names)]
    return out


def refs_in(prop: Any) -> set[str]:
    """Every contract name a property refers to with $ref, at any depth."""
    found: set[str] = set()
    if isinstance(prop, dict):
        for key, value in prop.items():
            if key == "$ref" and isinstance(value, str):
                found.add(ref_name(value))
            else:
                found |= refs_in(value)
    elif isinstance(prop, list):
        for value in prop:
            found |= refs_in(value)
    return found


def default_text(prop: Mapping[str, Any]) -> str:
    return json.dumps(prop["default"], ensure_ascii=False) if "default" in prop else "no default"


def widths(spec: str) -> str:
    r"""A column spec whose L{f\linewidth} columns include their padding, so fractions adding up to 1 or less fit."""
    return re.sub(r"L\{([0-9.]+)\\linewidth\}", r"L{\\dimexpr \1\\linewidth-2\\tabcolsep\\relax}", spec)


def keep_code_spellings(path: Path) -> Path:
    """Marks each line that quotes one of the code's own spellings, so the spelling check leaves that word alone."""
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        found = [w for w in CODE_SPELLINGS if re.search(rf"(?<![A-Za-z]){w}(?![A-Za-z])", line)]
        if found:
            lines[i] = f"{line} % codespell:ignore {','.join(found)}"
    return gh.write_text(path, "".join(f"{line}\n" for line in lines))


def code(name: str) -> gh.Raw:
    return gh.Raw(rf"\code{{{gh.latex_escape(name)}}}")


def breakable(text: str) -> gh.Raw:
    """Text in the code font that may break after punctuation or before a capitalised word, so it fits its column."""
    out = []
    for i, ch in enumerate(text):
        before, after = text[i - 1 : i], text[i + 1 : i + 2]
        if ch.isupper() and (before.islower() or (before.isupper() and after.islower())):
            out.append(r"\allowbreak{}")
        out.append(gh.latex_escape(ch))
        if ch in "[(,|_/.=^$":
            out.append(r"\allowbreak{}")
    return gh.Raw(r"\texttt{" + "".join(out) + "}")


def prose(text: str) -> gh.Raw:
    """Plain text in which a dotted or underscored code name may break after its . or _."""
    return gh.Raw(
        re.sub(r"(\\_|(?<=\w)\.(?=[A-Za-z]))", lambda m: m.group(1) + r"\allowbreak{}", gh.latex_escape(text))
    )


def field_rows(schemas: Mapping[str, Mapping[str, Any]], names: Iterable[str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for name in names:
        props = schemas[name].get("properties", {})
        for i, (field, prop) in enumerate(props.items()):
            kind = type_text(prop)
            limits = constraints(prop)
            rows.append(
                [
                    code(name) if i == 0 else "",
                    code(field),
                    breakable(kind + ("; " + "; ".join(limits) if limits else "")),
                    breakable(default_text(prop)),
                    prose(prop.get("description", "")),
                ]
            )
    return rows


def enum_defs(schemas: Mapping[str, Mapping[str, Any]]) -> dict[str, list[Any]]:
    """Every enumeration defined in any schema's $defs, by name, with its values (the same everywhere)."""
    found: dict[str, list[Any]] = {}
    for schema in schemas.values():
        for name, d in schema.get("$defs", {}).items():
            if "enum" in d:
                found[name] = list(d["enum"])
    return dict(sorted(found.items()))


def diagram(
    area: str, title: str, names: Sequence[str], schemas: Mapping[str, Mapping[str, Any]], contracts: set[str]
) -> str:
    """A Mermaid class diagram: each contract in the area, an arrow to each contract its fields refer to."""
    lines = [
        f"%% Generated by docs/submission/tools/{GENERATOR} from {SCHEMA_DIR}. Do not edit by hand.",
        f"%% {title}.",
        "classDiagram",
        "  direction LR",
    ]
    shown: set[str] = set(names)
    edges: list[str] = []
    for name in names:
        for field, prop in schemas[name].get("properties", {}).items():
            for target in sorted(refs_in(prop) & contracts):
                shown.add(target)
                edges.append(f"  {name} --> {target} : {field}")
    for name in sorted(shown):
        style = "" if name in names else ":::outside"
        lines.append(f"  class {name}{style}")
    lines += edges
    lines.append("  classDef outside fill:#f4f4f4,stroke:#999999,stroke-dasharray:3 3")
    lines.append(f"%% names: {', '.join(sorted(shown))}")
    return "\n".join(lines) + "\n"


def generate(root: Path, out: Path) -> list[Path]:
    schemas = load_schemas(root / SCHEMA_DIR)
    version = (root / VERSION).read_text(encoding="utf-8").strip()
    modules: dict[str, dict[str, str]] = gh.read_data(root / INTERFACES)["contracts"]
    groups: dict[str, list[str]] = {}
    for name in schemas:
        groups.setdefault(group_of(name, modules), []).append(name)
    order = [g for g in GROUPS if g in groups] + sorted(g for g in groups if g not in GROUPS)
    sources = [f"{SCHEMA_DIR}/", INTERFACES]
    written: list[Path] = []

    overview = [
        [code(n), g, gh.format_number(len(schemas[n].get("properties", {}))), schemas[n].get("description", "")]
        for g in order
        for n in groups[g]
    ]
    written.append(
        gh.write_table(
            out / "generated" / "contracts-overview.tex",
            ["Contract", "Module", "Fields", "Description (from the class docstring)"],
            overview,
            caption="Every contract in the schema export, by contracts module.",
            source=sources,
            label="04:tab:contracts-overview",
            generator=GENERATOR,
            colspec=widths(r"L{0.24\linewidth} L{0.11\linewidth} r L{0.5\linewidth}"),
            long=True,
        )
    )
    for g in order:
        table = gh.write_table(
            out / "generated" / f"contracts-{g}.tex",
            ["Contract", "Field", "Type and constraints", "Default", "Description"],
            field_rows(schemas, groups[g]),
            caption=f"Fields of the contracts in app.contracts.{g}.",
            source=f"{SCHEMA_DIR}/",
            label=f"04:tab:contracts-{g}",
            generator=GENERATOR,
            colspec=widths(
                r"L{0.16\linewidth} L{0.16\linewidth} L{0.34\linewidth} L{0.12\linewidth} L{0.22\linewidth}"
            ),
            long=True,
        )
        written.append(keep_code_spellings(table))
    enums = enum_defs(schemas)
    written.append(
        gh.write_table(
            out / "generated" / "contracts-enums.tex",
            ["Enumeration", "Values"],
            [[code(n), breakable(", ".join(str(v) for v in values))] for n, values in enums.items()],
            caption="The enumerations the contracts use, with their values.",
            source=f"{SCHEMA_DIR}/",
            label="04:tab:contracts-enums",
            generator=GENERATOR,
            colspec=widths(r"L{0.25\linewidth} L{0.68\linewidth}"),
            long=True,
        )
    )
    contracts = set(schemas)
    for area, title, members in AREAS:
        names = [n for g in members for n in groups.get(g, [])]
        path = out / "diagrams" / f"contracts-{area}.mmd"
        written.append(gh.write_text(path, diagram(area, title, names, schemas, contracts)))
    in_code = sorted(n for n, v in modules.items() if v.get("kind") == "model" and n not in contracts)
    written.append(
        gh.write_values(
            out / "generated" / "contract-values.tex",
            {
                "04-schema-version": version,
                "04-contract-count": len(schemas),
                "04-field-count": sum(len(s.get("properties", {})) for s in schemas.values()),
                "04-group-count": len(order),
                "04-enum-count": len(enums),
                "04-not-exported": ", ".join(in_code) if in_code else "none",
            },
            source=[f"{SCHEMA_DIR}/", VERSION, INTERFACES],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = stories.repo_root()
    parser.add_argument("--out", type=Path, default=root / DOC, help="the document's folder")
    args = parser.parse_args(argv)
    for path in generate(root, args.out):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
