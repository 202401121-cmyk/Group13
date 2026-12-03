"""DOC-14: makes the user guide's screenshots from the team's screens in docs/design/ui/ (WebP, 1440 px wide shots
saved at 720 px, light theme, mock mode with sample data only).

Each picture is cut at the dark footer (or at a set height, for long pages) and saved as a JPEG in ../images/. The
account page's sample email address is covered with a plain box: the document holds no email address, not even a
made-up one. Nothing else is changed.

It needs Pillow, which the documentation tools' environment does not have, so it is run by hand, not by build.py:
    C:\\mtv\\fontvenv\\Scripts\\python docs/submission/14-guide/source/convert_screens.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
SRC = REPO / "docs" / "design" / "ui"
OUT = HERE.parent / "images"

# screen name: (top, the most height to keep or None for "up to the footer")
SCREENS: dict[str, tuple[int, int | None]] = {
    "home": (0, 760),
    "request": (0, None),
    "understood": (0, None),
    "criteria": (0, None),
    "questions": (0, 470),
    "brief": (0, None),
    "research-progress": (0, None),
    "results": (0, 830),
    "results-empty": (0, None),
    "saved-search": (0, 400),
    "sign-in": (0, None),
    "my-searches": (0, None),
    "account": (0, 1180),
    "privacy": (0, 900),
}
# The sample address on the account page, in the 720 px picture: (left, top, right, bottom).
REDACT = {"account": [(128, 124, 206, 143)]}


def footer_top(im: Image.Image) -> int:
    """The first row whose mean brightness is below 60: the top of the dark footer (light theme)."""
    grey = im.convert("L")
    w, h = grey.size
    for y in range(h):
        if sum(grey.getpixel((x, y)) for x in range(0, w, 8)) / len(range(0, w, 8)) < 60:  # type: ignore[misc]
            return y
    return h


def convert(name: str, top: int, height: int | None) -> Path:
    im = Image.open(SRC / f"{name}-1440-light.webp").convert("RGB")
    bottom = footer_top(im) if height is None else min(top + height, footer_top(im))
    im = im.crop((0, top, im.width, bottom))
    draw = ImageDraw.Draw(im)
    for box in REDACT.get(name, []):
        draw.rectangle(box, fill=(225, 228, 232), outline=(170, 175, 182))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.jpg"
    im.save(path, "JPEG", quality=85, optimize=True)  # codespell:ignore optimize
    return path


def main() -> None:
    for name, (top, height) in SCREENS.items():
        print("wrote", convert(name, top, height).relative_to(REPO))


if __name__ == "__main__":
    main()
