"""bite.html -> index.html (standalone) + .build/{meta.json, shot-NN.png, grid-N.png, cache/}."""
import hashlib
import html
import json
import re
import subprocess
import sys
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import RUNTIME, BiteError, code, tikz
from .check import check

BLOCK = re.compile(r'<script type="text/(tikz|mpl)">(.*?)</script>|<pre data-lang="([^"]+)">(.*?)</pre>', re.S)
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
HEAD = re.compile(r'<title>.*?</title>|<meta name="tags"[^>]*>', re.S)
TAGS = re.compile(r'<meta name="tags" content="([^"]*)"')
COMPILERS = {"tikz": Path(tikz.__file__), "mpl": Path(__file__).with_name("mpl_runner.py")}


def _mpl(block: str, first_line: int) -> list[tuple[str | None, str]]:
    run = subprocess.run([sys.executable, "-m", "bites.mpl_runner"], input=textwrap.dedent(block),
                         capture_output=True, text=True)
    out = json.loads(run.stdout) if run.stdout.strip() else {"error": run.stderr.strip(), "line": 1}
    if "error" in out:
        raise BiteError(f"bite.html:{first_line + out['line'] - 1}: mpl: {out['error']}")
    return [tuple(f) for f in out["frames"]]


def _svg(svg: str, prefix: str) -> str:
    svg = re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->", "", svg, flags=re.S).strip()
    svg = re.sub(r'\bid="([^"]+)"', rf'id="{prefix}-\1"', svg)
    svg = re.sub(r'href="#([^"]+)"', rf'href="#{prefix}-\1"', svg)
    return re.sub(r"url\(#([^)]+)\)", rf"url(#{prefix}-\1)", svg)


def _frames_html(frames: list, key: str) -> str:
    svgs = [_svg(s, f"f{key[:10]}-{k}") for k, (_, s) in enumerate(frames)]
    if frames[0][0] is None:
        return f'<div class="stage bite-figure">{svgs[0]}</div>'
    inner = "".join(f'<div data-beat="{html.escape(n)}">{s}</div>' for (n, _), s in zip(frames, svgs))
    return f'<div class="stage bite-frames">{inner}</div>'


def build(bite: Path) -> dict:
    t0 = time.time()
    src = (bite / "bite.html").read_text()
    title = TITLE.search(src)
    if not title:
        raise BiteError("bite.html: needs a <title>")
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
            (cache / f"{jobs[k][3]}.json").write_text(json.dumps(f.result()))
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
        pos = m.end()
    parts.append(src[pos:])
    body = HEAD.sub("", "".join(parts))

    fill = {
        "head": "\n".join(HEAD.findall(src)),
        "vendor_css": (RUNTIME / "vendor/vendor.css").read_text(),
        "bite_css": (RUNTIME / "bite.css").read_text(),
        "code_css": code.css(),
        "vendor_js": (RUNTIME / "vendor/vendor.js").read_text().replace("</script", "<\\/script"),
        "bite_js": (RUNTIME / "bite.js").read_text(),
        "body": body,
    }
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m.group(1)], (RUNTIME / "template.html").read_text())
    index = bite / "index.html"
    index.write_text(page)

    beats, grids = check(index, out)
    tags = TAGS.search(src)
    meta = {
        "title": html.unescape(title.group(1).strip()),
        "tags": [t.strip() for t in tags.group(1).split(",") if t.strip()] if tags else [],
        "beats": beats,
        "built": time.time(),
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    return {**meta, "grids": grids, "compiled": len(fresh), "cached": len(jobs) - len(fresh),
            "seconds": time.time() - t0}
