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

from . import RUNTIME, BiteError, blank, code, colors, tikz
from .check import check, grid

# A block these patterns miss stays raw in the page, and the runtime fails on it.
BLOCK = re.compile(r"""<script\b[^>]*\btype=["']?text/(tikz|mpl)\b[^>]*>(.*?)</script>"""
                   r"""|(<pre\b[^>]*\bdata-lang=["']?([^"'\s>]+)[^>]*>)(.*?)</pre>""", re.S)
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
META = re.compile(r"""<meta\b[^>]*\bname=["']?tags\b[^>]*>""")
FOR = re.compile(r"""\bdata-for=["']?(\w*)["']?""")
CONTENT = re.compile(r"""\bcontent=(["'])(.*?)\1""")
CAPTION = re.compile(r"""(<figcaption\b(?:[^>"']|"[^"]*"|'[^']*')*)>(.*?)</figcaption>""", re.S)  # a ">" in a quoted value is not the tag's end
# Where a "<figcaption" is text, not a caption.
NOT_MARKUP = re.compile(r"<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", re.S)
SECTION = re.compile(r"<section\b.*?</section>", re.S | re.I)
# A compiled block is good until its text, the colors, this package or a locked dependency changes.
SALT = b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py"))) + (RUNTIME.parent / "uv.lock").read_bytes()


def _mpl(block: str, first_line: int, palette: dict[str, str], orientation: str) -> list[tuple[str | None, str]]:
    run = subprocess.run([sys.executable, "-P", "-m", "bites.mpl_runner", json.dumps(palette), orientation], input=textwrap.dedent(block),
                         capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": "0"})
    out = json.loads(run.stdout) if run.stdout.strip() else {"error": run.stderr.strip(), "line": 1}
    if "error" in out:
        raise BiteError(f"bite.html:{first_line + out['line'] - 1}: mpl: {out['error']}")
    return [tuple(f) for f in out["frames"]]


COMPILERS = {"tikz": tikz.compile_tikz, "mpl": _mpl}


def _svg(svg: str, prefix: str) -> str:
    svg = re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->", "", svg, flags=re.S).strip()
    # matplotlib's one rule, `*{...}`, would style every svg in the page. Its root inherits it down instead.
    if rule := re.search(r"<style[^>]*>\s*\*\{([^}]*)\}\s*</style>", svg):
        svg = svg.replace(rule.group(), "").replace("<svg ", f'<svg style="{rule.group(1)}" ', 1)
    assert "<style" not in svg, "a stylesheet in a generated svg applies to the whole page"
    svg = re.sub(r"""(\bid=["'])""", rf"\g<1>{prefix}-", svg)
    svg = re.sub(r"""(href=["']#)""", rf"\g<1>{prefix}-", svg)
    return re.sub(r"(url\(#)", rf"\g<1>{prefix}-", svg).replace("\n", " ")


def _frames_html(frames: dict[str, list], prefix: str, tag: str) -> str:
    """frames[view] is the block's [beat name, svg] list. The page shows the svg of its view, and a block for one orientation holds only that one."""
    only = FOR.search(tag)
    names = [n for n, _ in next(iter(frames.values()))]
    views = ["".join(f'<div class="view {mode}" data-for="{orientation}">{_svg(f[k][1], f"{prefix}-{mode}-{orientation}-{k}")}</div>'
                     for (mode, orientation), f in ((v.split(), f) for v, f in frames.items()) if not only or only.group(1) == orientation)
             for k in range(len(names))]
    only = only.group() if only else ""
    if names[0] is None:
        return f'<div class="stage bite-figure" {only}>{views[0]}</div>'
    inner = "".join(f'<div data-beat="{html.escape(n)}">{s}</div>' for n, s in zip(names, views))
    return f'<div class="stage bite-frames" {only}>{inner}</div>'


def _pre(tag: str, lang: str, raw: str, first_line: int) -> str:
    tag = re.sub(r"""\bclass=(["'])""", r"class=\1code ", tag) if "class=" in tag else tag.replace("<pre", '<pre class="code"', 1)
    return f"{tag.replace(chr(10), ' ')}{code.highlight(lang, raw, first_line)}</pre>"


def captions(src: str) -> list[re.Match]:
    """The figcaptions of a bite source in order, outside code and compiled blocks. Group 2 is the inner HTML. The page
    and `bites caption` both number captions this way."""
    spans = [m.span() for pattern in (BLOCK, NOT_MARKUP) for m in pattern.finditer(src)]
    return [m for m in CAPTION.finditer(src) if not any(a <= m.start() < b for a, b in spans)]


def _stamp(src: str) -> str:
    """Each caption carries its number and its source, so Bites.app can edit it. A newline in the source is written as
    &#10;, so every later line keeps its bite.html line."""
    parts, at = [], 0
    for n, m in enumerate(captions(src)):
        source = html.escape(m.group(2)).replace("\n", "&#10;")
        parts += [src[at:m.start()], f'{m.group(1)} data-src="{n}" data-source="{source}">{m.group(2)}</figcaption>']
        at = m.end()
    return "".join(parts) + src[at:]


def _keyed(body: str, around: str) -> str:
    """Each section of the body carries a key of what can change what it shows: its source, its place, the rest of the
    body, every script and style in the body (a section's script or style reaches the whole page), the page around the
    body and this tool. The check skips a concept whose key is the one it last passed with."""
    markup = list(NOT_MARKUP.finditer(body))
    found = [m for m in SECTION.finditer(body) if not any(n.start() <= m.start() < n.end() for n in markup)]
    rest = "".join(body[a:b] for a, b in zip([0, *(m.end() for m in found)], [*(m.start() for m in found), len(body)]))
    shared = "".join(n.group() for n in markup)
    base = hashlib.sha256(SALT + around.encode() + rest.encode() + shared.encode()).hexdigest()
    parts, at = [], 0
    for i, m in enumerate(found):
        key = hashlib.sha256(f"{base} {i} {m.group()}".encode()).hexdigest()[:16]
        parts += [body[at:m.start()], f'<section data-key="{key}"', body[m.start() + len("<section"):m.end()]]
        at = m.end()
    return "".join(parts) + body[at:]


def _replace(path: Path, text: str) -> None:
    part = path.with_suffix(".part")
    part.write_text(text)
    os.replace(part, path)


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


def build(bite: Path, mode: str = "sun", orientation: str = "landscape") -> str:
    """Builds and checks every view, and draws a grid of each view that mode and orientation ask for."""
    t0 = time.time()
    if not re.fullmatch(r"[a-z0-9-]+", bite.stem):
        raise BiteError(f"'{bite.stem}' cannot be a bite:// link. A slug is lowercase letters, digits and dashes")
    palette, src = colors.parse((bite / "bite.html").read_text())
    src = _stamp(src)
    title = TITLE.search(src)
    if not title:
        raise BiteError("bite.html: needs a <title>")
    tags = ""
    if meta_tag := META.search(src):
        content = CONTENT.search(meta_tag.group())
        if not content:
            raise BiteError('bite.html: the tags meta needs content="..."')
        tags = content.group(2)
    out = bite / ".build"
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    line = lambda at: src.count("\n", 0, at) + 1

    blocks = [m for m in BLOCK.finditer(src) if m.group(1)]
    files = {m.start(): cache / (hashlib.sha256(SALT + json.dumps([palette, *m.group(1, 2)]).encode()).hexdigest() + ".json")
             for m in blocks}
    # Reversed: of two equal blocks the first one is compiled, so an error names its line.
    fresh = {files[m.start()]: m for m in reversed(blocks) if not files[m.start()].exists()}
    with ThreadPoolExecutor(max_workers=max(1, len(colors.VIEWS) * len(fresh))) as pool:
        runs = {(file, view): pool.submit(COMPILERS[m.group(1)], m.group(2), line(m.start(2)), palette[view[0]], view[1])
                for file, m in fresh.items() for view in colors.VIEWS}
        for file, m in fresh.items():
            frames = {" ".join(view): runs[file, view].result() for view in colors.VIEWS}
            if len({tuple(n for n, _ in f) for f in frames.values()}) > 1:
                raise BiteError(f"bite.html:{line(m.start(2))}: the beats differ between landscape and portrait")
            _replace(file, json.dumps(frames))
    for stale in set(cache.iterdir()) - set(files.values()):
        stale.unlink()

    def compiled(m: re.Match) -> str:
        if m.group(1):
            new = _frames_html(json.loads(files[m.start()].read_text()), f"f{m.start()}", src[m.start():m.start(2)])  # unique in the page, also for two equal blocks
        else:
            new = _pre(m.group(3), m.group(4), m.group(5), line(m.start(5)))
        return new + blank(m)

    body = META.sub(blank, TITLE.sub(blank, BLOCK.sub(compiled, src), count=1), count=1)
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
    template = (RUNTIME / "template.html").read_text()
    fill_in = lambda values: re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)
    page = fill_in({**fill, "body": _keyed(body, fill_in({**fill, "body": ""}))})
    offset = fill_in({**fill, "body": "\0"}).split("\0")[0].count("\n")  # page line n is bite.html line n - offset
    index = bite / "index.html"
    draft = bite / ".index.html"  # replaces the last good page only when every step passes, as the build's last write
    draft.write_text(page)
    try:
        sun, beats, changed = check(draft, offset, out, _asked(mode, orientation))
        status = _record(bite, out, sun, beats, changed, mode, orientation, title, tags,
                         f"{len(fresh)} blocks compiled, {len(blocks) - len(fresh)} cached", t0)
        os.replace(draft, index)
    finally:
        draft.unlink(missing_ok=True)
    return status


