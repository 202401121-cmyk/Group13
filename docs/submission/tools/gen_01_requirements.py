"""The generators of the requirements specification (DOC-01).

They read backlog/stories.yaml, the release check's status table and the files in 01-requirements/source/, check them
against each other and against the tests in the repository, and write the tables, use cases, user stories, matrices and
quality findings into 01-requirements/generated/, with the use-case diagram in 01-requirements/diagrams/.

Run: python docs/submission/tools/gen_01_requirements.py [--out DIR]
"""

from __future__ import annotations

import argparse
import difflib
import itertools
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gen_01_tests
import gen_helpers as gh
import stories

GENERATOR = "gen_01_requirements.py"
DOC = "docs/submission/01-requirements"
SRC = DOC + "/source/"
LAB6 = SRC + "lab6-requirements.yaml"
PARTS = SRC + "refinement.yaml"
CASES = SRC + "use-cases.yaml"
MAP = SRC + "criteria-tests.yaml"
WHY = SRC + "story-rationale.yaml"
HOLDERS = SRC + "stakeholders.yaml"
DEPS = SRC + "dependencies.yaml"
DIFFS = SRC + "differences.yaml"
CONTEXT = SRC + "context.yaml"
TYPES = {"FR": "functional", "NFR": "non-functional", "DR": "domain"}
RANK = {"Must": 3, "Should": 2, "Could": 1}
VAGUE = (
    "acceptable",
    "appropriate",
    "clear",
    "easy",
    "efficient",
    "fast",
    "gracefully",
    "important",
    "major",
    "normal",
    "plain",
    "quickly",
    "relevant",
    "simple",
    "sufficient",
    "insufficient",
    "understandable",
    "user-friendly",
    "whenever possible",
    "where possible",
)
SIMILAR = 0.7
# American spellings inside text quoted word for word; the spelling check is told to pass them on that line only.
QUOTED_SPELLINGS = ("normalize",)  # codespell:ignore normalize
_OPENING = re.compile(r"^the (system|interface|architecture) shall ")
ACTORS = {"guest": "Guest shopper", "user": "Signed-in shopper", "member": "Team member"}
# External systems as the use-case diagram groups them.
GROUPS = {
    "LLM providers": "LLM providers",
    "Search provider": "Research and shopping services",
    "Reddit archive": "Research and shopping services",
    "YouTube": "Research and shopping services",
    "Page reader": "Research and shopping services",
    "Retailers": "Research and shopping services",
    "Citation check service": "Citation check service",
    "Embedding model": "Embedding model",
    "Database": "Supabase database",
    "Supabase Auth": "Supabase Auth and Google sign-in",
    "Google sign-in": "Supabase Auth and Google sign-in",
}


class SourceError(ValueError):
    """The sources disagree with each other or with the repository."""


@dataclass(frozen=True)
class Part:
    """One testable part of a requirement."""

    id: str
    text: str
    criteria: tuple[str, ...]
    target: str = ""
    unit: str = ""


@dataclass(frozen=True)
class Data:
    """Everything the tables are built from."""

    lab6: Mapping[str, Any]
    parts: Mapping[str, tuple[Part, ...]]
    cases: Sequence[Mapping[str, Any]]
    mapping: Mapping[str, Any]
    why: Mapping[str, str]
    holders: Mapping[str, Any]
    deps: Sequence[Mapping[str, str]]
    diffs: Sequence[Mapping[str, str]]
    context: Mapping[str, Sequence[Sequence[str]]]
    backlog: stories.Backlog
    tests: Mapping[str, gen_01_tests.TestCase]

    @property
    def requirements(self) -> list[Mapping[str, Any]]:
        return list(self.lab6["requirements"])


def criterion(data: Data, ref: str) -> Mapping[str, Any]:
    """The map entry of a criterion written US-NN.n."""
    story, _, number = ref.partition(".")
    try:
        entry: Mapping[str, Any] = data.mapping[story][int(number)]
    except (KeyError, ValueError) as exc:
        raise SourceError(f"unknown criterion {ref}") from exc
    return entry


