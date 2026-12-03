"""DOC-14: builds the source code package, ShopSense_source_<tag>.zip, and writes its manifest and its secret check.

The ZIP comes from `git archive` of the tagged commit, so it holds only files git tracks at that commit: no `.env`,
no caches, no node_modules and no build output can get in. The script then

1. lists every file of the tagged tree with its size (`git ls-tree -r -l`) and checks the ZIP holds exactly those
   files at those sizes;
2. checks that no path in it is one that must never ship (a `.env` file other than `.env.example`, a virtual
   environment, node_modules, a cache or build output);
3. reads every text file in the ZIP with banned_words.py's checks (AI tool names, email addresses, URLs with a
   password, key-shaped strings) and records each finding with its text masked.

It writes, into docs/submission/14-guide/generated/: source-manifest.csv (every file and its size), source-folders.tex
(files and bytes by top-level folder), source-scan.tex (the findings by kind) and source-values.tex (numbers for
sentences). The ZIP itself goes to --out (by default a folder under the system's temporary folder), which must be
outside the repository: it is never committed. With --record, it also writes a JSON record of this one build (the
ZIP's size and SHA-256, which depend on the machine's git), so CI's rebuild never changes a committed file.

Run: python docs/submission/tools/gen_14_source_zip.py --tag sprint-6 --out C:/mtv/docwork/14-guide
     [--record docs/submission/14-guide/source/zip-build.json]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import banned_words
import gen_helpers as gh
import stories

GENERATOR = "gen_14_source_zip.py"
DEFAULT_GENERATED = stories.repo_root() / "docs" / "submission" / "14-guide" / "generated"
# Where the ZIP goes when --out is not given: outside the repository, on any machine (build.py and CI).
DEFAULT_OUT = Path(tempfile.gettempdir()) / "shopsense-source"

# Paths that must never be in the package. A tracked file never matches these at sprint-6; the check proves it.
_FORBIDDEN = (
    ("a .env file", re.compile(r"(^|/)\.env(\.[A-Za-z0-9_-]+)?$")),
    ("node_modules", re.compile(r"(^|/)node_modules/")),
    ("a virtual environment", re.compile(r"(^|/)\.?venv/")),
    ("a Python cache", re.compile(r"(^|/)(__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache)/|\.pyc$")),
    ("the app's cache", re.compile(r"(^|/)\.cache/")),
    ("build output", re.compile(r"(^|/)(\.output|\.vercel|dist|coverage|playwright-report|test-results)/")),
)
_ALLOWED_ENV = re.compile(r"(^|/)\.env\.example$")
SECRET_KINDS = frozenset(kind for kind, _ in banned_words.SECRET_PATTERNS) - {"email address"}


@dataclass(frozen=True)
class Entry:
    path: str
    size: int


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True).stdout


def zip_name(tag: str) -> str:
    return f"ShopSense_source_{tag}"


def tree_entries(repo: Path, tag: str) -> list[Entry]:
    """Every file git tracks at the tag, with its size in bytes, sorted by path."""
    out = _git(repo, "ls-tree", "-r", "-l", "-z", tag).decode("utf-8")
    entries: list[Entry] = []
    for record in filter(None, out.split("\0")):
        meta, path = record.split("\t", 1)
        size = meta.split()[3]
        entries.append(Entry(path, int(size) if size.isdigit() else 0))
    return sorted(entries, key=lambda e: e.path)


def build_zip(repo: Path, tag: str, out_dir: Path) -> Path:
    """Writes out_dir/ShopSense_source_<tag>.zip with git archive. Refuses a folder inside the repository."""
    root = Path(_git(repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
    out = out_dir.resolve()
    if out == root or root in out.parents:
        raise ValueError(f"{out_dir} is inside the repository; write the ZIP outside it")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{zip_name(tag)}.zip"
    # No line-ending conversion, whatever the machine's settings: the files go in exactly as git holds them.
    as_stored = ("-c", "core.autocrlf=false", "-c", "core.eol=lf")
    _git(repo, *as_stored, "archive", "--format=zip", f"--prefix={zip_name(tag)}/", "-o", str(path), tag)
    return path


def zip_entries(path: Path, prefix: str) -> list[Entry]:
    """The files in the ZIP (folders left out), with the top folder taken off each path."""
    with zipfile.ZipFile(path) as z:
        files = [i for i in z.infolist() if not i.is_dir()]
    lead = prefix.rstrip("/") + "/"
    return sorted((Entry(i.filename.removeprefix(lead), i.file_size) for i in files), key=lambda e: e.path)


def compare(tree: Sequence[Entry], packed: Sequence[Entry]) -> list[str]:
    """Differences between the tagged tree and the ZIP, as sentences; empty when they match exactly."""
    a = {e.path: e.size for e in tree}
    b = {e.path: e.size for e in packed}
    problems = [f"missing from the ZIP: {p}" for p in sorted(a.keys() - b.keys())]
    problems += [f"in the ZIP but not tracked: {p}" for p in sorted(b.keys() - a.keys())]
    problems += [f"size differs: {p}" for p in sorted(a.keys() & b.keys()) if a[p] != b[p]]
    return problems


def forbidden(paths: Iterable[str]) -> list[tuple[str, str]]:
    """(path, why) for every path that must never be in the package."""
    found: list[tuple[str, str]] = []
    for p in paths:
        for why, pattern in _FORBIDDEN:
            if pattern.search(p) and not _ALLOWED_ENV.search(p):
                found.append((p, why))
                break
    return found


_TEST_PATH = re.compile(r"(^|/)(tests?|e2e|fixtures)/|\.(test|spec|coverage\.test)\.[jt]sx?$")
_LOCAL_DB = re.compile(r"@(localhost|127\.0\.0\.1)[:/]")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@(?P<domain>[A-Za-z0-9.-]+\.[A-Za-z]{2,})")
# Domains used only as placeholders: the reserved example domains, and email.com in Supabase's own commented template.
_PLACEHOLDER_DOMAINS = frozenset(
    {"example.com", "example.org", "example.net", "example.test", "example.invalid", "email.com"}
)
_PYTEST_ID = re.compile(r"\btests/\S+\.py::")
NEEDS_REVIEW = "needs review"


def _placeholder_domain(domain: str) -> bool:
    """example.com and the like, a reserved top-level domain (RFC 2606: .example, .test, .invalid), or email.com."""
    return domain in _PLACEHOLDER_DOMAINS or domain.rsplit(".", 1)[-1] in {"example", "test", "invalid"}


def classify(path: str, line: str, kind: str, found: str) -> str:
    """Why a finding is not a leak, in a few words, or NEEDS_REVIEW. Decided from the path and the line only."""
    if path == ".mailmap":
        return "a member's commit address in git's .mailmap"
    if kind == "URL with credentials" and _LOCAL_DB.search(line):
        return "a throwaway local test database"
    email = _EMAIL.fullmatch(found) if kind == "email address" else None
    if email and _placeholder_domain(email.group("domain").lower()):
        return "a placeholder address"
    if _PYTEST_ID.search(line):
        return "a test's name in a saved test log"
    if _TEST_PATH.search(path):
        return "a value in a test or a recorded test fixture"
    return NEEDS_REVIEW


@dataclass(frozen=True)
class Flagged:
    finding: banned_words.Finding
    why: str


@dataclass(frozen=True)
class ScanResult:
    text_files: int
    binary_files: int
    findings: list[Flagged]


def scan_zip(path: Path, prefix: str, hashes: frozenset[str], allow: frozenset[str]) -> ScanResult:
    """Runs banned_words' line check on every text file in the ZIP. A file with a NUL byte, or not UTF-8, is binary."""
    lead = prefix.rstrip("/") + "/"
    text = binary = 0
    findings: list[Flagged] = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            data = z.read(info)
            try:
                if b"\0" in data:
                    raise UnicodeDecodeError("utf-8", data, 0, 1, "NUL byte")
                body = data.decode("utf-8")
            except UnicodeDecodeError:
                binary += 1
                continue
            text += 1
            name = info.filename.removeprefix(lead)
            for n, line in enumerate(body.splitlines(), start=1):
                for kind, found in banned_words.check_line(line, hashes, allow):
                    hit = banned_words.Finding(name, n, kind, banned_words.mask(found))
                    findings.append(Flagged(hit, classify(name, line, kind, found)))
    return ScanResult(text, binary, findings)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest_csv(entries: Sequence[Entry]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["path", "size_bytes"])
    for e in entries:
        w.writerow([e.path, e.size])
    return buf.getvalue()


