"""DOC-15's generator: the final report's values, tables and timeline, the submission index and the combined glossary.

    python docs/submission/tools/gen_15_final_report.py             write generated/ and the timeline from source/
    python docs/submission/tools/gen_15_final_report.py --collect   first refresh source/ from git and the builds

`--collect` reads the merge commits between the sprint tags with git and the page count of every document from its own
build log (build each document first). Both are saved under 15-final-report/source/, so a normal run needs neither.
Results are taken from the other documents' generated values, so the report cannot disagree with them.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import stories
from build import parse_log
from gen_helpers import Raw, format_date, write_table, write_text, write_values

ROOT = Path(__file__).resolve().parents[3]
SUB = "docs/submission"
DOC = f"{SUB}/15-final-report"
GEN = "gen_15_final_report.py"
CHECK = "docs/reviews/sprint-6-check.md"
ROLES = f"{SUB}/common/sources/team-roles.md"
REGISTER = f"{SUB}/common/sources/decision-register.md"
GLOSSARY = f"{SUB}/common/glossary.tex"
ZIP_BUILD = f"{SUB}/14-guide/source/zip-build.json"
ZIP_MANIFEST = f"{SUB}/14-guide/generated/source-manifest.csv"
MERGES = f"{DOC}/source/merges.json"
PAGES = f"{DOC}/source/pages.json"
COMBINED_PDF = "ShopSense_Final_Submission.pdf"
SPRINTS = (1, 2, 3, 4, 5, 6)
CHECKED_UP_TO = 213

# Every document of the submission, in the order of the combined PDF. The final report comes first.
DOCUMENTS = (
    "15-final-report",
    "01-requirements",
    "02-sprint-1",
    "02-sprint-2",
    "02-sprint-3",
    "02-sprint-4",
    "02-sprint-5",
    "02-sprint-6",
    "03-system-design",
    "04-object-design",
    "05-design",
    "12-ui-ux",
    "06-unit-testing",
    "07-system-testing",
    "08-gui-testing",
    "09-mutation-testing",
    "10-nfr-testing",
    "13-ml",
    "11-not-completed",
    "14-guide",
)
# Git author names and the team's spellings (team-roles.md).
DISPLAY = {"Yash Patel": "Yashkumar Patel", "Harsh Kodavala": "Harshkumar Kodavala"}
# The same term under two names in two documents' glossary additions.
ALIASES = {"f1 score": "f1", "spearman's rank correlation": "spearman correlation"}

Git = Callable[[Sequence[str]], str]


def git(args: Sequence[str]) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def read(root: Path, path: str) -> str:
    return (root / path).read_text(encoding="utf-8")


# ---------------------------------------------------------------- collecting the saved sources


def collect_merges(run: Git) -> dict[str, list[dict[str, object]]]:
    """For each sprint, its merged pull requests: number, merge time in UTC and the authors of the commits it
    brought in (only needed past the last one the release check counted)."""
    out: dict[str, list[dict[str, object]]] = {}
    for n in SPRINTS:
        rng = f"sprint-{n}" if n == 1 else f"sprint-{n - 1}..sprint-{n}"
        rows: list[dict[str, object]] = []
        for line in run(["log", "--first-parent", "--merges", "--reverse", "--format=%H|%cI|%s", rng]).splitlines():
            sha, when, subject = line.split("|", 2)
            found = re.match(r"Merge pull request #(\d+) ", subject)
            if not found:
                continue
            pr = int(found[1])
            utc = datetime.fromisoformat(when).astimezone(UTC)
            row: dict[str, object] = {"pr": pr, "merged": utc.strftime("%Y-%m-%dT%H:%M:%SZ")}
            if pr > CHECKED_UP_TO:
                names = run(["log", "--no-merges", "--format=%an", f"{sha}^1..{sha}^2"]).split("\n")
                row["authors"] = sorted({a for a in names if a})
            rows.append(row)
        out[str(n)] = rows
    return out


def collect_pages(root: Path) -> dict[str, int]:
    """The page count of every document but this one, from its own build log."""
    pages: dict[str, int] = {}
    for doc in DOCUMENTS[1:]:
        count = parse_log(read(root, f"{SUB}/{doc}/build/main.log")).pages
        if count is None:
            raise ValueError(f"{doc}: no page count in its build log; build it first")
        pages[doc] = count
    return pages


# ---------------------------------------------------------------- reading the sources


def doc_values(root: Path, doc: str) -> dict[str, str]:
    """Every \\setval of a document's generated value files."""
    values: dict[str, str] = {}
    for path in sorted((root / SUB / doc / "generated").glob("*values*.tex")):
        for line in path.read_text(encoding="utf-8").splitlines():
            found = re.match(r"\\setval\{([^}]+)\}\{(.*)\}$", line)
            if found:
                values[found[1]] = found[2]
    return values