def parse_parts(raw: Mapping[str, Sequence[Sequence[object]]]) -> dict[str, tuple[Part, ...]]:
    out: dict[str, tuple[Part, ...]] = {}
    for rid, rows in raw.items():
        want = 4 if rid.startswith("NFR") else 2
        parts: list[Part] = []
        for i, row in enumerate(rows):
            if len(row) != want:
                raise SourceError(f"{rid} part {i + 1} has {len(row)} fields, not {want}")
            text, refs, *rest = [str(v) for v in row]
            target, unit = rest if rest else ("", "")
            parts.append(Part(f"{rid}.{chr(ord('a') + i)}", text, tuple(refs.split()), target, unit))
        out[rid] = tuple(parts)
    return out


def check(data: Data) -> None:
    """Fails when anything is missing, unknown or untraced."""
    ids = [r["id"] for r in data.requirements]
    if sorted(ids) != sorted(data.parts):
        raise SourceError(f"requirements without parts, or parts without a requirement: {set(ids) ^ set(data.parts)}")
    holders = {h["id"] for h in data.holders["stakeholders"]}
    known = set(data.backlog.ids())
    for s in data.backlog:
        if not s.req or not set(s.req) <= set(ids):
            raise SourceError(f"{s.id} has no requirement or an unknown one")
        if s.id not in data.why:
            raise SourceError(f"{s.id} has no rationale")
        entries = data.mapping.get(s.id, {})
        if sorted(entries) != list(range(1, len(s.criteria) + 1)):
            raise SourceError(f"{s.id}: the test map does not cover its criteria one to one")
        for n, e in entries.items():
            if not e.get("tests") and not e.get("reason"):
                raise SourceError(f"{s.id}.{n} has neither a test nor a reason")
            for ref in e.get("tests", []):
                if ref not in data.tests:
                    raise SourceError(f"{s.id}.{n} names a test that does not exist: {ref}")
    for r in data.requirements:
        if not r["stories"] or not set(r["stories"]) <= known:
            raise SourceError(f"{r['id']} has no story or an unknown one")
        linked = [data.backlog.get(i) for i in r["stories"]]
        if set(r["stories"]) != {s.id for s in data.backlog if r["id"] in s.req}:
            raise SourceError(f"{r['id']}: its stories differ from the backlog's links")
        if r["priority"] != max((s.priority for s in linked), key=RANK.__getitem__):
            raise SourceError(f"{r['id']}: its priority is not the highest of its stories")
        if sorted(r["sprints"]) != sorted({s.sprint for s in linked}):
            raise SourceError(f"{r['id']}: its sprints differ from its stories' sprints")
        if not set(r["stakeholders"]) <= holders:
            raise SourceError(f"{r['id']} names an unknown stakeholder")
        for p in data.parts[r["id"]]:
            if " shall " not in p.text:
                raise SourceError(f"{p.id} does not use shall")
            for ref in p.criteria:
                criterion(data, ref)
                if ref.partition(".")[0] not in r["stories"]:
                    raise SourceError(f"{p.id} cites {ref}, which is not a story of {r['id']}")
    for uc in data.cases:
        if not set(uc["stories"]) <= known or not set(uc["fr"]) | set(uc.get("nfr", [])) <= set(ids):
            raise SourceError(f"{uc['id']} names an unknown story or requirement")
        if not set(uc["actors"]) <= set(ACTORS):
            raise SourceError(f"{uc['id']} names an unknown actor")


def load(root: Path) -> Data:
    def read(path: str) -> Any:
        return gh.read_data(root / path)

    data = Data(
        lab6=read(LAB6),
        parts=parse_parts(read(PARTS)),
        cases=read(CASES),
        mapping=read(MAP),
        why=read(WHY),
        holders=read(HOLDERS),
        deps=read(DEPS),
        diffs=read(DIFFS),
        context=read(CONTEXT),
        backlog=stories.load(),
        tests=gen_01_tests.index_by_ref(gen_01_tests.build_index()),
    )
    check(data)
    return data


