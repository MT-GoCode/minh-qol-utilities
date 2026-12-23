import json
import os
import re
from pathlib import Path

HOME = Path(os.environ.get("BITES_HOME", Path.home() / "bites"))
DATA = Path.home() / ".local/share/bites"
RUNTIME = Path(__file__).resolve().parent.parent / "runtime"
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DATA / "playwright"))


class BiteError(Exception):
    """A problem in the bite source. The message names the bite.html line when one is known."""


def built(bite: Path) -> dict:
    """What the last good build of a bite left in meta.json, or nothing before one."""
    file = bite / ".build/meta.json"
    return json.loads(file.read_text()) if file.exists() else {}


def blank(m: re.Match) -> str:
    """What stands in for a part that is cut out or replaced: its line breaks, so every later line keeps its bite.html line."""
    return "\n" * m.group().count("\n")
