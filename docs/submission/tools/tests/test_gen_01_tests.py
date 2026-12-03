from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_01_tests as gen
import stories

PY = (
    "def test_a():\n    pass\n\ndef helper():\n    pass\n\n"
    + "class TestB:\n    async def test_c(self):\n        pass\n    x = 1\n"
)
TS = 'describe("d", () => {\n  it("says \\"hi\\"", f);\n  test.skip(`t ${x}`, f);\n  it.each([1])("n %s", f);\n});\n'


def _tree(root: Path) -> None:
    for rel, text in {
        "backend/tests/test_x.py": PY,
        "backend/tests/helper.py": PY,
        "backend/tests/node_modules/test_n.py": PY,
        "frontend/src/a.test.ts": TS,
        "frontend/src/a.ts": TS,
        "frontend/e2e/b.spec.ts": 'test("flow", f);\n',
    }.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def test_the_index_names_every_test(tmp_path: Path) -> None:
    _tree(tmp_path)
    found = gen.build_index(tmp_path)
    assert [t.ref for t in found] == [
        "backend/tests/test_x.py::test_a",
        "backend/tests/test_x.py::TestB::test_c",
        'frontend/src/a.test.ts::says "hi"',
        "frontend/src/a.test.ts::t ${x}",
        "frontend/src/a.test.ts::n %s",
        "frontend/e2e/b.spec.ts::flow",
    ]
    assert found[-1].kind == "playwright"
    assert len(gen.index_by_ref([*found, found[0]])) == len(found)
    assert gen.describe_count(tmp_path) == 1


def test_main_prints_the_count_and_writes_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tree(tmp_path)
    monkeypatch.setattr(stories, "repo_root", lambda: tmp_path)
    out = tmp_path / "index.json"
    assert gen.main(["--json", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))) == 6
    assert gen.main([]) == 0
    assert gen.describe_count() == 1
    assert "6 tests" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["gen"])
    with pytest.raises(SystemExit):
        runpy.run_path(str(TOOLS / "gen_01_tests.py"), run_name="__main__")
