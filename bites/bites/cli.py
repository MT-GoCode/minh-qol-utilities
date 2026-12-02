import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import HOME, BiteError


def _bite(arg: str) -> Path:
    path = Path(arg).expanduser()
    bite = path if path.suffix == ".bite" else HOME / f"{arg}.bite"
    if not (bite / "bite.html").exists():
        sys.exit(f"bites: no bite at {bite} (expected {bite / 'bite.html'})")
    return bite.resolve()


def cmd_build(args) -> None:
    from .build import build  # imports Playwright and Pillow, which only a build needs

    bite = _bite(args.bite)
    try:
        r = build(bite)
    except BiteError as e:
        sys.exit(f"bites: {e}")
    print(f"built {bite.stem} · {len(r['beats'])} beats · {r['compiled']} blocks compiled, "
          f"{r['cached']} cached · {r['seconds']:.1f}s")
    print(f"bite://{bite.stem}")
    for g in r["grids"]:
        print(f"grid: {g}")


def cmd_open(args) -> None:
    target = args.bite if args.bite.startswith("bite://") else str(_bite(args.bite))
    subprocess.run(["open", "-a", "Bites", target], check=True)


def cmd_ls(args) -> None:
    rows = []
    for meta in HOME.glob("*.bite/.build/meta.json"):
        m = json.loads(meta.read_text())
        slug = meta.parent.parent.stem
        hay = " ".join([slug, m["title"], *m["tags"]]).lower()
        if all(w in hay for w in (args.query or "").lower().split()):
            rows.append((m["built"], slug, m["title"], len(m["beats"])))
    for built, slug, title, n in sorted(rows, reverse=True):
        age = time.time() - built
        when = f"{age / 86400:.0f}d" if age > 86400 else f"{age / 3600:.0f}h" if age > 3600 else f"{age / 60:.0f}m"
        print(f"{slug:32} {n:3} beats  {when:>4}  {title}")


def main() -> None:
    p = argparse.ArgumentParser(prog="bites", description="Build and open bites in ~/bites.")
    sub = p.add_subparsers(required=True)
    b = sub.add_parser("build", help="build, check and screenshot a bite; prints the grid image paths")
    b.add_argument("bite", help="slug in ~/bites, or a path to a .bite folder")
    b.set_defaults(fn=cmd_build)
    o = sub.add_parser("open", help="show a bite in Bites.app (one tab per bite)")
    o.add_argument("bite", help="slug, path, or bite://slug#concept/beat")
    o.set_defaults(fn=cmd_open)
    ls = sub.add_parser("ls", help="list bites, newest first")
    ls.add_argument("query", nargs="?", help="words that must appear in slug, title or tags")
    ls.set_defaults(fn=cmd_ls)
    args = p.parse_args()
    args.fn(args)