def quoted(text: object) -> str:
    """Escaped text with curly quotation marks and backticked words set as code."""
    out = gh.latex_escape(text)
    out = re.sub(r"`([^`]*)`", r"\\texttt{\1}", out)
    return re.sub(r'"([^"]*)"', "\u201c\\1\u201d", out)


def cell(*lines: str) -> gh.Raw:
    """A table cell of several lines that are already LaTeX."""
    return gh.Raw(r"\newline ".join(line for line in lines if line))


def ids_tex(macro: str, ids: Sequence[str]) -> str:
    return ", ".join(rf"\{macro}{{{i}}}" for i in ids)


def refs_of(parts: Sequence[Part]) -> list[str]:
    """The criteria the parts cite, each once, in order."""
    return list(dict.fromkeys(ref for p in parts for ref in p.criteria))


def verification(data: Data, rid: str) -> str:
    """How a requirement is verified, worked out from the criteria its parts cite."""
    refs = refs_of(data.parts[rid])
    tested = [r for r in refs if criterion(data, r).get("tests")]
    other = [r for r in refs if r not in tested]
    partly = [r for r in tested if str(criterion(data, r).get("note", "")).startswith("partly")]
    count = len({t for r in tested for t in criterion(data, r)["tests"]})
    out = [f"Automated tests: {len(tested)} of {len(refs)} criteria ({count} tests)."]
    if partly:
        out.append(f"Only partly tested: {', '.join(partly)}.")
    if other:
        out.append(f"By review of records: {', '.join(other)}.")
    return " ".join(out)


def statuses(data: Data, ids: Sequence[str]) -> str:
    return "; ".join(f"{i} {data.backlog.get(i).status}" for i in ids)


def requirement_rows(data: Data, reqs: Sequence[Mapping[str, Any]]) -> list[list[object]]:
    rows: list[list[object]] = []
    for r in reqs:
        why = [f"\\textit{{Why ({s}):}} {quoted(data.why[s])}" for s in r["stories"]]
        rows.append(
            [
                cell(rf"\req{{{r['id']}}}", gh.latex_escape(r["priority"])),
                cell(quoted(r["statement"]), *why),
                cell(
                    ids_tex("ssid", r["stakeholders"]),
                    ids_tex("story", r["stories"]),
                    r"\textit{Status:} " + gh.latex_escape(statuses(data, r["stories"])),
                ),
                verification(data, r["id"]),
            ]
        )
    return rows


def requirement_tables(data: Data, out: Path) -> None:
    headers = ["ID, priority", "Statement and rationale", "Source, stories, status", "Verification"]
    spec = r"L{0.09\linewidth} L{0.38\linewidth} L{0.20\linewidth} L{0.18\linewidth}"
    groups: list[tuple[str, str, list[Mapping[str, Any]]]] = []
    for epic, name in sorted(data.backlog.epics.items()):
        reqs = [r for r in data.requirements if r["type"] == "FR" and r["epics"][0] == epic]
        groups.append((f"fr-epic-{epic}", f"Functional requirements of EPIC {epic}, {name}.", reqs))
    for kind in ("NFR", "DR"):
        reqs = [r for r in data.requirements if r["type"] == kind]
        groups.append((kind.lower(), f"The {TYPES[kind]} requirements.", reqs))
    for name, caption, reqs in groups:
        gh.write_table(
            out / f"{name}.tex",
            headers,
            requirement_rows(data, reqs),
            caption=caption,
            source=[LAB6, WHY, MAP, stories.STATUS_PATH],
            label=f"01:tab:{name}",
            generator=GENERATOR,
            colspec=spec,
            long=True,
        )
    for kind in ("FR", "NFR", "DR"):
        parts = [p for r in data.requirements if r["type"] == kind for p in data.parts[r["id"]]]
        headers = ["Part", "Testable statement", "Criteria"]
        spec = r"L{0.11\linewidth} L{0.57\linewidth} L{0.21\linewidth}"
        rows: list[list[object]] = [[p.id, gh.Raw(quoted(p.text)), ", ".join(p.criteria)] for p in parts]
        if kind == "NFR":
            headers = ["Part", "Testable statement", "Target", "Unit", "Criteria"]
            spec = r"L{0.09\linewidth} L{0.35\linewidth} L{0.15\linewidth} L{0.13\linewidth} L{0.12\linewidth}"
            rows = [[p.id, gh.Raw(quoted(p.text)), p.target, p.unit, ", ".join(p.criteria)] for p in parts]
        gh.write_table(
            out / f"parts-{kind.lower()}.tex",
            headers,
            rows,
            caption=f"Testable parts of the {TYPES[kind]} requirements"
            + (", with measurable targets." if kind == "NFR" else "."),
            source=[PARTS, stories.STORIES_PATH],
            label=f"01:tab:parts-{kind.lower()}",
            generator=GENERATOR,
            colspec=spec,
            long=True,
        )


