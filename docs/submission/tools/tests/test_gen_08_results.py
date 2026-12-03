from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_08_results as gen
import gen_08_specs as specs

LOG = """\
[a11y] a, home | light | pass
[a11y] a, home | dark | pass
[a11y] b, my searches | light | pass
  ok 1 [chromium] › e2e\\merge\\final-journeys.spec.ts:90:1 › a: one (2.5s)
  ✓  2 [chromium] › e2e/merge/reconnect.spec.ts:107:1 › two (1.0s)
  2 passed (0.5m)
"""

BAD = """\
[a11y] a, home | light | color-contrast (serious): x
[a11y] b, my searches | dark | pass
  2 passed (0.4m)
"""


def test_find_names_the_source_when_nothing_matches() -> None:
    with pytest.raises(ValueError, match=r"where\.md"):
        gen.find(r"nope", "text", "where.md")


def test_parse_merge_log_and_the_tables() -> None:
    ci = gen.parse_merge_log(LOG, "log")
    assert ci.tests == {"merge/final-journeys.spec.ts:90": 2.5, "merge/reconnect.spec.ts:107": 1.0}
    assert ci.passed == 2
    assert ci.minutes == 0.5
    assert len(ci.axe) == 3
    bad = gen.parse_merge_log(BAD, "bad")
    rows = gen.axe_rows(ci, bad, ci)
    assert rows == [
        ["a", "home", "pass", "pass", "violations: light"],
        ["b", "my searches", "pass", "not run", "pass in both"],
    ]
    merge = gen.merge_rows(ci, ci, ci)
    assert merge[0][1:] == ["a: one", "2.5", "2.5", "2.5"]


def test_counts_and_result_cells(tmp_path: Path) -> None:
    assert gen.counts("165 passed, 2 skipped, 1 failed; later 3 failed") == {"passed": 165, "skipped": 2, "failed": 1}
    md = tmp_path / "x.md"
    md.write_text("| A | b | 3 passed. 9 failed |\n", encoding="utf-8")
    run = gen.RecordedRun("x", "x.md", "| A |", 3)
    assert gen.result_cell(tmp_path, run) == "3 passed"
    missing = gen.RecordedRun("x", "x.md", "| Z |", 3)
    with pytest.raises(ValueError, match="no row starting"):
        gen.result_cell(tmp_path, missing)


def test_routes_and_screens(tmp_path: Path) -> None:
    assert gen._routes("results 1.5 KB, shared page 2.0") == [("results", "1.5"), ("shared", "2.0")]
    ui = tmp_path / gen.UI
    ui.mkdir(parents=True)
    for name in ("home-390-light.webp", "home-390-dark.webp", "home-1440-light.webp"):
        (ui / name).write_bytes(b"")
    rows, files = gen.screen_rows(tmp_path)
    assert rows == [["home", "yes", "yes", "yes", "no"]]
    assert files == 3


def test_usability_counts_filled_rows(tmp_path: Path) -> None:
    path = tmp_path / gen.USABILITY
    path.parent.mkdir(parents=True)
    path.write_text("| T1 | | |\n| T2 | phone | |\n| Tester | x |\n", encoding="utf-8")
    assert gen.usability(tmp_path) == (2, 1)


def test_the_real_sources() -> None:
    root = gen.ROOT
    assert gen.last_change(root, "frontend/e2e/quality/memory.spec.ts").endswith("2026)")
    spec_list = specs.read_specs(root)
    assert gen.line_of(spec_list, "quality/motion.spec.ts", "typing is never dropped").startswith(
        "quality/motion.spec.ts:"
    )
    rows = gen.mock_rows(root)
    assert rows[-1][1:5] == ["282", "not given", "not given", "not given"]
    assert len(gen.flaky_rows(root, spec_list)) == 5
    assert len(gen.perf_rows(root)) == 4
    bundle = gen.bundle_rows(root)
    assert bundle[0] == ["results", "167.7 KB", "167.7 KB", "170 KB"]
    assert ["home", "143.3 KB", "not recorded", "170 KB"] in bundle


def test_main_writes_from_the_real_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_08_results.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_08_results.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    for path in tmp_path.iterdir():
        assert path.read_text(encoding="utf-8") == (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8")
