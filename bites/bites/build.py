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

from . import RUNTIME, BiteError, blank, built, code, colors, tikz
from .check import check, grid
from .colors import ORIENTATIONS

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
# A library goes in the page when its global is named in the bite. A name in prose adds one for nothing, and a name
# this misses fails the check.
LIBRARIES = {name: re.compile(rf"\b{name}\b") for name in ("d3", "THREE", "p5")}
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
    """frames[orientation] is the block's [beat name, svg] list. The page keeps the svg of its orientation, and a block
    for one orientation holds only that one."""
    only = FOR.search(tag)
    names = [n for n, _ in next(iter(frames.values()))]
    views = ["".join(f'<div class="view" data-for="{orientation}">{_svg(f[k][1], f"{prefix}-{orientation}-{k}")}</div>'
                     for orientation, f in frames.items() if not only or only.group(1) == orientation)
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


def _vendor(src: str) -> str:
    used = ["base", *(name.lower() for name, named in LIBRARIES.items() if named.search(src))]
    return "\n".join((RUNTIME / f"vendor/dist/{f}.js").read_text() for f in used).replace("</script", "<\\/script")


def build(bite: Path, show: tuple[str, ...] = ORIENTATIONS[:1], views: tuple[str, ...] = ORIENTATIONS) -> str:
    """Builds the page, checks it in the views, and draws a grid of the ones to show."""
    t0 = time.time()
    if not re.fullmatch(r"[a-z0-9-]+", bite.stem):
        raise BiteError(f"'{bite.stem}' cannot be a bite:// link. A slug is lowercase letters, digits and dashes")
    raw = (bite / "bite.html").read_text()
    palette, src = colors.parse(raw)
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
    with ThreadPoolExecutor(max_workers=max(1, len(ORIENTATIONS) * len(fresh))) as pool:
        runs = {(file, o): pool.submit(COMPILERS[m.group(1)], m.group(2), line(m.start(2)), palette, o)
                for file, m in fresh.items() for o in ORIENTATIONS}
        for file, m in fresh.items():
            frames = {o: runs[file, o].result() for o in ORIENTATIONS}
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
        "palette_css": colors.css(palette),
        "vendor_css": (RUNTIME / "vendor/dist/vendor.css").read_text(),
        "bite_css": (RUNTIME / "bite.css").read_text(),
        "code_css": code.css(),
        "vendor_js": _vendor(src),
        "bite_js": (RUNTIME / "bite.js").read_text(),
        "body": body,
    }
    template = (RUNTIME / "template.html").read_text()
    fill_in = lambda values: re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)
    page = fill_in({**fill, "body": _keyed(body, fill_in({**fill, "body": ""}))})
    offset = fill_in({**fill, "body": "\0"}).split("\0")[0].count("\n")  # page line n is bite.html line n - offset
    index = bite / "index.html"
    draft = bite / ".index.html"  # replaces the last good page only when every step passes
    draft.write_text(page)
    try:
        beats, changed = check(draft, offset, out, views)
        last, digest = built(bite), hashlib.sha256(page.encode()).hexdigest()
        same = last.get("page") == digest
        if same and last["beats"] != beats:
            raise BiteError(f"the beats differ: {', '.join(last['passed'])} has {', '.join(last['beats'])}, {', '.join(views)} has {', '.join(beats)}")
        status = _grid(bite, out, beats, changed, show, f"{len(fresh)} blocks compiled, {len(blocks) - len(fresh)} cached", t0)
        os.replace(draft, index)
    finally:
        draft.unlink(missing_ok=True)
    # The last write: it says what index.html is, so it never describes a page that is not there yet.
    _replace(out / "meta.json", json.dumps({
        "title": html.unescape(title.group(1).strip()),
        "tags": [t.strip() for t in html.unescape(tags).split(",") if t.strip()],
        "beats": beats,
        "source": hashlib.sha256(raw.encode()).hexdigest(),
        "page": digest,
        "passed": sorted({*views, *(last["passed"] if same else [])}),  # every view this very page passed the check in
        "built": time.time(),
    }, indent=1))
    return status


def _grid(bite: Path, out: Path, beats: list[str], changed: dict, show: tuple[str, ...], blocks: str, t0: float) -> str:
    """Draws the grid of a checked build, and returns its status."""
    grids = []
    for o in show:
        folder = out / "shots" / o
        picked = changed[o] or beats
        grids.append((f"{o} | {len(picked)} of {len(beats)} beats shown", o,
                      [(folder / f"{b.replace('/', ' ')}.png").read_bytes() for b in picked]))
    status = f"built bite://{bite.stem} | {blocks} | {time.time() - t0:.1f}s"
    grid(grids, status).save(out / "grid.png")
    return "\n".join([status, *(label for label, *_ in grids)])
