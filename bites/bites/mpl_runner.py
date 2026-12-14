"""Runs one text/mpl block in its own process. Palette JSON and orientation in argv, code on stdin, JSON on stdout."""
import contextlib
import io
import json
import logging
import random
import sys
import traceback
import warnings

import matplotlib.pyplot as plt
import numpy as np

from .colors import cycle

plt.switch_backend("svg")  # before the first figure, which would start the Mac's window backend
C = json.loads(sys.argv[1])
portrait = sys.argv[2] == "portrait"
plt.rcParams.update({
    "svg.hashsalt": "bites",
    "font.family": ["STIXGeneral", "DejaVu Serif"],  # not cmr10: it draws _ < > | { } " as other characters
    "mathtext.fontset": "cm",
    "axes.formatter.use_mathtext": True,
    "font.size": 13,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.figsize": (4.5, 5) if portrait else (8, 4.5),  # about the shape of the stage
    "axes.prop_cycle": plt.cycler(color=[C[n] for n in cycle(C)]),
    **dict.fromkeys(["axes.edgecolor", "axes.labelcolor", "xtick.color", "ytick.color", "text.color", "hatch.color",
                     "patch.edgecolor", "boxplot.boxprops.color",
                     "boxplot.whiskerprops.color", "boxplot.capprops.color", "boxplot.flierprops.markeredgecolor"], C["ink"]),
    **dict.fromkeys(["grid.color", "legend.edgecolor"], C["grid"]),
    **dict.fromkeys(["figure.facecolor", "axes.facecolor", "legend.facecolor"], C["bg"]),
    **dict.fromkeys(["axes3d.xaxis.panecolor", "axes3d.yaxis.panecolor", "axes3d.zaxis.panecolor"], C["bg"]),
})
# A block runs once per orientation and must draw the same data.
random.seed(0)
np.random.seed(0)
default_rng = np.random.default_rng
np.random.default_rng = lambda seed=None: default_rng(0 if seed is None else seed)


class Raise(logging.Handler):
    def emit(self, record):
        raise UserWarning(record.getMessage())


# A missing glyph draws as an empty box, and a missing font as another font.
warnings.filterwarnings("error", message="Glyph")
logging.getLogger("matplotlib").addHandler(Raise(logging.WARNING))
frames: list[list] = []
called: list[str] = []


def _svg() -> str:
    buf = io.StringIO()
    plt.gcf().savefig(buf, format="svg", transparent=True)
    return buf.getvalue()


def beat(name: str):
    called.append(name)
    return _beat(name)


@contextlib.contextmanager
def _beat(name: str):
    yield
    frames.append([name, _svg()])


fig, ax = plt.subplots()
code = sys.stdin.read()
try:
    with contextlib.redirect_stdout(sys.stderr):  # stdout carries only the result
        exec(compile(code, "<mpl>", "exec"), {"np": np, "plt": plt, "fig": fig, "ax": ax, "beat": beat, "portrait": portrait, **C})
    if called != [name for name, _ in frames]:
        raise ValueError("write `with beat(...):`, a beat holds the lines inside it")
    frames = frames or [[None, _svg()]]
except Exception as e:
    frame = next((f for f in reversed(traceback.extract_tb(e.__traceback__)) if f.filename == "<mpl>"), None)
    line = e.lineno if isinstance(e, SyntaxError) else frame.lineno if frame else 1
    print(json.dumps({"error": f"{type(e).__name__}: {e}", "line": line}))
    sys.exit(1)
print(json.dumps({"frames": frames}))
