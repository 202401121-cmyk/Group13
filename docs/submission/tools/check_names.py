"""The code-names check for the submission documents (DOC-00).

Every code name a document or diagram mentions must exist in the repository at the commit the document describes.

Where names come from:
- .tex files: every \\code{name} (comments after an unescaped % are skipped);
- .mmd files: every `%% names: a, b, c` comment line (Mermaid comments start with %%);
- names.txt files (beside the .mmd files of a folder): one name per line, # comments.

How a name is checked, at the commit (default: the tag sprint-6), never in docs/submission itself:
- `/api/search` (starts with /): the text is somewhere in the code (git grep, fixed string);
- `backend/app/decide/` or `stories.yaml` (has a / or a file extension): a file or folder of that path, or a file of
  that name;
- `app.decide.rubric` (dotted): a module file or package of that path (backend/app/decide/rubric.py), else every part
  is a word in the code;
- anything else, such as `LLMClient` or `build_rubric()`: a whole word in the code (git grep -w; () is dropped).

It also checks IDs: \\story{US-07} must be a story in backlog/stories.yaml at the commit, and \\decision{D-53} a row of
docs/submission/common/sources/decision-register.md or a word in the code at the commit. --no-ids skips that.

One file can name its own commit, for a chapter about an earlier sprint: a line `% names-commit: sprint-3` in a .tex
file, `%% names-commit: sprint-3` in a .mmd file or `# names-commit: sprint-3` in a names.txt. Its names are then
checked at that commit; every other file's at --commit.

Usage: python docs/submission/tools/check_names.py PATH [PATH ...] [--commit sprint-3]
Every miss is printed as file:line. Exit code 0 when all are found, 1 when any is missing, 2 for a usage error.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath

DEFAULT_COMMIT = "sprint-6"
REGISTER = "docs/submission/common/sources/decision-register.md"
EXCLUDE = ":(exclude)docs/submission"
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", "build"})

_CODE_RE = re.compile(r"\\code\{((?:[^{}]|\{[^{}]*\})*)\}")
_STORY_RE = re.compile(r"\\story\{([^{}]*)\}")
_DECISION_RE = re.compile(r"\\decision\{([^{}]*)\}")
_MMD_NAMES_RE = re.compile(r"^\s*%%\s*names:\s*(.*)$")
_COMMENT_RE = re.compile(r"(?<!\\)%.*$")
_EXT_RE = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_REGISTER_ROW_RE = re.compile(r"^\|\s*((?:D|P)-\d+[a-z]?)\s*\|", re.MULTILINE)
_COMMIT_RE = re.compile(r"^\s*(?:%{1,2}|#)\s*names-commit:\s*(\S+)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class Name:
    path: str
    line: int
    kind: str  # "code", "story" or "decision"
    text: str
    commit: str | None = None  # None: the run's --commit


def _unescape(text: str) -> str:
    """\\code{build\\_rubric} and \\code{build_rubric} name the same thing."""
    return re.sub(r"\\([_&%#$])", r"\1", text).strip()


def names_in_tex(path: Path) -> Iterator[Name]:
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = _COMMENT_RE.sub("", raw)
        for m in _CODE_RE.finditer(line):
            yield Name(str(path), n, "code", _unescape(m.group(1)))
        for m in _STORY_RE.finditer(line):
            yield Name(str(path), n, "story", m.group(1).strip())
        for m in _DECISION_RE.finditer(line):
            yield Name(str(path), n, "decision", m.group(1).strip())


def names_in_mmd(path: Path) -> Iterator[Name]:
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        m = _MMD_NAMES_RE.match(raw)
        if m:
            for part in re.split(r"[,\s]+", m.group(1)):
                if part:
                    yield Name(str(path), n, "code", part)


def names_in_list(path: Path) -> Iterator[Name]:
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if line:
            yield Name(str(path), n, "code", line)


def file_commit(path: Path) -> str | None:
    """The commit a file names for itself with a names-commit line, or None."""
    m = _COMMIT_RE.search(path.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def collect(paths: Iterable[str | Path]) -> list[Name]:
    """Every name in the given files and folders, each with its file's own commit when it names one."""
    out: list[Name] = []
    for p in map(Path, paths):
        if p.is_dir():
            files = [f for f in sorted(p.rglob("*")) if f.is_file() and not (SKIP_DIRS & set(f.relative_to(p).parts))]
        elif p.is_file():
            files = [p]
        else:
            raise FileNotFoundError(f"{p} does not exist")
        for f in files:
            if f.name == "names.txt":
                found = list(names_in_list(f))
            elif f.suffix == ".tex":
                found = list(names_in_tex(f))
            elif f.suffix == ".mmd":
                found = list(names_in_mmd(f))
            else:
                continue
            commit = file_commit(f)
            out += [Name(n.path, n.line, n.kind, n.text, commit) for n in found]
    return out


