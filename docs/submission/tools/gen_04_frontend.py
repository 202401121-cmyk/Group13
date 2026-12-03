"""The object design's frontend tables (DOC-04): what each frontend/src/lib module exports, with its TypeScript types.

Reads the TypeScript files under frontend/src/lib/ (test files left out) and lists every `export`: functions with
their parameters and return types, classes, interfaces, types and constants. A small scanner reads the text; it does
not run TypeScript. Writes, in the document's folder:

- generated/frontend-<group>.tex: one table per group of lib modules (API client, adapters, streaming, ...);
- generated/frontend-files.tex: every non-test file in frontend/src/lib, its export count and its group;
- generated/frontend-values.tex: counts for sentences.

Run: python docs/submission/tools/gen_04_frontend.py [--out DIR]
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import gen_helpers as gh
import stories
from gen_04_contracts import breakable, code, widths

GENERATOR = "gen_04_frontend.py"
LIB = "frontend/src/lib"
DOC = "docs/submission/04-object-design"

# (key, title, files under frontend/src/lib). A file in no group is still listed in frontend-files.tex.
GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("client", "API client and contract checks", ("api/client.ts", "api/schemas.ts", "config.ts")),
    (
        "adapters",
        "Live adapters",
        (
            "request/liveAdapter.ts",
            "interview/liveAdapter.ts",
            "results/liveAdapter.ts",
            "account/liveAdapter.ts",
            "share/liveAdapter.ts",
        ),
    ),
    (
        "services",
        "Service choice (mock or live)",
        (
            "request/service.ts",
            "interview/service.ts",
            "results/service.ts",
            "account/service.ts",
            "share/service.ts",
            "auth/service.ts",
        ),
    ),
    ("streaming", "Streaming and progress", ("results/fetchStream.ts", "results/progress.ts", "results/searchWait.ts")),
    ("rerank", "Re-rank", ("results/rerank.ts", "results/score.ts")),
    ("refilter", "Re-filter", ("results/refilter.ts",)),
    ("export", "Export", ("results/csv.ts",)),
    ("share", "Share", ("share/types.ts", "share/mockService.ts")),
    (
        "auth",
        "Sign-in",
        ("auth/types.ts", "auth/liveService.ts", "auth/mockService.ts", "auth/shared.ts", "auth/sessionReset.ts"),
    ),
    ("session", "Session", ("session/store.ts",)),
)
_START = re.compile(
    r"^export\s+(?:declare\s+)?(?:default\s+)?(?P<async>async\s+)?"
    r"(?P<kind>function\*?|class|interface|type|const|let|enum|abstract\s+class)\s+(?P<name>[A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_OPEN = {"(": ")", "[": "]", "{": "}", "<": ">"}


@dataclass(frozen=True)
class Export:
    name: str
    kind: str
    signature: str
    line: int


def is_test(path: Path) -> bool:
    return ".test." in path.name or ".spec." in path.name


def balanced(text: str, start: int) -> int:
    """The index just after the bracket group that opens at text[start] ((, [, { or <), skipping => arrows."""
    stack: list[str] = []
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "=" and text[i + 1 : i + 2] == ">":
            i += 2
            continue
        if ch in _OPEN:
            stack.append(_OPEN[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
            if not stack:
                return i + 1
        i += 1
    return len(text)


def return_type(text: str, i: int) -> str:
    """A function's return type after its parameter list (text[i:] starts after the `)`), or "" when none."""
    rest = text[i:]
    m = re.match(r"\s*:\s*", rest)
    if not m:
        return ""
    j = i + m.end()
    k = j
    while k < len(text) and text[k] != ";" and not (text[k] == "{" and text[j:k].strip()):
        k = balanced(text, k) if text[k] in _OPEN else k + 1
    return " ".join(text[j:k].split())


def exports_of(text: str) -> Iterator[Export]:
    for m in _START.finditer(text):
        kind = m.group("kind").replace("abstract ", "")
        name = m.group("name")
        line = text.count("\n", 0, m.start()) + 1
        signature = ""
        if kind.startswith("function"):
            i = m.end()
            if i < len(text) and text[i] == "<":
                i = balanced(text, i)
            open_at = text.index("(", i)
            close = balanced(text, open_at)
            params = " ".join(text[open_at:close].split()).replace("( ", "(").replace(", )", ")").replace(",)", ")")
            ret = return_type(text, close)
            generics = " ".join(text[m.end() : open_at].split())
            signature = generics + params + (": " + ret if ret else "")
            kind = "function"
        elif kind in ("const", "let"):
            ann = re.match(r"\s*:\s*([^=]+?)\s*=", text[m.end() :])
            signature = ": " + " ".join(ann.group(1).split()) if ann else ""
            kind = "constant"
        yield Export(name, kind, signature, line)


def all_files(lib: Path) -> list[Path]:
    return sorted(p for p in lib.rglob("*.ts*") if p.suffix in (".ts", ".tsx") and not is_test(p))


def group_rows(lib: Path, files: Sequence[str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for rel in files:
        path = lib / rel
        if not path.is_file():
            rows.append([gh.Raw(rf"\src{{{rel}}}"), "", "missing at this commit", ""])
            continue
        for i, e in enumerate(exports_of(path.read_text(encoding="utf-8"))):
            rows.append(
                [
                    gh.Raw(rf"\src{{{rel}}}") if i == 0 else "",
                    code(e.name),
                    e.kind,
                    breakable(e.signature) if e.signature else "",
                ]
            )
    return rows


def generate(root: Path, out: Path) -> list[Path]:
    lib = root / LIB
    files = all_files(lib)
    grouped = {f: key for key, _, fs in GROUPS for f in fs}
    written: list[Path] = []
    for key, title, members in GROUPS:
        written.append(
            gh.write_table(
                out / "generated" / f"frontend-{key}.tex",
                ["File", "Export", "Kind", "Parameters and type"],
                group_rows(lib, members),
                caption=f"Frontend: {title.lower()}, every export.",
                source=f"{LIB}/",
                label=f"04:tab:frontend-{key}",
                generator=GENERATOR,
                colspec=widths(r"L{0.2\linewidth} L{0.2\linewidth} L{0.09\linewidth} L{0.43\linewidth}"),
                long=True,
            )
        )
    titles = {key: title for key, title, _ in GROUPS}
    file_rows: list[list[object]] = []
    total = 0
    for p in files:
        rel = p.relative_to(lib).as_posix()
        count = sum(1 for _ in exports_of(p.read_text(encoding="utf-8")))
        total += count
        group = grouped.get(rel)
        file_rows.append(
            [
                gh.Raw(rf"\src{{{rel}}}"),
                gh.format_number(count),
                gh.Raw(rf"{titles[group]} (Table~\ref{{04:tab:frontend-{group}}})") if group else "not detailed here",
            ]
        )
    written.append(
        gh.write_table(
            out / "generated" / "frontend-files.tex",
            ["File in frontend/src/lib", "Exports", "Detailed in"],
            file_rows,
            caption="Every frontend/src/lib file (tests left out), how many names it exports, and its table here.",
            source=f"{LIB}/",
            label="04:tab:frontend-files",
            generator=GENERATOR,
            colspec=widths(r"L{0.36\linewidth} r L{0.45\linewidth}"),
            long=True,
        )
    )
    written.append(
        gh.write_values(
            out / "generated" / "frontend-values.tex",
            {
                "04-fe-file-count": len(files),
                "04-fe-export-count": total,
                "04-fe-detailed-count": sum(1 for p in files if p.relative_to(lib).as_posix() in grouped),
            },
            source=f"{LIB}/",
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
