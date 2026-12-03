from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_08_specs as gen

SPEC = """\
/**
 * A made-up spec: it "covers" one page.
 */
import { expect, test } from "@playwright/test";

function local() {}

test.describe(`group ${size.width}`, () => {
  test("first @timing", async ({ page }) => {
    await page.goto("/a");
    await page.goto(`/s/${id}/b`);
    await reachBrief(page);
    local();
    await checkRow(page, "x");
    await page.getByRole("button").click();
    await page.getByLabel("x").fill("y");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.keyboard.press("Tab");
    expect(1).toBe(1);
    await expect.poll(() => 2).not.toEqual(3);
    expect((1.5).toFixed(1)).toBe("1.5");
    test.skip(!x, "no");
  });
});

test('second', async () => {
  const re = /a\\/[)}]b/g; // a comment with )
  /* a block ) comment */
  const s = "a \\" )";
  const t = `x ${`y ${"z"}`} \\` )`;
  return /re)/.test(s + t);
});
"""


def test_scanner_reads_blocks_titles_and_bodies() -> None:
    found = gen.blocks(SPEC)
    assert [(b.kind, b.title) for b in found] == [
        ("describe", "group [size.width]"),
        ("test", "first @timing"),
        ("test", "second"),
    ]
    assert found[2].body.endswith("})")
    assert found[1].line == 9


def test_previous_significant_and_unbalanced_brackets() -> None:
    assert gen._previous_significant("", 0) == ""
    assert gen._previous_significant("x = a / b", 6) == "a"
    assert gen._previous_significant("return /a/", 7) == ""
    assert gen._previous_significant("f(", 2) == "("
    with pytest.raises(ValueError, match="unbalanced"):
        gen._match("(a", 0)
    # A line comment running to the end of the text.
    with pytest.raises(ValueError, match="unbalanced"):
        gen._match("(a // no newline", 0)


def test_steps_and_asserts() -> None:
    body = gen.blocks(SPEC)[1].body
    steps = gen.steps_of(body, ["checkRow", "local", "reachBrief"])
    assert steps == (
        "opens /a, /s/…/b; uses checkRow, local, reachBrief; 1 axe call; 1 click; 1 fill; 1 viewport change; keys Tab"
    )
    assert gen.steps_of("()", []) == "no page steps of its own"
    assert gen.asserts_of(body) == (3, "3 expect calls: toBe 2, toEqual 1")
    assert gen.asserts_of("()") == (0, "0 expect calls")


def test_where_it_runs_and_test_runs() -> None:
    assert gen.where_it_runs("merge/x.spec.ts").startswith("merge config")
    assert gen.where_it_runs("live/x.spec.ts").startswith("live config")
    assert gen.where_it_runs("design/x.spec.ts").endswith("SCREENS_DIR set")
    assert gen.where_it_runs("x.spec.ts").startswith("mock config")
    assert (
        gen.test_runs("a @timing", "test.skip(x)", "m") == "timing project, one worker, after the rest; can skip itself"
    )
    assert gen.test_runs("a", "", "m") == "m"


def test_header_quotes_and_joined() -> None:
    assert gen.header_of("const x = 1;") == "The file has no header comment."
    assert gen.header_of(SPEC) == 'A made-up spec: it "covers" one page.'
    assert gen._quotes('say "a" and "b"') == "say “a” and “b”"
    assert gen.joined(["a"]) == "a"
    assert gen.joined(["a", "b", "c"]) == "a, b and c"


def _fake_root(tmp_path: Path, header: str = "") -> Path:
    e2e = tmp_path / "frontend" / "e2e"
    (e2e / "quality").mkdir(parents=True)
    (e2e / "merge").mkdir()
    (e2e / "quality" / "helpers.ts").write_text(
        'export const AXE_TAGS = ["wcag2a", "wcag2aa"];\nexport async function reachBrief() {}\n', encoding="utf-8"
    )
    (e2e / "quality" / "layout.ts").write_text("export function checkRow() {}\n", encoding="utf-8")
    (e2e / "merge" / "flow.ts").write_text("export async function startResearch() {}\n", encoding="utf-8")
    (e2e / "quality" / "viewport.spec.ts").write_text(
        '{ name: "390", width: 390 },\n{ name: "390 landscape", width: 844 },\n', encoding="utf-8"
    )
    (e2e / "a.spec.ts").write_text(SPEC, encoding="utf-8")
    (e2e / "merge" / "empty.spec.ts").write_text(header + "const x = 1;\n", encoding="utf-8")
    lock = {
        "packages": {
            f"node_modules/{p}": {"version": "1.0.0"}
            for p in ("@playwright/test", "@axe-core/playwright", "axe-core", "web-vitals")
        }
    }
    (tmp_path / "frontend" / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
    (tmp_path / "frontend" / "package.json").write_text(json.dumps({"engines": {"node": "24.x"}}), encoding="utf-8")
    log = tmp_path / gen.CI_LOG
    log.parent.mkdir(parents=True)
    log.write_text("x Chrome for Testing 1.2.3 (playwright chromium v9) downloaded to /x\n", encoding="utf-8")
    return tmp_path


def test_generate_on_a_made_up_tree(tmp_path: Path) -> None:
    root = _fake_root(tmp_path)
    out = tmp_path / "out"
    written = gen.generate(out, root)
    assert [p.name for p in written] == [
        "spec-summary.tex",
        "spec-list.tex",
        "viewports.tex",
        "tools.tex",
        "spec-coverage.tex",
        "spec-values.tex",
    ]
    listing = (out / "spec-list.tex").read_text(encoding="utf-8")
    assert r"\emph{It declares no test of its own.}" in listing
    assert r"\emph{Runs:} timing project" in listing
    assert r"\label{08:spec:merge-empty-spec-ts}" in listing
    values = (out / "spec-values.tex").read_text(encoding="utf-8")
    assert r"\setval{08-spec-files}{3}" in values
    assert r"\setval{08-viewport-widths}{390}" in values
    assert r"\setval{08-viewport-landscape}{390}" in values
    assert r"\setval{08-chrome}{1.2.3}" in values
    tools = (out / "tools.tex").read_text(encoding="utf-8")
    assert "1.2.3 (Playwright build v9)" in tools
    assert r"\src{a.spec.ts} & 390 \\" in (out / "viewports.tex").read_text(encoding="utf-8")


def test_missing_tags_or_browser_line_stop_the_build(tmp_path: Path) -> None:
    root = _fake_root(tmp_path)
    (root / gen.CI_LOG).write_text("nothing\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Chrome for Testing"):
        gen.chrome_version(root)
    (root / gen.AXE_FILE).write_text("nothing\n", encoding="utf-8")
    with pytest.raises(ValueError, match="AXE_TAGS"):
        gen.axe_tags(root)


def test_main_writes_from_the_real_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "wrote" in capsys.readouterr().out


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_08_specs.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "gen_08_specs.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_the_committed_files_are_up_to_date(tmp_path: Path) -> None:
    gen.main(["--out", str(tmp_path)])
    for path in tmp_path.iterdir():
        assert path.read_text(encoding="utf-8") == (gen.DEFAULT_OUT / path.name).read_text(encoding="utf-8")