def context_tables(data: Data, out: Path) -> None:
    rows: list[list[object]] = []
    for h in data.holders["stakeholders"]:
        reqs = [r["id"] for r in data.requirements if h["id"] in r["stakeholders"]]
        needs = [f"{p['name']}: {p['needs']}" for p in data.holders["personas"] if p["stakeholder"] == h["id"]]
        interest = cell(gh.latex_escape(", ".join(reqs) or "none"), *[quoted(n) for n in needs])
        rows.append([h["id"], h["name"], h["category"], interest])
    gh.write_table(
        out / "stakeholders.tex",
        ["ID", "Stakeholder", "Category", "Interests: requirements it is a source of; persona needs"],
        rows,
        caption="Stakeholders and their interests.",
        source=[HOLDERS, LAB6],
        label="01:tab:stakeholders",
        generator=GENERATOR,
        colspec=r"L{0.07\linewidth} L{0.21\linewidth} L{0.15\linewidth} L{0.43\linewidth}",
        long=True,
    )
    summary = data.lab6["summary"]
    gh.write_table(
        out / "summary.tex",
        ["Type", "Count", "Must", "Should"],
        [
            [k if k != "total" else "Total", *[gh.format_number(summary[k][c]) for c in ("count", "must", "should")]]
            for k in ("FR", "NFR", "DR", "total")
        ],
        caption="Requirements by type and priority.",
        source=LAB6,
        label="01:tab:summary",
        generator=GENERATOR,
        colspec="l r r r",
    )
    gh.write_table(
        out / "dependencies.tex",
        ["Service", "Used for", "When it fails", "Criteria"],
        [[d["service"], d["use"], d["failure"], d["basis"]] for d in data.deps],
        caption="External services and what happens when each fails.",
        source=[DEPS, "docs/modules.md", "docs/deploy.md"],
        label="01:tab:dependencies",
        generator=GENERATOR,
        colspec=r"L{0.21\linewidth} L{0.18\linewidth} L{0.34\linewidth} L{0.12\linewidth}",
        long=True,
    )
    gh.write_table(
        out / "differences.tex",
        ["Topic", "One source", "Other source", "In this document"],
        [[d["topic"], gh.Raw(quoted(d["first"])), gh.Raw(quoted(d["second"])), d["here"]] for d in data.diffs],
        caption="Where the sources disagree.",
        source=DIFFS,
        label="01:tab:differences",
        generator=GENERATOR,
        colspec=r"L{0.14\linewidth} L{0.25\linewidth} L{0.25\linewidth} L{0.21\linewidth}",
        long=True,
    )


def context_lists(data: Data, out: Path) -> None:
    """The environment, constraints and assumptions as lists, and what is out of scope as a table."""
    head = f"% Generated by docs/submission/tools/{GENERATOR} from {CONTEXT}. Do not edit by hand."
    for key in ("environment", "constraints", "assumptions"):
        items = [f"{quoted(text)} (Source: {quoted(source)}.)" for text, source in data.context[key]]
        gh.write_text(out / f"{key}.tex", "\n".join([head, *_flows(items)]) + "\n")
    gh.write_table(
        out / "out-of-scope.tex",
        ["Not done", "Reason"],
        [[gh.Raw(quoted(what)), why] for what, why in data.context["out_of_scope"]],
        caption="What ShopSense does not do, from the product document.",
        source=CONTEXT,
        label="01:tab:out-of-scope",
        generator=GENERATOR,
        colspec=r"L{0.45\linewidth} L{0.47\linewidth}",
        long=True,
    )


