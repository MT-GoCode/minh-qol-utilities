"""Loads a built bite in headless WebKit in both modes, fails on any error, and screenshots every beat.

A thing drawn in a color that only one mode's background shows is lost in the other, whatever drew it.
So everything visible in one mode must be visible at the same place in the other. Visible means against the
page background: text on a filled shape is not compared.
"""
import io
import math
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from playwright.sync_api import Error, sync_playwright

from . import BiteError
from .colors import HARNESS, MODES

VIEW = {"width": 1280, "height": 800}  # the runtime's fixed page size (bite.css)
COLS, TILE, GAP, STRIP = 3, (640, 400), 8, 32
# Measured over every tool: antialiasing alone differs between the modes by at most 8 levels and 1 px.
SEEN, REACH = 8, 2
# A tint is as strong as its color. A 3:1 color is at least 89 levels from black and 106 from white (#595959, #959595),
# so a tint at 8 levels in one mode is at most 8 * 255 / 89 = 23 in the other.
CLEAR = 23


def check(index: Path, offset: int) -> dict[str, bytes]:
    """Beat id -> PNG of that beat at its end state, in the mode of the hour. Page line n is bite.html line n - offset."""
    errors: list[str] = []

    def route(r):
        if r.request.url.startswith(("data:", "blob:")) or r.request.url.partition("?")[0] == index.as_uri():
            r.continue_()
        else:
            errors.append(f"loads {r.request.url}: a bite must be standalone")
            r.abort()

    def located(e: Error) -> str:
        lines = [int(n) - offset for n in re.findall(rf"/{re.escape(index.name)}:(\d+)", e.stack or "")]
        line = next((n for n in lines if n > 0), None)
        return f"bite.html:{line}: {e.message}" if line else e.message

    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(viewport=VIEW)
        page.route("**/*", route)
        page.on("pageerror", lambda e: errors.append(located(e)))
        page.on("console", lambda m: m.type in ("error", "warning") and errors.append(m.text))

        def visit(query: str) -> tuple[dict[str, bytes], dict[str, bytes]]:
            """Every beat as seen, and every beat with images and native controls covered: their colors are their own."""
            seen, drawn = {}, {}
            page.goto(index.as_uri() + query)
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

        try:
            shots, here = visit("")
            if not errors:
                mode = page.evaluate("document.documentElement.classList.contains('dark') ? 'dark' : 'light'")
                other = MODES[1 - MODES.index(mode)]
                _, there = visit(f"?mode={other}")
                errors += [lost for beat in there for a, b, x, y in ((mode, other, here, there), (other, mode, there, here))
                           if (lost := _lost(beat, a, b, x[beat], y[beat]))]
        except Error as e:
            errors.append(e.message)
        browser.close()
    if errors:
        raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))
    return shots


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


def grid(shots: list[bytes], status: str) -> Image.Image:
    rows = math.ceil(len(shots) / COLS)
    cols = min(COLS, len(shots))
    sheet = Image.new("RGB", (cols * (TILE[0] + GAP) - GAP, STRIP + rows * (TILE[1] + GAP) - GAP), "#8a877d")
    ImageDraw.Draw(sheet).text((10, 5), status, fill="white", font=ImageFont.load_default(size=18))
    for k, shot in enumerate(shots):
        at = (k % COLS * (TILE[0] + GAP), STRIP + k // COLS * (TILE[1] + GAP))
        sheet.paste(Image.open(io.BytesIO(shot)).convert("RGB").resize(TILE, Image.LANCZOS), at)
    return sheet