class Repo:
    """Looks names up in the repository at one commit, with git ls-tree and git grep."""

    def __init__(self, root: Path, commit: str) -> None:
        self.root = root
        self.commit = commit
        self._git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")

    def _git(self, *args: str, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, text=True, encoding="utf-8", check=False
        )
        if result.returncode not in ok:
            raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip() or 'failed'}")
        return result

    @property
    def files(self) -> frozenset[str]:
        return self._tree()

    @lru_cache(maxsize=1)  # noqa: B019 - one Repo per run, so the cache lives as long as the run
    def _tree(self) -> frozenset[str]:
        out = self._git("ls-tree", "-r", "--name-only", self.commit).stdout
        return frozenset(line for line in out.splitlines() if not line.startswith("docs/submission/"))

    @lru_cache(maxsize=1)  # noqa: B019 - as above
    def dirs(self) -> frozenset[str]:
        found: set[str] = set()
        for f in self.files:
            parts = PurePosixPath(f).parts
            for i in range(1, len(parts)):
                found.add("/".join(parts[:i]))
        return frozenset(found)

    @lru_cache(maxsize=4096)  # noqa: B019 - as above
    def grep(self, text: str, word: bool) -> bool:
        args = ["grep", "-q", "-I", "-F", "-e", text, self.commit, "--", ".", EXCLUDE]
        if word:
            args.insert(1, "-w")
        return self._git(*args, ok=(0, 1)).returncode == 0

    @lru_cache(maxsize=1)  # noqa: B019 - as above
    def stories(self) -> frozenset[str]:
        text = self._git("show", f"{self.commit}:backlog/stories.yaml").stdout
        return frozenset(re.findall(r"^\s*-\s*id:\s*(US-\d+)\s*$", text, re.MULTILINE))

    def path_exists(self, name: str) -> bool:
        p = name.removeprefix("./").strip("/")
        if p in self.files or p in self.dirs():
            return True
        if "/" not in p:
            return any(PurePosixPath(f).name == p for f in self.files)
        return any(f.endswith("/" + p) for f in self.files) or any(d.endswith("/" + p) for d in self.dirs())

    def module_exists(self, dotted: str) -> bool:
        rel = dotted.replace(".", "/")
        targets = (rel + ".py", rel + "/__init__.py", rel + ".ts", rel + ".tsx")
        return any(f == t or f.endswith("/" + t) for f in self.files for t in targets)

    def code_name_exists(self, name: str) -> bool:
        text = name.removesuffix("()").strip()
        if not text:
            return True
        if text.startswith("/"):
            return self.grep(text, word=False)
        if "/" in text:
            return self.path_exists(text)
        if _EXT_RE.search(text) and self.path_exists(text):
            return True
        if "." in text:
            if self.module_exists(text):
                return True
            return all(self.grep(part, word=True) for part in text.split(".") if part)
        return self.grep(text, word=True)


def register_ids(path: Path) -> tuple[frozenset[str], str]:
    """The decision IDs that are rows of the register, and the register's whole text."""
    if not path.is_file():
        return frozenset(), ""
    text = path.read_text(encoding="utf-8")
    return frozenset(_REGISTER_ROW_RE.findall(text)), text


def check(names: Sequence[Name], get_repo: Callable[[str | None], Repo], *, ids: bool, register: Path) -> list[str]:
    """Returns one message per name that is not found. get_repo gives the Repo for a name's commit (None: the
    run's default commit)."""
    misses: list[str] = []
    rows, register_text = register_ids(register) if ids else (frozenset(), "")
    for name in names:
        repo = get_repo(name.commit)
        if name.kind == "code":
            ok = repo.code_name_exists(name.text)
            what = "code name"
        elif not ids:
            continue
        elif name.kind == "story":
            ok = name.text in repo.stories()
            what = "story ID (backlog/stories.yaml)"
        else:
            ok = (
                name.text in rows
                or re.search(rf"\b{re.escape(name.text)}\b", register_text) is not None
                or repo.grep(name.text, word=True)
            )
            what = "decision ID"
        if not ok:
            misses.append(f"{name.path}:{name.line}: {what} '{name.text}' not found at {repo.commit}")
    return misses


def git_root(start: Path) -> Path:
    result = subprocess.run(
        ["git", "-C", str(start), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"{start} is not inside a git repository")
    return Path(result.stdout.strip())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checks that every code name in .tex and .mmd files exists.")
    parser.add_argument("paths", nargs="+", help=".tex, .mmd or names.txt files, or folders")
    parser.add_argument("--commit", default=DEFAULT_COMMIT, help="commit or tag to check against (default sprint-6)")
    parser.add_argument("--repo", type=Path, default=None, help="repository root (default: the one holding this file)")
    parser.add_argument("--no-ids", action="store_true", help="skip the \\story and \\decision ID checks")
    args = parser.parse_args(argv)
    try:
        root = args.repo if args.repo is not None else git_root(Path(__file__).resolve().parent)
        repos: dict[str, Repo] = {}

        def get_repo(commit: str | None) -> Repo:
            key = commit or args.commit
            if key not in repos:
                repos[key] = Repo(root, key)
            return repos[key]

        get_repo(None)
        names = collect(args.paths)
        misses = check(names, get_repo, ids=not args.no_ids, register=root / REGISTER)
    except (OSError, RuntimeError) as exc:
        print(f"check_names: {exc}", file=sys.stderr)
        return 2
    for miss in misses:
        print(miss)
    print(f"check_names: {len(names)} name(s) checked at {', '.join(repos)}, {len(misses)} not found")
    return 1 if misses else 0


if __name__ == "__main__":
    sys.exit(main())