def _flows(items: Sequence[str], env: str = "itemize") -> list[str]:
    return [rf"\begin{{{env}}}", *[r"\item{} " + i for i in items], rf"\end{{{env}}}"]


def use_cases_tex(data: Data) -> str:
    out: list[str] = [f"% Generated by docs/submission/tools/{GENERATOR} from {CASES}. Do not edit by hand."]
    for uc in data.cases:
        number = uc["id"].split("-")[1]
        reqs = [*uc["fr"], *uc.get("nfr", [])]
        actors = ", ".join(ACTORS[a] for a in uc["actors"])
        out += [
            rf"\subsection{{{uc['id']} {quoted(uc['name'])}}}\label{{01:uc:{number}}}",
            rf"\textbf{{Goal.}} {quoted(uc['goal'])}",
            "",
            rf"\textbf{{Actors.}} {actors}. \textbf{{Secondary actors.}} "
            + (gh.latex_escape(", ".join(uc["secondary"])) or "None")
            + ".",
            "",
            r"\textbf{Preconditions.} " + " ".join(quoted(p) for p in uc["pre"]),
            "",
            rf"\textbf{{Trigger.}} {quoted(uc['trigger'])}",
            "",
            r"\textbf{Main flow.}",
            *_flows([quoted(s) for s in uc["main"]], "enumerate"),
            r"\textbf{Alternative flows.}",
            *_flows([f"{a}. {quoted(t)}" for a, t in uc["alt"]]),
            r"\textbf{Exception flows.}",
            *_flows([f"E{i}. {quoted(c)}: {quoted(t)}" for i, (c, t) in enumerate(uc["exc"], start=1)]),
            r"\textbf{Postconditions.} " + " ".join(quoted(p) for p in uc["post"]),
            "",
            rf"\textbf{{Requirements.}} {ids_tex('req', reqs)}. \textbf{{Stories.}} {ids_tex('story', uc['stories'])}.",
            "",
        ]
    return "\n".join(out) + "\n"


def use_case_diagram(data: Data) -> str:
    out = [
        f"%% Generated by docs/submission/tools/{GENERATOR} from {CASES}. Do not edit by hand.",
        "%% names: frontend/src/routes/ backend/app/api/ backend/app/cli.py",
        "flowchart LR",
    ]
    out += [f'  {key}["Actor: {name}"]' for key, name in ACTORS.items()]
    out.append('  subgraph system["ShopSense"]')
    out.append("    direction TB")
    out += [f'    {uc["id"].replace("-", "")}(["{uc["id"]} {uc["name"]}"])' for uc in data.cases]
    out.append("  end")
    edges: dict[tuple[str, str], None] = {}
    externals: dict[str, str] = {}
    for uc in data.cases:
        node = uc["id"].replace("-", "")
        # A signed-in shopper can do all a guest can, so a shared use case is linked to the guest only.
        actors = [a for a in uc["actors"] if not (a == "user" and "guest" in uc["actors"])]
        out += [f"  {a} --- {node}" for a in actors]
        for s in uc["secondary"]:
            if s in GROUPS:
                key = externals.setdefault(GROUPS[s], f"ext{len(externals) + 1}")
                edges[(node, key)] = None
    out += [f'  {key}["System: {name}"]' for name, key in externals.items()]
    out += [f"  {a} -.- {b}" for a, b in edges]
    out.append('  user -. "does all a guest does" .-> guest')
    return "\n".join(out) + "\n"


def case_tables(data: Data, out: Path) -> None:
    gh.write_text(out / "use-cases.tex", use_cases_tex(data))
    gh.write_text(out.parent / "diagrams" / "use-cases.mmd", use_case_diagram(data))
    gh.write_table(
        out / "use-case-index.tex",
        ["Use case", "Name", "Requirements", "Stories"],
        [[u["id"], u["name"], ", ".join([*u["fr"], *u.get("nfr", [])]), ", ".join(u["stories"])] for u in data.cases],
        caption="Use cases with their requirements and stories.",
        source=CASES,
        label="01:tab:use-case-index",
        generator=GENERATOR,
        colspec=r"L{0.10\linewidth} L{0.21\linewidth} L{0.28\linewidth} L{0.26\linewidth}",
        long=True,
    )


