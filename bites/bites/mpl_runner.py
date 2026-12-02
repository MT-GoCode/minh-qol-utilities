"""Runs one text/mpl block in its own process. Code on stdin, JSON on stdout."""
import contextlib
import io
import json
import sys
import traceback
import warnings

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

plt.rcParams.update({
    "svg.hashsalt": "bites",
    "font.family": ["cmr10", "DejaVu Serif"],  # cmr10 covers ASCII only
    "mathtext.fontset": "cm",
    "axes.formatter.use_mathtext": True,
    "font.size": 13,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "#4a4843",
    "axes.labelcolor": "#1f1e1d",
    "xtick.color": "#4a4843",
    "ytick.color": "#4a4843",
    "text.color": "#1f1e1d",
})

warnings.filterwarnings("error", message="Glyph")  # a missing glyph draws as an empty box
frames: list[list] = []


def _svg() -> str:
    buf = io.StringIO()
    plt.gcf().savefig(buf, format="svg", transparent=True)
    return buf.getvalue()


@contextlib.contextmanager
def beat(name: str):
    yield
    frames.append([name, _svg()])


fig, ax = plt.subplots(figsize=(8, 4.5))
code = sys.stdin.read()
try:
    with contextlib.redirect_stdout(sys.stderr):  # stdout carries only the result
        exec(compile(code, "<mpl>", "exec"), {"np": np, "plt": plt, "fig": fig, "ax": ax, "beat": beat})
    frames = frames or [[None, _svg()]]
except Exception as e:
    line = e.lineno if isinstance(e, SyntaxError) else next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__)) if f.filename == "<mpl>"), 1)
    print(json.dumps({"error": f"{type(e).__name__}: {e}", "line": line}))
    sys.exit(1)
print(json.dumps({"frames": frames}))