def _asked(mode: str, orientation: str) -> list[tuple[str, str]]:
    """The views a grid may show. "sun" may be either mode."""
    modes = colors.MODES if mode in ("both", "sun") else [mode]
    orientations = colors.ORIENTATIONS if orientation == "both" else [orientation]
    return [(m, o) for o in orientations for m in modes]


def _record(bite: Path, out: Path, sun: str, beats: list[str], changed: dict, mode: str, orientation: str,
            title: re.Match, tags: str, blocks: str, t0: float) -> str:
    """Writes meta.json and the grid of a checked build, and returns its status."""
    grids = []
    for view in _asked(sun if mode == "sun" else mode, orientation):
        folder = out / "shots" / " ".join(view)
        picked = changed[view] or beats
        grids.append((f"{view[1]}, {view[0]} | {len(picked)} of {len(beats)} beats shown", view[1],
                      [(folder / f"{b.replace('/', ' ')}.png").read_bytes() for b in picked]))
    meta = {
        "title": html.unescape(title.group(1).strip()),
        "tags": [t.strip() for t in html.unescape(tags).split(",") if t.strip()],
        "beats": beats,
        "built": time.time(),
    }
    _replace(out / "meta.json", json.dumps(meta, indent=1))
    status = f"built bite://{bite.stem} | {blocks} | {time.time() - t0:.1f}s"
    grid(grids, status).save(out / "grid.png")
    return "\n".join([status, *(label for label, *_ in grids)])
