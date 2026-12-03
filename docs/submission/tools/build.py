"""The one-command build for the submission documents (DOC-00).

    python docs/submission/tools/build.py <NN-name>            one document, e.g. 01-requirements or template
    python docs/submission/tools/build.py --all                every document that has a main.tex
    python docs/submission/tools/build.py --list               the documents it can build
    python docs/submission/tools/build.py 15-final-report --pdf-name ShopSense_Final_Submission.pdf

For each document it:
1. runs the generators listed in <doc>/generators.txt (scripts in docs/submission/tools/, from the repository root);
2. renders every .mmd file under the document to a PDF beside it, with the pinned Mermaid CLI;
3. builds main.tex with Tectonic into <doc>/build/ and copies the PDF to docs/submission/build/<doc>.pdf;
4. fails on any LaTeX error, undefined reference or citation, label defined twice, or overfull box over 5pt.

A combined document (DOC-15) includes other documents' bodies with \\includedoc{01-requirements}{...}; steps 1 and 2
run for every document it includes first. Tectonic is found through the TECTONIC variable, else on PATH. The Mermaid
CLI is docs/submission/tools/mermaid/node_modules/.bin/mmdc (run `npm ci` there); Node comes from PATH, or from the
NODE_DIR variable when Node is not on PATH. Works on Windows and Linux.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SUBMISSION = TOOLS.parent
COMMON = SUBMISSION / "common"
REPO = SUBMISSION.parent.parent
MERMAID = TOOLS / "mermaid"
OUT = SUBMISSION / "build"
MAX_OVERFULL_PT = 5.0
NOT_DOCS = frozenset({"common", "tools", "build"})

Runner = Callable[[Sequence[str], Path, dict[str, str]], tuple[int, str]]

_INCLUDE_RE = re.compile(r"^[^%]*\\includedoc\{([^{}]+)\}", re.MULTILINE)
_OVERFULL_RE = re.compile(r"^Overfull \\[hv]box \((\d+(?:\.\d+)?)pt too (?:wide|high)\)(.*)$", re.MULTILINE)
_UNDEFINED_RES = (
    re.compile(r"LaTeX Warning: (?:Reference|Citation) `([^']*)' on page \S+ undefined"),
    re.compile(r"Package natbib Warning: Citation `([^']*)' on page \S+ undefined"),
)
_UNDEFINED_SUMMARY = "There were undefined references"
_MULTIPLY_RE = re.compile(r"LaTeX Warning: Label `([^']*)' multiply defined")
_PAGES_RE = re.compile(r"Output written on \S+ \((\d+) pages?")


class BuildError(Exception):
    """A missing tool or file that stops the build before it starts."""


@dataclass
class LogReport:
    errors: list[str] = field(default_factory=list)
    undefined: list[str] = field(default_factory=list)
    multiply_defined: list[str] = field(default_factory=list)
    overfull: list[str] = field(default_factory=list)
    pages: int | None = None

    @property
    def ok(self) -> bool:
        return not (self.errors or self.undefined or self.multiply_defined or self.overfull)


@dataclass
class Result:
    doc: str
    problems: list[str] = field(default_factory=list)
    pages: int | None = None
    pdf: Path | None = None
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.problems


def run(cmd: Sequence[str], cwd: Path, env: dict[str, str]) -> tuple[int, str]:
    """Runs a command and returns its exit code and its output (stdout and stderr together)."""
    proc = subprocess.run(
        list(cmd), cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def parse_log(text: str, max_overfull: float = MAX_OVERFULL_PT) -> LogReport:
    """Reads a LaTeX log: errors (lines starting with !), undefined references and citations, labels defined twice,
    overfull boxes over the limit, and the page count."""
    report = LogReport()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("! "):
            context = next((ln.strip() for ln in lines[i + 1 : i + 6] if ln.startswith("l.")), "")
            report.errors.append(f"{line[2:].strip()} {context}".strip())
    for pattern in _UNDEFINED_RES:
        report.undefined += [f"undefined: {m.group(1)}" for m in pattern.finditer(text)]
    if _UNDEFINED_SUMMARY in text and not report.undefined:
        report.undefined.append("undefined references (see the log)")
    report.multiply_defined = [f"label defined twice: {m.group(1)}" for m in _MULTIPLY_RE.finditer(text)]
    for m in _OVERFULL_RE.finditer(text):
        size = float(m.group(1))
        if size > max_overfull:
            report.overfull.append(f"overfull box {size}pt{m.group(2).rstrip()}")
    pages = _PAGES_RE.search(text)
    report.pages = int(pages.group(1)) if pages else None
    return report


def list_docs(root: Path | None = None) -> list[str]:
    """Every folder under docs/submission with a main.tex, in name order."""
    root = SUBMISSION if root is None else root
    return sorted(
        p.name for p in root.iterdir() if p.is_dir() and p.name not in NOT_DOCS and (p / "main.tex").is_file()
    )


def included_docs(doc_dir: Path) -> list[str]:
    """The documents a combined main.tex includes with \\includedoc{...}, in order."""
    return _INCLUDE_RE.findall((doc_dir / "main.tex").read_text(encoding="utf-8"))


def base_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    node_dir = env.get("NODE_DIR")
    if node_dir:
        env["PATH"] = node_dir + os.pathsep + env.get("PATH", "")
    return env


def find_tectonic(env: dict[str, str]) -> str:
    exe = env.get("TECTONIC") or shutil.which("tectonic", path=env.get("PATH"))
    if not exe:
        raise BuildError("Tectonic not found: set TECTONIC to its path or put it on PATH (see the README)")
    return exe


def mmdc_command(windows: bool | None = None, mermaid: Path | None = None) -> list[str]:
    """The Mermaid CLI from the pinned local install; on Windows through its .cmd shim, run by cmd."""
    windows = os.name == "nt" if windows is None else windows
    mermaid = MERMAID if mermaid is None else mermaid
    shim = mermaid / "node_modules" / ".bin" / ("mmdc.cmd" if windows else "mmdc")
    if not shim.is_file():
        raise BuildError(f"Mermaid CLI not found at {shim}: run `npm ci` in {mermaid}")
    return ["cmd", "/d", "/c", str(shim)] if windows else [str(shim)]


def run_generators(doc_dir: Path, runner: Runner, env: dict[str, str]) -> list[str]:
    """Runs each line of generators.txt (a script in tools/ and its arguments) from the repository root."""
    listing = doc_dir / "generators.txt"
    if not listing.is_file():
        return []
    problems: list[str] = []
    for n, raw in enumerate(listing.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        script, *args = shlex.split(line)
        path = TOOLS / script
        if not path.is_file():
            problems.append(f"{listing.name}:{n}: no generator {script} in docs/submission/tools/")
            continue
        code, output = runner([sys.executable, str(path), *args], REPO, env)
        if code != 0:
            problems.append(f"generator {script} failed ({code}): {output.strip()[-500:]}")
    return problems


def render_mermaid(doc_dir: Path, runner: Runner, env: dict[str, str], *, force: bool = False) -> list[str]:
    """Renders every .mmd under the document (not under build/) to a PDF beside it, when the PDF is missing or older."""
    sources = [p for p in sorted(doc_dir.rglob("*.mmd")) if "build" not in p.relative_to(doc_dir).parts]
    if not sources:
        return []
    config = MERMAID / "mermaid-config.json"
    puppeteer = MERMAID / "puppeteer-config.json"
    newest_config = max(config.stat().st_mtime, puppeteer.stat().st_mtime)
    cmd = mmdc_command()
    problems: list[str] = []
    for src in sources:
        pdf = src.with_suffix(".pdf")
        if not force and pdf.is_file() and pdf.stat().st_mtime >= max(src.stat().st_mtime, newest_config):
            continue
        # Mermaid CLI 12 fits the PDF page to the diagram by default (the old --pdfFit flag is gone).
        args = ["-i", str(src), "-o", str(pdf), "-c", str(config), "-p", str(puppeteer), "-q"]
        code, output = runner([*cmd, *args], MERMAID, env)
        if code != 0 or not pdf.is_file():
            problems.append(f"Mermaid failed on {src.relative_to(SUBMISSION).as_posix()}: {output.strip()[-500:]}")
    return problems


def compile_tex(doc_dir: Path, runner: Runner, env: dict[str, str]) -> tuple[LogReport, Path]:
    """Builds main.tex with Tectonic into <doc>/build/ (common/ is on its search path) and reads the log."""
    build_dir = doc_dir / "build"
    build_dir.mkdir(exist_ok=True)
    cmd = [find_tectonic(env), "--keep-logs", "--outdir", "build", "-Z", f"search-path={COMMON}", "main.tex"]
    code, output = runner(cmd, doc_dir, env)
    log = build_dir / "main.log"
    report = parse_log(log.read_text(encoding="utf-8", errors="replace") if log.is_file() else "")
    if code != 0 and not report.errors:
        report.errors.append(f"Tectonic exited with {code}: {output.strip()[-800:]}")
    return report, build_dir / "main.pdf"


def build_doc(
    doc: str,
    runner: Runner = run,
    *,
    mermaid: bool = True,
    generators: bool = True,
    tex: bool = True,
    force: bool = False,
    pdf_name: str | None = None,
) -> Result:
    """Builds one document (and prepares every document it includes). Never raises for a LaTeX problem: each one is
    in the result's problems."""
    started = time.monotonic()
    result = Result(doc)
    doc_dir = SUBMISSION / doc
    if not (doc_dir / "main.tex").is_file():
        result.problems.append(f"no {doc}/main.tex under docs/submission/")
        return result
    env = base_env()
    try:
        for part in [*included_docs(doc_dir), doc]:
            part_dir = SUBMISSION / part
            if not part_dir.is_dir():
                result.problems.append(f"{doc} includes {part}, which does not exist")
                continue
            if generators:
                result.problems += run_generators(part_dir, runner, env)
            if mermaid:
                result.problems += render_mermaid(part_dir, runner, env, force=force)
        if tex and not result.problems:
            report, pdf = compile_tex(doc_dir, runner, env)
            result.problems += report.errors + report.undefined + report.multiply_defined + report.overfull
            result.pages = report.pages
            if pdf.is_file():
                OUT.mkdir(exist_ok=True)
                result.pdf = Path(shutil.copyfile(pdf, OUT / f"{doc}.pdf"))
                if pdf_name:
                    shutil.copyfile(pdf, SUBMISSION / pdf_name)
            elif not result.problems:
                result.problems.append("Tectonic wrote no PDF")
    except BuildError as exc:
        result.problems.append(str(exc))
    result.seconds = time.monotonic() - started
    return result


