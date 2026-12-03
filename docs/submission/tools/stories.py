"""The product backlog, loaded once for every document (DOC-00).

Two sources, both in the repository:

- `backlog/stories.yaml`: each story's ID, title, requirement links, EPIC, priority, points, sprint, tier, role, goal,
  benefit and acceptance criteria. It has no owner or status field. The EPIC names come from its header comment.
- `docs/reviews/sprint-6-check.md`, section 5 ("Story status"): a table of ID, story, owner, status and evidence. This
  is the final status of every story and the owner the release check names (git spellings, for example "Yash Patel").

Read the working tree (the default) or any commit or tag (`commit="sprint-3"`, read with `git show`). The status table
exists from sprint-6 on; at an earlier commit `owner` and `status` are None.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml

STORIES_PATH = "backlog/stories.yaml"
STATUS_PATH = "docs/reviews/sprint-6-check.md"
STATUS_HEADING = "## 5. Story status"

_EPIC_RE = re.compile(r"(\d+)\s+(.+?)\s*(?:·|$)")


def repo_root() -> Path:
    """The repository's top folder: four levels above this file (docs/submission/tools/stories.py)."""
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class StoryStatus:
    """One row of the release check's status table."""

    id: str
    title: str
    owner: str
    status: str
    evidence: str


@dataclass(frozen=True)
class Story:
    """One story from backlog/stories.yaml, with its owner and final status from the release check when known."""

    id: str
    title: str
    req: tuple[str, ...]
    epic: int
    priority: str
    points: int
    sprint: int
    tier: str
    role: str
    goal: str
    benefit: str
    criteria: tuple[str, ...]
    ml: bool = False
    owner: str | None = None
    status: str | None = None
    evidence: str | None = None

    @property
    def front(self) -> str:
        """The story's front, in the words the repository uses (scripts/create_github_issues.py)."""
        return f"As a {self.role}, I want {self.goal}, so that {self.benefit}."

    @property
    def lead_owner(self) -> str | None:
        """The owner without a "(with ...)" note: "Om Pandya (with Rushiraj Navar)" gives "Om Pandya"."""
        return None if self.owner is None else self.owner.split(" (with ")[0]

    @property
    def number(self) -> int:
        """The number in the ID, for sorting: US-07 gives 7."""
        return int(self.id.split("-")[1])


@dataclass(frozen=True)
class Backlog:
    """Every story, in the order of backlog/stories.yaml, and the EPIC names."""

    stories: tuple[Story, ...]
    epics: dict[int, str] = field(default_factory=dict)
    source: str = STORIES_PATH
    status_source: str | None = None

    def __iter__(self) -> Iterator[Story]:
        return iter(self.stories)

    def __len__(self) -> int:
        return len(self.stories)

    def get(self, story_id: str) -> Story:
        """The story with this ID. Raises KeyError for an unknown ID."""
        for s in self.stories:
            if s.id == story_id:
                return s
        raise KeyError(f"{story_id} is not in {self.source}")

    def ids(self) -> list[str]:
        return [s.id for s in self.stories]

    def by_epic(self) -> dict[int, list[Story]]:
        """Stories grouped by EPIC number, EPICs in number order, stories in backlog order."""
        out: dict[int, list[Story]] = {}
        for s in sorted(self.stories, key=lambda s: s.epic):
            out.setdefault(s.epic, []).append(s)
        return out

    def by_sprint(self) -> dict[int, list[Story]]:
        """Stories grouped by planned sprint, sprints in number order, stories in backlog order."""
        out: dict[int, list[Story]] = {}
        for s in sorted(self.stories, key=lambda s: s.sprint):
            out.setdefault(s.sprint, []).append(s)
        return out

    def by_owner(self) -> dict[str, list[Story]]:
        """Stories grouped by the owner the release check names; stories with no owner are left out."""
        out: dict[str, list[Story]] = {}
        for s in self.stories:
            if s.owner is not None:
                out.setdefault(s.owner, []).append(s)
        return out

    def points(self, tier: str | None = None) -> int:
        """Total points, of one tier (core, plus, stretch) or of all stories."""
        return sum(s.points for s in self.stories if tier is None or s.tier == tier)


