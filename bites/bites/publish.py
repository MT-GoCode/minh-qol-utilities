"""The public site, on Vercel. Only this file knows the host.

The site is a folder that `vercel deploy` sends as one new version. bites.json lists the published bites and
snapshots.json the snapshots. Each bite is <slug>/index.html, the built page with the shared library taken out to
lib/, whose names carry their content so that no browser cache serves an old one. api/ping.js takes questions from
the web into the project's private Blob store, and `bites listen` takes them out with the project's key.

What is published lives on the host alone: every change starts from the live site, so any Mac can publish. The
project's env holds what every Mac needs: BITES_URL, the address of the site, and BITES_KEY, the key to its questions.
"""
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import DATA, HOME, RUNTIME, BiteError

PROJECT = "bites"
SITE = Path(os.environ.get("BITES_SITE", DATA / "site"))
LINK = SITE / ".vercel"  # the link to the project, which a deploy leaves out
ENV = LINK / ".env.production"
VERCEL = os.environ.get("BITES_VERCEL", "npx -y vercel@68.5.0").split()  # the tests use a stand-in
BLOB = "2.9.0"  # @vercel/blob, for api/ping.js
DEADLINE = 120  # a deploy returns when its version is live, so this is only for the edge to answer

VENDOR = RUNTIME / "vendor"
OWN = ("lib", "snapshots", "api")  # the site's folders, beside one folder per bite


def _vercel(*args: str) -> str:
    token = ["--token", os.environ["VERCEL_TOKEN"]] if "VERCEL_TOKEN" in os.environ else []
    run = subprocess.run([*VERCEL, *token, *args], cwd=SITE, capture_output=True, text=True)
    if run.returncode:
        raise BiteError(f"vercel {args[0]}: " + " ".join(run.stderr.strip().splitlines()[-3:]) +
                        "\n  bites uses your Vercel login (npx vercel login) or VERCEL_TOKEN")
    return run.stdout


def _pull() -> dict[str, str]:
    _vercel("env", "pull", str(ENV), "--environment", "production", "--yes")
    return _env()


def _env() -> dict[str, str]:
    lines = ENV.read_text().splitlines() if ENV.exists() else []
    return {k: v.strip('"') for k, _, v in (l.partition("=") for l in lines if "=" in l and not l.startswith("#"))}


def _project() -> dict[str, str]:
    """The project's env. The first time on a Mac it links the site folder, and the first time at all it makes the
    project, its Blob store and its key."""
    if not (LINK / "project.json").exists():
        SITE.mkdir(parents=True, exist_ok=True)
        _vercel("link", "--yes", "--project", PROJECT)  # it also writes .env.local and .gitignore, which a sync takes out
    env = _env() if ENV.exists() else _pull()
    if "BLOB_READ_WRITE_TOKEN" not in env:
        _vercel("blob", "create-store", PROJECT, "--access", "private", "--yes", "--environment", "production")
        env = _pull()
    if "BITES_KEY" not in env:  # Config, not Secret: a Secret pulls as a placeholder, and every Mac needs the key
        _vercel("env", "add", "BITES_KEY", "production", "--value", secrets.token_urlsafe(32), "--no-sensitive", "--force", "--yes")
        env = _pull()
    if "BITES_URL" not in env:  # another Mac may have published since this one pulled
        env = _pull()
    return env


def _open(url: str, method: str = "GET", body: dict | None = None, key: str = "") -> bytes:
    request = urllib.request.Request(url, method=method, data=body and json.dumps(body).encode(),
                                     headers={"content-type": "application/json", **({"authorization": f"Bearer {key}"} if key else {})})
    with urllib.request.urlopen(request, timeout=20) as r:
        return r.read()


def _get(url: str, path: str) -> str:
    try:
        return _open(f"{url}/{path}").decode()
    except (urllib.error.URLError, TimeoutError) as e:
        raise BiteError(f"{url}/{path}: {e}") from e


def _served(url: str, path: str) -> str | None:
    """What the site serves at path now, or None."""
    try:
        return _open(f"{url}/{path}").decode()
    except (urllib.error.URLError, TimeoutError):
        return None


def _sync(url: str | None) -> tuple[list[dict], list[str]]:
    """Makes the folder the live site, whatever a broken run or another Mac left in it. Returns the bites and the snapshots."""
    for p in SITE.iterdir():
        if p != LINK:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    if not url:
        return [], []
    entries, names = json.loads(_get(url, "bites.json")), json.loads(_get(url, "snapshots.json"))
    files = [f"{e['slug']}/index.html" for e in entries] + [f for n in names for f in (f"snapshots/{n}.html", f"snapshots/{n}/index.html")]
    with ThreadPoolExecutor(max_workers=max(1, len(files))) as pool:
        texts = dict(zip(files, pool.map(lambda f: _get(url, f), files)))
        libs = sorted(set(re.findall(r'"\.\./(lib/[\w.-]+)"', "".join(texts.values()))))
        texts |= dict(zip(libs, pool.map(lambda f: _get(url, f), libs)))
    for path, text in texts.items():
        (SITE / path).parent.mkdir(parents=True, exist_ok=True)
        (SITE / path).write_text(text)
    return entries, names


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


