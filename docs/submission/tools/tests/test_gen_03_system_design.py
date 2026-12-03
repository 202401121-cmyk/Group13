"""Tests of DOC-03's generator. The full run reads the real files of this repository (working tree only) and writes
into a temporary folder; the error paths are given small made-up files."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import TOOLS

import gen_03_system_design as gen
import stories

ROOT = stories.repo_root()


def _write(tmp_path: Path, name: str, text: str) -> str:
    """A made-up source file. Its absolute path replaces a source constant (root / absolute is the absolute one)."""
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("doc03") / "generated"
    gen.generate(ROOT, out)
    return out


def _text(built: Path, name: str) -> str:
    return (built / name).read_text(encoding="utf-8")


def test_the_committed_files_are_what_the_generator_writes(built: Path) -> None:
    committed = ROOT / gen.DOC / "generated"
    for path in built.iterdir():
        assert path.read_text(encoding="utf-8") == (committed / path.name).read_text(encoding="utf-8"), path.name
    assert (built.parent / "diagrams" / "er.mmd").read_text(encoding="utf-8") == (
        ROOT / gen.DOC / "diagrams" / "er.mmd"
    ).read_text(encoding="utf-8")


def test_the_main_facts(built: Path) -> None:
    values = _text(built, "values.tex")
    assert r"\setval{03-search-limit}{150}" in values
    assert r"\setval{03-limit-research}{40}" in values
    assert r"\setval{03-reddit-ttl-h}{24}" in values
    assert "worst-case.tex" in {p.name for p in built.iterdir()}
    assert r"\code{MATCHER\_FORCE\_FAIL}" in _text(built, "env.tex")
    assert "At most 6 web searches a search, of which at most 2 are price batches" in _text(built, "budgets.tex")
    assert r"\src{/api/search/runs/{search_id}/events}" in _text(built, "api.tex")


def test_small_formatters() -> None:
    assert gen.num(2000.0) == "2,000"
    assert gen.num(1.5) == "1.5"
    assert gen.duration(0) == "0 seconds"
    assert gen.duration(3661) == "1 hour 1 minute 1 second"
    assert gen.duration(7320) == "2 hours 2 minutes"
    assert gen.leading_number(" 5 s a turn") == 5.0
    with pytest.raises(ValueError, match="no number"):
        gen.leading_number("none")
    assert gen.mark({"turns_within_5s": 1}, "turns_within_") == "5"
    with pytest.raises(ValueError, match="no key"):
        gen.mark({}, "p", "_seconds")


def test_status_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    words = ["met", "Partly met (1 of 2)", "not met", "cancelled", "something else", None]
    monkeypatch.setattr(stories, "load", lambda root: [SimpleNamespace(status=w) for w in words])
    assert gen.status_counts(ROOT) == {"met": 1, "partly": 1, "not": 1, "cancelled": 1}


@pytest.mark.parametrize(
    ("constant", "text", "message"),
    [
        ("RELEASE", "nothing timed here\n", "timed staging search was not found"),
        ("RENDER", "services: []\n", "free plan's memory was not found"),
    ],
)
def test_values_stop_when_a_fact_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, constant: str, text: str, message: str
) -> None:
    monkeypatch.setattr(gen, constant, _write(tmp_path, "x.txt", text))
    with pytest.raises(ValueError, match=message):
        gen.values(ROOT)


def test_a_time_limit_that_disagrees_with_the_code_stops_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "| Module | Code | Input | Output | Fallback | Time limit | Config |\n|---|---|---|---|---|---|---|\n"
    text += "| intake | app/intake/ | IntakeInput | Intent | rules | 99 s | models.yaml |\n"
    monkeypatch.setattr(gen, "MODULES_MD", _write(tmp_path, "modules.md", text))
    with pytest.raises(ValueError, match="gives intake 99 s"):
        gen.stage_tables(ROOT, tmp_path)


def test_cells() -> None:
    assert str(gen._types("InterviewState, the schema's model")) == r"\src{InterviewState}, the schema's model"
    assert str(gen._env_names("DATABASE_URL (optional)")) == r"\code{DATABASE\_URL} (optional)"
    assert str(gen._triggers([])) == "none"
    assert str(gen._triggers(["keep_it (before update of user_id)"])) == (
        r"\code{keep\_it} (before update of user\_id)"
    )
    assert gen.provider_limits({"requests_per_day": 50}) == "50 requests a day"
    assert gen.route_providers({"routes": {"c": {"short": ["a"], "long": ["a", "b"]}}}, "c") == ["a", "b"]


def test_env_entries(tmp_path: Path) -> None:
    text = "# --- Group one ---\n# What A is.\nA=1\nB=\n\n# lost\n\n# --- Two ---\nC=2\n"
    path = Path(_write(tmp_path, "env.example", text))
    assert gen.env_entries(path) == [
        ("Group one", "A", "What A is."),
        ("Group one", "B", "What A is."),
        ("Two", "C", "What A is."),
    ]


def test_secret_marks_read_only_variable_tables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = "| Other |\n|---|\n| x |\n\n| Variable | Secret? |\n|---|---|\n| `A` | yes |\n\n"
    text += "| Variable | Production |\n|---|---|\n| `B` | x |\n\n| Variable |\n|---|\n"
    monkeypatch.setattr(gen, "DEPLOY", _write(tmp_path, "deploy.md", text))
    assert gen._secret_marks(ROOT) == ({"A": "yes", "B": ""}, {"A"}, {"B"})


def test_an_extra_environment_name_must_still_be_in_its_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _write(tmp_path, "main.py", "nothing")
    monkeypatch.setattr(gen, "CODE_ONLY_ENV", {"GONE_NAME": (source, "was here")})
    with pytest.raises(ValueError, match="GONE_NAME is no longer named"):
        gen.env_table(ROOT, tmp_path)


def test_auth_and_response() -> None:
    assert gen._auth("/a", {"responses": {"200": {}, "401": {}}}) == "signed in"
    assert gen._auth("/a", {"responses": {}, "parameters": [{"name": "token"}]}) == "link token"
    assert gen._auth("/a", {"responses": {}, "parameters": [{"name": "authorization"}]}) == "optional"
    assert gen._auth("/a", {"responses": {}}) == "none"
    assert str(gen._response({"responses": {"204": {}}})) == "204 (empty)"
    ref = {"responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/c/Health"}}}}}}
    assert str(gen._response(ref)) == r"200 \src{Health}"
    plain: dict[str, object] = {"responses": {"200": {"content": {"text/event-stream": {}}}}}
    assert str(gen._response(plain)) == r"200 \src{text/event-stream}"


def test_requirement_lines() -> None:
    lines = ["# comment", "-r other.txt", "", "???", "fastapi==1.0  # pin", '    "httpx>=2",']
    assert gen._py_requirements(lines) == [("fastapi", "==1.0"), ("httpx", ">=2")]
    assert gen._pyproject_deps("x", "dependencies = [") == []


def test_the_stack_says_when_a_version_is_not_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "PYPROJECT", _write(tmp_path, "pyproject.toml", "[project]\n"))
    monkeypatch.setattr(gen, "DATABASE_MD", _write(tmp_path, "database.md", "no command\n"))
    text = gen.stack_table(ROOT, tmp_path).read_text(encoding="utf-8")
    assert "requires nothing" in text
    assert "not found" in text


def test_decisions_name_only_and_no_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register = "| ID | Decision | Why |\n|---|---|---|\n| D-29 | secret place | x |\n| D-98 | Short row. |\n"
    monkeypatch.setattr(gen, "REGISTER", _write(tmp_path, "register.md", register))
    monkeypatch.setattr(gen, "cited_decisions", lambda root: {"D-29": 1, "D-98": 2, "P-07": 1})
    table, vals = gen.decisions_table(ROOT, tmp_path)
    text = table.read_text(encoding="utf-8")
    assert "secret place" not in text
    assert "The register's row gives no reason." in text
    assert r"\setval{03-proposals-list}{P-07}" in vals.read_text(encoding="utf-8")


def test_cited_decisions_skips_tests(tmp_path: Path) -> None:
    for rel, text in {
        "render.yaml": "# D-01",
        "backend/app/a.py": "# D-01 D-01 P-02",
        "backend/app/tests/b.py": "# D-77",
        "backend/app/c.test.ts": "// D-78",
        "backend/app/d.txt": "D-79",
    }.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert gen.cited_decisions(tmp_path) == {"D-01": 2, "P-02": 1}


def test_main_writes_to_the_given_or_the_default_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[Path] = []

    def fake(root: Path, out: Path) -> list[Path]:
        seen.append(out)
        return [out / "x.tex"]

    monkeypatch.setattr(gen, "generate", fake)
    assert gen.main(["--root", str(tmp_path)]) == 0
    assert gen.main(["--out", str(tmp_path / "o")]) == 0
    assert seen == [tmp_path / gen.DOC / "generated", tmp_path / "o"]
    assert "wrote" in capsys.readouterr().out


def test_run_as_a_script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "argv", ["gen", "--out", str(tmp_path / "generated")])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(TOOLS / "gen_03_system_design.py"), run_name="__main__")
    assert stop.value.code == 0
