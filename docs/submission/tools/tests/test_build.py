"""Tests for build.py. Tectonic, Node and the Mermaid CLI are never run here: a fake runner stands in for them and
writes what they would write. The real build runs in CI and in check_all.py."""

from __future__ import annotations

import os
import runpy
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import TOOLS

import build

GOOD_LOG = "This is XeTeX\nOutput written on main.xdv (7 pages, 1234 bytes).\n"


class FakeRunner:
    """Records each command and acts like the tool it names."""

    def __init__(self, log: str = GOOD_LOG, *, tex_code: int = 0, pdf: bool = True, fail: str = "") -> None:
        self.log = log
        self.tex_code = tex_code
        self.pdf = pdf
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, cmd: Sequence[str], cwd: Path, env: dict[str, str]) -> tuple[int, str]:
        cmd = list(cmd)
        self.calls.append(cmd)
        joined = " ".join(cmd)
        if self.fail and self.fail in joined:
            return 3, "it broke"
        if "-o" in cmd:  # the Mermaid CLI
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"%PDF-1.5")
            return 0, ""
        if "--outdir" in cmd:  # Tectonic
            out = cwd / "build"
            out.mkdir(exist_ok=True)
            (out / "main.log").write_text(self.log, encoding="utf-8")
            if self.pdf:
                (out / "main.pdf").write_bytes(b"%PDF-1.5")
            return self.tex_code, "tectonic output"
        return 0, "generator ran"


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A docs/submission folder in a temporary place, with tools, Mermaid and one document."""
    sub = tmp_path / "docs" / "submission"
    tools = sub / "tools"
    mermaid = tools / "mermaid"
    (mermaid / "node_modules" / ".bin").mkdir(parents=True)
    for shim in ("mmdc", "mmdc.cmd"):
        (mermaid / "node_modules" / ".bin" / shim).write_text("", encoding="utf-8")
    (mermaid / "mermaid-config.json").write_text("{}", encoding="utf-8")
    (mermaid / "puppeteer-config.json").write_text("{}", encoding="utf-8")
    (tools / "gen_01_x.py").write_text("", encoding="utf-8")
    (sub / "common").mkdir()
    doc = sub / "01-doc"
    (doc / "diagrams").mkdir(parents=True)
    (doc / "main.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
    (doc / "diagrams" / "a.mmd").write_text("flowchart LR\n", encoding="utf-8")
    (doc / "generators.txt").write_text("# comment\n\ngen_01_x.py --flag 'two words'\n", encoding="utf-8")
    for name, value in {
        "SUBMISSION": sub,
        "TOOLS": tools,
        "MERMAID": mermaid,
        "COMMON": sub / "common",
        "OUT": sub / "build",
        "REPO": tmp_path,
    }.items():
        monkeypatch.setattr(build, name, value)
    monkeypatch.setenv("TECTONIC", "tectonic-test")
    return sub


def test_parse_log_reads_errors_references_boxes_and_pages() -> None:
    log = "\n".join(
        [
            "! Undefined control sequence.",
            "<recently read> \\foo",
            "l.12 \\foo",
            "! Emergency stop.",
            "LaTeX Warning: Reference `00:fig:x' on page 3 undefined on input line 9.",
            "LaTeX Warning: Citation `paper' on page 4 undefined on input line 10.",
            "Package natbib Warning: Citation `other' on page 4 undefined on input line 11.",
            "LaTeX Warning: Label `00:sec:a' multiply defined.",
            "Overfull \\hbox (7.5pt too wide) in paragraph at lines 3--4",
            "Overfull \\vbox (12.0pt too high) has occurred while \\output is active",
            "Overfull \\hbox (4.9pt too wide) in paragraph at lines 5--5",
            "Output written on main.xdv (12 pages, 3456 bytes).",
        ]
    )
    report = build.parse_log(log)
    assert report.errors == ["Undefined control sequence. l.12 \\foo", "Emergency stop."]
    assert report.undefined == ["undefined: 00:fig:x", "undefined: paper", "undefined: other"]
    assert report.multiply_defined == ["label defined twice: 00:sec:a"]
    assert report.overfull == [
        "overfull box 7.5pt in paragraph at lines 3--4",
        "overfull box 12.0pt has occurred while \\output is active",
    ]
    assert report.pages == 12
    assert not report.ok


def test_parse_log_clean_and_summary_only() -> None:
    clean = build.parse_log(GOOD_LOG)
    assert clean.ok and clean.pages == 7
    summary = build.parse_log("LaTeX Warning: There were undefined references.\n")
    assert summary.undefined == ["undefined references (see the log)"]
    assert summary.pages is None


def test_run_returns_code_and_output(tmp_path: Path) -> None:
    code, output = build.run([sys.executable, "-c", "print('hi')"], tmp_path, dict(os.environ))
    assert code == 0 and output.strip() == "hi"


def test_list_docs_and_includes(site: Path) -> None:
    (site / "tools" / "main.tex").write_text("", encoding="utf-8")
    (site / "02-empty").mkdir()
    (site / "README.md").write_text("", encoding="utf-8")
    (site / "15-final").mkdir()
    (site / "15-final" / "main.tex").write_text(
        "\\includedoc{01-doc}{One}\n% \\includedoc{02-empty}{Two}\n\\includedoc{template}{T}\n", encoding="utf-8"
    )
    assert build.list_docs() == ["01-doc", "15-final"]
    assert build.list_docs(site) == ["01-doc", "15-final"]
    assert build.included_docs(site / "15-final") == ["01-doc", "template"]


def test_base_env_adds_node_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NODE_DIR", raising=False)
    assert build.base_env()["PYTHONUTF8"] == "1"
    monkeypatch.setenv("NODE_DIR", "/opt/node")
    monkeypatch.setenv("PATH", "/usr/bin")
    assert build.base_env()["PATH"] == "/opt/node" + os.pathsep + "/usr/bin"


def test_find_tectonic(monkeypatch: pytest.MonkeyPatch) -> None:
    assert build.find_tectonic({"TECTONIC": "/x/tectonic"}) == "/x/tectonic"
    monkeypatch.setattr(shutil, "which", lambda name, path=None: "/usr/bin/tectonic")
    assert build.find_tectonic({"PATH": "/usr/bin"}) == "/usr/bin/tectonic"
    monkeypatch.setattr(shutil, "which", lambda name, path=None: None)
    with pytest.raises(build.BuildError, match="Tectonic not found"):
        build.find_tectonic({})


def test_mmdc_command(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir = site / "tools" / "mermaid" / "node_modules" / ".bin"
    assert build.mmdc_command(windows=True) == ["cmd", "/d", "/c", str(bin_dir / "mmdc.cmd")]
    assert build.mmdc_command(windows=False) == [str(bin_dir / "mmdc")]
    monkeypatch.setattr(os, "name", "posix")
    assert build.mmdc_command() == [str(bin_dir / "mmdc")]
    with pytest.raises(build.BuildError, match="npm ci"):
        build.mmdc_command(windows=False, mermaid=site / "nowhere")


def test_run_generators(site: Path) -> None:
    runner = FakeRunner()
    assert build.run_generators(site / "01-doc", runner, {}) == []
    assert runner.calls[0][1:] == [str(site / "tools" / "gen_01_x.py"), "--flag", "two words"]
    assert build.run_generators(site / "common", runner, {}) == []
    (site / "01-doc" / "generators.txt").write_text("missing.py\ngen_01_x.py\n", encoding="utf-8")
    problems = build.run_generators(site / "01-doc", FakeRunner(fail="gen_01_x"), {})
    assert problems[0] == "generators.txt:1: no generator missing.py in docs/submission/tools/"
    assert problems[1].startswith("generator gen_01_x.py failed (3): it broke")


def test_render_mermaid(site: Path) -> None:
    doc = site / "01-doc"
    (doc / "build").mkdir()
    (doc / "build" / "skip.mmd").write_text("x", encoding="utf-8")
    runner = FakeRunner()
    assert build.render_mermaid(doc, runner, {}) == []
    assert len(runner.calls) == 1 and (doc / "diagrams" / "a.pdf").is_file()
    assert build.render_mermaid(doc, runner, {}) == []  # up to date: not drawn again
    assert len(runner.calls) == 1
    assert build.render_mermaid(doc, runner, {}, force=True) == []
    assert len(runner.calls) == 2
    problems = build.render_mermaid(doc, FakeRunner(fail="a.mmd"), {}, force=True)
    assert problems == ["Mermaid failed on 01-doc/diagrams/a.mmd: it broke"]
    assert build.render_mermaid(site / "common", runner, {}) == []


def test_compile_tex(site: Path) -> None:
    doc = site / "01-doc"
    report, pdf = build.compile_tex(doc, FakeRunner(), {"TECTONIC": "tt"})
    assert report.ok and report.pages == 7 and pdf.is_file()
    report, _ = build.compile_tex(doc, FakeRunner(tex_code=1), {"TECTONIC": "tt"})
    assert report.errors == ["Tectonic exited with 1: tectonic output"]
    report, _ = build.compile_tex(doc, FakeRunner(log="! Bad thing.\n", tex_code=1), {"TECTONIC": "tt"})
    assert report.errors == ["Bad thing."]
    (doc / "build" / "main.log").unlink()
    report, _ = build.compile_tex(doc, lambda cmd, cwd, env: (2, "no log"), {"TECTONIC": "tt"})
    assert report.errors == ["Tectonic exited with 2: no log"]


def test_build_doc_success_copies_the_pdf(site: Path) -> None:
    result = build.build_doc("01-doc", FakeRunner(), pdf_name="Final.pdf")
    assert result.ok and result.pages == 7
    assert result.pdf == site / "build" / "01-doc.pdf" and result.pdf.is_file()
    assert (site / "Final.pdf").is_file()
    assert "OK (7 pages" in build.summary(result)


def test_build_doc_problems(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert build.build_doc("99-none", FakeRunner()).problems == ["no 99-none/main.tex under docs/submission/"]
    (site / "15-final").mkdir()
    (site / "15-final" / "main.tex").write_text("\\includedoc{01-doc}{A}\n\\includedoc{07-gone}{B}\n", "utf-8")
    result = build.build_doc("15-final", FakeRunner())
    assert result.problems == ["15-final includes 07-gone, which does not exist"]
    failing = build.build_doc("01-doc", FakeRunner(log="Overfull \\hbox (9pt too wide) here\n"))
    assert failing.problems == ["overfull box 9.0pt here"]
    assert "FAILED" in build.summary(failing) and "  - overfull box" in build.summary(failing)
    (site / "01-doc" / "build" / "main.pdf").unlink()
    no_pdf = build.build_doc("01-doc", FakeRunner(pdf=False))
    assert no_pdf.problems == ["Tectonic wrote no PDF"]
    bad = build.build_doc("01-doc", FakeRunner(log="! Oops.\n", pdf=False, tex_code=1))
    assert bad.problems == ["Oops."]
    skipped = build.build_doc("01-doc", FakeRunner(), mermaid=False, generators=False, tex=False)
    assert skipped.ok and skipped.pages is None
    assert "no page count" in build.summary(skipped)
    monkeypatch.delenv("TECTONIC")
    monkeypatch.setattr(shutil, "which", lambda name, path=None: None)
    assert build.build_doc("01-doc", FakeRunner()).problems[0].startswith("Tectonic not found")


def test_main(site: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert build.main(["--list"], FakeRunner()) == 0
    assert capsys.readouterr().out.strip() == "01-doc"
    assert build.main(["01-doc", "--pdf-name", "X.pdf"], FakeRunner()) == 0
    assert "build: 1 of 1 built" in capsys.readouterr().out
    assert (site / "X.pdf").is_file()
    assert build.main(["--all", "--force"], FakeRunner()) == 0
    assert build.main(["--all", "--no-mermaid", "--no-generators", "--no-tex"], FakeRunner()) == 0
    assert build.main(["01-doc"], FakeRunner(tex_code=1, log="! Broken.\n")) == 1
    assert "failed: 01-doc" in capsys.readouterr().out


def test_runs_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["build.py", "--list"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "build.py"), run_name="__main__")
    assert exit_info.value.code == 0
