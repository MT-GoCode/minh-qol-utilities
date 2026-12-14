"""Loads a built bite in headless WebKit, fails on any error, and screenshots every beat whose concept changed.

A producer and its consumers. Pages in one browser step through the beats that need it, in parallel, and screenshot
each. A pool of processes compares each beat's light and dark pictures as soon as both exist. A beat needs it in a view
when its concept's key (build.py stamps it on the section: the concept's source, the page around it and this tool) is
not the key it last passed with there, or its picture is gone. .build/checked.json keeps those keys, written only when
every check passes, beside the pictures in .build/shots.

A thing drawn in a color that only one mode's background shows is lost in the other, whatever drew it. So everything
visible in one mode must be visible at the same place in the other. Visible means against the page background: text
on a filled shape is not compared. Colors do not depend on the window's shape, so only landscape is compared. Portrait
is stepped for its errors, and shot in light for the questions pinned on it.
"""
import asyncio
import io
import json
import math
import os
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import Error, async_playwright
from scipy.ndimage import maximum_filter

from . import BiteError
from .colors import HARNESS, MODES, ORIENTATIONS

GAP, STRIP = 8, 32
HEIGHT, WIDTH = {"landscape": 400, "portrait": 640}, 1960  # of a tile, and of a row of them
# Measured over every tool: antialiasing alone differs between the modes by at most 8 levels and 1 px.
SEEN, REACH = 8, 2
# A tint is as strong as its color. A 3:1 color is at least 89 levels from black and 106 from white (#595959, #959595),
# so a tint at 8 levels in one mode is at most 8 * 255 / 89 = 23 in the other.
CLEAR = 23
COMPARED = [("light", "landscape"), ("dark", "landscape")]
SHOT = [*COMPARED, ("light", "portrait")]  # every build keeps these; a grid can ask for the others
PAGES = 8  # measured: 137 beats in one browser take 14.6 s on 1 page, 4.5 s on 4 and 2.9 s on 8
FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"  # the beat is painted
OWN = "img, image:not(.bite-frames *, .bite-figure *), input, select"  # their colors are their own: covered to compare


def name(view: tuple[str, str]) -> str:
    return " ".join(view)


def check(index: Path, offset: int, out: Path, asked: list[tuple[str, str]]) -> tuple[str, list[str], dict]:
    """Checks what changed and keeps its pictures in out/shots. Returns the mode of the hour, every beat in order, and
    per view the beats whose picture changed. Page line n is bite.html line n - offset."""
    return asyncio.run(_check(index, offset, out, [*SHOT, *(v for v in asked if v not in SHOT)]))


