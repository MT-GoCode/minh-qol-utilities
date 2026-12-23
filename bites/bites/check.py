"""Loads a built bite in headless WebKit, fails on any error, and screenshots every beat whose concept changed.

Pages in one browser step through the beats that need it, in parallel, in every view (a window size) asked for,
and screenshot each. A beat needs it in a view when its concept's key (build.py stamps it on the section: the concept's source, the
page around it and this tool) is not the key it last passed with there, or its picture is gone. .build/checked.json
keeps those keys, written only when every check passes, beside the pictures in .build/shots.
"""
import asyncio
import json
import math
import io
import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import Error, async_playwright

from . import BiteError
from .colors import VIEWS

GAP, STRIP = 8, 32
HEIGHT, WIDTH = {"landscape": 400, "portrait": 640, "laptop": 480, "phone": 420}, 1960  # of a tile, and of a row of them
PAGES = 8  # measured: 137 beats in one browser take 14.6 s on 1 page, 4.5 s on 4 and 2.9 s on 8
FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"  # the beat is painted


def check(index: Path, offset: int, out: Path, views: tuple[str, ...]) -> tuple[list[str], dict[str, list[str]]]:
    """Checks what changed and keeps its pictures in out/shots. Returns every beat in order, and per view the
    beats whose picture changed. Page line n is bite.html line n - offset."""
    try:
        return asyncio.run(_check(index, offset, out, views))
    except Error as e:  # the browser itself failed: a crashed page, a timeout
        raise BiteError(f"page failed: {e.message}") from e


async def _check(index: Path, offset: int, out: Path, views: tuple[str, ...]):
    errors: list[str] = []
    done_file = out / "checked.json"
    done = json.loads(done_file.read_text()) if done_file.exists() else {}
    shots: dict[str, dict[str, bytes]] = {o: {} for o in views}

    def located(e: Error) -> str:
        lines = [int(n) - offset for n in re.findall(rf"/{re.escape(index.name)}(?:\?[^:\s]*)?:(\d+)", e.stack or "")]
        line = next((n for n in lines if n > 0), None)
        return f"bite.html:{line}: {e.message}" if line else e.message

    async def open_page(browser, view: str):
        """A page of the bite. It records every error, and loads nothing else."""
        where = "" if view == views[0] else f"{view}: "
        page = await browser.new_page(viewport=dict(zip(("width", "height"), VIEWS[view])))

        async def route(r):
            if r.request.url.startswith(("data:", "blob:")) or r.request.url.partition("?")[0] == index.as_uri():
                await r.continue_()
            else:
                errors.append(f"loads {r.request.url}: a bite must be standalone")
                await r.abort()
        await page.route("**/*", route)
        page.on("pageerror", lambda e: errors.append(where + located(e)))
        page.on("console", lambda m: m.type in ("error", "warning") and errors.append(where + m.text))
        await page.goto(f"{index.as_uri()}?check")
        await page.wait_for_function("window.bite && (bite.ready || bite.error)")
        return page

    async def shoot(browser, view: str, todo: list[int], beats: list[str]):
        page = await open_page(browser, view)
        for i in todo:
            if errors:
                return
            await page.evaluate("i => { try { bite.go(i, { instant: true }) } catch (e) { reportError(e) } }", i)
            await page.evaluate(FRAMES)
            shots[view][beats[i]] = await page.screenshot()

    async with async_playwright() as p:
        browser = await p.webkit.launch()
        try:
            # One page per view first: the beats, and the key of each beat's concept. A section kept for one
            # orientation only (data-for) is its own concept with its own key, so a beat's key can differ between them.
            first = await asyncio.gather(*(open_page(browser, o) for o in views))
            if errors:
                raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))
            found = [await page.evaluate("bite.beats.map(b => [b.id, b.concept.section.dataset.key])") for page in first]
            # The page is black: a bite that paints its own background hides what is drawn in its colors.
            painted = await first[0].evaluate("[document.documentElement, document.body].map(n => getComputedStyle(n).backgroundColor)")
            if painted[0] != "rgb(0, 0, 0)" or painted[1] not in ("rgba(0, 0, 0, 0)", "rgb(0, 0, 0)"):
                raise BiteError(f"the page background is {' and '.join(painted)}, and a bite is drawn on black. Leave the page background alone")
            if any(k is None for f in found for _, k in f):
                raise BiteError("a <section> has no key from the build, so it could never be checked again. Write it as <section data-concept=...>")
            beats = [b for b, _ in found[0]]
            for view, f in zip(views[1:], found[1:]):
                if (other := [b for b, _ in f]) != beats:
                    raise BiteError(f"the beats differ: {views[0]} has {', '.join(beats)}, {view} has {', '.join(other)}")
            keys = {o: [k for _, k in f] for o, f in zip(views, found)}
            await asyncio.gather(*(page.close() for page in first))
            todo = {o: [i for i, b in enumerate(beats) if done.get(o, {}).get(b) != keys[o][i]
                        or not (out / "shots" / o / f"{b.replace('/', ' ')}.png").exists()]
                    for o in views}
            # The pages go where the work is: every view with work gets one, and each further page goes to the
            # one with the most beats per page, to PAGES in all.
            pages = {o: 1 for o, items in todo.items() if items}
            while pages and sum(pages.values()) < PAGES:
                o = max(pages, key=lambda o: len(todo[o]) / pages[o])
                if len(todo[o]) <= pages[o]:
                    break
                pages[o] += 1
            # Each page takes a run of neighbouring beats, so a concept's scene is built on one page, not on every page.
            runs = [(o, todo[o][len(todo[o]) * k // n:len(todo[o]) * (k + 1) // n]) for o, n in pages.items() for k in range(n)]
            ran = await asyncio.gather(*(shoot(browser, o, items, beats) for o, items in runs), return_exceptions=True)
            if failed := next((r for r in ran if isinstance(r, BaseException)), None):
                raise failed
        finally:
            await browser.close()
    if errors:
        raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))

    changed = {}
    for o in views:
        folder = out / "shots" / o
        folder.mkdir(parents=True, exist_ok=True)
        files = {b: folder / f"{b.replace('/', ' ')}.png" for b in beats}
        for old in set(folder.glob("*.png")) - set(files.values()):
            old.unlink()
        changed[o] = [b for b in beats if b in shots[o] and (not files[b].exists() or files[b].read_bytes() != shots[o][b])]
        for b, png in shots[o].items():
            files[b].write_bytes(png)
        done[o] = dict(zip(beats, keys[o]))
    part = done_file.with_suffix(".part")  # a build stopped while writing leaves the last good list
    part.write_text(json.dumps(done, indent=1))
    os.replace(part, done_file)
    return beats, changed


def grid(groups: list[tuple[str, str, list[bytes]]], status: str) -> Image.Image:
    """One picture: the status, then per group its label and a grid of its beats. A group is (label, view, beats)."""
    font, rows, height, widest = ImageFont.load_default(size=18), [], STRIP, 0
    for label, view, shots in groups:
        rows.append((height, label, None))
        height += STRIP
        tiles = [Image.open(io.BytesIO(s)).convert("RGB") for s in shots]
        h = HEIGHT[view]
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
