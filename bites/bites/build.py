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

from . import RUNTIME, BiteError, code, tikz
from .check import check, grid

# A block these patterns miss stays raw in the page, and the runtime fails on it.
BLOCK = re.compile(r"""<script\b[^>]*\btype=["']?text/(tikz|mpl)\b[^>]*>(.*?)</script>"""
                   r"""|<pre\b[^>]*\bdata-lang=["']?([^"'\s>]+)[^>]*>(.*?)</pre>""", re.S)
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
META = re.compile(r"""<meta\b[^>]*\bname=["']?tags\b[^>]*>""")
CONTENT = re.compile(r"""\bcontent=(["'])(.*?)\1""")
COMPILERS = {"tikz": Path(tikz.__file__), "mpl": Path(__file__).with_name("mpl_runner.py")}


def _mpl(block: str, first_line: int) -> list[tuple[str | None, str]]:
    run = subprocess.run([sys.executable, "-P", "-m", "bites.mpl_runner"], input=textwrap.dedent(block),
                         capture_output=True, text=True)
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


def _frames_html(frames: list, key: str) -> str:
    svgs = [_svg(s, f"f{key[:10]}-{k}") for k, (_, s) in enumerate(frames)]
    if frames[0][0] is None:
        return f'<div class="stage bite-figure">{svgs[0]}</div>'
    inner = "".join(f'<div data-beat="{html.escape(n)}">{s}</div>' for (n, _), s in zip(frames, svgs))
    return f'<div class="stage bite-frames">{inner}</div>'


def _replace(path: Path, text: str) -> None:
    part = path.with_suffix(".part")
    part.write_text(text)
    os.replace(part, path)


def build(bite: Path) -> str:
    t0 = time.time()
    src = (bite / "bite.html").read_text()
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
            salt = COMPILERS[m.group(1)].read_bytes()
            key = hashlib.sha256(salt + m.group(1).encode() + m.group(2).encode()).hexdigest()
            jobs[m.start()] = (m.group(1), m.group(2), src.count("\n", 0, m.start(2)) + 1, key)
    fresh = {k: j for k, j in jobs.items() if not (cache / f"{j[3]}.json").exists()}
    with ThreadPoolExecutor(max_workers=max(1, len(fresh))) as pool:
        futures = {k: pool.submit(tikz.compile_tikz if kind == "tikz" else _mpl, body, line)
                   for k, (kind, body, line, key) in fresh.items()}
        for k, f in futures.items():
            _replace(cache / f"{jobs[k][3]}.json", json.dumps(f.result()))
    used = {f"{j[3]}.json" for j in jobs.values()}
    for stale in cache.glob("*.json"):
        if stale.name not in used:
            stale.unlink()

    parts, pos = [], 0
    for m in blocks:
        parts.append(src[pos:m.start()])
        if m.group(1):
            key = jobs[m.start()][3]
            parts.append(_frames_html(json.loads((cache / f"{key}.json").read_text()), key))
        else:
            parts.append(code.highlight(m.group(3), m.group(4), src.count("\n", 0, m.start(4)) + 1))
        parts.append("\n" * m.group().count("\n"))  # keeps every later line at its bite.html line
        pos = m.end()
    parts.append(src[pos:])
    page_src = "".join(parts)
    blank = lambda m: "\n" * m.group().count("\n")
    body = META.sub(blank, TITLE.sub(blank, page_src, count=1), count=1)

    fill = {
        "head": title.group(),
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
