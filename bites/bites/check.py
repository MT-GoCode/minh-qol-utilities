"""Loads a built bite in headless WebKit, fails on any error, and screenshots every beat into one grid."""
import io
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import Error, sync_playwright

from . import BiteError

VIEW = {"width": 1280, "height": 800}  # the runtime's fixed page size (bite.css)
COLS, TILE, GAP, STRIP = 3, (640, 400), 8, 32


def check(index: Path, offset: int) -> dict[str, bytes]:
    """Beat id -> PNG of that beat at its end state. Page line n is bite.html line n - offset."""
    errors: list[str] = []
    shots: dict[str, bytes] = {}

    def route(r):
        if r.request.url.startswith(("data:", "blob:")) or r.request.url == index.as_uri():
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
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        try:
            page.goto(index.as_uri())
            page.wait_for_function("window.bite && (bite.ready || bite.error)")
            ids = page.evaluate("bite.beats.map(b => b.id)")
            for i, beat in enumerate([] if errors else ids):
                page.evaluate("i => bite.go(i, { instant: true })", i)
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                shots[beat] = page.screenshot()
            if not errors and (failed := page.evaluate("bite.error")):
                errors.append(failed)
        except Error as e:
            errors.append(e.message)
        browser.close()
    if errors:
        raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))
    return shots


def grid(shots: list[bytes], status: str) -> Image.Image:
    rows = math.ceil(len(shots) / COLS)
    cols = min(COLS, len(shots))
    sheet = Image.new("RGB", (cols * (TILE[0] + GAP) - GAP, STRIP + rows * (TILE[1] + GAP) - GAP), "#8a877d")
    ImageDraw.Draw(sheet).text((10, 5), status, fill="white", font=ImageFont.load_default(size=18))
    for k, shot in enumerate(shots):
        at = (k % COLS * (TILE[0] + GAP), STRIP + k // COLS * (TILE[1] + GAP))
        sheet.paste(Image.open(io.BytesIO(shot)).convert("RGB").resize(TILE, Image.LANCZOS), at)
    return sheet
