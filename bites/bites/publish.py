"""The public site: a git repo that GitHub Pages serves. Only this file knows the host.

bites.json lists the published bites. Each is <slug>/index.html, the built page with the shared library taken out
to lib/, whose names carry their content so that no cache serves an old one.
"""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import DATA, HOME, RUNTIME, BiteError

REPO = os.environ.get("BITES_SITE_REPO", "https://github.com/MT-GoCode/bites.git")
URL = os.environ.get("BITES_SITE_URL", "https://mt-gocode.github.io/bites")
SITE = Path(os.environ.get("BITES_SITE", DATA / "site"))
DEADLINE = 600  # GitHub Pages gives up on a deployment after 10 minutes

VENDOR = RUNTIME / "vendor"
OWN = ("lib", "snapshots")  # the site's folders, beside one folder per bite


def _git(*args: str) -> str:
    run = subprocess.run(["git", "-C", SITE, *args], capture_output=True, text=True)
    if run.returncode:
        raise BiteError(f"git {args[0]}: {run.stderr.strip()}")
    return run.stdout


def _sync() -> None:
    """The site as it is on the host, whatever a broken run or another Mac left here."""
    if not (SITE / ".git").exists():
        SITE.mkdir(parents=True, exist_ok=True)
        _git("init", "-q", "-b", "main")
        _git("remote", "add", "origin", REPO)
    _git("fetch", "-q", "origin")
    if _git("branch", "-r", "--list", "origin/main"):
        _git("reset", "-q", "--hard", "origin/main")
    _git("clean", "-qfd")


def _entries() -> list[dict]:
    file = SITE / "bites.json"
    return json.loads(file.read_text()) if file.exists() else []


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _bare(slug: str) -> str:
    """The built page without the shared library."""
    index = HOME / f"{slug}.bite/index.html"
    if not index.exists():
        raise BiteError(f"{slug} is not built. Run bites build {slug}")
    page = index.read_text()
    for text in (f"<style>{(VENDOR / 'vendor.css').read_text()}</style>\n",
                 "<script>" + (VENDOR / "vendor.js").read_text().replace("</script", "<\\/script") + "</script>\n"):
        if page.count(text) != 1:
            raise BiteError(f"{slug} was built by another version of bites. Run bites build {slug}")
        page = page.replace(text, "")
    return page


def _entry(slug: str, version: str) -> dict:
    bite = HOME / f"{slug}.bite"
    meta = json.loads((bite / ".build/meta.json").read_text())
    return {"slug": slug, "title": meta["title"], "tags": meta["tags"], "beats": meta["beats"],
            "edited": (bite / "bite.html").stat().st_mtime, "version": version}


def _lib(name: str) -> str:
    """Puts a library file on the site and returns its address from a bite's page."""
    text = (VENDOR / name).read_text()
    stem, ext = name.split(".")
    file = f"lib/{stem}.{_hash(text)}.{ext}"
    (SITE / "lib").mkdir(exist_ok=True)
    (SITE / file).write_text(text)
    return file


def _page(slug: str) -> dict:
    if slug in OWN:
        raise BiteError(f"the site keeps its own files in {slug}/. Give {slug}.bite another name")
    bare = _bare(slug)
    css, js, site = (_lib(n) for n in ("vendor.css", "vendor.js", "site.js"))
    version = _hash(bare + css + js + site)
    head = f'<link rel="stylesheet" href="../{css}">\n<script src="../{js}"></script>\n'
    page = bare.replace("<style>", head + "<style>", 1)
    cut = page.rindex("</body>")
    page = f'{page[:cut]}<script src="../{site}" data-slug="{slug}" data-version="{version}"></script>\n{page[cut:]}'
    (SITE / slug).mkdir(exist_ok=True)
    (SITE / slug / "index.html").write_text(page)
    return _entry(slug, version)