def md_rows(text: str, heading: str) -> list[list[str]]:
    """The rows of the first Markdown table after a heading, without its header and rule."""
    start = text.index(heading)
    rows: list[list[str]] = []
    for line in text[start:].splitlines()[1:]:
        if line.startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif rows:
            break
    return rows[2:]


def roles(root: Path) -> dict[str, str]:
    return {r[0]: r[1] for r in md_rows(read(root, ROLES), "# ShopSense team and roles")}


def merged_by_member(root: Path, merges: dict[str, list[dict[str, object]]]) -> dict[str, tuple[int, int]]:
    """Merged pull requests per member (whole project, Sprint 6): the release check's counts up to the pull request
    it stopped at, plus the later ones from git."""
    counts: dict[str, tuple[int, int]] = {}
    for row in md_rows(read(root, CHECK), "### The whole project"):
        if row[0].startswith("**"):
            continue
        counts[DISPLAY.get(row[0], row[0])] = (int(row[1]), int(row[2]))
    for row6 in merges["6"]:
        authors = row6.get("authors", [])
        assert isinstance(authors, list)
        for author in authors:
            name = DISPLAY.get(str(author), str(author))
            total, last = counts[name]
            counts[name] = (total + 1, last + 1)
    return counts


def decisions(root: Path) -> int:
    return len(set(re.findall(r"^\| (D-\d+) \|", read(root, REGISTER), re.MULTILINE)))


def title_and_author(root: Path, doc: str) -> tuple[str, str]:
    """The title and author of a document's own title page (the final report: its standalone wrapper)."""
    name = "report.tex" if doc == DOCUMENTS[0] else "main.tex"
    text = read(root, f"{SUB}/{doc}/{name}")
    found = re.search(r"\\sstitlepage\{([^{}]+)\}.*?\{([^{}\\]+)\}\s*\\tableofcontents", text, re.DOTALL)
    if not found:
        raise ValueError(f"{doc}: no title page found")
    return found[1], found[2]


# ---------------------------------------------------------------- the glossary of the combined PDF


