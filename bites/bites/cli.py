import argparse
import base64
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import HOME, BiteError


def _bite(arg: str, needs: str) -> Path:
    path = Path(arg).expanduser()
    bite = path if path.suffix == ".bite" else HOME / f"{arg}.bite"
    if not (bite / needs).exists():
        sys.exit(f"bites: {bite / needs} does not exist")
    return bite.resolve()


def cmd_build(args) -> None:
    from .build import build  # imports Playwright and Pillow, which only a build needs

    bite = _bite(args.bite, "bite.html")
    status = build(bite, args.mode, args.orientation)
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


def _print(bite: Path, questions: list[dict]) -> None:
    print(f"{len(questions)} question{'s' * (len(questions) > 1)} about bite://{bite.stem}, sent from Bites.app:")
    for n, q in enumerate(questions, 1):
        shot = bite / ".build/shots/light landscape" / f"{q['beat'].replace('/', ' ')}.png"
        print(f"\n{n}. At {q['beat']}, on \"{q['target']}\", {q['x']:.0%} across and {q['y']:.0%} down the picture ({shot}):\n   {q['text']}")
    print()


def cmd_listen(args) -> None:
    """Waits for questions sent from Bites.app, prints them and takes them, so each is read once."""
    named = [_bite(s, "bite.html") for s in args.slugs]
    while not (pings := [b / "ping.json" for b in named or HOME.glob("*.bite") if (b / "ping.json").exists()]):
        time.sleep(1)
    for ping in pings:
        read = ping.parent / ".build/ping.json"
        os.replace(ping, read)  # a ping the app writes from now on is a new file
        _print(ping.parent, json.loads(read.read_text())["questions"])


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
    ls = sub.add_parser("ls", help="list bites, newest first")
    ls.add_argument("words", nargs="*", help="words that must all appear in slug, title or tags")
    ls.set_defaults(fn=cmd_ls)
    lis = sub.add_parser("listen", help="wait for questions that Minh sends from Bites.app, and print them")
    lis.add_argument("slugs", nargs="*", help="none: any bite")
    lis.set_defaults(fn=cmd_listen)
    args = p.parse_args()
    try:
        args.fn(args)
    except BiteError as e:
        sys.exit(f"bites: {e}")
