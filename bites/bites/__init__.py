import os
from pathlib import Path

HOME = Path(os.environ.get("BITES_HOME", Path.home() / "bites"))
DATA = Path.home() / ".local/share/bites"
RUNTIME = Path(__file__).resolve().parent.parent / "runtime"
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DATA / "playwright"))


class BiteError(Exception):
    """A problem in the bite source. The message names the bite.html line when one is known."""


def tex_bin() -> Path:
    found = sorted((DATA / "tinytex/TinyTeX/bin").glob("*/latex"))
    if not found:
        raise BiteError(f"TinyTeX is missing under {DATA}. Run bites/setup.sh.")
    return found[0].parent