def summary(result: Result) -> str:
    pages = f"{result.pages} pages" if result.pages is not None else "no page count"
    head = f"{result.doc}: {'OK' if result.ok else 'FAILED'} ({pages}, {result.seconds:.0f} s)"
    return "\n".join([head, *(f"  - {p}" for p in result.problems)])


def main(argv: Sequence[str] | None = None, runner: Runner = run) -> int:
    parser = argparse.ArgumentParser(description="Builds the submission documents with Tectonic.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("doc", nargs="?", help="the document folder, e.g. 01-requirements or template")
    target.add_argument("--all", action="store_true", help="build every document that has a main.tex")
    target.add_argument("--list", action="store_true", help="list the documents")
    parser.add_argument("--no-mermaid", action="store_true", help="skip rendering the .mmd files")
    parser.add_argument("--no-generators", action="store_true", help="skip the generators")
    parser.add_argument("--no-tex", action="store_true", help="only run the generators and Mermaid")
    parser.add_argument("--force", action="store_true", help="render every diagram again, even when up to date")
    parser.add_argument("--pdf-name", help="also copy the PDF to docs/submission/<this name> (one document only)")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(list_docs()))
        return 0
    docs = list_docs() if args.all else [args.doc]
    results = [
        build_doc(
            d,
            runner,
            mermaid=not args.no_mermaid,
            generators=not args.no_generators,
            tex=not args.no_tex,
            force=args.force,
            pdf_name=None if args.all else args.pdf_name,
        )
        for d in docs
    ]
    for r in results:
        print(summary(r))
    failed = [r.doc for r in results if not r.ok]
    print(
        f"build: {len(results) - len(failed)} of {len(results)} built"
        + (f"; failed: {', '.join(failed)}" if failed else "")
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
