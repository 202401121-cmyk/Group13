"""Every check for one document, in one command (DOC-00).

    python docs/submission/tools/check_all.py <NN-name> [--commit sprint-6]

Runs, from the repository root:
1. build.py <NN-name>: generators, Mermaid, Tectonic; no LaTeX error, undefined reference or overfull box over 5pt;
2. check_names.py on the document's folder, against the commit (default sprint-6);
3. banned_words.py on the document's folder and its generators (tools/gen_<NN>_*.py and their tests);
4. codespell with docs/submission/tools/codespell.cfg on the same files.
It prints one line per check and the page count, and exits 1 when any check fails.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence

from build import REPO, SUBMISSION, TOOLS, Runner, base_env, run

_PAGES_RE = re.compile(r"\((\d+) pages,")


def doc_files(doc: str) -> list[str]:
    """The document's folder and its own generator files and tests, as paths from the repository root."""
    paths = [f"docs/submission/{doc}"]
    prefix = "00" if doc == "template" else doc.split("-", 1)[0]
    if prefix.isdigit():
        own = sorted(TOOLS.glob(f"gen_{prefix}_*.py")) + sorted((TOOLS / "tests").glob(f"test_gen_{prefix}_*.py"))
        paths += [p.relative_to(REPO).as_posix() for p in own]
    return paths


def steps(doc: str, commit: str) -> list[tuple[str, list[str]]]:
    py = sys.executable
    files = doc_files(doc)
    return [
        ("build", [py, str(TOOLS / "build.py"), doc]),
        ("check_names", [py, str(TOOLS / "check_names.py"), f"docs/submission/{doc}", "--commit", commit]),
        ("banned_words", [py, str(TOOLS / "banned_words.py"), *files]),
        ("spelling", [py, "-m", "codespell_lib", "--config", "docs/submission/tools/codespell.cfg", *files]),
    ]


def main(argv: Sequence[str] | None = None, runner: Runner = run) -> int:
    parser = argparse.ArgumentParser(description="Builds one document and runs every check on it.")
    parser.add_argument("doc", help="the document folder, e.g. 01-requirements")
    parser.add_argument("--commit", default="sprint-6", help="the commit or tag its code names are checked against")
    args = parser.parse_args(argv)
    if not (SUBMISSION / args.doc / "main.tex").is_file():
        print(f"check_all: no docs/submission/{args.doc}/main.tex", file=sys.stderr)
        return 2
    env = base_env()
    lines: list[str] = []
    failed = 0
    pages = "unknown"
    for name, cmd in steps(args.doc, args.commit):
        code, output = runner(cmd, REPO, env)
        print(f"===== {name} =====\n{output.rstrip()}")
        if name == "build":
            found = _PAGES_RE.search(output)
            pages = found.group(1) if found else pages
        failed += code != 0
        lines.append(f"{name:<13} {'PASS' if code == 0 else f'FAIL (exit {code})'}")
    print(f"===== summary: {args.doc} =====")
    print("\n".join(lines))
    print(f"pages         {pages}")
    print(f"check_all: {'all checks passed' if not failed else f'{failed} check(s) failed'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