async def _check(index: Path, offset: int, out: Path, views: list[tuple[str, str]]):
    errors: list[str] = []
    done_file = out / "checked.json"
    done = json.loads(done_file.read_text()) if done_file.exists() else {}
    shots: dict[tuple[str, str], dict[str, tuple[bytes, bytes]]] = {v: {} for v in views}  # beat -> (seen, compared)
    compared: dict[str, asyncio.Future] = {}
    pool = None

    def located(e: Error) -> str:
        lines = [int(n) - offset for n in re.findall(rf"/{re.escape(index.name)}(?:\?[^:\s]*)?:(\d+)", e.stack or "")]
        line = next((n for n in lines if n > 0), None)
        return f"bite.html:{line}: {e.message}" if line else e.message

    async def open_page(browser, view: tuple[str, str] | None):
        """A page of the bite in a view, or by the sun with None. It records every error, and loads nothing else."""
        orientation = view[1] if view else "landscape"
        where = "" if orientation == "landscape" else f"{orientation}: "
        page = await browser.new_page(viewport=dict(zip(("width", "height"), ORIENTATIONS[orientation])))

        async def route(r):
            if r.request.url.startswith(("data:", "blob:")) or r.request.url.partition("?")[0] == index.as_uri():
                await r.continue_()
            else:
                errors.append(f"loads {r.request.url}: a bite must be standalone")
                await r.abort()
        await page.route("**/*", route)
        page.on("pageerror", lambda e: errors.append(where + located(e)))
        page.on("console", lambda m: m.type in ("error", "warning") and errors.append(where + m.text))
        await page.goto(f"{index.as_uri()}?check" + (f"&mode={view[0]}" if view else ""))
        await page.wait_for_function("window.bite && (bite.ready || bite.error)")
        return page

    async def shoot(browser, view, todo: list[int], beats: list[str]):
        page = await open_page(browser, view)
        if errors:
            return
        own = page.locator(OWN)
        for i in todo:
            await page.evaluate("i => { try { bite.go(i, { instant: true }) } catch (e) { reportError(e) } }", i)
            await page.evaluate(FRAMES)
            if errors:
                return
            seen = await page.screenshot()
            kept = await page.screenshot(mask=[own], mask_color="#808080") if view in COMPARED and await own.count() else seen
            shots[view][beats[i]] = (seen, kept)
            if all(beats[i] in shots[v] for v in COMPARED):
                nonlocal pool
                pool = pool or ProcessPoolExecutor(os.cpu_count())
                light, dark = (shots[v][beats[i]][1] for v in COMPARED)
                compared[beats[i]] = asyncio.get_running_loop().run_in_executor(pool, _lost_both, beats[i], light, dark)

    async with async_playwright() as p:
        browser = await p.webkit.launch()
        try:
            # One page per orientation first: the beats, and the key of each beat's concept, which a version of a
            # section for one orientation makes different in the other.
            first = await asyncio.gather(*(open_page(browser, view) for view in (None, ("light", "portrait"))))
            if errors:
                raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))
            sun = await first[0].evaluate("document.documentElement.classList.contains('dark') ? 'dark' : 'light'")
            found = [await page.evaluate("bite.beats.map(b => [b.id, b.concept.section.dataset.key])") for page in first]
            beats = [b for b, _ in found[0]]
            if (other := [b for b, _ in found[1]]) != beats:
                raise BiteError(f"the beats differ: landscape has {', '.join(beats)}, portrait has {', '.join(other)}")
            keys = {o: [k for _, k in f] for o, f in zip(ORIENTATIONS, found)}
            await asyncio.gather(*(page.close() for page in first))
            todo = {v: [i for i, b in enumerate(beats) if done.get(name(v), {}).get(b) != keys[v[1]][i]
                        or not (out / "shots" / name(v) / f"{b.replace('/', ' ')}.png").exists()]
                    for v in views}
            # The pages go where the work is: each view gets a share of PAGES as large as its share of the beats.
            total = sum(map(len, todo.values()))
            jobs = []
            for v, items in todo.items():
                n = min(len(items), max(1, round(PAGES * len(items) / total))) if items else 0
                jobs += [shoot(browser, v, items[k::n], beats) for k in range(n)]
            await asyncio.gather(*jobs)
            lost = [m for f in compared.values() for m in await f if m]
        finally:
            await browser.close()
            if pool:
                pool.shutdown()
    errors += lost
    if errors:
        raise BiteError("page failed:\n  " + "\n  ".join(dict.fromkeys(errors)))

    changed = {}
    for v in views:
        folder = out / "shots" / name(v)
        folder.mkdir(parents=True, exist_ok=True)
        files = {b: folder / f"{b.replace('/', ' ')}.png" for b in beats}
        for old in set(folder.glob("*.png")) - set(files.values()):
            old.unlink()
        changed[v] = [b for b in beats if b in shots[v] and (not files[b].exists() or files[b].read_bytes() != shots[v][b][0])]
        for b, (seen, _) in shots[v].items():
            files[b].write_bytes(seen)
        done[name(v)] = dict(zip(beats, keys[v[1]]))
    done_file.write_text(json.dumps(done, indent=1))
    return sun, list(beats), changed


def _over(png: bytes, mode: str, levels: int) -> np.ndarray:
    """Where the picture differs from its background by more than levels, in any channel."""
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    bg = np.array(Image.new("RGB", (1, 1), HARNESS["bg"][MODES.index(mode)]).getpixel((0, 0)), dtype=np.uint8)
    return (np.maximum(a, bg) - np.minimum(a, bg)).max(axis=2) > levels


def _lost(beat: str, a: str, b: str, png_a: bytes, png_b: bytes) -> str | None:
    gone = _over(png_a, a, CLEAR) & ~maximum_filter(_over(png_b, b, SEEN), size=2 * REACH + 1)
    if not gone.any():
        return None
    ys, xs = np.nonzero(gone)
    return (f"{beat}: something drawn at x {xs.min()} to {xs.max() + 1}, y {ys.min()} to {ys.max() + 1} shows in {a} mode and not in "
            f"{b} mode. Its color there is the background's (a color from outside the list, a wash too close to it, an unlit face), "
            f"or it is drawn by a clock or an unseeded random number")


def _lost_both(beat: str, light: bytes, dark: bytes) -> list[str | None]:
    return [_lost(beat, "light", "dark", light, dark), _lost(beat, "dark", "light", dark, light)]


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