def stories_tex(data: Data) -> str:
    out = [f"% Generated by docs/submission/tools/{GENERATOR} from {stories.STORIES_PATH} and {stories.STATUS_PATH}."]
    for epic, items in data.backlog.by_epic().items():
        out.append(rf"\subsection{{EPIC {epic}: {gh.latex_escape(data.backlog.epics[epic])}}}\label{{01:epic:{epic}}}")
        for s in items:
            meta = (
                f"{s.points} points; priority {s.priority}; {s.tier.title()}; sprint {s.sprint}; owner {s.owner}; "
                f"requirements {', '.join(s.req)}; final status: {s.status}."
            )
            out += [
                rf"\subsubsection*{{{s.id} {quoted(s.title)}}}",
                rf"\textbf{{Front.}} {quoted(s.front)}",
                "",
                r"\textbf{Back (acceptance criteria).}",
                *_flows([quoted(c) for c in s.criteria], "enumerate"),
                rf"{{\small {gh.latex_escape(meta)}\par}}",
            ]
    return "\n".join(out) + "\n"


def test_ref(ref: str) -> str:
    """A test as LaTeX: its file, then its name (pytest names as code, titles as text)."""
    file, _, name = ref.partition("::")
    shown = rf"\src{{{name}}}" if file.endswith(".py") else quoted(name)
    return rf"\src{{{file}}}: {shown}"


def criterion_cell(entry: Mapping[str, Any]) -> gh.Raw:
    lines = [test_ref(t) for t in entry.get("tests", [])]
    if entry.get("reason"):
        lines.append(r"\textit{No test:} " + quoted(entry["reason"]))
    if entry.get("note"):
        lines.append(r"\textit{Note:} " + quoted(entry["note"]))
    if entry.get("see"):
        lines.append(rf"\textit{{See:}} \src{{{entry['see']}}}")
    return cell(*lines)


def reverse_rows(data: Data) -> list[list[object]]:
    """One row per test file: how many of its tests are used, the criteria they check and the requirements."""
    files: dict[str, tuple[set[str], dict[str, None], set[str]]] = {}
    for s in data.backlog:
        for n, e in sorted(data.mapping[s.id].items()):
            for ref in e.get("tests", []):
                tests, criteria, reqs = files.setdefault(ref.partition("::")[0], (set(), {}, set()))
                tests.add(ref)
                criteria[f"{s.id}.{n}"] = None
                reqs.update(s.req)
    order = [r["id"] for r in data.requirements]
    return [
        [gh.Raw(rf"\src{{{f}}}"), gh.format_number(len(t)), ", ".join(c), ", ".join(sorted(r, key=order.index))]
        for f, (t, c, r) in sorted(files.items())
    ]


