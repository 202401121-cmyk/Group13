"""The banned-words check for the submission documents (DOC-00, D-10).

It fails when a file holds:

1. an AI tool's, coding assistant's or chat model's name (the list in banned_words.txt, kept as SHA-256 hashes so the
   names are never written in the repository), matched as a whole word in any case. The app's own AI services
   (Groq, Gemini, Mistral, OpenRouter, Cerebras) and model ids such as openai/gpt-oss-120b are not on the list;
2. an email address;
3. a URL with a user name and password in it (scheme://user:<password>@host is fine: a placeholder, not a password);
4. a string that looks like a key: a known key prefix (sk-, gsk_, AIza, ghp_, hf_, a JSON web token and others), a
   private key block, or a long token after a key-ish label (api_key=..., token: ..., password=...).

Findings 2 to 4 can be false positives (a package written name@version is not one, but a sum labelled "token" is).
Two ways to accept one: put the exact string on its own line in banned_allow.txt, or end the line with a comment
holding `banned-words: allow`. Neither ever accepts a name from step 1.

Usage: python docs/submission/tools/banned_words.py PATH [PATH ...]   (files or folders)
Exit code 0 when nothing is found, 1 when something is, 2 for a usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST_FILE = HERE / "banned_words.txt"
ALLOW_FILE = HERE / "banned_allow.txt"
INLINE_ALLOW = "banned-words: allow"

TEXT_SUFFIXES = frozenset(
    {".tex", ".sty", ".cls", ".bib", ".mmd", ".md", ".txt", ".py", ".yaml", ".yml", ".json", ".csv", ".cfg", ".toml"}
)
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache", "build", ".mypy_cache", ".ruff_cache"})

_WORD_SPLIT = re.compile(r"[^A-Za-z0-9]+")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
# A password written as a placeholder, not a password: <password>, $VAR, ${VAR} or ****.
_PLACEHOLDER = re.compile(r"^(?:<[^<>]+>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\*+)$")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email address", re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")),
    ("URL with credentials", re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/:@]+:(?P<password>[^\s/@]+)@")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("key (sk-)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("key (gsk_)", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("key (AIza)", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("key (csk-)", re.compile(r"\bcsk-[A-Za-z0-9]{20,}")),
    ("key (fc-)", re.compile(r"\bfc-[0-9a-f]{24,}")),
    ("key (jina_)", re.compile(r"\bjina_[A-Za-z0-9]{20,}")),
    ("key (hf_)", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("key (GitHub token)", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("key (Slack token)", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("key (AWS)", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("key (Supabase)", re.compile(r"\bsb_(?:secret|publishable)_[A-Za-z0-9_-]{16,}")),
    ("key (JSON web token)", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}")),
    (
        "labelled token",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|access[_-]?key|auth[_-]?key)\b[\"']?\s*[:=]\s*[\"']?"
            r"(?P<value>[A-Za-z0-9_\-+/=.]{16,})"
        ),
    ),
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str
    shown: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}: {self.shown}"


def mask(text: str) -> str:
    """Shows only the start of a finding, so the check never prints a whole secret or a banned name."""
    keep = 1 if len(text) < 8 else 4
    return text[:keep] + "*" * min(len(text) - keep, 12)


def load_hashes(path: Path = LIST_FILE) -> frozenset[str]:
    """The banned names' SHA-256 hashes: one per line; blank lines and # comments are skipped."""
    hashes: set[str] = set()
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not _HEX64.match(line):
            raise ValueError(f"{path}:{n}: not a lower-case SHA-256 hash")
        hashes.add(line)
    return frozenset(hashes)


def load_allow(path: Path = ALLOW_FILE) -> frozenset[str]:
    """Exact strings accepted as false positives of the email, URL and key checks (one per line, # comments)."""
    if not path.is_file():
        return frozenset()
    lines = (raw.strip() for raw in path.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


def word_hash(word: str) -> str:
    return hashlib.sha256(word.lower().encode("utf-8")).hexdigest()


def _normalise(line: str) -> str:
    """Undoes LaTeX's escapes of _ & % # so an escaped key or address is still seen."""
    return re.sub(r"\\([_&%#$])", r"\1", line)


def check_line(line: str, hashes: frozenset[str], allow: frozenset[str]) -> Iterator[tuple[str, str]]:
    """Yields (kind, matched text) for every problem in one line of text."""
    for word in _WORD_SPLIT.split(line):
        if word and word_hash(word) in hashes:
            yield "AI tool name (D-10)", word
    if INLINE_ALLOW in line:
        return
    text = _normalise(line)
    for kind, pattern in SECRET_PATTERNS:
        for m in pattern.finditer(text):
            found = m.group("value") if "value" in pattern.groupindex else m.group(0)
            if found in allow or m.group(0) in allow:
                continue
            if "password" in pattern.groupindex and _PLACEHOLDER.match(m.group("password")):
                continue
            if kind == "labelled token" and not (re.search(r"[A-Za-z]", found) and re.search(r"\d", found)):
                continue
            yield kind, found


def iter_files(paths: Iterable[str | Path]) -> Iterator[Path]:
    """Every text file under the given paths, skipping build output, caches and node_modules."""
    for p in map(Path, paths):
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in TEXT_SUFFIXES and not (SKIP_DIRS & set(f.relative_to(p).parts)):
                    yield f
        else:
            raise FileNotFoundError(f"{p} does not exist")


def check_files(paths: Iterable[str | Path], hashes: frozenset[str], allow: frozenset[str]) -> list[Finding]:
    findings: list[Finding] = []
    for f in iter_files(paths):
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            findings.append(Finding(str(f), 0, "not UTF-8 text", "-"))
            continue
        for n, line in enumerate(text.splitlines(), start=1):
            for kind, found in check_line(line, hashes, allow):
                findings.append(Finding(str(f), n, kind, mask(found)))
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fails on AI tool names, emails, credential URLs and keys.")
    parser.add_argument("paths", nargs="+", help="files or folders to check")
    parser.add_argument("--list", type=Path, default=LIST_FILE, help="the hashed name list")
    parser.add_argument("--allow", type=Path, default=ALLOW_FILE, help="the false-positive allow-list")
    args = parser.parse_args(argv)
    try:
        hashes = load_hashes(args.list)
        allow = load_allow(args.allow)
        findings = check_files(args.paths, hashes, allow)
    except (OSError, ValueError) as exc:
        print(f"banned_words: {exc}", file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    print(f"banned_words: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":  # pragma: no cover - the command-line entry; main() is tested directly
    sys.exit(main())
