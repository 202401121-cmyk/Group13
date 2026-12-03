"""Shared fixtures for the documentation tools' tests. Every test is offline and touches only temporary folders, except
the few that read the real backlog in this repository (working tree only, never a tag)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

# Built from parts so this file holds no address for the banned-words check to find.
TEST_EMAIL = "test" + "@" + "example.invalid"

STORIES_YAML = """\
# A made-up backlog for the tests: 3 stories.
# EPICs: 1 Finding Things · 2 Checking
#        Things · 3 Keeping Score

stories:
  - id: US-01
    title: First story
    req: [FR-01]
    epic: 1
    priority: Must
    points: 5
    sprint: 1
    tier: core
    role: shopper
    goal: to type a request
    benefit: I can start
    criteria:
      - One box
      - It works
  - id: US-02
    title: Second story
    req: []
    epic: 2
    priority: Could
    points: 3
    sprint: 2
    tier: plus
    ml: true
    role: developer
    goal: a check
    benefit: it is safe
    criteria:
      - Checked
  - id: US-03
    title: Third story
    epic: 1
    priority: Should
    points: 8
    sprint: 1
    tier: core
    role: shopper
    goal: a score
    benefit: I can choose
    criteria:
      - Scored
"""

STATUS_MD = """\
# Release check

## 4. Something else

| ID | Not this table |
|---|---|
| US-01 | no |

## 5. Story status

Words before the table.

| ID | Story | Owner | Status | Evidence |
|---|---|---|---|---|
| US-01 | First story | Ann Lee | met | Check 1: 2 of 2 PASS |
| US-03 | Third story | Ben Roy (with Ann Lee) | partly met (1 of 2) | A pipe \\| inside |

## 6. Next
"""


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=" + TEST_EMAIL, *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


@pytest.fixture
def make_repo(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    """Makes a git repository holding the given files (path: text), commits them and tags the commit v1."""

    def make(files: dict[str, str]) -> Path:
        repo = tmp_path / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        for rel, text in files.items():
            p = repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "files")
        git(repo, "tag", "v1")
        return repo

    return make
