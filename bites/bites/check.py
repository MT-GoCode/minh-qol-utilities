"""Loads a built bite in headless WebKit, fails on any error, and screenshots every beat."""
import math
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from . import BiteError

VIEW = {"width": 1280, "height": 800}
# 3 x 2 tiles of 640 x 400. Claude scales an image to at most 1568 px on the long side, which keeps
# each tile about 520 px wide: the bar text and labels stay readable.
COLS, ROWS, TILE = 3, 2, (640, 400)


def check(index: Path, out: Path) -> tuple[list[str], list[Path]]:
    errors: list[str] = []
    for old in [*out.glob("shot-*.png"), *out.glob("grid-*.png")]:
        old.unlink()
    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(viewport=VIEW)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.goto(index.as_uri())
        page.wait_for_function("window.bite && (window.bite.ready || window.bite.error)")
        if errors or page.evaluate("bite.error"):
            raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors or [page.evaluate("bite.error")])))
        ids = page.evaluate("bite.beats.map(b => b.id)")
        shots = []
        for i in range(len(ids)):
            page.evaluate("i => bite.go(i, { instant: true })", i)
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            shot = out / f"shot-{i + 1:02d}.png"
            page.screenshot(path=shot)
            shots.append(shot)
        browser.close()
    if errors:
        raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))
    return ids, _grids(shots, out)


def _grids(shots: list[Path], out: Path) -> list[Path]:
    per = COLS * ROWS
    grids = []
    for g in range(math.ceil(len(shots) / per)):
        chunk = shots[g * per:(g + 1) * per]
        rows = math.ceil(len(chunk) / COLS)
        sheet = Image.new("RGB", (TILE[0] * COLS + 8 * (COLS - 1), TILE[1] * rows + 8 * (rows - 1)), "#8a877d")
        for k, shot in enumerate(chunk):
            tile = Image.open(shot).convert("RGB").resize(TILE, Image.LANCZOS)
            sheet.paste(tile, ((k % COLS) * (TILE[0] + 8), (k // COLS) * (TILE[1] + 8)))
        path = out / f"grid-{g + 1}.png"
        sheet.save(path)
        grids.append(path)
    return grids
