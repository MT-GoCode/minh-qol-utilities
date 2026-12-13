import argparse
import base64
import contextlib
import fcntl
import io
import json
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


@contextlib.contextmanager
def _locked(bite: Path):
    """One build or caption edit of a bite at a time: two would write the same files."""
    (bite / ".build").mkdir(exist_ok=True)
    with open(bite / ".build/lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def cmd_build(args) -> None:
    from .build import build  # imports Playwright and Pillow, which only a build needs

    bite = _bite(args.bite, "bite.html")
    with _locked(bite):
        status = build(bite, args.mode, args.orientation)
    grid = bite / ".build/grid.png"
    if args.show:
        from PIL import Image

        jpeg = io.BytesIO()
        Image.open(grid).save(jpeg, "JPEG", quality=80)
        print("data:image/jpeg;base64," + base64.b64encode(jpeg.getvalue()).decode(), end="")
    else:
        print(f"{status}\ngrid: {grid}")


def cmd_caption(args) -> None:
    """Replaces the source of caption n with stdin's {"was", "text"}, and builds. A failed build puts the old source back."""
    from .build import build, captions

    bite = _bite(args.bite, "bite.html")
    edit = json.load(sys.stdin)
    with _locked(bite):
        src = (bite / "bite.html").read_text()
        found = captions(src)
        if not 0 <= args.n < len(found) or found[args.n].group(2) != edit["was"]:
            sys.exit(f"bites: caption {args.n} of {bite.stem} changed since the page was built. Reload and edit again")
        m = found[args.n]
        mine = src[:m.start(2)] + edit["text"] + src[m.end(2):]
        (bite / "bite.html").write_text(mine)
        try:
            build(bite)
        except BaseException as e:  # a failed build, a crash or Ctrl-C: the page and its source stay one pair
            # An agent's edit made during the build is not under the lock, and is kept.
            if (bite / "bite.html").read_text() != mine:
                sys.exit(f"bites: bite.html changed during the build, so the caption edit was not undone. Check the caption. The build failed: {e}")
            (bite / "bite.html").write_text(src)
            raise
    print(f"built bite://{bite.stem}")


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


def _sent(bite: Path) -> list[Path]:
    """The questions Minh sent about a bite. A bite never opened in Bites.app has no folder, and none."""
    return sorted((bite / "questions/sent").glob("*.json"))


# x and y are fractions of the page above the bar. A portrait page scrolls, and its shot shows only the first screen.
WHERE = {"landscape": "the picture above the bar, in landscape", "portrait": "the whole scrolled page above the bar, in portrait"}


def cmd_listen(args) -> None:
    """Prints every question sent from Bites.app, then each new one once, until it is stopped."""
    named = [_bite(s, "bite.html") for s in args.slugs]
    seen: set[Path] = set()
    while True:
        for f in [f for b in named or sorted(HOME.glob("*.bite")) for f in _sent(b) if f not in seen]:
            seen.add(f)
            try:
                q = json.loads(f.read_text())
            except FileNotFoundError:  # resolved since the glob
                continue
            bite = f.parent.parent.parent
            shot = bite / f".build/shots/light {q['orientation']}" / f"{q['beat'].replace('/', ' ')}.png"
            print(f"Question {q['id']} about bite://{bite.stem}, at {q['beat']}, on \"{q['target']}\", {q['x']:.0%} across and "
                  f"{q['y']:.0%} down {WHERE[q['orientation']]} ({shot}):\n   {q['text']}\n"
                  f"   When it is answered: bites resolve {bite.stem} {q['id']}\n", flush=True)
        time.sleep(1)  # a sent question reaches the agent within a second, for one glob per bite


def cmd_resolve(args) -> None:
    if bool(args.slug) == args.all:
        sys.exit("bites: name a bite, or use --all")
    files = [f for b in ([_bite(args.slug, "bite.html")] if args.slug else sorted(HOME.glob("*.bite"))) for f in _sent(b)]
    if args.ids:
        by_id = {f.stem: f for f in files}
        if missing := [i for i in args.ids if i not in by_id]:
            sys.exit(f"bites: {args.slug} has no sent question {', '.join(missing)}")
        files = [by_id[i] for i in args.ids]
    for f in files:
        f.unlink()
    print(f"resolved {len(files)} question{'s' * (len(files) != 1)}")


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
    cap = sub.add_parser("caption", help='replace the source of one caption with stdin\'s {"was", "text"} and build')
    cap.add_argument("bite", help="slug in ~/bites, or a path to a .bite folder")
    cap.add_argument("n", type=int, help="the caption's number (its data-src)")
    cap.set_defaults(fn=cmd_caption)
    ls = sub.add_parser("ls", help="list bites, newest first")
    ls.add_argument("words", nargs="*", help="words that must all appear in slug, title or tags")
    ls.set_defaults(fn=cmd_ls)
    lis = sub.add_parser("listen", help="print every question Minh sends from Bites.app, as it comes, until stopped")
    lis.add_argument("slugs", nargs="*", help="none: every bite")
    lis.set_defaults(fn=cmd_listen)
    res = sub.add_parser("resolve", help="clear answered questions, which takes their marks off the picture")
    res.add_argument("slug", nargs="?", help="the bite")
    res.add_argument("ids", nargs="*", help="none: every sent question of the bite")
    res.add_argument("--all", action="store_true", help="every sent question of every bite")
    res.set_defaults(fn=cmd_resolve)
    args = p.parse_args()
    try:
        args.fn(args)
    except BiteError as e:
        sys.exit(f"bites: {e}")