def braced(text: str, start: int) -> tuple[str, int]:
    """The contents of the brace group starting at `start`, and the position after it."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start + 1 : i], i + 1
    raise ValueError("unbalanced braces in a glossary file")


def entries(text: str) -> list[tuple[str, str, str, str]]:
    """Every entry of a glossary file as (kind, key, term, definition)."""
    out: list[tuple[str, str, str, str]] = []
    for found in re.finditer(r"^\\(newacronym|newglossaryentry)(?:\[[^\]]*\])?(?=\{)", text, re.MULTILINE):
        key, at = braced(text, found.end())
        second, at = braced(text, text.index("{", at))
        if found[1] == "newacronym":
            long, _ = braced(text, text.index("{", at))
            out.append(("acronym", key, second, long))
            continue
        fields: dict[str, str] = {}
        for field in ("name", "description"):
            head = re.search(rf"\b{field}\s*=\s*", second)
            if not head:
                raise ValueError(f"glossary entry {key} has no {field}")
            if second[head.end()] == "{":
                fields[field], _ = braced(second, head.end())
            else:
                fields[field] = second[head.end() :].split(",", 1)[0]
        out.append(("entry", key, fields["name"], fields["description"]))
    return out


def squash(text: str) -> str:
    return " ".join(text.split()).rstrip(".").lower()


def term_of(name: str) -> str:
    return ALIASES.get(squash(name), squash(name))


def combined_glossary(root: Path) -> tuple[str, list[tuple[str, str, bool]]]:
    """The combined PDF's glossary additions: every document's entries, with one printed entry per term. A term the
    shared glossary or an earlier document already defines goes to a glossary that is not printed, so its \\gls still
    works. Returns the LaTeX and, per repeated term, (term, the documents that define it, whether they differ)."""
    seen: dict[str, list[tuple[str, str, str]]] = {}
    for _, key, name, definition in entries(read(root, GLOSSARY)):
        seen.setdefault(term_of(name), []).append(("shared glossary", key, squash(definition)))
    lines = [
        f"% Generated by docs/submission/tools/{GEN} from every glossary-additions.tex. Do not edit by hand.",
        r"\newignoredglossary{ssrepeat}",
    ]
    added: set[str] = set()
    for doc in DOCUMENTS:
        path = root / SUB / doc / "glossary-additions.tex"
        if not path.is_file():
            continue
        for kind, key, name, definition in entries(path.read_text(encoding="utf-8")):
            term = term_of(name)
            first = term not in seen
            seen.setdefault(term, []).append((doc, key, squash(definition)))
            option = "" if first else "type=ssrepeat"
            if kind == "acronym":
                optional = f"[{option}]" if option else ""
                lines.append(rf"\newacronym{optional}{{{key}}}{{{name}}}{{{definition}}}")
            else:
                prefix = f"{option}," if option else ""
                lines.append(rf"\newglossaryentry{{{key}}}{{{prefix}name={{{name}}},description={{{definition}}}}}")
            if not first:
                added.add(term)
    keep = "".join(rf"\glsadd{{{seen[t][0][1]}}}" for t in sorted(added))
    lines.append(rf"\newcommand{{\ssglsrepeats}}{{{keep}}}")
    repeated = [
        (term, ", ".join(w for w, _, _ in seen[term]), len({d for _, _, d in seen[term]}) > 1) for term in sorted(added)
    ]
    return "\n".join(lines) + "\n", repeated


# ---------------------------------------------------------------- tables


def day(stamp: object) -> date:
    return date.fromisoformat(str(stamp)[:10])


def timeline(merges: dict[str, list[dict[str, object]]]) -> str:
    lines = [
        f"%% Generated by docs/submission/tools/{GEN} from {MERGES}. Do not edit by hand.",
        "gantt",
        "    dateFormat YYYY-MM-DD",
        "    axisFormat %d %b",
        "    todayMarker off",
        "    section Merged work",
    ]
    for n in SPRINTS:
        rows = merges[str(n)]
        start, end = day(rows[0]["merged"]), day(rows[-1]["merged"]) + timedelta(days=1)
        lines.append(f"    Sprint {n}, {len(rows)} pull requests :s{n}, {start}, {end}")
    return "\n".join(lines) + "\n"


def story_ids(items: Sequence[stories.Story]) -> Raw:
    return Raw(", ".join(rf"\story{{{s.id}}}" for s in items) or "none")


def met(story: stories.Story) -> bool:
    return str(story.status).startswith("met")


def write_all(root: Path) -> None:
    out = root / DOC / "generated"
    backlog = list(stories.load(root=str(root)))
    merges: dict[str, list[dict[str, object]]] = json.loads(read(root, MERGES))
    pages: dict[str, int] = json.loads(read(root, PAGES))
    zip_build = json.loads(read(root, ZIP_BUILD))
    values = {d: doc_values(root, d) for d in DOCUMENTS[1:]}

    def v(doc: str, name: str) -> Raw:
        return Raw(values[doc][name])

    member_counts = merged_by_member(root, merges)
    team_roles = roles(root)
    team_rows: list[list[object]] = []
    for name, role in team_roles.items():
        own = [s for s in backlog if DISPLAY.get(str(s.lead_owner), str(s.lead_owner)) == name]
        total, last = member_counts[name]
        team_rows.append([name, role, total, last, sum(met(s) for s in own), story_ids(own)])
    write_table(
        out / "team.tex",
        ["Member", "Role", "PRs", "In S6", "Met", "Stories owned"],
        team_rows,
        caption="Each member's role, merged pull requests, and stories owned (with how many are met).",
        source=[ROLES, CHECK, MERGES, "backlog/stories.yaml"],
        label="15:tab:team",
        generator=GEN,
        colspec=r"L{0.17\linewidth}L{0.19\linewidth}rrrL{0.32\linewidth}",
        long=True,
    )

    sprint_rows: list[list[object]] = []
    for n in SPRINTS:
        rows = merges[str(n)]
        own = [s for s in backlog if s.sprint == n]
        sprint_rows.append(
            [
                Raw(str(n)),
                format_date(day(rows[0]["merged"])),
                format_date(day(rows[-1]["merged"])),
                len(rows),
                len(own),
                sum(s.points for s in own),
                sum(met(s) for s in own),
            ]
        )
    write_table(
        out / "sprints.tex",
        ["Sprint", "First merge", "Last merge", "PRs", "Stories", "Points", "Met"],
        sprint_rows,
        caption="The six sprints: merge dates (UTC) between the tags, and each sprint's backlog stories at the end.",
        source=[MERGES, "backlog/stories.yaml", CHECK],
        label="15:tab:sprints",
        generator=GEN,
        colspec="rllrrrr",
    )
    write_text(root / DOC / "diagrams" / "timeline.mmd", timeline(merges))

    t, n_, u = "07-system-testing", "10-nfr-testing", "06-unit-testing"
    g, m, s = "08-gui-testing", "09-mutation-testing", "11-not-completed"
    e, s6 = "13-ml", "02-sprint-6"
    status = Counter(str(x.status).split(" (")[0] for x in backlog)
    pr_only = sum("pull request only" in str(x.status) for x in backlog)
    results: list[list[object]] = [
        [
            "Stories",
            Raw(
                f"{status['met']} met ({pr_only} of them on pull request only), {status['partly met']} partly met, "
                f"{status['cancelled']} cancelled, of {len(backlog)}"
            ),
            Raw(r"\seedoc{11:sec:summary}{DOC-11}"),
        ],
        [
            "Acceptance criteria",
            Raw(
                f"{v(t, '07-result-pass')} pass, {v(t, '07-result-fail')} fail, {v(t, '07-result-blocked')} blocked, "
                f"{v(t, '07-result-unclear')} unclear, {v(t, '07-result-cancelled')} cancelled, "
                f"of {v(t, '07-criteria')}"
            ),
            Raw(r"\seedoc{07:sec:summary}{DOC-07}"),
        ],
        [
            "Non-functional requirements",
            Raw(
                f"{v(n_, '10-count-met')} met, {v(n_, '10-count-partly-met')} partly met, "
                f"{v(n_, '10-count-not-met')} not met, of {v(n_, '10-nfr-count')}"
            ),
            Raw(r"\seedoc{10:sec:summary}{DOC-10}"),
        ],
        [
            "Automated tests",
            Raw(
                f"backend {v(u, '06-backend-ci-tests')} run in CI ({v(u, '06-backend-ci-passed')} passed); frontend "
                f"{v(u, '06-fe-tests')}; machine learning {v(u, '06-ml-passed')} passed"
            ),
            Raw(r"\seedoc{06:sec:counts}{DOC-06}"),
        ],
        [
            "Coverage",
            Raw(
                f"backend and machine learning scripts {v(u, '06-gate-backend')} of lines and branches; frontend "
                f"functions {v(u, '06-fe-functions')}; citation service on Linux {v(u, '06-nli-linux')}"
            ),
            Raw(r"\seedoc{06:sec:coverage}{DOC-06}"),
        ],
        [
            "Mutation score",
            Raw(
                f"{v(m, '09-final-score')} of {v(m, '09-final-mutants')} mutants in the final run; lowest module in "
                f"the nightly run {v(m, '09-nightly-lowest-score')}; target {v(m, '09-target')}"
            ),
            Raw(r"\seedoc{09:sec:results}{DOC-09}"),
        ],
        [
            "End-to-end journeys",
            Raw(
                f"{v(g, '08-ci-passed')} of {v(g, '08-ci-tests')} passed in CI; {v(g, '08-axe-rows')} accessibility "
                f"rows with {v(g, '08-axe-fails')} violations"
            ),
            Raw(r"\seedoc{08:sec:journeys}{DOC-08}"),
        ],
        [
            "Speed (20 briefs)",
            Raw(
                f"interview turns within limit {v(n_, '10-speed-turns-within')} of {v(n_, '10-speed-turns')}; full "
                f"searches within limit {v(n_, '10-speed-searches-within')} of {v(n_, '10-speed-searches')}"
            ),
            Raw(r"\seedoc{10:sec:groups}{DOC-10}"),
        ],
        [
            "Staging demo search",
            Raw(f"nothing ranked after {v(s, '11-rc-staging-time')} (release check verdict: {v(s, '11-rc-verdict')})"),
            Raw(r"\seedoc{11:sec:open}{DOC-11}"),
        ],
    ]
    write_table(
        out / "results.tex",
        ["Area", "Final measured result", "Detail"],
        results,
        caption="The final measured numbers.",
        source=[f"{SUB}/{d}/generated" for d in (u, t, g, m, n_, s)],
        label="15:tab:results",
        generator=GEN,
        colspec=r"L{0.2\linewidth}L{0.5\linewidth}L{0.22\linewidth}",
        long=True,
    )

    nfr_rows = [
        [
            Raw(rf"\req{{{k}}}"),
            v(n_, f"10-cat-{k}"),
            v(n_, f"10-pri-{k}"),
            v(n_, f"10-verdict-{k}"),
        ]
        for k in (f"NFR-{i:02d}" for i in range(1, 18))
    ]
    write_table(
        out / "nfr.tex",
        ["NFR", "Category", "Priority", "Verdict"],
        nfr_rows,
        caption="The verdict on each non-functional requirement.",
        source=f"{SUB}/{n_}/generated/values.tex",
        label="15:tab:nfr",
        generator=GEN,
        long=True,
    )

    matcher = (
        f"own test pairs: F1 {v(s, '11-us15-f1')} against fuzzy matching's {v(s, '11-us15-fuzzy-f1')}; "
        f"{v(s, '11-us15-default')} matching stays the default"
    )
    ml_rows: list[list[object]] = [
        [Raw(r"\story{US-15}"), "Product matcher", Raw(matcher)],
        [Raw(r"\story{US-16}"), "Source trust", Raw(f"only {v(s, '11-us16-conflicts')} seeded conflicts entered")],
        [
            Raw(r"\story{US-04}"),
            "Interview planner",
            Raw(f"{v(s, '11-us04-fewer')} fewer questions (target {v(s, '11-us04-target')})"),
        ],
        [
            Raw(r"\story{US-19}"),
            "Ranking stability",
            Raw(f"close brief: median {v(s, '11-us19-median')}; tie-aware {v(s, '11-us19-untied')}"),
        ],
        [
            Raw(r"\story{US-22}"),
            "Citation check",
            Raw(f"caught {v(s, '11-us22-caught')}; wrongly rejected {v(s, '11-us22-rejected')}"),
        ],
        [
            Raw(r"\story{US-36}"),
            "Promotion risk score",
            Raw(f"held-out F1 {v(e, '13-p-model-f1')} against the rules' {v(e, '13-p-rules-f1')}"),
        ],
    ]
    for row in ml_rows:
        row.append(next(str(x.status) for x in backlog if rf"\story{{{x.id}}}" == row[0]))
    write_table(
        out / "ml.tex",
        ["Story", "Part", "Measured", "Story status"],
        ml_rows,
        caption="The machine learning parts, what was measured and each story's final status.",
        source=[f"{SUB}/{s}/generated/values.tex", f"{SUB}/{e}/generated/values-promo.tex", CHECK],
        label="15:tab:ml",
        generator=GEN,
        colspec=r"lL{0.2\linewidth}L{0.42\linewidth}L{0.18\linewidth}",
    )

    open_rows = [[Raw(rf"\story{{{x.id}}}"), x.title, str(x.status)] for x in backlog if not met(x)]
    write_table(
        out / "not-completed.tex",
        ["Story", "Title", "Final status"],
        open_rows,
        caption="The stories not completed.",
        source=["backlog/stories.yaml", CHECK],
        label="15:tab:not-completed",
        generator=GEN,
        colspec=r"lL{0.55\linewidth}L{0.24\linewidth}",
        long=True,
    )

    index_rows: list[list[object]] = [
        [Raw(rf"\src{{{COMBINED_PDF}}}"), "The combined submission: every document below", "all authors", "-"]
    ]
    for doc in DOCUMENTS:
        title, author = title_and_author(root, doc)
        count: object = pages.get(doc, "-")
        index_rows.append([Raw(rf"\src{{{doc}.pdf}}"), title, author, count])
    index_rows.append([Raw("-"), "Contribution document", "to be added later by the product owner", "-"])
    write_table(
        out / "index.tex",
        ["File", "Title", "Author", "Pages"],
        index_rows,
        caption="Every PDF of the submission, with the pages of its standalone build.",
        source=[f"{SUB}/<folder>/main.tex", PAGES],
        label="15:tab:index",
        generator=GEN,
        colspec=r"L{0.31\linewidth}L{0.4\linewidth}L{0.17\linewidth}r",
        long=True,
    )

    glossary, repeated = combined_glossary(root)
    write_text(out / "glossary-combined.tex", glossary)
    write_table(
        out / "repeated-terms.tex",
        ["Term", "Defined in", "Wording"],
        [[term, where, "differs" if differ else "same"] for term, where, differ in repeated],
        caption="Glossary terms defined in more than one place; the combined glossary prints the first.",
        source=[GLOSSARY, f"{SUB}/<folder>/glossary-additions.tex"],
        label="15:tab:terms",
        generator=GEN,
        colspec=r"L{0.26\linewidth}L{0.54\linewidth}l",
        long=True,
    )

    all_rows = [r for k in merges for r in merges[k]]
    write_values(
        out / "values.tex",
        {
            "15-stories": len(backlog),
            "15-points": sum(x.points for x in backlog),
            "15-met": status["met"],
            "15-pr-only": pr_only,
            "15-partly": status["partly met"],
            "15-cancelled": status["cancelled"],
            "15-members": len(team_roles),
            "15-prs": len(all_rows),
            "15-decisions": decisions(root),
            "15-first-merge": format_date(day(all_rows[0]["merged"])),
            "15-last-merge": format_date(day(all_rows[-1]["merged"])),
            "15-zip-name": zip_build["zip"],
            "15-zip-bytes": zip_build["zip_bytes"],
            "15-zip-sha-first": zip_build["zip_sha256"][:32],
            "15-zip-sha-second": zip_build["zip_sha256"][32:],
            "15-zip-files": v("14-guide", "14-zip-files"),
            "15-fr": v("01-requirements", "01-fr"),
            "15-nfr": v("01-requirements", "01-nfr"),
            "15-dr": v("01-requirements", "01-dr"),
            "15-use-cases": v("01-requirements", "01-use-cases"),
            "15-criteria": v(t, "07-criteria"),
            "15-pass": v(t, "07-result-pass"),
            "15-nfr-met": v(n_, "10-count-met"),
            "15-nfr-partly": v(n_, "10-count-partly-met"),
            "15-all-tests": v(u, "06-all-tests"),
            "15-mutation": v(m, "09-final-score"),
            "15-gate": v(u, "06-gate-backend"),
            "15-journeys": v(g, "08-ci-passed"),
            "15-sprint-6-ci": v(s6, "02-6-ci-jobs"),
            "15-verdict": v(s, "11-rc-verdict"),
            "15-staging-time": v(s, "11-rc-staging-time"),
            "15-stages": v("03-system-design", "03-stage-count"),
        },
        source=[MERGES, ZIP_BUILD, REGISTER, "backlog/stories.yaml", CHECK, f"{SUB}/<folder>/generated"],
        generator=GEN,
    )


def main(argv: Sequence[str] | None = None, root: Path = ROOT, run: Git = git) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--collect" in args:
        write_text(root / MERGES, json.dumps(collect_merges(run), indent=1) + "\n")
        write_text(root / PAGES, json.dumps(collect_pages(root), indent=1) + "\n")
    write_all(root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
