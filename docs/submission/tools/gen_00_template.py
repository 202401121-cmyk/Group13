"""The template's generator (DOC-00): an example of a generated table and generated values.

It writes docs/submission/template/generated/stories-by-epic.tex (stories, points and final status per EPIC) and
docs/submission/template/generated/values.tex (numbers used inside sentences), from backlog/stories.yaml and the
release check's status table (docs/reviews/sprint-6-check.md, section 5), through stories.py.

Run: python docs/submission/tools/gen_00_template.py [--out DIR]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import gen_helpers as gh
import stories

GENERATOR = "gen_00_template.py"
DEFAULT_OUT = stories.repo_root() / "docs" / "submission" / "template" / "generated"


def epic_rows(backlog: stories.Backlog) -> list[list[object]]:
    """One row per EPIC: number, name, stories, points, and how many the release check calls met."""
    rows: list[list[object]] = []
    for epic, items in backlog.by_epic().items():
        met = sum(1 for s in items if (s.status or "").startswith("met"))
        rows.append(
            [
                str(epic),
                backlog.epics.get(epic, ""),
                gh.format_number(len(items)),
                gh.format_number(sum(s.points for s in items)),
                gh.format_number(met),
            ]
        )
    return rows


def generate(out: Path, backlog: stories.Backlog) -> list[Path]:
    sources = [stories.STORIES_PATH, stories.STATUS_PATH]
    table = gh.write_table(
        out / "stories-by-epic.tex",
        ["EPIC", "Name", "Stories", "Points", "Met"],
        epic_rows(backlog),
        caption="Stories, points and stories met, by EPIC.",
        source=sources,
        label="00:tab:stories-by-epic",
        generator=GENERATOR,
        colspec="r L{0.52\\linewidth} r r r",
    )
    met = sum(1 for s in backlog if (s.status or "").startswith("met"))
    values = gh.write_values(
        out / "values.tex",
        {
            "00-story-count": len(backlog),
            "00-points": backlog.points(),
            "00-epic-count": len(backlog.epics),
            "00-met-count": met,
        },
        source=sources,
        generator=GENERATOR,
    )
    return [table, values]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.load()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
