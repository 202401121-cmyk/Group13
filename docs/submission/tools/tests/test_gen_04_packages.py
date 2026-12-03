from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_04_packages as gen
import stories

DOC = Path(stories.repo_root()) / gen.DOC

COMMON = """\
import os
X: int
OTHER = 1
SEARCH_TIME_LIMIT_S = 240.0
STAGE_TIME_LIMITS_S: dict = {StageName.INTAKE: 5.0, "text": 1.0, StageName.CRITERIA: OTHER}
"""


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_imports_are_resolved() -> None:
    text = (
        "import os, app.db.save\nfrom . import near\nfrom ..llm.client import C\nfrom app import cache\n"
        "from app.intake import parse\nfrom typing import Any\nfrom os import path\n"
    )
    assert list(gen.imports_in(Path("extract/stage.py"), text)) == [
        ("app.db.save", set()),
        ("app.extract", {"near"}),
        ("app.llm.client", {"C"}),
        ("app.cache", set()),
        ("app.intake", {"parse"}),
    ]


def test_time_limits_take_only_what_they_can_read() -> None:
    assert gen.time_limits(COMMON) == ([("intake", 5.0)], 240.0)
    assert gen.time_limits("SEARCH_TIME_LIMIT_S = a + 1\nSTAGE_TIME_LIMITS_S = make()\n") == ([], None)


def test_generate(tmp_path: Path) -> None:
    write(tmp_path, "backend/app/contracts/common.py", COMMON)
    write(tmp_path, "backend/app/main.py", "from app.api import router\nfrom app.odd import x\n")
    write(tmp_path, "backend/app/api/routes.py", "from app.contracts import Intent\nfrom . import other\n")
    write(
        tmp_path,
        "backend/app/verify/stage.py",
        "from app.extract.tiers import TierStage\nfrom app.contracts import C\n",
    )
    write(tmp_path, "backend/app/odd.py", "")
    out = tmp_path / "doc"
    gen.generate(tmp_path, out)
    diagram = (out / "diagrams" / "packages.mmd").read_text(encoding="utf-8")
    assert "odd[odd]" in diagram and "entry -->|1 of 2| contracts" in diagram
    assert "main --> api" in diagram and "verify --> extract" not in diagram
    values = (out / "generated" / "package-values.tex").read_text(encoding="utf-8")
    assert r"\setval{04-stage-class-imports}{1}" in values and r"\setval{04-search-limit}{240}" in values
    assert r"\code{TierStage}" in (out / "generated" / "stage-imports.tex").read_text(encoding="utf-8")
    assert gen.layer_of("odd") == "other"


def test_the_committed_files_are_up_to_date(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out
    made = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert made
    for p in made:
        assert p.read_text(encoding="utf-8") == (DOC / p.relative_to(tmp_path)).read_text(encoding="utf-8"), p.name


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_04_packages.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_04_packages.py"), run_name="__main__")
    assert exit_info.value.code == 0
