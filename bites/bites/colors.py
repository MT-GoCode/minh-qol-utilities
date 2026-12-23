"""The colors of a bite: one list in bite.html plus the harness's own bg, ink and grid. A bite is drawn on black."""
import builtins
import keyword
import re

from . import BiteError, blank

HARNESS = {"bg": "#000000", "ink": "#ffffff", "grid": "#737373"}
ORIENTATIONS = ("landscape", "portrait")
# The windows a build can check: two for Bites.app, which a build checks by default, and two for a card. The runtime fills any window.
VIEWS = {"landscape": (1280, 800), "portrait": (450, 800),  # Bites.app, at 16:10 and 9:16
         "laptop": (728, 600), "phone": (360, 420)}  # a card in T3 Code: its text column by card.html's HEIGHT, and its phone limit
RESERVED = {*HARNESS, "np", "plt", "fig", "ax", "beat", "portrait", *keyword.kwlist, *dir(builtins)}  # a name is also a Python variable
MIN_CONTRAST = 3  # WCAG 2.1, 1.4.11: graphics against what is next to them

STYLE = re.compile(r"<style\b.*?</style>", re.S)
COLOR = re.compile(r"--([a-z]+)\s*:\s*(#(?i:[0-9a-f]{6}))\s*;")
# Prose and code blocks may hold "#123" or "0x7ffe12". Tags, styles and scripts may not.
CODE = re.compile(r"(<pre\b[^>]*>)(.*?)(?=</pre>)", re.S)
PROSE = re.compile(r"(<(?:script|style)\b.*?</(?:script|style)>)|(?<=>)[^<]+", re.S)
USE = re.compile(r"var\(--([\w-]+)")
LITERAL = re.compile(r"(?<![&\w])#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b|\b0x[0-9a-f]{6}\b|(?<![.\w])(?:rgb|hsl)a?\(", re.I)


def _luminance(color: str) -> float:
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    low, high = sorted((_luminance(a), _luminance(b)))
    return (high + 0.05) / (low + 0.05)


def _wash(name: str) -> bool:
    """A wash is a pale fill: it needs no contrast, and no plot draws a line or a bar in it."""
    return name.startswith("wash")


def cycle(palette: dict[str, str]) -> list[str]:
    """The names of the colors a plot takes in turn: the list in order, in every tool."""
    return [n for n in palette if n not in HARNESS and not _wash(n)] or ["ink"]


def parse(src: str) -> tuple[dict[str, str], str]:
    """({name: hex}, the source without the color list, line for line)."""
    def fail(at: int, msg: str):
        raise BiteError(f"bite.html:{src.count(chr(10), 0, at) + 1}: {msg}")

    palette = dict(HARNESS)
    lists = [m for m in STYLE.finditer(src) if COLOR.search(m.group())]
    if len(lists) > 1:
        fail(lists[1].start(), "a second color list. All colors go in one <style>")
    if lists:
        for m in COLOR.finditer(src, lists[0].start(), lists[0].end()):
            name = m.group(1)
            if name in RESERVED or name in palette:
                fail(m.start(), f"the color name '{name}' is already taken")
            value = palette[name] = m.group(2).lower()
            ratio = contrast(value, palette["bg"])
            if ratio < MIN_CONTRAST and not _wash(name):
                fail(m.start(), f"--{name} is hard to see: {value} has contrast {ratio:.1f} against the black "
                                f"background, the minimum is {MIN_CONTRAST}")
        body = lists[0]
        rest_of_list = COLOR.sub(blank, body.group())
        if m := re.search(r"--[\w-]+\s*:", rest_of_list):
            fail(body.start() + m.start(), "a color is `--name: #rrggbb;` with a name of lowercase letters")
        src = src[:body.start()] + rest_of_list + src[body.end():]
    spaces = lambda text: re.sub(r"[^\n]", " ", text)
    rest = CODE.sub(lambda m: m.group(1) + spaces(m.group(2)), src)
    rest = PROSE.sub(lambda m: m.group(1) or spaces(m.group()), rest)
    if m := re.search(r"light-dark\(", rest):
        fail(m.start(), "bites draw on black only: a color is `--name: #rrggbb;` with a name of lowercase letters")
    if m := LITERAL.search(rest):
        fail(m.start(), f"the color {m.group()} is outside the color list")
    for m in USE.finditer(rest):
        if m.group(1) not in palette and not re.search(rf"--{m.group(1)}\s*:", rest):
            fail(m.start(), f"no color named '{m.group(1)}'")
    return palette, src


def css(palette: dict[str, str]) -> str:
    return ":root{" + "".join(f"--{n}:{v};" for n, v in palette.items()) + "color-scheme:dark;}"