def _save(env: dict[str, str], entries: list[dict], names: list[str]) -> str:
    """Writes the lists and the site's own files, drops library files no page uses, deploys, and returns the address."""
    entries.sort(key=lambda e: -e["edited"])
    (SITE / "bites.json").write_text(json.dumps(entries, indent=1))
    (SITE / "snapshots.json").write_text(json.dumps(sorted(names)))
    (SITE / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta name="color-scheme" content="light dark"><title>Bites</title><body><script src="{_lib("site.js")}"></script></body></html>')
    (SITE / "api").mkdir(exist_ok=True)
    shutil.copy(RUNTIME / "api/ping.js", SITE / "api/ping.js")
    (SITE / "package.json").write_text(json.dumps({"private": True, "type": "module", "dependencies": {"@vercel/blob": BLOB}}))
    used = "".join(p.read_text() for p in SITE.glob("**/*.html"))
    for file in (SITE / "lib").iterdir():
        if file.name not in used:
            file.unlink()
    url = json.loads(_vercel("deploy", "--prod", "--yes", "--json"))["deployment"]["productionUrl"]
    if env.get("BITES_URL") != url:
        _vercel("env", "add", "BITES_URL", "production", "--value", url, "--no-sensitive", "--force", "--yes")
        _pull()
    return url


def _wait(url: str, live) -> None:
    """Returns when the site serves what was deployed."""
    end = time.time() + DEADLINE
    while not live():
        if time.time() > end:
            raise BiteError(f"deployed, and {url} does not serve it after {DEADLINE} s")
        time.sleep(1)


def publish(slugs: list[str]) -> list[str]:
    """Publishes the slugs, updates every published bite of this Mac, and returns the links once all are live."""
    env = _project()
    entries, names = _sync(env.get("BITES_URL"))
    old = {e["slug"]: e for e in entries}
    mine = list(dict.fromkeys([*slugs, *(s for s in old if (HOME / f"{s}.bite").exists())]))
    if not mine:
        raise BiteError("nothing is published yet. Name the bites to publish")
    new = {s: _page(s) for s in mine}
    url = _save(env, list({**old, **new}.values()), names)

    def live() -> bool:
        served = {e["slug"]: e["version"] for e in json.loads(_served(url, "bites.json") or "[]")}
        return all(served.get(s) == e["version"] and f'data-version="{e["version"]}"' in (_served(url, f"{s}/") or "") for s, e in new.items())
    _wait(url, live)
    return [f"{url}/{s}/" for s in (slugs or mine)]


def unpublish(names: list[str]) -> None:
    """Takes bites and snapshots off the site. An empty list takes off everything."""
    env = _project()
    entries, snaps = _sync(env.get("BITES_URL"))
    slugs = {e["slug"] for e in entries}
    names = names or sorted(slugs | set(snaps))
    if missing := sorted(set(names) - slugs - set(snaps)):
        raise BiteError(f"{' '.join(missing)} is not published")
    for name in names:
        if name in slugs:
            shutil.rmtree(SITE / name)
        if name in snaps:
            shutil.rmtree(SITE / "snapshots" / name)
            (SITE / f"snapshots/{name}.html").unlink()
    url = _save(env, [e for e in entries if e["slug"] not in names], [n for n in snaps if n not in names])
    _wait(url, lambda: not any(_served(url, f"{n}/") or _served(url, f"snapshots/{n}.html") for n in names))


def snapshot(name: str, slugs: list[str]) -> str:
    """One HTML file that holds the bites and works offline. Returns a link that downloads it."""
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise BiteError(f"'{name}' cannot be a link. A name is lowercase letters, digits and dashes")
    pages = {s: _bare(s) for s in slugs}
    data = json.dumps({"bites": [_entry(s, "") for s in slugs], "pages": pages}).replace("<", "\\u003c")
    read = lambda n: (VENDOR / n).read_text().replace("</script", "<\\/script")
    env = _project()
    entries, names = _sync(env.get("BITES_URL"))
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
    url = _save(env, entries, sorted({*names, name}))
    _wait(url, lambda: _served(url, f"snapshots/{name}.html") == text and _served(url, f"snapshots/{name}/"))
    return f"{url}/snapshots/{name}/"


def link(slug: str, beat: str = "") -> str:
    url = _project().get("BITES_URL")
    entry = next((e for e in json.loads(_get(url, "bites.json")) if e["slug"] == slug), None) if url else None
    if not entry:
        raise BiteError(f"{slug} is not published. Run bites publish {slug}")
    if beat and beat not in entry["beats"]:
        raise BiteError(f"{slug} has no beat '{beat}'. It has {', '.join(entry['beats'])}")
    return f"{url}/{slug}/" + (f"#{beat}" if beat else "")


def inbox(slugs: list[str]) -> list[dict]:
    """Questions sent from the site for these bites (any bite when none) and not yet taken, one list per send. A
    question asked on a page that has changed since is marked older. A Mac that has never published has no site."""
    if not (LINK / "project.json").exists():
        return []
    env = _project()
    if "BITES_URL" not in env:
        return []
    query = "&".join(f"slug={s}" for s in slugs)
    try:
        pings = json.loads(_open(f"{env['BITES_URL']}/api/ping?{query}", key=env["BITES_KEY"]))
    except urllib.error.HTTPError as e:
        if e.code < 500:  # a refusal, which asking again does not change. 5xx is the host's own trouble, and passes
            raise BiteError(f"{env['BITES_URL']}/api/ping refused this Mac: {e.code} {e.reason}") from e
        raise
    if pings:
        live = {e["slug"]: e["version"] for e in json.loads(_open(f"{env['BITES_URL']}/bites.json"))}
        for p in pings:
            p["slug"] = p["pathname"].split("/")[1]
            for q in p["questions"]:
                q["older"] = q["version"] != live.get(p["slug"])
    return pings


def take(pings: list[dict]) -> None:
    """Takes questions off the site once they are read."""
    if pings:
        env = _env()
        _open(f"{env['BITES_URL']}/api/ping", "DELETE", {"pathnames": [p["pathname"] for p in pings]}, env["BITES_KEY"])
