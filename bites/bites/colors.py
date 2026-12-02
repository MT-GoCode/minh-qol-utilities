"""The colors of a bite: one light-dark list in bite.html plus the harness's own bg, ink and grid."""
import builtins
import keyword
import re

from . import BiteError, blank

HARNESS = {"bg": ("#ffffff", "#000000"), "ink": ("#000000", "#ffffff"), "grid": ("#8c8c8c", "#737373")}
MODES = ("light", "dark")
ORIENTATIONS = {"landscape": (1280, 800), "portrait": (450, 800)}  # checked at 16:10 and 9:16, the runtime fills any window
VIEWS = [(mode, orientation) for orientation in ORIENTATIONS for mode in MODES]
RESERVED = {*HARNESS, "np", "plt", "fig", "ax", "beat", "portrait", *keyword.kwlist, *dir(builtins)}  # a name is also a Python variable
MIN_CONTRAST = 3  # WCAG 2.1, 1.4.11: graphics against what is next to them

STYLE = re.compile(r"<style\b.*?</style>", re.S)
COLOR = re.compile(r"--([a-z]+)\s*:\s*light-dark\(\s*(#(?i:[0-9a-f]{6}))\s*,\s*(#(?i:[0-9a-f]{6}))\s*\)\s*;")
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


def parse(src: str) -> tuple[dict[str, dict[str, str]], str]:
    """({mode: {name: hex}}, the source without the color list, line for line)."""
    def fail(at: int, msg: str):
        raise BiteError(f"bite.html:{src.count(chr(10), 0, at) + 1}: {msg}")

    palette = {mode: {n: pair[i] for n, pair in HARNESS.items()} for i, mode in enumerate(MODES)}
    lists = [m for m in STYLE.finditer(src) if COLOR.search(m.group())]
    if len(lists) > 1:
        fail(lists[1].start(), "a second color list. All colors go in one <style>")
    if lists:
        for m in COLOR.finditer(src, lists[0].start(), lists[0].end()):
            name = m.group(1)
            if name in RESERVED or name in palette["light"]:
                fail(m.start(), f"the color name '{name}' is already taken")
            for i, mode in enumerate(MODES):
                value = palette[mode][name] = m.group(2 + i).lower()
                ratio = contrast(value, palette[mode]["bg"])
                if ratio < MIN_CONTRAST and not _wash(name):
                    fail(m.start(), f"--{name} is hard to see in {mode} mode: {value} has contrast {ratio:.1f} "
                                    f"against {palette[mode]['bg']}, the minimum is {MIN_CONTRAST}")
        body = lists[0]
        src = src[:body.start()] + COLOR.sub(blank, body.group()) + src[body.end():]
    spaces = lambda text: re.sub(r"[^\n]", " ", text)
    rest = CODE.sub(lambda m: m.group(1) + spaces(m.group(2)), src)
    rest = PROSE.sub(lambda m: m.group(1) or spaces(m.group()), rest)
    if m := re.search(r"light-dark\(", rest):
        fail(m.start(), "a color is `--name: light-dark(#rrggbb, #rrggbb);` with a name of lowercase letters")
    if m := LITERAL.search(rest):
        fail(m.start(), f"the color {m.group()} is outside the color list")
    for m in USE.finditer(rest):
        if m.group(1) not in palette["light"] and not re.search(rf"--{m.group(1)}\s*:", rest):
            fail(m.start(), f"no color named '{m.group(1)}'")
    return palette, src


def css(palette: dict[str, dict[str, str]]) -> str:
    def block(mode: str) -> str:
        return "".join(f"--{n}:{v};" for n, v in palette[mode].items()) + f"color-scheme:{mode};"
    return f":root{{{block('light')}}}:root.dark{{{block('dark')}}}"
