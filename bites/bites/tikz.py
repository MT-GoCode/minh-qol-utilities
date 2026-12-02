"""TikZ block -> one SVG per beat.

The block is copied into two files that keep its line numbers: pre.tex (the lines before
\\begin{tikzpicture}, used as extra preamble) and pic.tex (the picture). A LaTeX error at l.N of
either file is therefore line N of the block. Each `%% beat: Name` line becomes a scope whose
content is invisible on pages before that beat, so every page keeps the full bounding box.
"""
import re
import subprocess
import tempfile
from pathlib import Path

from . import BiteError, tex_bin

MARKER = re.compile(r"^[ \t]*%%[ \t]*beat:[ \t]*(.+?)[ \t]*$", re.M)

MAIN = r"""\def\pgfsysdriver{pgfsys-dvisvgm.def}
\documentclass[tikz]{standalone}
\usepackage{amsmath,amssymb,bm}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usetikzlibrary{positioning,arrows.meta,calc,fit,backgrounds,decorations.pathreplacing,shapes,3d}
\tikzset{bite beat/.code={\ifnum#1>\bitek\relax\tikzset{opacity=0}\fi}}
\input{pre.tex}
\begin{document}
%PAGES%
\end{document}
"""


def compile_tikz(block: str, first_line: int) -> list[tuple[str | None, str]]:
    lines = block.split("\n")
    begin = next((i for i, l in enumerate(lines) if r"\begin{tikzpicture}" in l), None)
    if begin is None:
        raise BiteError(f"bite.html:{first_line}: a text/tikz block needs \\begin{{tikzpicture}}")
    if sum(r"\begin{tikzpicture}" in l for l in lines) > 1:
        raise BiteError(f"bite.html:{first_line}: a text/tikz block holds exactly one tikzpicture")
    names = MARKER.findall(block)
    pic = list(lines)
    beat = 0
    for i, line in enumerate(pic):
        if MARKER.match(line):
            beat += 1
            pic[i] = ("\\end{scope}" if beat > 1 else "") + f"\\begin{{scope}}[bite beat={beat}]"
        elif names and r"\end{tikzpicture}" in line:
            pic[i] = line.replace(r"\end{tikzpicture}", r"\end{scope}\end{tikzpicture}")
    pre = lines[:begin] + [""] * (len(lines) - begin)
    pic = [""] * begin + pic[begin:]
    pages = max(1, len(names))

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "pre.tex").write_text("\n".join(pre))
        (d / "pic.tex").write_text("\n".join(pic))
        (d / "main.tex").write_text(MAIN.replace(
            "%PAGES%", "\n".join(f"\\def\\bitek{{{k}}}\\input{{pic.tex}}" for k in range(1, pages + 1))))
        bin_ = tex_bin()
        run = subprocess.run([bin_ / "latex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
                             cwd=d, capture_output=True, text=True)
        if run.returncode:
            raise BiteError(_latex_error(run.stdout, first_line))
        run = subprocess.run([bin_ / "dvisvgm", "--no-fonts", "--page=1-",
                              "--output=frame-%p.svg", "main.dvi"], cwd=d, capture_output=True, text=True)
        svgs = sorted(d.glob("frame-*.svg"), key=lambda p: int(p.stem.split("-")[1]))
        if run.returncode or len(svgs) != pages:
            raise BiteError(f"bite.html:{first_line}: dvisvgm failed\n{run.stderr.strip()}")
        return [(names[k] if names else None, p.read_text()) for k, p in enumerate(svgs)]


def _latex_error(log: str, first_line: int) -> str:
    msg = re.search(r"^! (.+)$", log, re.M)
    at = re.search(r"^l\.(\d+) ?(.*)$", log, re.M)
    where = f"bite.html:{first_line + int(at.group(1)) - 1}" if at else f"bite.html:{first_line}"
    detail = f"\n    {at.group(2)}" if at and at.group(2) else ""
    return f"{where}: TikZ: {msg.group(1) if msg else log.strip().splitlines()[-1]}{detail}"
