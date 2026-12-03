"""Tests for DOC-12 (gen_12_ui_ux.py): the real files at the working tree, and small made-up inputs for every
rule and every error the generator can stop on."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import gen_12_ui_ux as gen
import stories

ROOT = stories.repo_root()

CSS = """\
:root {
  --radius: 0.5rem;
  --radius-sm: calc(var(--radius) - 4px);
  --radius-xl: calc(var(--radius) + 4px);
  --background: oklch(1 0 0); /* white #FFFFFF */
  --foreground: oklch(0 0 0); /* black #000001 */
  --muted: oklch(0.5 0 0); /* text #111111 on #222222 */
  --grey: oklch(0.99 0 0);
  --shadow-soft: 0 1px 2px oklch(0 0 0 / 4%);
  --ease-out: cubic-bezier(
    0.16,
    1,
    0.3,
    1
  );
}

.dark {
  --background: oklch(0 0 0);
  --foreground: oklch(1 0 0);
  --shadow-soft: 0 1px 2px oklch(0 0 0 / 30%);
}

.slide {
  animation: slide 450ms var(--ease-out) backwards;
}
.hover {
  transition:
    transform 250ms ease,
    border-color 250ms ease;
}
.still {
  margin: 0;
}
.wash.ready {
  animation: drift 26s ease-in-out infinite;
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before {
    animation-duration: 0.01ms !important;
  }
  .slide,
  .wash {
    animation: none;
  }
}
"""


def test_the_real_files_give_every_table_and_value(tmp_path: Path) -> None:
    written = gen.generate(tmp_path, ROOT)
    names = sorted(p.name for p in written)
    assert names == sorted(
        [
            "tokens.tex",
            "contrast.tex",
            "motion.tex",
            "typescale.tex",
            "before-after.tex",
            "routes.tex",
            "us33.tex",
            "elevation.tex",
            "before-screens.tex",
            "values.tex",
        ]
    )
    values = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert r"\setval{12-failing}{0}" in values
    assert r"\setval{12-bg-light}{\#FAFAFA}" in values
    assert r"\setval{12-serif-after}{Newsreader}" in values
    routes = (tmp_path / "routes.tex").read_text(encoding="utf-8")
    assert r"\label{12:tab:routes}" in routes
    assert "none kept" in routes


def test_main_writes_to_the_folder_it_is_given(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gen.main(["--out", str(tmp_path)]) == 0
    assert "values.tex" in capsys.readouterr().out


def test_running_the_script_writes_the_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["gen_12_ui_ux.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(TOOLS / "gen_12_ui_ux.py"), run_name="__main__")
    assert stop.value.code == 0
    assert (tmp_path / "tokens.tex").exists()


def test_block_reads_nested_braces_and_stops_on_a_missing_rule() -> None:
    assert "animation-duration" in gen.block(CSS, "@media (prefers-reduced-motion: reduce)")
    with pytest.raises(ValueError, match="no rule"):
        gen.block(CSS, ".missing")


def test_tokens_light_and_dark() -> None:
    light, dark = gen.theme(CSS, "light"), gen.theme(CSS, "dark")
    assert light["background"] == (1.0, 0.0, 0.0)
    assert dark["background"] == (0.0, 0.0, 0.0)
    assert dark["grey"] == light["grey"]  # dark keeps a token it does not set


def test_hex_and_contrast_match_known_values() -> None:
    assert gen.to_hex((1.0, 0.0, 0.0)) == "FFFFFF"
    assert gen.to_hex((0.0, 0.0, 0.0)) == "000000"
    assert gen.contrast((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)) == pytest.approx(21, abs=0.05)
    # A colour outside the sRGB range is clipped, as the contrast test does.
    assert gen.to_hex((0.7, 0.4, 30.0)).startswith("FF")


def test_comment_hexes_keep_single_values_only() -> None:
    assert gen.comment_hexes(CSS) == [("background", "FFFFFF", "FFFFFF"), ("foreground", "000001", "000000")]


def test_contrast_rows_and_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "CONTRAST_PAIRS", [("foreground", "background", 4.5), ("grey", "background", 3.0)])
    rows, lowest = gen.contrast_rows(CSS)
    assert rows[0][2:4] == ["text", "4.50:1"]
    assert rows[1][2] == "edge"
    assert lowest["edge-light"] < 1.1
    assert gen.count_failing(CSS) == 1  # grey on white in light mode; in dark both are dark grey on black? no: grey
    # stays light in dark mode, so it passes there.


def test_motion_rows_name_what_reduced_motion_does(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gen, "MOTION", [(".slide", "slides"), (".hover", "hover"), (".wash.ready", "drifts", ".wash")])
    rows = gen.motion_rows(CSS)
    assert [r[3] for r in rows] == ["switched off by name", "cut to 0.01 ms by the global rule", "switched off by name"]
    assert "250ms" in str(rows[1][2])
    monkeypatch.setattr(gen, "MOTION", [(".still", "nothing")])
    with pytest.raises(ValueError, match="no animation"):
        gen.motion_rows(CSS)


def test_grab_ease_radius_and_shadows() -> None:
    assert gen.ease(CSS, "ease-out") == "cubic-bezier(0.16, 1, 0.3, 1)"
    assert gen.radius(CSS) == "0.5rem (8 px)"
    with pytest.raises(ValueError, match="nothing matches"):
        gen.serif_family(CSS)
    shadows = gen.shadow_rows(CSS)
    assert "4" in str(shadows[0][1]) and "30" in str(shadows[0][2])


def test_tt_breaks_and_escapes() -> None:
    assert str(gen.tt("--a.b")) == r"\texttt{-\allowbreak{}{}-\allowbreak{}a.\allowbreak{}b}"
    assert "co{}lor" in str(gen.tt("border-" + "co" + "lor"))
    assert gen.px(12.0) == "12" and gen.px(13.5) == "13.5"


def test_serif_headings_group_sizes() -> None:
    files = {
        "a.tsx": 'className="font-serif text-[2.75rem] leading-[1.08] tracking-[-0.02em] md:text-[4rem] md:leading-[1.1]"',  # noqa: E501
        "b.tsx": 'className="font-serif text-[2rem]" and className="font-serif text-lg" and `font-serif text-[2rem]`',
        "c.tsx": 'className="font-serif text-[1.75rem] leading-tight"',
    }
    rows = gen.type_rows(files)
    assert rows[0] == ["44", "md 64", "1.08, md 1.1", "-0.02 em", "1"]
    assert rows[1] == ["32", "same", "default", "0 em", "2"]
    assert rows[2][2] == "tight"


def test_before_after_rows_say_none_for_a_new_token() -> None:
    before = ':root {\n  --radius: 0.75rem;\n  --background: oklch(1 0 0);\n}\n--font-serif: "Old", serif;\n'
    after = CSS.replace(":root {", ":root {\n  --cta: oklch(0 0 0);", 1) + '--font-serif: "New", serif;\n'
    for name in ("foreground", "primary", "muted-foreground", "border", "ink"):
        after = after.replace(":root {", f":root {{\n  --{name}: oklch(0.5 0 0);", 1)
        before = before.replace(":root {", f":root {{\n  --{name}: oklch(0.5 0 0);", 1)
    rows = gen.before_after_rows(before, after)
    assert str(rows[6][1]).endswith("{none}")
    assert rows[-1][1:] == ["Old", "New"]


TREE = """\
export interface FileRoutesByFullPath {
  '/': typeof IndexRoute
  '/criteria': typeof CriteriaRoute
}
"""


def test_route_rows_check_routes_and_screenshots(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        gen, "ROUTES", {"/": ("Home", ("home",), ("12:sec:a",)), "/criteria": ("Old", (), ("12:sec:b",))}
    )
    rows = gen.route_rows(TREE, {"home"})
    assert rows[1][2] == "none kept"
    assert str(rows[0][3]) == r"\ref{12:sec:a}"
    with pytest.raises(ValueError, match="no screenshot"):
        gen.route_rows(TREE, set())
    monkeypatch.setattr(gen, "ROUTES", {"/": ("Home", ("home",), ("12:sec:a",))})
    with pytest.raises(ValueError, match="routes differ"):
        gen.route_rows(TREE, {"home"})


def test_screen_names_and_widths_skip_other_files() -> None:
    names = ["home-1440-light.webp", "home-390-dark.webp", "README.md", "results-gone-390-light.webp"]
    assert gen.screen_names(names) == {"home", "results-gone"}
    assert gen.screen_widths(names) == [390, 1440]


def test_numstat_counts_binary_files_as_files_only() -> None:
    assert gen.numstat_totals("3\t1\ta.py\n-\t-\tb.webp\n") == (2, 3, 1)


def test_before_rows_label_the_data_and_a_missing_after() -> None:
    data: dict[str, list[dict[str, str | None]]] = {
        "screens": [
            {"file": "a.png", "commit": "abc", "date": "2026-11-18", "mode": "mock", "after": "x"},
            {"file": "b.png", "commit": "def", "date": "2026-11-30", "mode": "live", "after": None},
        ]
    }
    rows = gen.before_rows(data)
    assert rows[0][1:] == ["abc", "18 Nov 2026", "mock data", "x"]
    assert rows[1][3:] == ["live search", "none kept"]


def test_layout_values_stop_when_button_sizes_are_missing() -> None:
    css = (ROOT / gen.STYLES).read_text(encoding="utf-8")
    nav = (ROOT / gen.NAVBAR).read_text(encoding="utf-8")
    values = gen.layout_values(css, nav, (ROOT / gen.PILL).read_text(encoding="utf-8"))
    assert values["12-nav-height"] == "68"
    with pytest.raises(ValueError, match="button sizes"):
        gen.layout_values(css, nav, "no sizes here")


def test_the_saved_sources_parse() -> None:
    pr = json.loads((ROOT / gen.PR_JSON).read_text(encoding="utf-8"))
    assert pr["number"] == 210
    shots = json.loads((ROOT / gen.BEFORE_SHOTS).read_text(encoding="utf-8"))
    assert all((ROOT / s["file"]).exists() for s in shots["screens"])