def trace_tables(data: Data, out: Path) -> None:
    gh.write_table(
        out / "trace-req-stories.tex",
        ["Requirement", "Stories", "Use cases", "Final status of the stories"],
        [
            [
                r["id"],
                ", ".join(r["stories"]),
                ", ".join(u["id"] for u in data.cases if r["id"] in [*u["fr"], *u.get("nfr", [])]) or "none",
                statuses(data, r["stories"]),
            ]
            for r in data.requirements
        ],
        caption="Requirements to stories and use cases.",
        source=[LAB6, CASES, stories.STATUS_PATH],
        label="01:tab:trace-req-stories",
        generator=GENERATOR,
        colspec=r"L{0.15\linewidth} L{0.17\linewidth} L{0.16\linewidth} L{0.37\linewidth}",
        long=True,
    )
    for epic, items in data.backlog.by_epic().items():
        rows: list[list[object]] = [
            [f"{s.id}.{n}", criterion_cell(data.mapping[s.id][n])] for s in items for n in range(1, len(s.criteria) + 1)
        ]
        gh.write_table(
            out / f"trace-tests-{epic}.tex",
            ["Criterion", "Tests (file: name), or the reason there is none"],
            rows,
            caption=f"Stories to acceptance criteria to tests, EPIC {epic}.",
            source=MAP,
            label=f"01:tab:trace-tests-{epic}",
            generator=GENERATOR,
            colspec=r"L{0.10\linewidth} L{0.82\linewidth}",
            long=True,
        )
    gh.write_table(
        out / "trace-reverse.tex",
        ["Test file", "Tests", "Criteria checked", "Requirements"],
        reverse_rows(data),
        caption="The reverse matrix: test files to criteria and requirements.",
        source=[MAP, stories.STORIES_PATH],
        label="01:tab:trace-reverse",
        generator=GENERATOR,
        colspec=r"L{0.32\linewidth} r L{0.27\linewidth} L{0.18\linewidth}",
        long=True,
    )
    rows = []
    for r in data.requirements:
        refs = refs_of(data.parts[r["id"]])
        tested = sum(1 for ref in refs if criterion(data, ref).get("tests"))
        rows.append(
            [r["id"], gh.format_number(len(r["stories"])), gh.format_number(len(refs)), gh.format_number(tested)]
        )
    gh.write_table(
        out / "check-requirements.tex",
        ["Requirement", "Stories", "Criteria cited", "Criteria with a test"],
        rows,
        caption="Check: every requirement has at least one story and cited criteria.",
        source=[LAB6, PARTS, MAP],
        label="01:tab:check-requirements",
        generator=GENERATOR,
        colspec="l r r r",
        long=True,
    )
    rows = []
    for s in data.backlog:
        entries = data.mapping[s.id].values()
        tested = sum(1 for e in entries if e.get("tests"))
        rows.append(
            [
                s.id,
                ", ".join(s.req),
                gh.format_number(len(s.criteria)),
                gh.format_number(tested),
                gh.format_number(len(s.criteria) - tested),
            ]
        )
    gh.write_table(
        out / "check-stories.tex",
        ["Story", "Requirements", "Criteria", "With a test", "With a reason only"],
        rows,
        caption="Check: every story has a requirement and every criterion a test or a reason.",
        source=[stories.STORIES_PATH, MAP],
        label="01:tab:check-stories",
        generator=GENERATOR,
        colspec="l L{0.22\\linewidth} r r r",
        long=True,
    )