def folder_rows(entries: Sequence[Entry]) -> list[list[object]]:
    """Files and bytes by top-level folder; files at the root are one row, "(root files)"."""
    files: Counter[str] = Counter()
    size: Counter[str] = Counter()
    for e in entries:
        top = e.path.split("/", 1)[0] + "/" if "/" in e.path else "(root files)"
        files[top] += 1
        size[top] += e.size
    rows: list[list[object]] = []
    for top in sorted(files, key=lambda t: (t == "(root files)", t)):
        rows.append(
            [
                gh.Raw(rf"\src{{{top}}}") if top != "(root files)" else top,
                gh.format_number(files[top]),
                gh.format_number(size[top]),
            ]
        )
    rows.append(
        [gh.Raw(r"\textbf{Total}"), gh.format_number(sum(files.values())), gh.format_number(sum(size.values()))]
    )
    return rows


def scan_rows(scan: ScanResult) -> list[list[object]]:
    """One row per kind of finding and reason: how many, and in how many files."""
    groups: dict[tuple[str, str], list[banned_words.Finding]] = {}
    for f in scan.findings:
        groups.setdefault((f.finding.kind, f.why), []).append(f.finding)
    rows: list[list[object]] = []
    for kind, why in sorted(groups):
        items = groups[(kind, why)]
        rows.append([kind, why, gh.format_number(len(items)), gh.format_number(len({f.path for f in items}))])
    return rows


