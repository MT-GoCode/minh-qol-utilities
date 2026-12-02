"""<pre data-lang> blocks -> highlighted HTML with one .line per line and named .mark regions.

`⟦name:text⟧` marks a region. The markers are removed, the plain code is tokenized by Pygments,
and every token is cut at line and mark boundaries, so marks may cross tokens and lines.
"""
import html
import re

from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.token import STANDARD_TYPES
from pygments.util import ClassNotFound

from . import BiteError

MARK = re.compile(r"⟦([^⟦⟧]*?)⟧")
NAME = re.compile(r"([a-z][a-z0-9-]*):(.*)", re.S)
STYLES = {"pre.code": "default", ":root.dark pre.code": "github-dark"}


def css() -> str:
    return "\n".join(HtmlFormatter(style=s, nobackground=True).get_style_defs(where) for where, s in STYLES.items())


def _class(ttype) -> str:
    while ttype not in STANDARD_TYPES:
        ttype = ttype.parent
    return STANDARD_TYPES[ttype]


def highlight(lang: str, raw: str, first_line: int) -> str:
    if raw.startswith("\n"):
        raw, first_line = raw[1:], first_line + 1
    raw = raw.rstrip()
    plain, marks, pos = [], [], 0
    for m in MARK.finditer(raw):
        named = NAME.fullmatch(m.group(1))
        if not named:
            line = first_line + raw.count("\n", 0, m.start())
            raise BiteError(f"bite.html:{line}: a mark is ⟦name:text⟧ with a lowercase name, got ⟦{m.group(1)}⟧")
        plain.append(raw[pos:m.start()])
        start = sum(map(len, plain))
        plain.append(named.group(2))
        marks.append((start, start + len(named.group(2)), named.group(1)))
        pos = m.end()
    plain.append(raw[pos:])
    code = "".join(plain)
    if stray := re.search("[⟦⟧]", code):
        line = first_line + code.count("\n", 0, stray.start())
        raise BiteError(f"bite.html:{line}: an unclosed or nested ⟦name:text⟧ mark")
    try:
        lexer = get_lexer_by_name(lang, stripnl=False, ensurenl=False)
    except ClassNotFound:
        raise BiteError(f"bite.html:{first_line}: Pygments has no language '{lang}'") from None

    cuts = sorted({0, len(code)} | {i for s, e, _ in marks for i in (s, e)} | {i for i, ch in enumerate(code) if ch == "\n"})
    lines, cur, offset = [], [], 0
    for ttype, value in lexer.get_tokens(code):
        end = offset + len(value)
        bounds = [offset] + [c for c in cuts if offset < c < end] + [end]
        for a, b in zip(bounds, bounds[1:]):
            piece = code[a:b]
            for k, part in enumerate(piece.split("\n")):
                if k:
                    lines.append("".join(cur))
                    cur = []
                if not part:
                    continue
                cls = _class(ttype)
                span = f'<span class="{cls}">{html.escape(part)}</span>' if cls else html.escape(part)
                name = next((n for s, e, n in marks if s <= a < e), None)
                cur.append(f'<span class="mark" data-mark="{name}">{span}</span>' if name else span)
        offset = end
    assert offset == len(code), "Pygments changed the code text; mark offsets would be wrong"
    lines.append("".join(cur))
    body = "".join(f'<span class="line">{l or " "}</span>' for l in lines)
    return body
