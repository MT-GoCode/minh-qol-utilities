import argparse
import base64
import io
import json
import subprocess
import sys
import time
from pathlib import Path

from . import HOME, BiteError, publish


def _bite(arg: str, needs: str) -> Path:
    path = Path(arg).expanduser()
    bite = path if path.suffix == ".bite" else HOME / f"{arg}.bite"
    if not (bite / needs).exists():
        sys.exit(f"bites: {bite / needs} does not exist")
    return bite.resolve()


def cmd_build(args) -> None:
    from .build import build  # imports Playwright and Pillow, which only a build needs

    bite = _bite(args.bite, "bite.html")
    try:
        status = build(bite, args.mode, args.orientation)
    except BiteError as e:
        sys.exit(f"bites: {e}")
    grid = bite / ".build/grid.png"
    if args.show:
        from PIL import Image

        jpeg = io.BytesIO()
        Image.open(grid).save(jpeg, "JPEG", quality=80)
        print("data:image/jpeg;base64," + base64.b64encode(jpeg.getvalue()).decode(), end="")
    else:
        print(f"{status}\ngrid: {grid}")


def cmd_open(args) -> None:
    slug, _, beat = args.bite.removeprefix("bite://").partition("#")
    bite = _bite(slug, "index.html")
    if bite.parent == HOME.resolve():
        target = f"bite://{bite.stem}" + (f"#{beat}" if beat else "")
    elif beat:
        sys.exit("bites: only a bite in ~/bites can be opened at a beat")
    else:
        target = str(bite)
    subprocess.run(["open", "-a", "Bites", target], check=True)


def _published(do) -> None:
    try:
        print(do())
    except BiteError as e:
        sys.exit(f"bites: {e}")


def cmd_publish(args) -> None:
    _published(lambda: "\n".join(publish.publish(args.slugs)))


def cmd_unpublish(args) -> None:
    if bool(args.names) == args.all:
        sys.exit("bites: name what to unpublish, or use --all")
    _published(lambda: publish.unpublish(args.names) or "unpublished")


def cmd_snapshot(args) -> None:
    _published(lambda: publish.snapshot(args.name, args.slugs))


def cmd_link(args) -> None:
    _published(lambda: publish.link(*args.bite.partition("#")[::2]))


def cmd_ls(args) -> None:
    rows = []
    for meta in HOME.glob("*.bite/.build/meta.json"):
        m = json.loads(meta.read_text())
        slug = meta.parent.parent.stem
        hay = " ".join([slug, m["title"], *m["tags"]]).lower()
        if all(w.lower() in hay for w in args.words):
            rows.append((m["built"], slug, m["title"], len(m["beats"])))
    for built, slug, title, n in sorted(rows, reverse=True):
        age = time.time() - built
        when = f"{age / 86400:.0f}d" if age > 86400 else f"{age / 3600:.0f}h" if age > 3600 else f"{age / 60:.0f}m"
        print(f"{slug:32} {n:3} beats  {when:>4}  {title}")


def main() -> None:
    p = argparse.ArgumentParser(prog="bites", description="Build and open bites in ~/bites.")
    sub = p.add_subparsers(required=True)
    b = sub.add_parser("build", help="build and check a bite, and show a grid of its beats")
    b.add_argument("bite", help="slug in ~/bites, or a path to a .bite folder")
    b.add_argument("--show", action="store_true",
                   help="print the grid as one data URI, which Claude Code's Bash tool shows as a picture")
    b.add_argument("--mode", choices=["sun", "light", "dark", "both"], default="sun", help="grid of which mode (default: by the sun)")
    b.add_argument("--orientation", choices=["landscape", "portrait", "both"], default="landscape", help="grid of which orientation")
    b.set_defaults(fn=cmd_build)
    o = sub.add_parser("open", help="show a bite in Bites.app (one tab per bite)")
    o.add_argument("bite", help="slug, path, or bite://slug#concept/beat")
    o.set_defaults(fn=cmd_open)
    pub = sub.add_parser("publish", help="publish bites, update every published one, wait until live, print the links")
    pub.add_argument("slugs", nargs="*", help="none: only update what is published")
    pub.set_defaults(fn=cmd_publish)
    un = sub.add_parser("unpublish", help="take bites or snapshots off the site")
    un.add_argument("names", nargs="*")
    un.add_argument("--all", action="store_true", help="everything, snapshots too")
    un.set_defaults(fn=cmd_unpublish)
    snap = sub.add_parser("snapshot", help="publish one offline HTML file of some bites, print its download link")
    snap.add_argument("name")
    snap.add_argument("slugs", nargs="+")
    snap.set_defaults(fn=cmd_snapshot)
    li = sub.add_parser("link", help="print the public link of a published bite")
    li.add_argument("bite", help="slug or slug#concept/beat")
    li.set_defaults(fn=cmd_link)
    ls = sub.add_parser("ls", help="list bites, newest first")
    ls.add_argument("words", nargs="*", help="words that must all appear in slug, title or tags")
    ls.set_defaults(fn=cmd_ls)
    args = p.parse_args()
    args.fn(args)