def finding_rows(scan: ScanResult) -> list[list[object]]:
    return [
        [gh.Raw(rf"\src{{{f.finding.path}}}"), gh.format_number(f.finding.line), f.finding.kind, f.why]
        for f in scan.findings
    ]


def generate(repo: Path, tag: str, out_dir: Path, generated: Path, record: Path | None = None) -> list[Path]:
    """Builds the ZIP; writes the manifest, tables and values. Raises when the ZIP is not exactly the tree."""
    tree = tree_entries(repo, tag)
    path = build_zip(repo, tag, out_dir)
    packed = zip_entries(path, zip_name(tag))
    problems = compare(tree, packed)
    if problems:
        raise ValueError("the ZIP does not match the tagged tree: " + "; ".join(problems[:5]))
    bad = forbidden(e.path for e in packed)
    scan = scan_zip(path, zip_name(tag), banned_words.load_hashes(), banned_words.load_allow())
    commit = _git(repo, "rev-parse", f"{tag}^{{commit}}").decode("utf-8").strip()
    src = [f"git ls-tree -r -l {tag}", f"{zip_name(tag)}.zip"]
    written = [gh.write_text(generated / "source-manifest.csv", manifest_csv(packed))]
    written.append(
        gh.write_table(
            generated / "source-folders.tex",
            ["Folder", "Files", "Bytes"],
            folder_rows(packed),
            caption=f"What the source package holds, by top-level folder (tag {tag}).",
            source=["docs/submission/14-guide/generated/source-manifest.csv"],
            label="14:tab:source-folders",
            generator=GENERATOR,
            colspec="l r r",
        )
    )
    review = [f for f in scan.findings if f.why == NEEDS_REVIEW]
    if review:
        raise ValueError(f"{len(review)} finding(s) need review, the first: {review[0].finding}")
    secret = [f for f in scan.findings if f.finding.kind in SECRET_KINDS]
    written.append(
        gh.write_table(
            generated / "source-scan.tex",
            ["Finding", "Why it is not a leak", "Count", "Files"],
            scan_rows(scan) or [["nothing found", "-", "0", "0"]],
            caption="What the secret check found in the source package, by kind and reason.",
            source=src,
            label="14:tab:source-scan",
            generator=GENERATOR,
            colspec="L{0.27\\linewidth} L{0.42\\linewidth} r r",
        )
    )
    written.append(
        gh.write_table(
            generated / "source-findings.tex",
            ["File", "Line", "Finding", "Why it is not a leak"],
            finding_rows(scan) or [["nothing found", "-", "-", "-"]],
            caption="Every finding of the secret check, by file and line. The matched text is not shown.",
            source=src,
            label="14:tab:source-findings",
            generator=GENERATOR,
            colspec="L{0.42\\linewidth} r L{0.17\\linewidth} L{0.26\\linewidth}",
            long=True,
        )
    )
    written.append(
        gh.write_values(
            generated / "source-values.tex",
            {
                "14-zip-name": f"{zip_name(tag)}.zip",
                "14-zip-tag": tag,
                "14-zip-commit": commit[:7],
                "14-zip-files": len(packed),
                "14-zip-bytes": sum(e.size for e in packed),
                "14-zip-folders": len({e.path.split("/", 1)[0] for e in packed if "/" in e.path}),
                "14-zip-forbidden": len(bad),
                "14-zip-text-files": scan.text_files,
                "14-zip-binary-files": scan.binary_files,
                "14-zip-findings": len(scan.findings),
                "14-zip-secret-findings": len(secret),
                "14-zip-email-findings": sum(1 for f in scan.findings if f.finding.kind == "email address"),
                "14-zip-name-findings": sum(1 for f in scan.findings if f.finding.kind == "AI tool name (D-10)"),
                "14-zip-review-findings": len(review),
            },
            source=src,
            generator=GENERATOR,
        )
    )
    if record is None:
        return written
    info = {
        "zip": path.name,
        "tag": tag,
        "commit": commit,
        "zip_bytes": path.stat().st_size,
        "zip_sha256": sha256(path),
        "git_version": _git(repo, "--version").decode("utf-8").strip(),
        "forbidden_paths": [{"path": p, "why": why} for p, why in bad],
    }
    record.parent.mkdir(parents=True, exist_ok=True)
    written.append(gh.write_text(record, json.dumps(info, indent=2) + "\n"))
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tag", default="sprint-6", help="the tag to package (default sprint-6)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the ZIP, outside the repository")
    parser.add_argument("--repo", type=Path, default=stories.repo_root(), help="the repository (default: this one)")
    parser.add_argument("--generated", type=Path, default=DEFAULT_GENERATED, help="folder for the generated files")
    parser.add_argument("--record", type=Path, help="also write a JSON record of this build here")
    args = parser.parse_args(argv)
    try:
        written = generate(args.repo, args.tag, args.out, args.generated, args.record)
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"gen_14_source_zip: {exc}", file=sys.stderr)
        return 1
    for p in written:
        print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
