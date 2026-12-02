"""Loads a built bite in headless WebKit in every view, fails on any error, and screenshots every beat.

A thing drawn in a color that only one mode's background shows is lost in the other, whatever drew it.
So everything visible in one mode must be visible at the same place in the other. Visible means against the
page background: text on a filled shape is not compared.
"""
import io
import math
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from playwright.sync_api import Error, sync_playwright

from . import BiteError
from .colors import HARNESS, MODES, ORIENTATIONS

GAP, STRIP = 8, 32
HEIGHT, WIDTH = {"landscape": 400, "portrait": 640}, 1960  # of a tile, and of a row of them
# Measured over every tool: antialiasing alone differs between the modes by at most 8 levels and 1 px.
SEEN, REACH = 8, 2
# A tint is as strong as its color. A 3:1 color is at least 89 levels from black and 106 from white (#595959, #959595),
# so a tint at 8 levels in one mode is at most 8 * 255 / 89 = 23 in the other.
CLEAR = 23


def check(index: Path, offset: int) -> tuple[str, dict[tuple[str, str], dict[str, bytes]]]:
    """The mode of the hour, and per view: beat id -> PNG of that beat at its end state. Page line n is bite.html line n - offset."""
    with ThreadPoolExecutor() as pool:  # a browser per orientation
        runs = list(pool.map(lambda orientation: _visit(index, offset, orientation), ORIENTATIONS))
    for orientation, (_, _, errors) in zip(ORIENTATIONS, runs):
        if errors:
            where = "" if orientation == "landscape" else f"{orientation}: "
            raise BiteError("page failed:\n  " + "\n  ".join(where + e for e in dict.fromkeys(errors)))
    beats = [list(shots[sun]) for sun, shots, _ in runs]
    if beats[0] != beats[1]:
        raise BiteError(f"the beats differ: landscape has {', '.join(beats[0])}, portrait has {', '.join(beats[1])}")
    return runs[0][0], {(mode, orientation): shots[mode] for orientation, (_, shots, _) in zip(ORIENTATIONS, runs) for mode in MODES}


def _visit(index: Path, offset: int, orientation: str) -> tuple[str, dict[str, dict[str, bytes]], list[str]]:
    """The mode of the hour, per mode: beat id -> PNG, and the errors."""
    errors: list[str] = []

    def route(r):
        if r.request.url.startswith(("data:", "blob:")) or r.request.url.partition("?")[0] == index.as_uri():
            r.continue_()
        else:
            errors.append(f"loads {r.request.url}: a bite must be standalone")
            r.abort()

    def located(e: Error) -> str:
        lines = [int(n) - offset for n in re.findall(rf"/{re.escape(index.name)}(?:\?[^:\s]*)?:(\d+)", e.stack or "")]
        line = next((n for n in lines if n > 0), None)
        return f"bite.html:{line}: {e.message}" if line else e.message

    def shoot(page, query: str) -> tuple[dict[str, bytes], dict[str, bytes]]:
        """Every beat as seen, and every beat with images and native controls covered: their colors are their own."""
        seen, drawn = {}, {}
        page.goto(f"{index.as_uri()}?check{query}")
        page.wait_for_function("window.bite && (bite.ready || bite.error)")
        own = page.locator("img, image:not(.bite-frames *, .bite-figure *), input, select")
        for i, beat in enumerate([] if errors else page.evaluate("bite.beats.map(b => b.id)")):
            page.evaluate("i => { try { bite.go(i, { instant: true }) } catch (e) { reportError(e) } }", i)
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            if errors:
                break
            seen[beat] = drawn[beat] = page.screenshot()
            if own.count():
                drawn[beat] = page.screenshot(mask=[own], mask_color="#808080")
        return seen, drawn

    sun, seen, drawn = "", {}, {}
    with sync_playwright() as p:
        browser = p.webkit.launch()
        try:
            page = browser.new_page(viewport=dict(zip(("width", "height"), ORIENTATIONS[orientation])))
            page.route("**/*", route)
            page.on("pageerror", lambda e: errors.append(located(e)))
            page.on("console", lambda m: m.type in ("error", "warning") and errors.append(m.text))
            first = shoot(page, "")
            if not errors:
                sun = page.evaluate("document.documentElement.classList.contains('dark') ? 'dark' : 'light'")
                other = MODES[1 - MODES.index(sun)]
                seen[sun], drawn[sun] = first
                seen[other], drawn[other] = shoot(page, f"&mode={other}")
            if not errors:
                errors += [lost for beat in drawn[other] for a, b in (MODES, MODES[::-1])
                           if (lost := _lost(beat, a, b, drawn[a][beat], drawn[b][beat]))]
        except Error as e:
            errors.append(e.message)
        browser.close()
    return sun, seen, errors


def _over(png: bytes, mode: str, levels: int) -> Image.Image:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    r, g, b = ImageChops.difference(img, Image.new("RGB", img.size, HARNESS["bg"][MODES.index(mode)])).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > levels else 0)


def _lost(beat: str, a: str, b: str, png_a: bytes, png_b: bytes) -> str | None:
    near_b = _over(png_b, b, SEEN).filter(ImageFilter.MaxFilter(2 * REACH + 1))
    box = ImageChops.subtract(_over(png_a, a, CLEAR), near_b).getbbox()
    return box and (f"{beat}: something drawn at x {box[0]} to {box[2]}, y {box[1]} to {box[3]} shows in {a} mode and not in "
                    f"{b} mode. Its color there is the background's (a color from outside the list, a wash too close to it, an unlit face), "
                    f"or it is drawn by a clock or an unseeded random number")


def grid(groups: list[tuple[str, str, list[bytes]]], status: str) -> Image.Image:
    """One picture: the status, then per group its label and a grid of its beats. A group is (label, orientation, beats)."""
    font, rows, height, widest = ImageFont.load_default(size=18), [], STRIP, 0
    for label, orientation, shots in groups:
        rows.append((height, label, None))
        height += STRIP
        tiles = [Image.open(io.BytesIO(s)).convert("RGB") for s in shots]
        h = HEIGHT[orientation]
        w = h * tiles[0].width // tiles[0].height
        cols = (WIDTH + GAP) // (w + GAP)
        for k, tile in enumerate(tiles):
            rows.append((height + k // cols * (h + GAP), None, (k % cols * (w + GAP), tile.resize((w, h), Image.LANCZOS))))
        height += math.ceil(len(tiles) / cols) * (h + GAP)
        widest = max(widest, min(cols, len(tiles)) * (w + GAP) - GAP)
    sheet = Image.new("RGB", (max(widest, 640), height), "#8a877d")
    draw = ImageDraw.Draw(sheet)
    draw.text((10, 5), status, fill="white", font=font)
    for y, label, tile in rows:
        if label:
            draw.text((10, y + 5), label, fill="white", font=font)
        else:
            sheet.paste(tile[1], (tile[0], y))
    return sheet
