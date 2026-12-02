"""bite.html -> index.html (standalone) + .build/{meta.json, grid.png, shots/, cache/}."""
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import RUNTIME, BiteError, code, colors, tikz
from .check import check, grid

# A block these patterns miss stays raw in the page, and the runtime fails on it.
BLOCK = re.compile(r"""<script\b[^>]*\btype=["']?text/(tikz|mpl)\b[^>]*>(.*?)</script>"""
                   r"""|(<pre\b[^>]*\bdata-lang=["']?([^"'\s>]+)[^>]*>)(.*?)</pre>""", re.S)
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
META = re.compile(r"""<meta\b[^>]*\bname=["']?tags\b[^>]*>""")
CONTENT = re.compile(r"""\bcontent=(["'])(.*?)\1""")
COMPILERS = {"tikz": Path(tikz.__file__), "mpl": Path(__file__).with_name("mpl_runner.py")}


def _mpl(block: str, first_line: int, palette: dict[str, str]) -> list[tuple[str | None, str]]:
    run = subprocess.run([sys.executable, "-P", "-m", "bites.mpl_runner", json.dumps(palette)], input=textwrap.dedent(block),
                         capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": "0"})
    out = json.loads(run.stdout) if run.stdout.strip() else {"error": run.stderr.strip(), "line": 1}
    if "error" in out:
        raise BiteError(f"bite.html:{first_line + out['line'] - 1}: mpl: {out['error']}")
    return [tuple(f) for f in out["frames"]]


def _svg(svg: str, prefix: str) -> str:
    svg = re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->", "", svg, flags=re.S).strip()
    # matplotlib's one rule, `*{...}`, would style every svg in the page. Its root inherits it down instead.
    if rule := re.search(r"<style[^>]*>\s*\*\{([^}]*)\}\s*</style>", svg):
        svg = svg.replace(rule.group(), "").replace("<svg ", f'<svg style="{rule.group(1)}" ', 1)
    assert "<style" not in svg, "a stylesheet in a generated svg applies to the whole page"
    svg = re.sub(r"""(\bid=["'])""", rf"\g<1>{prefix}-", svg)
    svg = re.sub(r"""(href=["']#)""", rf"\g<1>{prefix}-", svg)
    return re.sub(r"(url\(#)", rf"\g<1>{prefix}-", svg).replace("\n", " ")


def _frames_html(frames: dict[str, list], prefix: str) -> str:
    """frames[mode] is the block's [beat name, svg] list. The page shows the svg of its mode."""
    names = [n for n, _ in frames["light"]]
    both = ["".join(f'<div class="mode-{mode}">{_svg(frames[mode][k][1], f"{prefix}-{mode}-{k}")}</div>'
                    for mode in colors.MODES) for k in range(len(names))]
    if names[0] is None:
        return f'<div class="stage bite-figure">{both[0]}</div>'
    inner = "".join(f'<div data-beat="{html.escape(n)}">{s}</div>' for n, s in zip(names, both))
    return f'<div class="stage bite-frames">{inner}</div>'


def _replace(path: Path, text: str) -> None:
    part = path.with_suffix(".part")
    part.write_text(text)
    os.replace(part, path)


def _pre(tag: str, lang: str, raw: str, first_line: int) -> str:
    tag = re.sub(r"""\bclass=(["'])""", r"class=\1code ", tag) if "class=" in tag else tag.replace("<pre", '<pre class="code"', 1)
    return f"{tag}{code.highlight(lang, raw, first_line)}</pre>"


def _sun(localtime: str) -> str:
    """Latitude and longitude of the time zone's city, from macOS's own time zone table."""
    zone = localtime.split("/zoneinfo/")[1]
    row = next((l.split("\t") for l in Path("/usr/share/zoneinfo/zone.tab").read_text().splitlines()
                if l.split("\t")[2:3] == [zone]), None)
    if not row:
        raise BiteError(f"the time zone {zone} has no city in zone.tab, so day and night are unknown")
    def degrees(s: str) -> float:  # +DDMM, +DDDMM, +DDMMSS or +DDDMMSS
        d = len(s) - 1 - (2 if len(s) in (5, 6) else 4)
        return (1 if s[0] == "+" else -1) * (int(s[1:1 + d]) + int(s[1 + d:3 + d]) / 60 + int(s[3 + d:] or 0) / 3600)
    return ",".join(str(degrees(s)) for s in re.findall(r"[+-]\d+", row[1]))


def build(bite: Path) -> str:
    t0 = time.time()
    if not re.fullmatch(r"[a-z0-9-]+", bite.stem):
        raise BiteError(f"'{bite.stem}' cannot be a bite:// link. A slug is lowercase letters, digits and dashes")
    palette, src = colors.parse((bite / "bite.html").read_text())
    title = TITLE.search(src)
    if not title:
        raise BiteError("bite.html: needs a <title>")
    meta_tag = META.search(src)
    content = CONTENT.search(meta_tag.group()) if meta_tag else None
    if meta_tag and not content:
        raise BiteError('bite.html: the tags meta needs content="..."')
    tags = content.group(2) if content else ""
    out = bite / ".build"
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)

    blocks = list(BLOCK.finditer(src))
    jobs = {}
    for m in blocks:
        if m.group(1):
            salt = COMPILERS[m.group(1)].read_bytes() + (RUNTIME.parent / "uv.lock").read_bytes()
            key = hashlib.sha256(salt + json.dumps([palette, m.group(1), m.group(2)]).encode()).hexdigest()
            jobs[m.start()] = (m.group(1), m.group(2), src.count("\n", 0, m.start(2)) + 1, key)
    fresh = {k: j for k, j in jobs.items() if not (cache / f"{j[3]}.json").exists()}
    with ThreadPoolExecutor(max_workers=max(1, 2 * len(fresh))) as pool:
        futures = {(k, mode): pool.submit(tikz.compile_tikz if kind == "tikz" else _mpl, body, line, palette[mode])
                   for k, (kind, body, line, key) in fresh.items() for mode in colors.MODES}
        for k in fresh:
            frames = {mode: futures[k, mode].result() for mode in colors.MODES}
            _replace(cache / f"{jobs[k][3]}.json", json.dumps(frames))
    used = {f"{j[3]}.json" for j in jobs.values()}
    for stale in cache.glob("*.json"):
        if stale.name not in used:
            stale.unlink()

    parts, pos = [], 0
    for m in blocks:
        parts.append(src[pos:m.start()])
        if m.group(1):
            key = jobs[m.start()][3]
            parts.append(_frames_html(json.loads((cache / f"{key}.json").read_text()), f"f{m.start()}"))  # unique in the page, also for two equal blocks
        else:
            parts.append(_pre(m.group(3), m.group(4), m.group(5), src.count("\n", 0, m.start(5)) + 1))
        parts.append("\n" * m.group().count("\n"))  # keeps every later line at its bite.html line
        pos = m.end()
    parts.append(src[pos:])
    page_src = "".join(parts)
    blank = lambda m: "\n" * m.group().count("\n")
    body = META.sub(blank, TITLE.sub(blank, page_src, count=1), count=1)

    fill = {
        "head": title.group(),
        "sun": _sun(os.path.realpath("/etc/localtime")),
        "palette_css": colors.css(palette),
        "vendor_css": (RUNTIME / "vendor/vendor.css").read_text(),
        "bite_css": (RUNTIME / "bite.css").read_text(),
        "code_css": code.css(),
        "vendor_js": (RUNTIME / "vendor/vendor.js").read_text().replace("</script", "<\\/script"),
        "bite_js": (RUNTIME / "bite.js").read_text(),
        "body": body,
    }
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m.group(1)], (RUNTIME / "template.html").read_text())
    index = bite / "index.html"
    draft = bite / ".index.html"  # replaces the last good page only when it passes
    draft.write_text(page)
    try:
        shots = check(draft, page[:page.rindex(body)].count("\n"))
    except BiteError:
        draft.unlink()
        raise
    os.replace(draft, index)
    beats = list(shots)
    kept = out / "shots"
    kept.mkdir(exist_ok=True)
    before = {p.stem: p.read_bytes() for p in kept.glob("*.png")}
    names = {b: b.replace("/", " ") for b in beats}
    changed = [b for b in beats if before.get(names[b]) != shots[b]] or beats
    for old in kept.glob("*.png"):
        old.unlink()
    for b in beats:
        (kept / f"{names[b]}.png").write_bytes(shots[b])
    meta = {
        "title": html.unescape(title.group(1).strip()),
        "tags": [t.strip() for t in html.unescape(tags).split(",") if t.strip()],
        "beats": beats,
        "built": time.time(),
    }
    _replace(out / "meta.json", json.dumps(meta, indent=1))
    status = (f"built bite://{bite.stem} | {len(changed)} of {len(beats)} beats shown | {len(fresh)} blocks compiled, "
              f"{len(jobs) - len(fresh)} cached | {time.time() - t0:.1f}s")
    grid([shots[b] for b in changed], status).save(out / "grid.png")
    return status
