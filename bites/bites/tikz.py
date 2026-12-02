"""TikZ block -> one SVG per beat.

Beat k is the picture with every later part cut out. The full picture is typeset first and saves its
bounding box, and each cut picture restores that box, so all beats share one frame. Cut lines are
blanked and never removed, so a LaTeX error at l.N of any file is line N of the block.
"""
import re
import subprocess
import tempfile
from pathlib import Path

from . import DATA, BiteError
from .colors import cycle

NEAR = re.compile(r"[ \t]*%+[ \t]*beat\b.*", re.I)
MARKER = re.compile(r"[ \t]*%%[ \t]*beat:[ \t]*(.+?)[ \t]*")
BEGIN, END = r"\begin{tikzpicture}", r"\end{tikzpicture}"

MAIN = r"""\def\pgfsysdriver{pgfsys-dvisvgm.def}
\documentclass[tikz,dvisvgm]{standalone}
\usepackage[T1]{fontenc}
\usepackage{lmodern,amsmath,amssymb,bm}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usetikzlibrary{positioning,arrows.meta,calc,fit,backgrounds,decorations.pathreplacing,patterns,shapes,3d}
\newif\ifportrait\%ORIENTATION%
%COLORS%
\tikzset{every picture/.append style={color=ink, pattern color=ink,
  execute at begin picture={\pgfmathsetseed{1}\pgfsetinnerstrokecolor{bg}}}, help lines/.append style={color=grid}}
\pgfplotsset{every axis/.append style={grid style={draw=grid}, major grid style={draw=grid}, minor grid style={draw=grid},
  every tick/.append style={draw=ink}, legend style={fill=bg, draw=grid}}}
\makeatletter
\def\bitesave{\xdef\bitebox{\global\pgf@picminx=\the\pgf@picminx\global\pgf@picminy=\the\pgf@picminy
  \global\pgf@picmaxx=\the\pgf@picmaxx\global\pgf@picmaxy=\the\pgf@picmaxy}}
\makeatother
\input{pre.tex}
\begin{document}
%PAGES%
\end{document}
"""


def _bin() -> Path:
    found = sorted((DATA / "tinytex/TinyTeX/bin").glob("*/latex"))
    if not found:
        raise BiteError(f"TinyTeX is missing under {DATA}. Run bites/setup.sh.")
    return found[0].parent


def compile_tikz(block: str, first_line: int, palette: dict[str, str], orientation: str) -> list[tuple[str | None, str]]:
    lines = block.split("\n")
    at = [[i for i, l in enumerate(lines) if tag in l] for tag in (BEGIN, END)]
    if [len(a) for a in at] != [1, 1]:
        raise BiteError(f"bite.html:{first_line}: a text/tikz block holds exactly one tikzpicture")
    (begin,), (end,) = at
    marks = [i for i, l in enumerate(lines) if MARKER.fullmatch(l)]
    if marks and not begin < marks[0] <= marks[-1] < end:
        raise BiteError(f"bite.html:{first_line + marks[0]}: a beat marker must be inside the tikzpicture")
    for i, l in enumerate(lines):
        if NEAR.fullmatch(l) and i not in marks:
            raise BiteError(f"bite.html:{first_line + i}: a beat marker is `%% beat: Name`, got `{l.strip()}`")
        if i > end and l.strip():
            raise BiteError(f"bite.html:{first_line + i}: text after the tikzpicture: `{l.strip()}`")
    names = [MARKER.fullmatch(lines[i]).group(1) for i in marks]

    def picture(cut_from: int, box: str) -> str:
        head, tail = lines[end].split(END, 1)
        kept = lines[begin:cut_from] + [""] * (end - cut_from)
        return "\n".join([""] * begin + kept + [(head if cut_from == end else "") + box + END + tail])

    files = {"full": picture(end, r"\bitesave")}
    files |= {f"beat{k}": picture(marks[k], r"\bitebox") for k in range(1, len(marks))}

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "pre.tex").write_text("\n".join(lines[:begin]))
        for name, text in files.items():
            (d / f"{name}.tex").write_text(text)
        (d / "main.tex").write_text(MAIN.replace("%ORIENTATION%", "portraittrue" if orientation == "portrait" else "portraitfalse").replace("%COLORS%", _colors(palette)).replace("%PAGES%", "\n".join(f"\\input{{{n}.tex}}" for n in files)))
        bin_ = _bin()
        run = subprocess.run([bin_ / "latex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
                             cwd=d, capture_output=True, text=True, errors="replace")
        if run.returncode:
            raise BiteError(_latex_error(run.stdout, first_line))
        if lost := re.search(r"does not support.*", run.stdout):
            raise BiteError(f"bite.html:{first_line}: TikZ: the SVG driver {lost.group()}")
        run = subprocess.run([bin_ / "dvisvgm", "--no-fonts", "--page=1-", "--output=frame-%p.svg", "main.dvi"],
                             cwd=d, capture_output=True, text=True)
        svgs = sorted(d.glob("frame-*.svg"), key=lambda p: int(p.stem.split("-")[1]))
        if run.returncode or len(svgs) != len(files):
            raise BiteError(f"bite.html:{first_line}: dvisvgm failed\n{run.stderr.strip()}")
        full, *cut = [p.read_text() for p in svgs]
        return list(zip(names or [None], [*cut, full]))


def _colors(palette: dict[str, str]) -> str:
    define = "\n".join(f"\\definecolor{{{n}}}{{HTML}}{{{v[1:].upper()}}}" for n, v in palette.items())
    names = cycle(palette) * 2  # pgfplots strips the braces of a list with one entry and reads its options as entries
    lines, bars = ",".join(f"{{color={n}}}" for n in names), ",".join(f"{{draw={n}, fill={n}}}" for n in names)
    return f"{define}\n\\pgfplotsset{{cycle list={{{lines}}}, bar cycle list/.style={{/pgfplots/cycle list={{{bars}}}}}}}"


def _latex_error(log: str, first_line: int) -> str:
    msg = re.search(r"^! (.+)$", log, re.M)
    at = re.search(r"^l\.(\d+) ?(.*)$", log, re.M)
    where = f"bite.html:{first_line + int(at.group(1)) - 1}" if at else f"bite.html:{first_line}"
    detail = f"\n    {at.group(2)}" if at and at.group(2) else ""
    return f"{where}: TikZ: {msg.group(1) if msg else log.strip().splitlines()[-1]}{detail}"