def _save(entries: list[dict], message: str) -> None:
    """Writes the list, drops library files no page uses, and pushes."""
    entries.sort(key=lambda e: -e["edited"])
    (SITE / "bites.json").write_text(json.dumps(entries, indent=1))
    (SITE / ".nojekyll").touch()
    (SITE / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta name="color-scheme" content="light dark"><title>Bites</title><body><script src="{_lib("site.js")}"></script></body></html>')
    used = "".join(p.read_text() for p in SITE.glob("**/index.html"))
    for file in (SITE / "lib").iterdir():
        if file.name not in used:
            file.unlink()
    _git("add", "-A")
    if _git("status", "--porcelain"):
        _git("commit", "-q", "-m", message)
    _git("push", "-q", "origin", "HEAD:main")  # also a commit that an earlier run could not push


def _fetch(path: str) -> str | None:
    run = subprocess.run(["curl", "-fsSL", "--max-time", "20", f"{URL}/{path}?{time.time_ns()}"], capture_output=True, text=True)
    return run.stdout if run.returncode == 0 else None


def _wait(live) -> None:
    """Returns when the host serves what was pushed."""
    end = time.time() + DEADLINE
    while not live():
        if time.time() > end:
            raise BiteError(f"pushed, and {URL} does not serve it after {DEADLINE} s")
        time.sleep(3)


def publish(slugs: list[str]) -> list[str]:
    """Publishes the slugs, updates every published bite of this Mac, and returns the links once all are live."""
    _sync()
    old = {e["slug"]: e for e in _entries()}
    mine = list(dict.fromkeys([*slugs, *(s for s in old if (HOME / f"{s}.bite").exists())]))
    if not mine:
        raise BiteError("nothing is published yet. Name the bites to publish")
    new = {s: _page(s) for s in mine}
    _save(list({**old, **new}.values()), f"publish {' '.join(slugs) or 'all'}")

    def live() -> bool:
        served = {e["slug"]: e["version"] for e in json.loads(_fetch("bites.json") or "[]")}
        return all(served.get(s) == e["version"] and f'data-version="{e["version"]}"' in (_fetch(f"{s}/") or "") for s, e in new.items())
    _wait(live)
    return [f"{URL}/{s}/" for s in (slugs or mine)]


def unpublish(names: list[str]) -> None:
    """Takes bites and snapshots off the site. An empty list takes off everything."""
    _sync()
    entries = _entries()
    slugs, snapshots = {e["slug"] for e in entries}, {p.stem for p in (SITE / "snapshots").glob("*.html")}
    names = names or sorted(slugs | snapshots)
    if missing := sorted(set(names) - slugs - snapshots):
        raise BiteError(f"{' '.join(missing)} is not published")
    for name in names:
        if name in slugs:
            shutil.rmtree(SITE / name)
        if name in snapshots:
            shutil.rmtree(SITE / "snapshots" / name)
            (SITE / f"snapshots/{name}.html").unlink()
    _save([e for e in entries if e["slug"] not in names], f"unpublish {' '.join(names)}")
    _wait(lambda: not any(_fetch(f"{n}/") or _fetch(f"snapshots/{n}.html") for n in names))


def snapshot(name: str, slugs: list[str]) -> str:
    """One HTML file that holds the bites and works offline. Returns a link that downloads it."""
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise BiteError(f"'{name}' cannot be a link. A name is lowercase letters, digits and dashes")
    pages = {s: _bare(s) for s in slugs}
    data = json.dumps({"bites": [_entry(s, "") for s in slugs], "pages": pages}).replace("<", "\\u003c")
    read = lambda n: (VENDOR / n).read_text().replace("</script", "<\\/script")
    _sync()
    out = SITE / "snapshots"
    (out / name).mkdir(parents=True, exist_ok=True)
    text = (
        f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<style>{(VENDOR / "vendor.css").read_text()}</style><script>{read("vendor.js")}</script></head><body>\n'
        f'<script type="application/json" id="bites">{data}</script>\n'
        '<script>(() => { const { bites, pages } = JSON.parse(document.getElementById("bites").textContent);\n'
        '  window.snapshotBite = new URLSearchParams(location.search).get("b") ?? bites[0].slug;\n  document.write(pages[window.snapshotBite]); })();</script>\n'
        f'<script>{read("site.js")}</script></body></html>')
    (out / f"{name}.html").write_text(text)
    (out / name / "index.html").write_text(
        f'<!doctype html><meta charset="utf-8"><title>{html.escape(name)}</title><a href="../{name}.html" download></a><script>document.querySelector("a").click()</script>')
    _save(_entries(), f"snapshot {name}")
    _wait(lambda: _fetch(f"snapshots/{name}.html") == text and _fetch(f"snapshots/{name}/"))
    return f"{URL}/snapshots/{name}/"


def link(slug: str, beat: str = "") -> str:
    _sync()
    entry = next((e for e in _entries() if e["slug"] == slug), None)
    if not entry:
        raise BiteError(f"{slug} is not published. Run bites publish {slug}")
    if beat and beat not in entry["beats"]:
        raise BiteError(f"{slug} has no beat '{beat}'. It has {', '.join(entry['beats'])}")
    return f"{URL}/{slug}/" + (f"#{beat}" if beat else "")
