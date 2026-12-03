"""DOC-06's evidence snapshot: statements and branches in each Python file, as coverage.py counts them (no test run).

CI's coverage reports skip every fully covered file (`--cov-report=term-missing:skip-covered`), so they print only the
totals. This script reads the same files with coverage.py's own parser and the same settings (the `exclude_lines` and
`partial_branches` of the config file), so each file's statements and branches are counted exactly as CI counted them.
Its totals are checked against CI's TOTAL line in the document's generator. It writes a JSON file under the document's
`source/` folder; the generator (gen_06_unit_testing.py) reads that file. Run it once, at the commit the document
describes:

    python docs/submission/tools/gen_06_snapshot.py --root backend --config backend/pyproject.toml \
        --folders app evals scripts --out docs/submission/06-unit-testing/source/static-backend.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import coverage
from coverage.python import PythonFileReporter

import gen_helpers as gh


@contextmanager
def _working_dir(path: Path) -> Iterator[None]:
    before = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(before)


def count_file(cov: coverage.Coverage, path: Path) -> dict[str, int]:
    """Statements, branches and excluded lines of one file, as coverage.py's report counts them."""
    reporter = PythonFileReporter(str(path.resolve()), coverage=cov)
    exits = reporter.exit_counts()
    return {
        "statements": len(reporter.lines()),
        "branches": sum(count for count in exits.values() if count > 1),
        "excluded": len(reporter.excluded_lines()),
    }


def snapshot(root: Path, config: Path, folders: Sequence[str]) -> dict[str, object]:
    """Every .py file under the folders (paths relative to root), counted with the settings in config."""
    files: dict[str, dict[str, int]] = {}
    settings = str(config.resolve())  # before the move into root, so a path relative to here still works
    with _working_dir(root):
        cov = coverage.Coverage(config_file=settings, data_file=None)
        for folder in folders:
            for path in sorted(Path(folder).rglob("*.py")):
                files[path.as_posix()] = count_file(cov, path)
    return {
        "tool": f"coverage.py {coverage.__version__}",
        "python": platform.python_version(),
        "root": root.as_posix(),
        "config": config.as_posix(),
        "folders": list(folders),
        "files": files,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, required=True, help="the folder coverage runs from")
    parser.add_argument("--config", type=Path, required=True, help="the coverage settings file")
    parser.add_argument("--folders", nargs="+", required=True, help="folders under root to count")
    parser.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    args = parser.parse_args(argv)
    data = snapshot(args.root, args.config, args.folders)
    gh.write_text(args.out, json.dumps(data, indent=1, sort_keys=True) + "\n")
    print(f"wrote {args.out}: {len(data['files'])} files")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