def _read(path: str, commit: str | None, root: Path) -> str | None:
    """A file's text from the working tree, or from a commit with git show. None when it does not exist there."""
    if commit is None:
        p = root / path
        return p.read_text(encoding="utf-8") if p.is_file() else None
    result = subprocess.run(
        ["git", "-C", str(root), "show", f"{commit}:{path}"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8")


def parse_epics(text: str) -> dict[int, str]:
    """The EPIC names from the header comment of stories.yaml ("# EPICs: 1 User Discovery ... · 2 ...")."""
    header: list[str] = []
    collecting = False
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        body = line.lstrip("#").strip()
        if body.startswith("EPICs:"):
            collecting = True
            body = body.removeprefix("EPICs:")
        elif not collecting:
            continue
        header.append(body)
    joined = " ".join(header)
    return {int(m.group(1)): m.group(2).strip() for m in _EPIC_RE.finditer(joined)}


def _split_row(line: str) -> list[str]:
    """The cells of a Markdown table row. A pipe written as \\| stays in its cell."""
    inner = line.strip().removeprefix("|").removesuffix("|")
    cells = re.split(r"(?<!\\)\|", inner)
    return [c.strip().replace("\\|", "|") for c in cells]


def parse_status_table(text: str) -> dict[str, StoryStatus]:
    """The status table in section 5 of the release check, keyed by story ID. Raises ValueError when the section or
    its table is missing, or a row does not have five cells."""
    start = text.find(STATUS_HEADING)
    if start < 0:
        raise ValueError(f"no '{STATUS_HEADING}' section")
    section = text[start + len(STATUS_HEADING) :]
    end = section.find("\n## ")
    if end >= 0:
        section = section[:end]
    rows: dict[str, StoryStatus] = {}
    header_seen = False
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = _split_row(line)
        if cells[0] == "ID":
            header_seen = True
            continue
        if set(cells[0]) <= {"-", ":"}:
            continue
        if len(cells) != 5:
            raise ValueError(f"status row has {len(cells)} cells, not 5: {line[:60]}")
        rows[cells[0]] = StoryStatus(*cells)
    if not header_seen or not rows:
        raise ValueError(f"no status table under '{STATUS_HEADING}'")
    return rows


def _story(raw: dict[str, Any], status: StoryStatus | None) -> Story:
    return Story(
        id=str(raw["id"]),
        title=str(raw["title"]),
        req=tuple(str(r) for r in raw.get("req") or []),
        epic=int(raw["epic"]),
        priority=str(raw["priority"]),
        points=int(raw["points"]),
        sprint=int(raw["sprint"]),
        tier=str(raw["tier"]),
        role=str(raw["role"]),
        goal=str(raw["goal"]),
        benefit=str(raw["benefit"]),
        criteria=tuple(str(c) for c in raw["criteria"]),
        ml=bool(raw.get("ml", False)),
        owner=status.owner if status else None,
        status=status.status if status else None,
        evidence=status.evidence if status else None,
    )


@cache
def load(commit: str | None = None, root: str | None = None) -> Backlog:
    """Loads the backlog once per (commit, root). `commit` None reads the working tree; a tag or hash reads that
    commit. The status table is read from the same place; when it is missing there, owner and status stay None."""
    base = Path(root) if root is not None else repo_root()
    text = _read(STORIES_PATH, commit, base)
    if text is None:
        where = f"at {commit}" if commit else f"under {base}"
        raise FileNotFoundError(f"{STORIES_PATH} not found {where}")
    data = yaml.safe_load(text)
    status_text = _read(STATUS_PATH, commit, base)
    statuses = parse_status_table(status_text) if status_text is not None else {}
    stories = tuple(_story(raw, statuses.get(str(raw["id"]))) for raw in data["stories"])
    return Backlog(
        stories=stories,
        epics=parse_epics(text),
        source=STORIES_PATH if commit is None else f"{STORIES_PATH} at {commit}",
        status_source=None if status_text is None else STATUS_PATH,
    )


def missing_from_status(backlog: Backlog) -> list[str]:
    """IDs of stories the status table does not list (an empty list when every story has a status)."""
    return [s.id for s in backlog if s.status is None]