def vague_words(text: str) -> list[str]:
    """The vague words a statement uses."""
    low = text.lower()
    return [w for w in VAGUE if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", low)]


def unmeasured(parts: Sequence[Part]) -> list[str]:
    """The testable parts that use a vague word and give no number."""
    return [p.id for p in parts if vague_words(p.text) and not re.search(r"\d", p.text + p.target)]


def similar(items: Sequence[tuple[str, str]], limit: float = SIMILAR) -> list[tuple[str, str, float]]:
    """Pairs of statements whose wording is alike (difflib ratio at or above the limit)."""
    out: list[tuple[str, str, float]] = []
    for (a, x), (b, y) in itertools.combinations(items, 2):
        # The shared opening ("The system shall") is left out, so only the rest of the wording is compared.
        left, right = _OPENING.sub("", x.lower()), _OPENING.sub("", y.lower())
        ratio = difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()
        if ratio >= limit:
            out.append((a, b, ratio))
    return out


def quality(data: Data, out: Path) -> dict[str, int]:
    rows: list[list[object]] = []
    for r in data.requirements:
        words = vague_words(r["statement"])
        if words:
            left = unmeasured(data.parts[r["id"]])
            fix = (
                f"Replaced for testing by {len(data.parts[r['id']])} testable parts"
                if not left
                else f"Still unmeasured in {', '.join(left)}"
            )
            rows.append([r["id"], ", ".join(words), fix + "."])
    gh.write_table(
        out / "quality-vague.tex",
        ["Requirement", "Vague words in the Lab 6 statement", "What was done"],
        rows,
        caption="Vague words found by the scan.",
        source=[LAB6, PARTS],
        label="01:tab:quality-vague",
        generator=GENERATOR,
        colspec=r"L{0.15\linewidth} L{0.31\linewidth} L{0.42\linewidth}",
        long=True,
    )
    parts = [p for ps in data.parts.values() for p in ps]
    pairs = similar([(r["id"], r["statement"]) for r in data.requirements]) + similar([(p.id, p.text) for p in parts])
    found: list[list[object]] = [[a, b, gh.format_number(round(x, 2), 2)] for a, b, x in pairs]
    gh.write_table(
        out / "quality-similar.tex",
        ["First", "Second", "Likeness (0 to 1)"],
        found or [["none", "none", "none"]],
        caption=f"Statements with alike wording (likeness {SIMILAR} or more).",
        source=[LAB6, PARTS],
        label="01:tab:quality-similar",
        generator=GENERATOR,
        colspec="l l r",
        long=True,
    )
    return {
        "01-vague": len(rows),
        "01-vague-parts": len(unmeasured(parts)),
        "01-similar": len(pairs),
        "01-unverified": sum(1 for r in data.requirements if not refs_of(data.parts[r["id"]])),
    }


def counts(data: Data) -> dict[str, object]:
    entries = [e for s in data.backlog for e in data.mapping[s.id].values()]
    tested = [e for e in entries if e.get("tests")]
    used = {t for e in tested for t in e["tests"]}
    reqs = data.requirements
    in_case = {s for u in data.cases for s in u["stories"]}
    statuses_ = [(s.status or "").split(" (")[0] for s in data.backlog]
    parts = [p for ps in data.parts.values() for p in ps]
    return {
        **{f"01-{t.lower()}": sum(1 for r in reqs if r["type"] == t) for t in TYPES},
        "01-requirements": len(reqs),
        "01-parts": len(parts),
        "01-stories": len(data.backlog),
        "01-points": data.backlog.points(),
        "01-stakeholders": len(data.holders["stakeholders"]),
        "01-use-cases": len(data.cases),
        "01-criteria": len(entries),
        "01-criteria-tested": len(tested),
        "01-criteria-reason": len(entries) - len(tested),
        "01-criteria-partly": sum(1 for e in tested if str(e.get("note", "")).startswith("partly")),
        "01-tests-used": len(used),
        "01-tests-all": len(data.tests),
        "01-test-files": len({t.partition("::")[0] for t in used}),
        "01-met": statuses_.count("met"),
        "01-partly-met": statuses_.count("partly met"),
        "01-cancelled": statuses_.count("cancelled"),
        "01-no-case": ", ".join(s.id for s in data.backlog if s.id not in in_case) or "none",
    }


def keep_quoted_spellings(folder: Path) -> int:
    """Marks each generated line that holds quoted American spelling. Returns how many lines were marked."""
    marked = 0
    for path in sorted(folder.glob("*.tex")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            words = [w for w in QUOTED_SPELLINGS if re.search(rf"\b{w}\b", line)]
            if words:
                lines[i] = f"{line} % codespell:ignore {','.join(words)}"
                marked += 1
        gh.write_text(path, "\n".join(lines) + "\n")
    return marked


def generate(out: Path, data: Data) -> dict[str, object]:
    requirement_tables(data, out)
    context_tables(data, out)
    context_lists(data, out)
    case_tables(data, out)
    gh.write_text(out / "stories.tex", stories_tex(data))
    trace_tables(data, out)
    values = {**counts(data), **quality(data, out)}
    gh.write_values(
        out / "values.tex",
        values,
        source=[LAB6, PARTS, CASES, MAP, HOLDERS, stories.STORIES_PATH, stories.STATUS_PATH],
        generator=GENERATOR,
    )
    keep_quoted_spellings(out)
    return values


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = stories.repo_root()
    parser.add_argument("--out", type=Path, default=root / DOC / "generated", help="folder for the .tex files")
    args = parser.parse_args(argv)
    for name, value in generate(args.out, load(root)).items():
        print(f"{name}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
