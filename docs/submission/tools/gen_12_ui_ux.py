"""DOC-12's generator: the design system's numbers, read from the frontend's own files.

It writes docs/submission/12-ui-ux/generated/:
- tokens.tex: every colour token with its hex value in light and dark (from frontend/src/styles.css);
- contrast.tex: every text and control pair that frontend/src/test/contrast.test.ts checks, with its ratio in light and
  dark, worked out the same way as that test (oklch, clipped to sRGB, WCAG relative luminance);
- motion.tex: each motion class with its animation or transition, and what reduced motion does to it;
- typescale.tex: every serif heading size used in frontend/src, with how many times it is used;
- before-after.tex: tokens before the redesign (PR #210) and after;
- routes.tex: every route in frontend/src/routeTree.gen.ts and the sections of DOC-12 that cover it;
- values.tex: numbers used in sentences (sizes, counts, dates).

Run: python docs/submission/tools/gen_12_ui_ux.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import gen_helpers as gh
import stories

GENERATOR = "gen_12_ui_ux.py"
DOC = "docs/submission/12-ui-ux"
STYLES = "frontend/src/styles.css"
CONTRAST_TEST = "frontend/src/test/contrast.test.ts"
BEFORE = f"{DOC}/source/styles-before-pr210.css"
PR_JSON = f"{DOC}/source/pr-210.json"
NUMSTAT = f"{DOC}/source/pr-210-numstat.txt"
BEFORE_SHOTS = f"{DOC}/source/before-screenshots.json"
ROUTE_TREE = "frontend/src/routeTree.gen.ts"
SRC = "frontend/src"
NAVBAR = "frontend/src/components/shopsense/Navbar.tsx"
PILL = "frontend/src/components/shopsense/pill-button.ts"
SCREENS = "docs/design/ui"
DEFAULT_OUT = stories.repo_root() / DOC / "generated"

# Tailwind's default spacing unit (0.25rem, 4 px): h-11 is 11 units. styles.css sets no --spacing of its own.
SPACING_PX = 4
REM_PX = 16

Oklch = tuple[float, float, float]

# The colour tokens shown, in order, with what each one is for (from the comments in styles.css and
# docs/frontend-design.md, section 1).
TOKEN_ROLES: list[tuple[str, str]] = [
    ("background", "page canvas"),
    ("foreground", "text"),
    ("surface", "header and raised surfaces"),
    ("card", "cards"),
    ("muted-foreground", "secondary text"),
    ("eyebrow", "small capital labels"),
    ("primary", "links and focus"),
    ("primary-foreground", "text on primary"),
    ("primary-soft", "stat pills, tinted notices"),
    ("primary-soft-foreground", "text on primary-soft"),
    ("accent", "hover wash"),
    ("secondary", "quiet fills"),
    ("muted", "muted fills"),
    ("border", "hairlines"),
    ("frame", "section frame lines"),
    ("input", "a field's edge"),
    ("ring", "focus ring"),
    ("cta", "solid action button"),
    ("cta-foreground", "text on the action button"),
    ("success", "done state"),
    ("success-soft", "done badge fill"),
    ("success-border", "done card edge"),
    ("running", "running badge fill"),
    ("running-foreground", "running state text"),
    ("running-border", "running card edge"),
    ("champagne", "warning fill"),
    ("champagne-foreground", "warning text"),
    ("destructive", "errors"),
    ("destructive-foreground", "text on destructive"),
    ("glow", "accent lines, dots, meters (never text)"),
    ("ink", "dark closing band and footer"),
    ("ink-foreground", "text on ink"),
    ("ink-muted", "secondary text on ink"),
    ("wash-top", "hero wash at its darkest"),
]

# The pairs contrast.test.ts checks, in its order: (foreground, background, minimum ratio).
_TEXT_SURFACES = ("background", "surface", "card", "popover", "muted", "secondary", "accent", "primary-soft")
_MUTED_SURFACES = ("surface", "primary-soft", "background", "card", "muted", "secondary", "accent")
CONTRAST_PAIRS: list[tuple[str, str, float]] = [
    *[("foreground", s, 4.5) for s in _TEXT_SURFACES],
    ("card-foreground", "card", 4.5),
    ("popover-foreground", "popover", 4.5),
    ("primary-foreground", "primary", 4.5),
    ("destructive-foreground", "destructive", 4.5),
    ("primary-soft-foreground", "primary-soft", 4.5),
    ("champagne-foreground", "champagne", 4.5),
    ("secondary-foreground", "secondary", 4.5),
    ("accent-foreground", "accent", 4.5),
    *[("muted-foreground", s, 4.5) for s in _MUTED_SURFACES],
    *[("primary", s, 4.5) for s in ("background", "surface", "card")],
    *[("destructive", s, 4.5) for s in ("background", "surface", "card")],
    *[("eyebrow", s, 4.5) for s in ("background", "surface", "card", "muted", "secondary", "wash-top")],
    ("muted-foreground", "wash-top", 4.5),
    ("foreground", "wash-top", 4.5),
    ("success", "success-soft", 4.5),
    ("success", "card", 4.5),
    ("running-foreground", "running", 4.5),
    ("cta-foreground", "cta", 4.5),
    *[(t, s, 4.5) for s in ("ink", "ink-raised") for t in ("ink-foreground", "ink-muted")],
    ("ink-foreground", "ink-well", 4.5),
    ("glow", "ink-well", 3.0),
    *[(e, s, 3.0) for e in ("input", "ring", "primary", "muted-foreground") for s in ("background", "surface", "card")],
]

# Motion classes in styles.css, with what each one moves. A third item names the selector a reduced-motion block uses
# for it, when that differs from the rule's own selector.
MOTION: list[tuple[str, ...]] = [
    (".animate-step-in", "a new line in a live panel slides up"),
    (".animate-tier-in", "a result group slides up as it arrives"),
    (".meter-fill", "a score meter fills once"),
    ('.step-card[data-state="running"]::before', "the light along a running step card"),
    (".step-card", "a step card's edge changes with its state"),
    (".step-thread::after", "the thread to the next step fills"),
    ("[data-reveal]", "a section rises into place"),
    (".interactive-card", "card hover"),
    (".shopsense-button", "button hover and press"),
    (".animate-rise", "a page hero rises in"),
    (".animate-menu", "the phone menu opens"),
    (".animate-ambient.motion-ready", "the hero wash drifts", ".animate-ambient"),
]

# Every route, what it is, the screenshots kept of it (file prefixes in docs/design/ui) and the sections covering it.
ROUTES: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "/": ("Home (landing)", ("home",), ("12:sec:flows", "12:sec:wf-landing", "12:sec:scr-info")),
    "/research": (
        "Request, then what we understood",
        ("request", "understood"),
        ("12:sec:flows", "12:sec:wf-request", "12:sec:scr-search"),
    ),
    "/criteria": ("Older link: moves a confirmed brief to its session", (), ("12:sec:flows",)),
    "/s/$sessionId/criteria": ("Criteria", ("criteria",), ("12:sec:flows", "12:sec:wf-criteria", "12:sec:scr-search")),
    "/s/$sessionId/questions": (
        "Interview questions",
        ("questions",),
        ("12:sec:flows", "12:sec:wf-interview", "12:sec:scr-search"),
    ),
    "/s/$sessionId/brief": ("Brief", ("brief",), ("12:sec:flows", "12:sec:wf-interview", "12:sec:scr-search")),
    "/s/$sessionId/results": (
        "Live research, then results and the source drawer",
        (
            "research-progress",
            "results",
            "results-rerank",
            "results-disputed",
            "results-couldnt-check",
            "results-empty",
            "results-gone",
        ),
        ("12:sec:flows", "12:sec:wf-research", "12:sec:wf-results", "12:sec:wf-drawer", "12:sec:scr-results"),
    ),
    "/my-searches/": ("My searches", ("my-searches",), ("12:sec:flows", "12:sec:wf-account", "12:sec:scr-account")),
    "/my-searches/$searchId": (
        "A saved search with its share panel",
        ("saved-search",),
        ("12:sec:flows", "12:sec:wf-shared", "12:sec:scr-account"),
    ),
    "/shared/$token": (
        "Shared result (read-only)",
        ("shared",),
        ("12:sec:flows", "12:sec:wf-shared", "12:sec:scr-account"),
    ),
    "/account": ("Account and memory", ("account",), ("12:sec:flows", "12:sec:wf-account", "12:sec:scr-account")),
    "/account/deleted": ("Account deleted", (), ("12:sec:flows", "12:sec:scr-account")),
    "/sign-in": ("Sign in", ("sign-in",), ("12:sec:flows", "12:sec:wf-account", "12:sec:scr-account")),
    "/about": ("About", ("about",), ("12:sec:scr-info",)),
    "/features": ("Features", ("features",), ("12:sec:scr-info",)),
    "/faq": ("Questions and answers", ("faq",), ("12:sec:scr-info",)),
    "/contact": ("Contact", ("contact",), ("12:sec:scr-info",)),
    "/privacy": ("Privacy", ("privacy",), ("12:sec:scr-info",)),
}


# ---------------------------------------------------------------------------------------------------- reading CSS
def block(css: str, selector: str) -> str:
    """The body of the first rule whose selector line is exactly `selector {`, braces matched."""
    m = re.search(rf"(?m)^\s*{re.escape(selector)} \{{", css)
    if not m:
        raise ValueError(f"no rule for {selector!r}")
    depth, i = 1, m.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(css[i], 0)
        i += 1
    return css[m.end() : i - 1]


def reduced_motion_selectors(css: str) -> set[str]:
    """Every selector named inside the @media (prefers-reduced-motion: reduce) blocks."""
    found: set[str] = set()
    for m in re.finditer(r"(?m)^\s*@media \(prefers-reduced-motion: reduce\) \{", css):
        inner = block(css[m.start() :], "@media (prefers-reduced-motion: reduce)")
        for head in re.findall(r"([^{};]+)\{", inner):
            found.update(part.strip() for part in head.split(","))
    return found


def tokens(css: str, selector: str) -> dict[str, Oklch]:
    """The oklch tokens of one block, read with the same pattern as contrast.test.ts."""
    out: dict[str, Oklch] = {}
    for m in re.finditer(r"--([a-z-]+):\s*oklch\(([\d.]+)\s+([\d.]+)\s+([\d.]+)\)", block(css, selector)):
        out[m.group(1)] = (float(m.group(2)), float(m.group(3)), float(m.group(4)))
    return out


def theme(css: str, mode: str) -> dict[str, Oklch]:
    """Light is :root; dark is :root overlaid with .dark, as the page applies them."""
    root = tokens(css, ":root")
    return root if mode == "light" else {**root, **tokens(css, ".dark")}


def linear_rgb(colour: Oklch) -> tuple[float, float, float]:
    """oklch to linear sRGB, clipped to the gamut (the same maths as contrast.test.ts)."""
    lightness, chroma, hue = colour
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3

    def clip(v: float) -> float:
        return min(1.0, max(0.0, v))

    return (
        clip(4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_),
        clip(-1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_),
        clip(-0.0041960863 * l_ - 0.7034186147 * m_ + 1.707614701 * s_),
    )


def to_hex(colour: Oklch) -> str:
    """The sRGB hex value (gamma-encoded, rounded), e.g. FAFAFA."""

    def encode(v: float) -> int:
        e = 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
        return round(e * 255)

    return "".join(f"{encode(v):02X}" for v in linear_rgb(colour))


def luminance(colour: Oklch) -> float:
    r, g, b = linear_rgb(colour)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(x: Oklch, y: Oklch) -> float:
    hi, lo = sorted((luminance(x), luminance(y)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def rem_px(text: str) -> float:
    """'0.75rem' or '0.75' (rem) in px."""
    return float(text.removesuffix("rem")) * REM_PX


def px(value: float) -> str:
    return gh.format_number(round(value, 1)).removesuffix(".0")


def tt(text: str) -> gh.Raw:
    """Code text in typewriter, escaped, with -- kept as two hyphens and a line break allowed after - . / : [ ( ,"""
    escaped = gh.latex_escape(text).replace("--", "-{}-")
    breakable = re.sub(r"([-./:\[(,])", r"\1\\allowbreak{}", escaped)
    # The CSS word is American by definition; an empty group keeps the spelling check off it.
    return gh.Raw(r"\texttt{" + breakable.replace("color", "co{}lor") + "}")


def swatch(hexcode: str) -> gh.Raw:
    return gh.Raw(rf"\fcolorbox[HTML]{{8A8A8A}}{{{hexcode}}}{{\rule{{0pt}}{{1.2ex}}\hspace{{1.2em}}}}")


# ---------------------------------------------------------------------------------------------------- tables
def token_rows(css: str) -> list[list[object]]:
    light, dark = theme(css, "light"), theme(css, "dark")
    rows: list[list[object]] = []
    for name, role in TOKEN_ROLES:
        lh, dh = to_hex(light[name]), to_hex(dark[name])
        rows.append([tt(f"--{name}"), role, swatch(lh), tt(f"#{lh}"), swatch(dh), tt(f"#{dh}")])
    return rows


def comment_hexes(css: str) -> list[tuple[str, str, str]]:
    """Light tokens whose own line in :root has a comment naming exactly one hex value: (token, comment hex,
    computed hex). A comment with two values (text on fill) is about a pair, so it is skipped."""
    light = theme(css, "light")
    out: list[tuple[str, str, str]] = []
    for m in re.finditer(r"(?m)^[ \t]*--([a-z-]+):[ \t]*oklch\([^)]*\);[ \t]*/\*(.*)\*/", block(css, ":root")):
        found = re.findall(r"#([0-9A-Fa-f]{6})", m.group(2))
        if len(found) == 1:
            out.append((m.group(1), found[0].upper(), to_hex(light[m.group(1)])))
    return out


def ratio(value: float) -> str:
    return gh.format_number(value, 2) + ":1"


def contrast_rows(css: str) -> tuple[list[list[object]], dict[str, float]]:
    """One row per checked pair: the ratio in light and dark. Also the lowest text and edge ratios in each mode."""
    light, dark = theme(css, "light"), theme(css, "dark")
    rows: list[list[object]] = []
    lowest = {"text-light": math.inf, "text-dark": math.inf, "edge-light": math.inf, "edge-dark": math.inf}
    for fg, bg, need in CONTRAST_PAIRS:
        kind = "text" if need == 4.5 else "edge"
        rl, rd = contrast(light[fg], light[bg]), contrast(dark[fg], dark[bg])
        lowest[f"{kind}-light"] = min(lowest[f"{kind}-light"], rl)
        lowest[f"{kind}-dark"] = min(lowest[f"{kind}-dark"], rd)
        rows.append([tt(f"--{fg}"), tt(f"--{bg}"), kind, ratio(need), ratio(rl), ratio(rd)])
    return rows, lowest


def count_failing(css: str) -> int:
    light, dark = theme(css, "light"), theme(css, "dark")
    return sum(1 for fg, bg, need in CONTRAST_PAIRS for t in (light, dark) if contrast(t[fg], t[bg]) < need)


def global_reduced_duration(css: str) -> str:
    """The duration the first reduced-motion block gives every animation, e.g. '0.01 ms'."""
    value = grab(r"prefers-reduced-motion: reduce\)\s*\{[^}]*?animation-duration:\s*([\d.]+)ms", css)
    return f"{value} ms"


def motion_rows(css: str) -> list[list[object]]:
    reduced = reduced_motion_selectors(css)
    cut = global_reduced_duration(css)
    rows: list[list[object]] = []
    for selector, what, *alias in MOTION:
        body = block(css, selector)
        m = re.search(r"(?m)^\s*(animation|transition):\s*([^;]+);", body)
        if not m:
            raise ValueError(f"{selector} has no animation or transition")
        value = " ".join(m.group(2).split())
        named = (alias or [selector])[0] in reduced
        off = "switched off by name" if named else f"cut to {cut} by the global rule"
        rows.append([tt(selector), what, tt(value), off])
    return rows


def ease(css: str, name: str) -> str:
    inner = grab(rf"--{name}:\s*cubic-bezier\(([^)]*)\)", css)
    return "cubic-bezier(" + ", ".join(p.strip() for p in inner.split(",")) + ")"


_SIZE = re.compile(r"(?:(sm|md|lg|xl):)?text-\[([\d.]+)rem\]")
_LEAD = re.compile(r"(?:(sm|md|lg|xl):)?leading-(?:\[([\d.]+)\]|(tight))")
_TRACK = re.compile(r"tracking-\[(-?[\d.]+)em\]")


def serif_headings(files: dict[str, str]) -> Counter[tuple[str, str, str, str]]:
    """Every serif heading size in the code: (phone size, wider sizes, line height, tracking) and its count."""
    found: Counter[tuple[str, str, str, str]] = Counter()
    for text in files.values():
        for m in re.finditer(r"font-serif ([^\"`]*)", text):
            classes = m.group(1)
            sizes = _SIZE.findall(classes)
            base = [s for bp, s in sizes if not bp]
            if not base:
                continue
            wider = ", ".join(f"{bp} {px(rem_px(s))}" for bp, s in sizes if bp)
            leads = ", ".join(f"{bp + ' ' if bp else ''}{v or t}" for bp, v, t in _LEAD.findall(classes))
            track = _TRACK.search(classes)
            found[(px(rem_px(base[0])), wider or "same", leads or "default", track.group(1) if track else "0")] += 1
    return found


def type_rows(files: dict[str, str]) -> list[list[object]]:
    found = serif_headings(files)
    ordered = sorted(found.items(), key=lambda kv: (-float(kv[0][0]), kv[0][1], -kv[1]))
    return [[a, b, c, f"{d} em", gh.format_number(n)] for (a, b, c, d), n in ordered]


def before_after_rows(before: str, after: str) -> list[list[object]]:
    """Tokens before PR #210 and after, in light mode (a token the old file lacked shows 'none')."""
    old, new = theme(before, "light"), theme(after, "light")
    rows: list[list[object]] = []
    for name in ("background", "foreground", "primary", "muted-foreground", "border", "ink", "cta"):
        was = f"#{to_hex(old[name])}" if name in old else "none"
        rows.append([tt(f"--{name}"), tt(was), tt(f"#{to_hex(new[name])}")])
    rows.append([tt("--radius"), tt(radius(before)), tt(radius(after))])
    rows.append([tt("--font-serif"), serif_family(before), serif_family(after)])
    return rows


def grab(pattern: str, text: str) -> str:
    """The first group of the first match of `pattern`; a missing match stops the generator."""
    m = re.search(pattern, text)
    if not m:
        raise ValueError(f"nothing matches {pattern!r}")
    return m.group(1)


def radius(css: str) -> str:
    value = grab(r"--radius:\s*([\d.]+rem)", css)
    return f"{value} ({px(rem_px(value))} px)"


def serif_family(css: str) -> str:
    return grab(r'--font-serif:\s*"([^"]+)"', css)


def route_paths(tree: str) -> list[str]:
    body = tree[tree.index("export interface FileRoutesByFullPath {") :]
    body = body[: body.index("}")]
    return re.findall(r"'([^']+)': typeof", body)


def route_rows(tree: str, screens: set[str]) -> list[list[object]]:
    paths = route_paths(tree)
    if set(paths) != set(ROUTES):
        raise ValueError(f"routes differ: code {sorted(set(paths) ^ set(ROUTES))}")
    rows: list[list[object]] = []
    for path in paths:
        what, shots, secs = ROUTES[path]
        missing = [s for s in shots if s not in screens]
        if missing:
            raise ValueError(f"no screenshot named {missing}")
        shot = ", ".join(shots) if shots else "none kept"
        rows.append([tt(path), what, shot, gh.Raw(", ".join(rf"\ref{{{s}}}" for s in secs))])
    return rows


_SHOT = re.compile(r"^(.+)-(\d+)-(light|dark)\.webp$")


def screen_names(names: Sequence[str]) -> set[str]:
    """Screen names from file names like home-1440-light.webp."""
    return {m.group(1) for n in names if (m := _SHOT.match(n))}


def screen_widths(names: Sequence[str]) -> list[int]:
    """The window widths the screenshots were taken at, narrowest first."""
    return sorted({int(m.group(2)) for n in names if (m := _SHOT.match(n))})


def shadow_rows(css: str) -> list[list[object]]:
    """Each shadow token, light and dark (dark keeps the light value where .dark does not set one)."""
    pattern = r"(?m)^\s*--(shadow-[a-z-]+):\s*([^;]+);"
    light = dict(re.findall(pattern, block(css, ":root")))
    dark = {**light, **dict(re.findall(pattern, block(css, ".dark")))}
    return [[tt(f"--{k}"), tt(" ".join(v.split())), tt(" ".join(dark[k].split()))] for k, v in light.items()]


def before_rows(data: dict[str, list[dict[str, str | None]]]) -> list[list[object]]:
    """The screenshots kept from before the redesign, with the screenshot of the same screen after it."""
    rows: list[list[object]] = []
    for s in data["screens"]:
        mode = "mock data" if s["mode"] == "mock" else "live search"
        rows.append(
            [
                gh.Raw(rf"\src{{{s['file']}}}"),
                str(s["commit"]),
                gh.format_date(str(s["date"])),
                mode,
                s["after"] or "none kept",
            ]
        )
    return rows


def numstat_totals(text: str) -> tuple[int, int, int]:
    """Files changed, lines added and lines removed (binary files count as files only)."""
    files = added = removed = 0
    for line in text.splitlines():
        a, r, _ = line.split("\t", 2)
        files += 1
        if a != "-":
            added += int(a)
            removed += int(r)
    return files, added, removed


def layout_values(css: str, navbar: str, pill: str) -> dict[str, object]:
    container = block(css, "@utility page-container")
    pads = [px(rem_px(p)) for p in re.findall(r"padding-inline:\s*([\d.]+rem)", container)]
    bps = [px(rem_px(b)) for b in re.findall(r"min-width:\s*([\d.]+rem)", container)]
    frame = block(css, "@utility section-frame")
    eyebrow = block(css, "@utility eyebrow")
    heights = [int(h) * SPACING_PX for h in re.findall(r"\bh-(\d+)\b", pill)]
    sizes = re.findall(r"text-\[([\d.]+)px\]", pill)
    if not (heights and sizes):
        raise ValueError("button sizes not found")
    radius_px = rem_px(grab(r"--radius:\s*([\d.]+rem)", css))
    radii = {
        k: radius_px + float(sign + n)
        for k, sign, n in re.findall(r"--radius-(\w+):\s*calc\(var\(--radius\)\s*([+-])\s*(\d+)px\)", css)
    }
    return {
        "12-container": px(rem_px(grab(r"max-width:\s*([\d.]+rem)", container))),
        "12-pad-phone": pads[0],
        "12-pad-tablet": pads[1],
        "12-pad-desktop": pads[2],
        "12-bp-tablet": bps[0],
        "12-bp-desktop": bps[1],
        "12-frame-inset": px(rem_px(grab(r"margin-inline:\s*([\d.]+rem)", frame))),
        "12-eyebrow-size": px(rem_px(grab(r"font-size:\s*([\d.]+rem)", eyebrow))),
        "12-eyebrow-track": grab(r"letter-spacing:\s*([\d.]+em)", eyebrow),
        "12-nav-height": px(rem_px(grab(r"h-\[([\d.]+rem)\]", navbar))),
        "12-button-min": str(min(heights)),
        "12-button-max": str(max(heights)),
        "12-button-text-sm": sizes[0],
        "12-button-text-lg": sizes[-1],
        "12-radius": px(radius_px),
        "12-radius-sm": px(radii["sm"]),
        "12-radius-md": px(radii["md"]),
        "12-radius-xl": px(radii["xl"]),
        "12-radius-2xl": px(radii["2xl"]),
    }


# ---------------------------------------------------------------------------------------------------- writing
def read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8")


def source_files(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in sorted((root / SRC).rglob("*.tsx"))}


def generate(out: Path, root: Path) -> list[Path]:
    css = read(root, STYLES)
    before = read(root, BEFORE)
    screen_files = sorted(p.name for p in (root / SCREENS).iterdir())
    screens = screen_names(screen_files)
    written: list[Path] = []
    written.append(
        gh.write_table(
            out / "tokens.tex",
            ["Token", "Use", "", "Light", "", "Dark"],
            token_rows(css),
            caption="Colour tokens and their hex values in light and dark mode.",
            source=STYLES,
            label="12:tab:tokens",
            generator=GENERATOR,
            colspec="l L{0.30\\linewidth} c l c l",
            long=True,
            note="Hex values are worked out from the oklch values in the stylesheet, clipped to the sRGB range.",
        )
    )
    crow, lowest = contrast_rows(css)
    written.append(
        gh.write_table(
            out / "contrast.tex",
            ["Foreground", "Background", "Kind", "Needs", "Light", "Dark"],
            crow,
            caption="Every colour pair the contrast test checks, with its ratio in each mode.",
            source=[STYLES, CONTRAST_TEST],
            label="12:tab:contrast",
            generator=GENERATOR,
            colspec="l l l r r r",
            long=True,
        )
    )
    written.append(
        gh.write_table(
            out / "motion.tex",
            ["Class", "What moves", "Animation or transition", "With reduced motion"],
            motion_rows(css),
            caption="Motion classes, their timing and what reduced motion does to them.",
            source=STYLES,
            label="12:tab:motion",
            generator=GENERATOR,
            colspec="L{0.24\\linewidth} L{0.18\\linewidth} L{0.28\\linewidth} L{0.17\\linewidth}",
            long=True,
        )
    )
    files = source_files(root)
    written.append(
        gh.write_table(
            out / "typescale.tex",
            ["Phone (px)", "Wider screens (px)", "Line height", "Tracking", "Uses"],
            type_rows(files),
            caption="Every serif heading size in the frontend's code, largest first.",
            source=f"{SRC}/**/*.tsx",
            label="12:tab:typescale",
            generator=GENERATOR,
            colspec="r L{0.30\\linewidth} l l r",
        )
    )
    written.append(
        gh.write_table(
            out / "before-after.tex",
            ["Token", "Before PR #210", "After"],
            before_after_rows(before, css),
            caption="Light-mode tokens before the redesign and at tag sprint-6.",
            source=[BEFORE, STYLES],
            label="12:tab:before-after",
            generator=GENERATOR,
            colspec="l l l",
        )
    )
    tree = read(root, ROUTE_TREE)
    written.append(
        gh.write_table(
            out / "routes.tex",
            ["Route", "Page", "Screenshots kept", "Sections"],
            route_rows(tree, screens),
            caption="Every route of the frontend and where this document covers it.",
            source=[ROUTE_TREE, SCREENS],
            label="12:tab:routes",
            generator=GENERATOR,
            colspec="L{0.25\\linewidth} L{0.22\\linewidth} L{0.24\\linewidth} L{0.17\\linewidth}",
            long=True,
        )
    )
    story = stories.load(root=str(root)).get("US-33")
    written.append(
        gh.write_table(
            out / "us33.tex",
            ["", "Acceptance criterion of US-33"],
            [[str(i), c] for i, c in enumerate(story.criteria, start=1)],
            caption="The acceptance criteria of US-33, the story the redesign belongs to.",
            source=stories.STORIES_PATH,
            label="12:tab:us33",
            generator=GENERATOR,
            colspec="r L{0.85\\linewidth}",
        )
    )
    written.append(
        gh.write_table(
            out / "elevation.tex",
            ["Token", "Light", "Dark"],
            shadow_rows(css),
            caption="Shadow tokens, the only elevation the pages use.",
            source=STYLES,
            label="12:tab:elevation",
            generator=GENERATOR,
            colspec="L{0.20\\linewidth} L{0.34\\linewidth} L{0.34\\linewidth}",
        )
    )
    written.append(
        gh.write_table(
            out / "before-screens.tex",
            ["Screenshot", "Commit", "Added", "Data", "Same screen after"],
            before_rows(json.loads(read(root, BEFORE_SHOTS))),
            caption="Screenshots in the repository from before the redesign.",
            source=BEFORE_SHOTS,
            label="12:tab:before-screens",
            generator=GENERATOR,
            colspec="L{0.36\\linewidth} l l l L{0.20\\linewidth}",
        )
    )
    pr = json.loads(read(root, PR_JSON))
    nfiles, added, removed = numstat_totals(read(root, NUMSTAT))
    light, dark = theme(css, "light"), theme(css, "dark")
    hexes = comment_hexes(css)
    values: dict[str, object] = {
        **layout_values(css, read(root, NAVBAR), read(root, PILL)),
        "12-ease-out": ease(css, "ease-out"),
        "12-ease-spring": ease(css, "ease-spring"),
        "12-pair-count": len(CONTRAST_PAIRS),
        "12-check-count": 2 * len(CONTRAST_PAIRS),
        "12-failing": count_failing(css),
        "12-low-text-light": ratio(lowest["text-light"]),
        "12-low-text-dark": ratio(lowest["text-dark"]),
        "12-low-edge-light": ratio(lowest["edge-light"]),
        "12-low-edge-dark": ratio(lowest["edge-dark"]),
        "12-token-count": len(TOKEN_ROLES),
        "12-comment-hex-count": len(hexes),
        "12-comment-hex-differ": sum(1 for _, said, got in hexes if said != got),
        "12-primary-comment": "#" + dict((n, c) for n, c, _ in hexes)["primary"],
        "12-bg-light": f"#{to_hex(light['background'])}",
        "12-bg-dark": f"#{to_hex(dark['background'])}",
        "12-fg-light": f"#{to_hex(light['foreground'])}",
        "12-primary-light": f"#{to_hex(light['primary'])}",
        "12-primary-dark": f"#{to_hex(dark['primary'])}",
        "12-cta-light": f"#{to_hex(light['cta'])}",
        "12-glow-light": f"#{to_hex(light['glow'])}",
        "12-route-count": len(route_paths(tree)),
        "12-screenshot-count": len([n for n in screen_files if n.endswith(".webp")]),
        "12-screen-count": len(screens),
        "12-pr-number": pr["number"],
        "12-pr-merged": gh.format_date(pr["mergedAt"]),
        "12-pr-commit": pr["mergeCommit"][:7],
        "12-pr-files": nfiles,
        "12-pr-added": added,
        "12-pr-removed": removed,
        "12-serif-before": serif_family(before),
        "12-serif-after": serif_family(css),
        "12-us33-title": story.title,
        "12-us33-front": story.front,
        "12-us33-status": story.status or "no status",
        "12-phone-width": screen_widths(screen_files)[0],
        "12-desk-width": screen_widths(screen_files)[-1],
        "12-need-text": ratio(4.5),
        "12-need-edge": ratio(3.0),
    }
    written.append(
        gh.write_values(
            out / "values.tex",
            values,
            source=[
                STYLES,
                NAVBAR,
                PILL,
                ROUTE_TREE,
                SCREENS,
                PR_JSON,
                NUMSTAT,
                BEFORE,
                stories.STORIES_PATH,
                stories.STATUS_PATH,
            ],
            generator=GENERATOR,
        )
    )
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DOC-12's generator: the design system's numbers.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder for the generated .tex files")
    args = parser.parse_args(argv)
    for path in generate(args.out, stories.repo_root()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
