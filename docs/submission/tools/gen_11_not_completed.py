"""DOC-11's generator: the requirements and acceptance criteria not completed, with the numbers that measure them.

Sources, all in the repository:
- backlog/stories.yaml and the release check's status table (docs/reviews/sprint-6-check.md, section 5), through
  stories.py: every story's status, owner, requirements and criteria (quoted verbatim);
- docs/reviews/sprint-6-check.md: the open release-check items (section 1), the staging demo steps (section 3) and the
  uncertain points (section 5);
- docs/submission/11-not-completed/source/entries.yaml: which criterion each entry is about, and "facts", each read
  from its own file (a result record, a review check, the code, or a saved pull request description) by a JSON path, a
  regular expression, or both. No number is typed in entries.yaml or in body.tex.

It writes docs/submission/11-not-completed/generated/: values.tex, status-counts.tex, not-completed.tex,
requirements.tex, story-US-xx.tex (one per entry), open-items.tex, staging-steps.tex, study.tex, carried.tex,
uncertain.tex and coverage.tex.

Run: python docs/submission/tools/gen_11_not_completed.py [--out DIR] [--entries FILE]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import gen_helpers as gh
import stories
from gen_helpers import Raw

GENERATOR = "gen_11_not_completed.py"
DOC = "docs/submission/11-not-completed"
ENTRIES = f"{DOC}/source/entries.yaml"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"
CHECK = stories.STATUS_PATH
STUDY = "backend/evals/results/final_report.json"

_PLACE_RE = re.compile(r"\{([A-Za-z0-9-]+)\}")
_COUNTS_RE = re.compile(
    r"\*\*Counts:\*\* (\d+) met \(\d+ of them on their pull request only\), (\d+) partly met, (\d+) not met, "
    r"(\d+) cancelled"
)
_PARTLY_RE = re.compile(r"^partly met \((\d+) of (\d+)\)$")

# Status groups, in the order the summary shows them. A status belongs to the first group whose test it passes.
GROUPS: tuple[tuple[str, Callable[[str], bool]], ...] = (
    ("met", lambda s: s == "met"),
    ("met, with a note", lambda s: s.startswith("met (")),
    ("partly met", lambda s: s.startswith("partly met")),
    ("not met", lambda s: s == "not met"),
    ("cancelled", lambda s: s == "cancelled"),
)


def group_of(status: str) -> str:
    """The summary group of a release-check status word."""
    for name, test in GROUPS:
        if test(status):
            return name
    raise ValueError(f"status {status!r} fits no group")


# ---------------------------------------------------------------- reading facts


def _walk(data: Any, path: str) -> Any:
    """Follows a dotted path through dicts and lists (a list item by its number)."""
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def _format(value: Any, fmt: str) -> str:
    """Formats one fact for LaTeX."""
    kind, _, arg = fmt.partition(":")
    if kind == "text":
        return gh.latex_escape(value)
    if kind == "date":
        return gh.format_date(str(value))
    if kind == "count":
        return gh.format_number(len(value))
    number = float(value)
    if kind == "int":
        return gh.format_number(int(number))
    if kind == "dec":
        return gh.format_number(number, int(arg))
    if kind == "pct":
        return gh.format_percent(number, int(arg))
    if kind == "pctv":
        return gh.format_percent(number, int(arg), ratio=False)
    raise ValueError(f"unknown format {fmt!r}")


def read_fact(spec: Mapping[str, Any], root: Path) -> str:
    """Reads one fact from its file and returns it formatted for LaTeX."""
    path = root / str(spec["file"])
    value: Any
    if "json" in spec:
        value = _walk(json.loads(path.read_text(encoding="utf-8")), str(spec["json"]))
    else:
        value = path.read_text(encoding="utf-8")
    if "regex" in spec:
        found = re.search(str(spec["regex"]), str(value), re.S)
        if found is None:
            raise ValueError(f"{spec['file']}: no match for {spec['regex']!r}")
        value = found.group(1)
    return _format(value, str(spec["fmt"]))


def read_facts(specs: Mapping[str, Mapping[str, Any]], root: Path) -> dict[str, str]:
    return {name: read_fact(spec, root) for name, spec in specs.items()}


def fill(template: str, facts: Mapping[str, str]) -> Raw:
    """Escapes a sentence and puts each {fact} in its place. An unknown fact name is an error."""
    out: list[str] = []
    last = 0
    for m in _PLACE_RE.finditer(template):
        out.append(gh.latex_escape(template[last : m.start()]))
        if m.group(1) not in facts:
            raise KeyError(f"no fact named {m.group(1)!r}")
        out.append(facts[m.group(1)])
        last = m.end()
    out.append(gh.latex_escape(template[last:]))
    return Raw("".join(out))


# ---------------------------------------------------------------- Markdown from the release check


def md_inline(text: str) -> Raw:
    """Turns one Markdown table cell into LaTeX: `code`, **bold** and [text](link) (the link's text only)."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    parts = text.split("`")
    out: list[str] = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(r"\texttt{" + gh.latex_escape(part) + "}")
        else:
            bolds = part.split("**")
            out.append(
                "".join(
                    (r"\textbf{" + gh.latex_escape(b) + "}") if j % 2 else gh.latex_escape(b)
                    for j, b in enumerate(bolds)
                )
            )
    return Raw("".join(out))


def md_table(text: str, header: str) -> list[list[str]]:
    """The body rows of the Markdown table whose header row starts with `header`."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(header):
            rows: list[list[str]] = []
            for row in lines[i + 2 :]:
                if not row.startswith("|"):
                    break
                cells = re.split(r"(?<!\\)\|", row.strip().removeprefix("|").removesuffix("|"))
                rows.append([c.strip() for c in cells])
            return rows
    raise ValueError(f"no table starting {header!r}")


def md_numbered(text: str, heading: str) -> list[str]:
    """The items of the numbered list under a heading; an item's wrapped lines are joined."""
    after = text.split(heading, 1)
    if len(after) != 2:
        raise ValueError(f"no heading {heading!r}")
    items: list[str] = []
    for line in after[1].splitlines()[1:]:
        if line.startswith("#"):
            break
        m = re.match(r"^\d+\.\s+(.*)$", line)
        if m:
            items.append(m.group(1).strip())
        elif line.startswith("   ") and items:
            items[-1] += " " + line.strip()
    if not items:
        raise ValueError(f"no numbered list under {heading!r}")
    return items


def release_counts(text: str) -> tuple[int, int, int, int]:
    """The release check's own count line: met, partly met, not met, cancelled."""
    m = _COUNTS_RE.search(text)
    if m is None:
        raise ValueError("no count line in the release check")
    met, partly, not_met, cancelled = (int(g) for g in m.groups())
    return met, partly, not_met, cancelled


# ---------------------------------------------------------------- the tables


def counts(backlog: stories.Backlog) -> dict[str, int]:
    out = {name: 0 for name, _ in GROUPS}
    for s in backlog:
        out[group_of(s.status or "")] += 1
    return out


def check_counts(by_group: Mapping[str, int], release: tuple[int, int, int, int]) -> None:
    """Stops the build if the status table and the check's own count line disagree."""
    mine = (
        by_group["met"] + by_group["met, with a note"],
        by_group["partly met"],
        by_group["not met"],
        by_group["cancelled"],
    )
    if mine != release:
        raise ValueError(f"the status table gives {mine}, the count line {release}")


def not_completed(backlog: stories.Backlog) -> list[stories.Story]:
    """Stories the release check does not call met, in backlog order."""
    return [s for s in backlog if group_of(s.status or "") in ("partly met", "not met", "cancelled")]


def unmet_criteria(backlog: stories.Backlog) -> int:
    """How many criteria the partly met stories miss, from their 'partly met (N of M)' words."""
    total = 0
    for s in backlog:
        m = _PARTLY_RE.match(s.status or "")
        if m:
            total += int(m.group(2)) - int(m.group(1))
    return total


def check_entries(backlog: stories.Backlog, entries: Sequence[Mapping[str, Any]]) -> None:
    """Stops the build unless every story not completed has an entry, and each partly met story has one entry for each
    criterion its 'partly met (N of M)' words say it misses (an entry marked counted_met is not a miss)."""
    by_id = {str(e["id"]): e for e in entries}
    for s in not_completed(backlog):
        if s.id not in by_id:
            raise ValueError(f"{s.id} is not completed and has no entry")
        m = _PARTLY_RE.match(s.status or "")
        if m is None:
            continue
        missed = int(m.group(2)) - int(m.group(1))
        given = sum(1 for c in by_id[s.id]["criteria"] if not c.get("counted_met"))
        if given != missed:
            raise ValueError(f"{s.id} misses {missed} criteria, its entry gives {given}")


def requirement_rows(items: Sequence[stories.Story]) -> list[list[object]]:
    reqs: dict[str, list[str]] = {}
    for s in items:
        for r in s.req:
            reqs.setdefault(r, []).append(s.id)
    order = {"FR": 0, "NFR": 1, "DR": 2}

    def key(r: str) -> tuple[int, int]:
        kind, _, num = r.partition("-")
        return order[kind], int(num)

    return [[Raw(rf"\req{{{r}}}"), Raw(", ".join(rf"\story{{{i}}}" for i in reqs[r]))] for r in sorted(reqs, key=key)]


def story_block(story: stories.Story, entry: Mapping[str, Any], facts: Mapping[str, str]) -> str:
    """One story's generated part: heading, owner, status, requirements, and each criterion with its measure."""
    sid = story.id
    reqs = ", ".join(rf"\req{{{r}}}" for r in story.req)
    lines = [
        f"% Generated by docs/submission/tools/{GENERATOR} from {stories.STORIES_PATH}, {CHECK} and {ENTRIES}. "
        "Do not edit by hand; rebuild instead.",
        rf"\subsection{{{sid}: {gh.latex_escape(story.title)}}}\label{{11:sec:{sid}}}",
        r"{\raggedright\noindent\textbf{Owner:} "
        + gh.latex_escape(story.owner or "")
        + r". \textbf{Release check status:} "
        + gh.latex_escape(story.status or "")
        + r". \textbf{Requirements:} "
        + reqs
        + r". \textbf{Planned sprint:} "
        + gh.format_number(story.sprint)
        + r".\par}",
        "",
        r"\noindent\textbf{The story:} \textit{" + gh.latex_escape(story.front) + "}",
    ]
    for crit in entry["criteria"]:
        n = crit["n"]
        if crit.get("counted_met"):
            head = (
                rf"\textbf{{Criterion {gh.format_number(int(n))} (counted met, not re-checked).}} "
                + "``"
                + gh.latex_escape(story.criteria[int(n) - 1])
                + "''"
            )
        elif n is None:
            head = r"\textbf{Team target.} " + gh.latex_escape(crit["target"])
        else:
            head = (
                rf"\textbf{{Criterion {gh.format_number(int(n))}.}} "
                + "``"
                + gh.latex_escape(story.criteria[int(n) - 1])
                + "''"
            )
        srcs = ", ".join(rf"\src{{{p}}}" for p in crit["sources"])
        lines += [
            r"\begin{quote}" + head + r"\end{quote}",
            r"\noindent\textbf{Measured:} " + fill(crit["measured"], facts),
            "",
            r"{\raggedright\small\noindent\textit{Date: " + facts[crit["date"]] + r". Source:} " + srcs + r"\par}",
            "",
        ]
    lines += [
        r"\noindent{\small\textbf{The release check's evidence:} " + md_inline(story.evidence or "") + r"\par}",
        "",
    ]
    return "\n".join(lines) + "\n"


def study_rows(study: Mapping[str, Any]) -> list[list[object]]:
    names = {"all": "All", "seen": "Seen", "unseen": "New"}
    rows: list[list[object]] = []
    for key, label in names.items():
        t = study["totals"][key]
        rows.append(
            [
                label,
                gh.format_number(t["finished"]),
                gh.format_number(t["with_a_ranked_product"]),
                gh.format_number(t["found"]),
                gh.format_number(t["priced"]),
                gh.format_number(t["ranked_checked"]),
                gh.format_number(t["ranked_unchecked"]),
                gh.format_number(t["confidence"]["low"]),
                gh.format_number(t["seconds_median"]),
            ]
        )
    return rows


def generate(out: Path, backlog: stories.Backlog, entries: Mapping[str, Any], root: Path) -> list[Path]:
    check_text = (root / CHECK).read_text(encoding="utf-8")
    facts = read_facts(entries["facts"], root)
    by_group = counts(backlog)
    check_counts(by_group, release_counts(check_text))
    pending = not_completed(backlog)
    check_entries(backlog, entries["stories"])
    written: list[Path] = []

    status_src = [stories.STORIES_PATH, CHECK]
    written.append(
        gh.write_table(
            out / "status-counts.tex",
            ["Final status", "Stories", "Points"],
            [
                [
                    name,
                    gh.format_number(by_group[name]),
                    gh.format_number(sum(s.points for s in backlog if group_of(s.status or "") == name)),
                ]
                for name, _ in GROUPS
            ],
            caption="Every story's final status, as the Sprint 6 release check gives it.",
            source=status_src,
            label="11:tab:status-counts",
            generator=GENERATOR,
            colspec="l r r",
        )
    )
    written.append(
        gh.write_table(
            out / "not-completed.tex",
            ["ID", "Story", "Owner", "Status", "Section"],
            [
                [
                    Raw(rf"\story{{{s.id}}}"),
                    s.title,
                    s.owner or "",
                    s.status or "",
                    Raw(rf"\ref{{11:sec:{s.id}}}"),
                ]
                for s in pending
            ],
            caption="The stories not completed, in backlog order.",
            source=status_src,
            label="11:tab:not-completed",
            generator=GENERATOR,
            colspec=r"l L{0.34\linewidth} L{0.2\linewidth} L{0.14\linewidth} r",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "requirements.tex",
            ["Requirement", "Stories not completed that trace to it"],
            requirement_rows(pending),
            caption="The requirements these stories trace to, by the stories' requirement links.",
            source=stories.STORIES_PATH,
            label="11:tab:requirements",
            generator=GENERATOR,
            colspec=r"l L{0.6\linewidth}",
        )
    )
    for entry in entries["stories"]:
        story = backlog.get(entry["id"])
        written.append(gh.write_text(out / f"story-{story.id}.tex", story_block(story, entry, facts)))

    written.append(
        gh.write_table(
            out / "open-items.tex",
            ["ID", "Failure", "Owner"],
            [[r[0], md_inline(r[1]), r[2]] for r in md_table(check_text, "| ID | Failure |")],
            caption="The release check's open items, quoted from its summary.",
            source=CHECK,
            label="11:tab:open-items",
            generator=GENERATOR,
            colspec=r"l L{0.62\linewidth} L{0.2\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "staging-steps.tex",
            ["Demo step", "Time", "What the shopper saw", "Result"],
            [[md_inline(c) for c in r] for r in md_table(check_text, "| Demo step |")],
            caption="The staging guest search, timed against the demo script, quoted from the release check.",
            source=CHECK,
            label="11:tab:staging-steps",
            generator=GENERATOR,
            colspec=r"L{0.2\linewidth} L{0.13\linewidth} L{0.45\linewidth} l",
            long=True,
        )
    )
    study = json.loads((root / STUDY).read_text(encoding="utf-8"))["study"]
    written.append(
        gh.write_table(
            out / "study.tex",
            ["Briefs", "Run", "Any ranked", "Found", "Priced", "Checked", "Unchecked", "Low", "Median s"],
            study_rows(study),
            caption=f"The {study['totals']['all']['briefs']}-brief study of {gh.format_date(study['dates'][0])}: "
            "products found, priced and ranked.",
            source=STUDY,
            label="11:tab:study",
            generator=GENERATOR,
            colspec="l r r r r r r r r",
            note="Seen and New: categories seen before, and new ones. Run: briefs that "
            "finished. Any ranked: briefs with at least one ranked product. Checked and "
            "Unchecked: products ranked with a checked price, and in the tier for unchecked prices. Low: ranked "
            "products with low confidence. Median s: the median time of a brief, in seconds.",
        )
    )
    written.append(
        gh.write_table(
            out / "carried.tex",
            ["Item", "What it was", "Where it ended", "Section"],
            [[c["id"], c["what"], c["ended"], Raw(rf"\ref{{{c['ref']}}}")] for c in entries["carried"]],
            caption="Sprint 5's failures and blocked items carried into Sprint 6, and where each ended.",
            source=[ENTRIES, "docs/reviews/sprint-5-check.md", CHECK],
            label="11:tab:carried",
            generator=GENERATOR,
            colspec=r"l L{0.36\linewidth} L{0.36\linewidth} r",
        )
    )
    uncertain = md_numbered(check_text, "### Uncertain points")
    written.append(
        gh.write_text(
            out / "uncertain.tex",
            f"% Generated by docs/submission/tools/{GENERATOR} from {CHECK}. Do not edit by hand; rebuild instead.\n"
            + "\\begin{enumerate}\n"
            + "".join(f"  \\item {md_inline(u)}\n" for u in uncertain)
            + "\\end{enumerate}\n",
        )
    )
    covered = [s for s in backlog if group_of(s.status or "") != "met"]
    rows: list[list[object]] = [
        [Raw(rf"\story{{{s.id}}} {gh.latex_escape(s.title)}"), s.status or "", Raw(rf"\ref{{11:sec:{s.id}}}")]
        for s in covered
    ]
    rows += [[x["item"], "", Raw(rf"\ref{{{x['ref']}}}")] for x in entries["coverage_extra"]]
    written.append(
        gh.write_table(
            out / "coverage.tex",
            ["Item", "Release check status", "Section"],
            rows,
            caption="Coverage of this document: every story not plainly met, and every other item in scope.",
            source=[stories.STORIES_PATH, CHECK, ENTRIES],
            label="11:tab:coverage",
            generator=GENERATOR,
            colspec=r"L{0.56\linewidth} L{0.26\linewidth} r",
            long=True,
        )
    )
    values: dict[str, object] = {f"11-{k}": Raw(v) for k, v in facts.items()}
    values.update(
        {
            "11-stories": len(backlog),
            "11-met": by_group["met"] + by_group["met, with a note"],
            "11-met-note": by_group["met, with a note"],
            "11-met-pr-only": sum(1 for s in backlog if "pull request only" in (s.status or "")),
            "11-met-changed": sum(1 for s in backlog if "changed by" in (s.status or "")),
            "11-partly": by_group["partly met"],
            "11-not-met": by_group["not met"],
            "11-cancelled": by_group["cancelled"],
            "11-unmet-criteria": unmet_criteria(backlog),
            "11-requirements": len(requirement_rows(pending)),
            "11-open-items": len(md_table(check_text, "| ID | Failure |")),
            "11-uncertain": len(uncertain),
            "11-carried": len(entries["carried"]),
        }
    )
    sources = sorted({stories.STORIES_PATH, CHECK, ENTRIES, *(str(s["file"]) for s in entries["facts"].values())})
    written.append(gh.write_values(out / "values.tex", values, source=sources, generator=GENERATOR))
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    parser.add_argument("--entries", type=Path, default=stories.repo_root() / ENTRIES, help="the entries file")
    args = parser.parse_args(argv)
    entries = gh.read_data(args.entries)
    for path in generate(args.out, stories.load(), entries, stories.repo_root()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
