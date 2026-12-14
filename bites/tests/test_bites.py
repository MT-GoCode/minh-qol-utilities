import base64
import io
import json
import os
import plistlib
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from bites import BiteError
from bites.build import _sun, build as build_here
from bites.code import highlight


# ---------------------------------------------------------------- bites on disk

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
CLI = Path(sys.executable).with_name("bites")
BEATS = {
    "softmax": ["softmax/scores", "softmax/exponentiate", "softmax/normalize"],
    "residual": ["residual-stream/attention-reads", "residual-stream/attention-adds", "residual-stream/mlp"],
    "sigmoid": ["sigmoid/curve", "sigmoid/derivative"],
    "rotation": ["rotation/basis", "rotation/rotate"],
    "dot-product-projection": ["dot-product/vectors", "dot-product/shadow", "dot-product/turn"],
    "descent": ["descent/bowl", "descent/step", "descent/converge"],
}


@pytest.fixture
def home(tmp_path):
    return tmp_path


def bites(home: Path, *args: str) -> subprocess.CompletedProcess:
    env = {"BITES_HOME": str(home), "HOME": str(Path.home()), "PATH": "/usr/bin:/bin"}
    return subprocess.run([CLI, *args], capture_output=True, text=True, env=env)


def write(home: Path, body: str, name: str = "t") -> Path:
    bite = home / f"{name}.bite"
    bite.mkdir(exist_ok=True)
    (bite / "bite.html").write_text("<title>t</title>" + body)
    return bite


def build(home: Path, name: str = "t") -> str:
    r = bites(home, "build", name)
    assert r.returncode == 0, r.stderr
    return r.stdout


def refused(home: Path, name: str = "t") -> str:
    r = bites(home, "build", name)
    assert r.returncode != 0, r.stdout
    return r.stderr


def copy(home: Path, name: str) -> Path:
    return Path(shutil.copytree(EXAMPLES / f"{name}.bite", home / f"{name}.bite"))


def example(home: Path, name: str) -> Path:
    bite = copy(home, name)
    build(home, name)
    return bite


def change(bite: Path, old: str, new: str) -> None:
    src = bite / "bite.html"
    assert old in src.read_text(), old
    src.write_text(src.read_text().replace(old, new))


def built_page(home: Path, body: str) -> str:
    bite = write(home, body)
    build(home)
    return (bite / "index.html").read_text()


def line_of(bite: Path, text: str) -> int:
    return next(i for i, l in enumerate((bite / "bite.html").read_text().splitlines(), 1) if text in l)


def shots(home: Path, name="t"):
    return [Image.open(p).convert("RGB") for p in sorted((home / f"{name}.bite/.build/shots/light landscape").glob("*.png"))]


# ---------------------------------------------------------------- pages and pictures

@pytest.fixture
def browse(home):
    """Opens the page of a built bite in a mode, or by the sun with mode=None. One WebKit, closed after the test."""
    with sync_playwright() as p:
        browser = p.webkit.launch()

        def page(name="t", mode="light", size=(1280, 800), at=None, app=None):
            tab = browser.new_page(viewport={"width": size[0], "height": size[1]})
            if at:
                tab.clock.set_fixed_time(at)
            if app is not None:
                tab.add_init_script(FAKE_APP % json.dumps(app))
            tab.goto((home / f"{name}.bite/index.html").as_uri() + (f"?mode={mode}" if mode else ""))
            tab.wait_for_function("bite.ready")
            return tab

        page.browser = browser
        yield page
        browser.close()


# What Bites.app gives a page, as its Swift handlers do it: question files beside the bite by state, and the keys.
FAKE_APP = """(() => {
  const files = { draft: {}, sent: {}, ...%s }, keys = { page: {}, menu: [{ id: 'File/Reopen Closed Tab/0', title: 'Reopen Closed Tab', key: 't', mods: ['shift', 'command'] }] };
  window.posted = [];
  window.files = files;
  window.biteApp = { post: async (name, body = {}) => {
    window.posted.push([name, JSON.parse(JSON.stringify(body))]);
    if (name === 'questions') {
      const copy = o => JSON.parse(JSON.stringify(o));
      if (body.op === 'list') return { draft: Object.values(copy(files.draft)), sent: Object.values(copy(files.sent)) };
      if (body.op === 'write') files.draft[body.question.id] = copy(body.question);
      if (body.op === 'delete') delete files.draft[body.id];
      if (body.op === 'send') {
        const n = Object.keys(files.draft).length;
        Object.assign(files.sent, files.draft);
        files.draft = {};
        return n;
      }
      return null;
    }
    if (name === 'caption') return null;
    if (name === 'keys') {
      if (body.op === 'page') keys.page = body.value;
      if (body.op === 'menu') Object.assign(keys.menu.find(m => m.id === body.id), { key: body.key, mods: body.mods });
      return body.op === 'get' ? keys : keys.menu;
    }
  } };
})()"""


@pytest.fixture
def softmax_page(home, browse):
    example(home, "softmax")
    return browse("softmax", mode=None)


def shot(page) -> Image.Image:
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    return Image.open(io.BytesIO(page.screenshot())).convert("RGB")


def pixels(img: Image.Image) -> list[tuple]:
    return [tuple(p) for p in np.asarray(img).reshape(-1, 3).tolist()]


def ink(img: Image.Image) -> int:
    """Pixels that differ from the background."""
    flat = Image.new("RGB", img.size, img.getpixel((0, 0)))
    return sum(ImageChops.difference(img, flat).convert("L").point(lambda v: v > 12 and 255).histogram()[1:])


STAGE, CAPTION = (0, 0, 1280, 590), (0, 595, 1280, 750)

# The colors of the page in each mode, stated here and never read from the code under test.
SEEN = {
    "light": dict(bg=(255, 255, 255), ink=(0, 0, 0), grid=(0x8c, 0x8c, 0x8c), score=(0x3f, 0x5f, 0x9e)),
    "dark": dict(bg=(0, 0, 0), ink=(255, 255, 255), grid=(0x73, 0x73, 0x73), score=(0x8a, 0xb4, 0xf0)),
}


# ---------------------------------------------------------------- bite sources

LIST = "<style>:root { --score: light-dark(#3f5f9e, #8ab4f0); --washy: light-dark(#eeeeee, #222222); }</style>"
CAP = "<figcaption data-beat='x'>a</figcaption>"
TIKZ = "<script type='text/tikz'>\n\\begin{tikzpicture}\n%s\n\\end{tikzpicture}\n%s</script>"
RECT = "const r = d3.select(stage).append('rect').attr('width', 640).attr('height', 400).attr('fill', 'blue').node();"

# For a scene with a shape `c` and its label `l`: how many pixels apart their centers are.
OFF = ("window.off = () => { const a = c.getBoundingClientRect(), b = l.getBoundingClientRect();"
       "return Math.hypot(a.x + a.width / 2 - b.x - b.width / 2, a.y + a.height / 2 - b.y - b.height / 2); };")


def one(scene: str, beats="AB", stage='<svg class="stage" viewBox="0 0 640 400"></svg>') -> str:
    caps = "".join(f'<figcaption data-beat="{b}">c</figcaption>' for b in beats)
    return f'<section data-concept="C">{stage}{caps}<script>bite.scene(({{ section, stage, beat }}) => {{ {scene} }});</script></section>'


def svg(js): return one(js + "; beat('A'); beat('B');")
def div(js): return one(js + "; beat('A'); beat('B');", stage='<div class="stage"></div>')
def html(markup): return f'<section data-concept="C">{markup}<figcaption data-beat="A">a</figcaption></section>'
def p5(draw): return div("new p5(s => { s.setup = () => s.createCanvas(600, 400); s.draw = () => { s.clear(); %s }; }, stage)" % draw)
def canvas(js): return div("const c = document.createElement('canvas'); c.width = 600; c.height = 400; stage.append(c); const g = c.getContext('2d'); " + js)
def mpl(code): return html("<script type='text/mpl'>\n%s\n</script>" % code)
def bare(code): return mpl("ax.set_axis_off()\n" + code)
def axes(code): return mpl("[s.set_visible(False) for s in ax.spines.values()]; ax.tick_params(length=0, labelbottom=False, labelleft=False)\n" + code)
def tikz(code): return html("<script type='text/tikz'>\n\\begin{tikzpicture}\n%s\n\\end{tikzpicture}\n</script>" % code)
def plot(options, code): return tikz("\\begin{axis}[axis line style={draw=none}, ticks=none, %s]\n%s\\end{axis}" % (options, code))
def three(js): return div("""const gl = new THREE.WebGLRenderer(); gl.setSize(600, 400); stage.append(gl.domElement);
  const world = new THREE.Scene(), cam = new THREE.PerspectiveCamera(40, 1.5, 0.1, 100); cam.position.set(2, 2, 4); cam.lookAt(0, 0, 0);
  %s; gl.setAnimationLoop(() => gl.render(world, cam))""" % js)


def batch(entries: dict[str, str]) -> str:
    """One bite with a concept per entry."""
    return LIST + "".join(body.replace('data-concept="C"', f'data-concept="{name}"') for name, body in entries.items())


def beat_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()) + "/a"


# ---------------------------------------------------------------- units

def test_highlight_marks_cross_tokens_and_lines():
    out = highlight("python", "\nx = ⟦a:foo(1)\ny⟧ + 2\n", 10)
    text = re.sub(r"<[^>]+>", "", out).replace("&#x27;", "'")
    assert text == "x = foo(1)y + 2"
    marked = "".join(re.findall(r'data-mark="a"><span[^>]*>([^<]*)</span>', out))
    assert marked == "foo(1)y"
    assert out.count('<span class="line">') == 2


def test_sun_is_at_the_time_zones_city():
    assert [float(v) for v in _sun("/x/zoneinfo/America/Los_Angeles").split(",")] == pytest.approx([34.0522, -118.2428], abs=1e-3)
    assert [float(v) for v in _sun("/x/zoneinfo/Asia/Ho_Chi_Minh").split(",")] == pytest.approx([10.75, 106.6667], abs=1e-3)
    with pytest.raises(BiteError, match="no city"):
        _sun("/x/zoneinfo/UTC")


# ---------------------------------------------------------------- what a build makes

@pytest.mark.parametrize("name", BEATS)
def test_example_builds_and_shows_every_beat(home, name):
    bite = copy(home, name)
    bites(home, "build", name, "--mode", "light")
    assert json.loads((bite / ".build/meta.json").read_text())["beats"] == BEATS[name]
    shots = [Image.open(bite / ".build/shots/light landscape" / f"{b.replace('/', ' ')}.png").convert("RGB") for b in BEATS[name]]
    for shot in shots:
        assert ink(shot.crop(STAGE)) > 1000
        assert ink(shot.crop(CAPTION)) > 1000
    for a, b in zip(shots, shots[1:]):
        assert ImageChops.difference(a.crop(STAGE), b.crop(STAGE)).getbbox()
    grid = Image.open(bite / ".build/grid.png").convert("RGB")
    for k, shot in enumerate(shots):
        tile = grid.crop((k * 648, 64, k * 648 + 640, 464))
        assert ImageChops.difference(tile, shot.resize((640, 400), Image.LANCZOS)).getbbox() is None


def test_rebuild_shows_only_changed_beats_and_show_prints_a_picture(home):
    bite = copy(home, "sigmoid")
    assert "2 of 2 beats shown" in build(home, "sigmoid")
    change(bite, "Its slope is", "The slope is")
    assert "1 of 2 beats shown" in build(home, "sigmoid")
    assert Image.open(bite / ".build/grid.png").size == (640, 472)
    out = bites(home, "build", "sigmoid", "--show").stdout
    jpeg = Image.open(io.BytesIO(base64.b64decode(out.removeprefix("data:image/jpeg;base64,"), validate=True)))
    assert jpeg.size == (1288, 472)


def test_a_rebuild_checks_only_the_concepts_that_changed_and_a_missing_picture(home):
    bite = write(home, captions("First.", "Second."))
    build(home)
    shot = lambda b: bite / ".build/shots/light landscape" / f"{b}.png"
    first, second = shot("c0 a"), shot("c1 a")
    before = first.stat().st_mtime_ns, second.stat().st_mtime_ns
    change(bite, "Second.", "Second, edited.")
    assert "landscape, light | 1 of 2 beats shown" in bites(home, "build", "t", "--mode", "light").stdout
    assert first.stat().st_mtime_ns == before[0] and second.stat().st_mtime_ns != before[1]  # the first concept was not shot again
    first.unlink()
    build(home)
    assert first.exists()


def test_a_cached_build_still_fails_on_a_new_defect_twice_and_rechecks_all_after_a_shared_edit(home):
    bite = write(home, "<script>const shared = 1;</script>" + captions("First.", "Second."))
    build(home)
    first = bite / ".build/shots/light landscape/c0 a.png"
    change(bite, "Second.", "<span style='color:black'>Second.</span>")  # lost in dark mode, in one concept
    for _ in range(2):  # a failed build keeps no keys, so it fails again
        assert "c1/a: something drawn" in refused(home)
    change(bite, "<span style='color:black'>Second.</span>", "Second.")
    build(home)
    before = first.stat().st_mtime_ns
    change(bite, "const shared = 1;", "const shared = 2;")  # code that every concept can use
    build(home)
    assert first.stat().st_mtime_ns != before


def test_an_edit_to_one_concepts_script_rechecks_a_concept_that_uses_it(home):
    stage = '<svg class="stage" viewBox="0 0 640 400"></svg>'
    write(home, f'<section data-concept="A">{stage}<figcaption data-beat="a">a</figcaption>'
                "<script>function helper() { return 1; } bite.scene(({ beat }) => { beat('a'); });</script></section>"
                f'<section data-concept="B">{stage}<figcaption data-beat="b">b</figcaption>'
                "<script>bite.scene(({ beat }) => { helper(); beat('b'); });</script></section>")
    build(home)
    change(home / "t.bite", "function helper() { return 1; } ", "")
    assert "helper" in refused(home)


def test_cache_recompiles_only_changed_blocks(home):
    bite = copy(home, "residual")
    assert "1 blocks compiled, 0 cached" in build(home, "residual")
    change(bite, "Attention reads a normalized copy of it.", "Attention reads a normalized copy.")
    assert "0 blocks compiled, 1 cached" in build(home, "residual")
    change(bite, "{Attention}", "{Self-attention}")
    assert "1 blocks compiled, 0 cached" in build(home, "residual")
    assert len(list((bite / ".build/cache").glob("*.json"))) == 1


def test_a_change_of_the_tool_recompiles_every_block(home, monkeypatch):
    bite = example(home, "residual")
    assert "0 blocks compiled, 1 cached" in build(home, "residual")
    monkeypatch.setattr("bites.build.SALT", b"another version")
    assert "1 blocks compiled, 0 cached" in build_here(bite)


def test_a_failed_build_keeps_the_last_good_page(home):
    bite = example(home, "softmax")
    good = (bite / "index.html").read_text()
    change(bite, "const total =", "const total = nope +")
    refused(home, "softmax")
    assert (bite / "index.html").read_text() == good
    assert not (bite / ".index.html").exists()


EDITED = LIST + """<section data-concept="C"><svg class="stage" viewBox="0 0 640 400"></svg>
<figcaption data-beat="A">The <em>softmax</em> of $\\textcolor{score}{s}$
spans two lines.</figcaption>
<figcaption data-beat="B">b</figcaption></section>"""


def edit_caption(home, n, was, text, name="t"):
    env = {"BITES_HOME": str(home), "HOME": str(Path.home()), "PATH": "/usr/bin:/bin"}
    return subprocess.Popen([CLI, "caption", name, str(n)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env), json.dumps({"was": was, "text": text})


def caption(home, n, was, text, name="t"):
    run, edit = edit_caption(home, n, was, text, name)
    out, err = run.communicate(edit, timeout=120)
    return run.returncode, out + err


def test_a_caption_edit_replaces_exactly_its_source_and_builds(home):
    bite = write(home, EDITED)
    build(home)
    page = (bite / "index.html").read_text()
    was = "The <em>softmax</em> of $\\textcolor{score}{s}$\nspans two lines."
    assert 'data-src="0" data-source="The &lt;em&gt;softmax&lt;/em&gt; of $\\textcolor{score}{s}$&#10;spans two lines."' in page
    code, said = caption(home, 0, was, was.replace("softmax", "argmax"))
    assert code == 0, said
    assert (bite / "bite.html").read_text() == "<title>t</title>" + EDITED.replace("softmax", "argmax")
    assert "argmax" in (bite / "index.html").read_text()


def test_a_stale_caption_edit_is_refused_and_a_failed_build_puts_the_source_back(home):
    bite = write(home, EDITED)
    build(home)
    source = (bite / "bite.html").read_text()
    code, said = caption(home, 1, "not b", "c")
    assert code != 0 and "changed since" in said and (bite / "bite.html").read_text() == source
    code, said = caption(home, 1, "b", "$\\frac{1}$")
    assert code != 0 and "KaTeX" in said and (bite / "bite.html").read_text() == source


def test_a_failed_caption_build_keeps_an_edit_made_to_bite_html_meanwhile(home):
    bite = write(home, EDITED)
    build(home)
    run, edit = edit_caption(home, 1, "b", "$\\frac{1}$")
    run.stdin.write(edit)
    run.stdin.close()
    deadline = time.time() + 20
    while "frac" not in (bite / "bite.html").read_text() and time.time() < deadline:
        time.sleep(0.05)
    agent = (bite / "bite.html").read_text().replace("spans two lines", "spans two lines, said the agent")
    (bite / "bite.html").write_text(agent)  # an agent's edit during the build, which takes no lock
    said = run.stderr.read() if run.wait(timeout=120) else ""
    assert "changed during the build" in said and "KaTeX" in said
    assert (bite / "bite.html").read_text() == agent


def test_a_beat_name_with_a_greater_than_sign_builds_and_its_caption_is_edited(home):
    bite = write(home, '<section data-concept="C"><svg class="stage" viewBox="0 0 640 400"></svg>'
                       '<figcaption data-beat="x > 0">positive</figcaption><figcaption data-beat="y">b</figcaption></section>')
    build(home)
    code, said = caption(home, 0, "positive", "above zero")
    assert code == 0, said
    assert '<figcaption data-beat="x > 0">above zero</figcaption>' in (bite / "bite.html").read_text()


def test_two_caption_edits_at_once_both_survive(home):
    bite = write(home, EDITED)
    build(home)
    first = edit_caption(home, 1, "b", "second beat")
    second = edit_caption(home, 0, "The <em>softmax</em> of $\\textcolor{score}{s}$\nspans two lines.", "first beat")
    for run, edit in (first, second):
        run.stdin.write(edit)
        run.stdin.close()
    assert [run.wait(timeout=120) for run, _ in (first, second)] == [0, 0]
    src = (bite / "bite.html").read_text()
    assert ">first beat</figcaption>" in src and ">second beat</figcaption>" in src


def test_a_defect_after_a_multiline_caption_names_its_line(home):
    bite = write(home, EDITED.replace("</section>", "<script>bite.scene(({ beat }) => { beat('A'); oops(); beat('B'); });</script></section>"))
    assert f"bite.html:{line_of(bite, 'oops')}:" in refused(home)


def test_a_figcaption_inside_a_script_is_text_and_the_real_caption_is_still_edited(home):
    bite = write(home, EDITED.replace("</section>", "<script>bite.scene(({ beat, section }) => { section.dataset.note = '<figcaption>x</figcaption>'; beat('A'); beat('B'); });</script></section>"))
    build(home)
    code, said = caption(home, 1, "b", "c")
    assert code == 0, said
    assert "'<figcaption>x</figcaption>'" in (bite / "bite.html").read_text() and ">c</figcaption>" in (bite / "bite.html").read_text()


def test_a_landscape_caption_builds_down_to_an_11px_font_and_fails_below(home):
    built_page(home, captions(WORDS * 48))  # needs about 12.1 px
    write(home, captions(WORDS * 64))  # needs about 10 px
    assert "Split it into more beats" in refused(home)


def test_ls_matches_all_words_and_open_needs_a_built_bite(home):
    example(home, "softmax")
    assert "softmax" in bites(home, "ls", "softmax", "attention").stdout
    assert bites(home, "ls", "softmax", "zebra").stdout == ""
    r = bites(home, "open", "bite://missing#a/b")
    assert r.returncode != 0 and "does not exist" in r.stderr


def test_tikz_beats_share_a_frame_and_hold_only_their_parts(home):
    page = built_page(home, r"""<section data-concept="T"><script type='text/tikz' id="x">
\begin{tikzpicture}[scale=1.3]
  \node[draw] (a) {A};
%% beat: One
  \draw[green] (0,0) -- (1,1);
%% beat: Two
  \begin{scope}[on background layer]\fill[red, fill opacity=0.5] (-3,-3) rectangle (4,4);\end{scope}
\end{tikzpicture}</script><figcaption data-beat="One">a</figcaption><figcaption data-beat="Two">b</figcaption></section>""")
    frames = re.findall(r'<div data-beat="[^"]*"><div class="view light" data-for="landscape">.*?</div>', page, re.S)
    assert len(frames) == 2
    boxes = [re.search(r"viewBox='([^']+)'", f).group(1) for f in frames]
    assert boxes[0] == boxes[1]
    assert "#f00" not in frames[0] and "#f00" in frames[1]
    assert "#0f0" in frames[0] and "#0f0" in frames[1]


def test_two_tikz_blocks_do_not_share_ids(home):
    block = r"<section data-concept='C%d'><script type='text/tikz'>\begin{tikzpicture}\node{%s};\end{tikzpicture}</script><figcaption data-beat='B'>c</figcaption></section>"
    page = built_page(home, block % (1, "abc") + block % (2, r"\textsf{abc}") + block % (3, "abc"))  # 1 and 3 are the same picture
    svgs = re.findall(r'<div class="view light" data-for="landscape">(<svg.*?</svg>)', page, re.S)
    ids = [set(re.findall(r"""\bid=["']([^"']+)""", s)) for s in svgs]
    assert len(ids) == 3 and all(ids) and len(set.union(*ids)) == sum(map(len, ids))
    for s, own in zip(svgs, ids):
        assert set(re.findall(r"""(?:href=["']#|url\(#)([^"')]+)""", s)) <= own


def test_random_tikz_points_stay_where_they_are_from_beat_to_beat(home):
    built_page(home, '<section data-concept="C"><script type="text/tikz">\n\\begin{tikzpicture}\n\\foreach \\i in {1,...,20} \\fill (8*rnd,4*rnd) circle (.1);\n%% beat: A\n\\draw (0,-1) -- (1,-1);\n%% beat: B\n\\draw (2,-1) -- (3,-1);\n\\end{tikzpicture}</script>'
                     '<figcaption data-beat="A">a</figcaption><figcaption data-beat="B">a</figcaption></section>')
    a, b = [s.crop((0, 0, 1280, 450)) for s in shots(home)]
    assert ImageChops.difference(a, b).getbbox() is None and ink(a) > 1000


def test_tikz_turns_and_stretches_text(home):
    built_page(home, tikz(r"\node {\rotatebox{90}{rotated}};"))
    stage = shots(home)[0].crop(STAGE)
    l, t, r, b = ImageChops.difference(stage, Image.new("RGB", stage.size, stage.getpixel((0, 0)))).getbbox()
    assert b - t > 3 * (r - l)


def test_a_later_mpl_frame_replaces_the_earlier_one(home):
    built_page(home, "<section data-concept='M'><script type='text/mpl'>\nax.axis('off')\nwith beat('A'): ax.plot([0, 1], color='red', lw=9)\n"
                     "ax.clear(); ax.axis('off')\nwith beat('B'): ax.plot([1, 0], color='blue', lw=9)\n</script>"
                     "<figcaption data-beat='A'>a</figcaption><figcaption data-beat='B'>b</figcaption></section>")
    a, b = [set(pixels(s)) for s in shots(home)]
    assert (255, 0, 0) in a and (255, 0, 0) not in b and (0, 0, 255) in b


def test_mpl_style_does_not_reach_other_svgs(home, browse):
    built_page(home, batch({"S": svg("d3.select(stage).append('path').attr('stroke-linecap', 'round')"), "M": mpl("ax.plot([0, 1])")}))
    assert browse().evaluate("getComputedStyle(document.querySelector('.stage path')).strokeLinecap") == "round"


def test_mpl_draws_the_characters_it_is_given(home):
    char = lambda name, c: bare(f"ax.text(.5, .5, {c!r}, fontsize=200, ha='center')").replace('data-concept="C"', f'data-concept="{name}"')
    built_page(home, char("a under", "_") + char("b bar", "|"))  # cmr10 draws a dot and a dash
    sizes = []
    for stage in (s.crop(STAGE) for s in shots(home)):
        l, t, r, b = ImageChops.difference(stage, Image.new("RGB", stage.size, stage.getpixel((0, 0)))).getbbox()
        sizes.append((r - l) / (b - t))
    assert sizes[0] > 4 and sizes[1] < 1 / 4


def test_an_mpl_label_past_the_figure_edge_is_whole(home, browse):
    built_page(home, mpl("ax.set_xlabel('gggg', fontsize=90)"))
    page = browse()
    bottom = page.evaluate("document.querySelector('.view.light[data-for=landscape] svg').getBoundingClientRect().bottom")
    below = np.asarray(shot(page))[int(bottom) + 2:750]
    assert (below < 100).all(axis=2).sum() > 2000  # the caption alone is a few dozen


def test_print_in_mpl_is_harmless(home):
    change(copy(home, "sigmoid"), "x = np.linspace(-6, 6, 400)", "x = np.linspace(-6, 6, 400); print('hi')")
    build(home, "sigmoid")


def test_code_block_keeps_its_attributes(home):
    page = built_page(home, "<section data-concept='A'><pre id='mine' class='x' style='font-size:9px' data-lang='python'>\na = 1\n</pre><figcaption data-beat='x'>a</figcaption></section>")
    assert "<pre id='mine' class='code x' style='font-size:9px' data-lang='python'>" in page


# ---------------------------------------------------------------- what a build refuses

@pytest.mark.parametrize("name, find, replace, expect", [
    ("softmax", 'data-beat="Normalize"', 'data-beat="Normalise"', "do not match captions"),
    ("softmax", "⟦power:np.exp(s)⟧", "⟦np.exp(s)⟧", "bite.html:LINE: a mark is ⟦name:text⟧"),
    ("softmax", "const total =", "const total = undefinedThing +", "undefinedThing"),
    ("softmax", "{s_i}}}$.", "{s_i}}$.", "unrendered math"),
    ("softmax", "<title>Softmax turns scores into probabilities</title>", "", "needs a <title>"),
    ("residual", r"\draw[->] (ln1) -- (attn);", r"\drawx[->] (ln1) -- (attn);", "bite.html:LINE: TikZ: Undefined control sequence"),
    ("sigmoid", "s = 1 / (1 + np.exp(-x))", "s = 1 / (1 + np.exq(-x))", "bite.html:LINE: mpl: AttributeError"),
    ("rotation", "beat('Rotate'", "beat('Spin'", "do not match captions"),
    ("softmax", "⟦power:np.exp(s)⟧", "⟦power:np.exp(s)", "bite.html:LINE: an unclosed or nested"),
    ("softmax", "bite.hl(code, 'total')", "bite.hl(code, 'nope')", "bite.hl found nothing"),
    ("softmax", "const yp =", "svg.append('text').text('$x^2$'); const yp =", "unrendered math"),
    ("softmax", "<pre data-lang=", "<img src='https://example.com/a.png'><pre data-lang=", "must be standalone"),
    ("softmax", '<pre data-lang="python">', '<pre data-lang = "python">', "did not recognize this block"),
    ("sigmoid", "s = 1 / (1 + np.exp(-x))", "s = 1 / (1 + np.exp(-x)", "bite.html:LINE: mpl: SyntaxError"),
    ("sigmoid", 'label=r"$\\sigma(x)$"', 'label="\U00013000"', "mpl: UserWarning"),
])
def test_defect_fails_build(home, name, find, replace, expect):
    bite = copy(home, name)
    line = line_of(bite, find)
    change(bite, find, replace)
    assert expect.replace("LINE", str(line)) in refused(home, name)


@pytest.mark.parametrize("body, expect", [
    (one("beat('A', t => t.to('.stage', { opacity: 0.9 })); beat('B', t => t.to('.stage', { opacity: 0.5 }, '-=0.5'));"), "starts before the beat"),
    ("<section data-concept='A'>" + CAP + "\n<script>\nbite.scene(() => {\n  foo.bar();\n});\n</script></section>", "bite.html:4: Can't find variable: foo"),
    ("<section data-concept='A'>" + CAP + CAP + "</section>", "share the link name"),
    ("<section data-concept='A'>" + CAP + "</section>\n<section data-concept='B'>" + CAP + "\n<script>bite.scene(() => {\n  foo.bar();\n});</script></section>", "bite.html:4: Can't find variable: foo"),
    (one("beat('A'); beat('B');").replace('data-beat="A"', 'data-beat="A" data-loop'), "loops and nothing in it moves"),
    (LIST + "\n<section data-concept='A'><p style='color: #123456'>a</p>" + CAP + "</section>", "bite.html:2: the color #123456 is outside"),
    (LIST + one("new THREE.Color(0xff00ff); beat('A'); beat('B');"), "the color 0xff00ff is outside"),
    (LIST + LIST.replace("score", "other").replace("washy", "washz") + "<section data-concept='A'>" + CAP + "</section>", "a second color list"),
    (LIST.replace("#8ab4f0", "#222222") + "<section data-concept='A'>" + CAP + "</section>", "hard to see in dark mode"),
    (LIST + "\n" + one("d3.select(stage).attr('fill', 'var(--scroe)'); beat('A'); beat('B');"), "bite.html:2: no color named 'scroe'"),
    (LIST + "\n<section data-concept='A'><pre style='color:#f00' data-lang='python'>\na = '#123'\n</pre>" + CAP + "</section>", "bite.html:2: the color #f00"),
    (LIST + "<section data-concept='A'><figcaption data-beat='x'>$\\color{score}{x}$</figcaption></section>", "useTextcolor"),
    (LIST.replace("--score", "--sum") + "<section data-concept='A'>" + CAP + "</section>", "already taken"),
    (LIST.replace("--score", "--lambda") + "<section data-concept='A'>" + CAP + "</section>", "already taken"),
    (LIST.replace("--score", "--Score") + "<section data-concept='A'>" + CAP + "</section>", "a color is `--name"),
    (LIST.replace("--score", "--grid") + "<section data-concept='A'>" + CAP + "</section>", "already taken"),
    (LIST.replace("#3f5f9e", "blue") + "<section data-concept='A'>" + CAP + "</section>", "a color is `--name"),
    ("<section data-concept='A'><figcaption data-beat='x'>$\\textcolor{nope}{x}$</figcaption></section>", "no color named"),
    ("<section data-concept='A'><pre data-lang='python'>\n" + "x = 1\n" * 60 + "</pre>" + CAP + "</section>", "too big for the stage"),
    ("<section data-concept='A'><figcaption data-beat='x'>\\(x^2\\)</figcaption></section>", "unrendered math"),
    ("<section data-concept='A'><figcaption data-beat='Step $k$'>a</figcaption></section>", "names are plain text"),
    ("<section data-concept='A'><script type = 'text/tikz'>x</script>" + CAP + "</section>", "did not recognize this block"),
    (one("beat('A', t => t.to('.nope', { opacity: 0 })); beat('B');"), "GSAP target"),
    (one("console.error('boom'); beat('A'); beat('B');"), "boom"),
    ("<section data-concept='A'><p>a</p></section>", "has no <figcaption"),
    ("<section data-concept='A'>" + CAP + "<script>bite.scene(() => {}); bite.scene(() => {});</script></section>", "two bite.scene calls"),
    ("<section data-concept='A'>" + TIKZ % ("%% beat: x", "") + CAP + "<script>bite.scene(() => {});</script></section>", "both beat frames and a bite.scene"),
    ("<section data-concept='A'>" + TIKZ % ("% beat: x", "") + CAP + "</section>", "bite.html:3: a beat marker is"),
    ("<section data-concept='A'>" + TIKZ % ("\\node{a};", "\\oops\n") + CAP + "</section>", "bite.html:5: text after"),
    ("<section data-concept='A'><figcaption data-beat='x'>a</figcaption><section data-concept='B'><figcaption data-beat='y'>b</figcaption></section></section>", "inside another element"),
    ("<section data-concept='A'><script type='text/mpl'>\nwith beat('x'): pass\n</script><script type='text/mpl'>\nwith beat('x'): ax.plot([1])\n</script><figcaption data-beat='x'>a</figcaption></section>", "two blocks with beats"),
    ("<img src='pic.png'><section data-concept='A'><figcaption data-beat='x'>a</figcaption></section>", "must be standalone"),
    (one("new p5(s => { s.setup = () => s.createCanvas(9, 9);\ns.draw = () => { nope(); }; }, stage); beat('A'); beat('B');", stage='<div class="stage"></div>'), "bite.html:2: Can't find variable: nope"),
    (one("const gl = new THREE.WebGLRenderer();\ngl.setAnimationLoop(() => { nope(); }); beat('A'); beat('B');"), "bite.html:2: Can't find variable: nope"),
    ("<section data-concept='A'><script type='text/mpl'>\nwith beat('y'): ax.plot([1])\n</script>" + CAP + "</section>", "do not match captions"),
    ("<section data-concept='A'>" + TIKZ % ("%% beat: y", "") + CAP + "</section>", "do not match captions"),
    ("<section data-concept='A'>" + TIKZ % ("%% beat: x", "") + CAP.replace("'x'", "'x' data-loop") + "</section>", "loops and nothing in it moves"),
    (one("const side = section.querySelector('.side'); beat('A'); beat('B', t => t.set(side, { display: 'block' }));", stage='<div class="stage"></div><div class="side" style="display:none;width:400px">s</div>'), "the stage changes size"),
    ("<section data-concept='A'><script type='text/mpl'>\nbeat('x')\nax.plot([1])\n</script>" + CAP + "</section>", "write `with beat(...):`"),
    ("<section data-concept='A'><figcaption data-beat='x'>$\\href{x}{y}$</figcaption></section>", "\\href is not allowed"),
    ("<section data-concept='A'><svg class='stage'></svg><pre data-lang='python'>\n" + "x = " + "1 + " * 40 + "1\n</pre>" + CAP + "</section>", "too big for the stage"),
    (one("bite.hl(section.querySelector('pre.code'), '1-9'); beat('A'); beat('B');", stage="<pre data-lang='python'>\na = 1\n</pre>"), "bite.hl found nothing"),
    ("<section data-concept='A'>" + TIKZ % ("\\usetikzlibrary{fadings}\\fill[path fading=north] (0,0) rectangle (3,2);", "") + CAP + "</section>", "does not support"),
    (one("stage.append(document.createElement('canvas')); beat('A'); beat('B');"), "a canvas is inside an <svg>"),
    (one("const c = document.createElement('canvas'); stage.append(c); bite.tex(c, 'x', 9, 9); beat('A'); beat('B');", stage='<div class="stage"></div>'), "bite.tex cannot put a label in a <canvas>"),
    (one("beat('A', t => t.to(stage, { x: 9, repeat: -1 })); beat('B');"), "use data-loop"),
    ("<section data-concept='A'><script type='text/mpl'>\nax.set_title(r'$日$')\n</script>" + CAP + "</section>", "does not have a glyph"),
    ("<section data-concept='A'><script type='text/mpl'>\nax.set_title('a', fontfamily='Nope Sans')\n</script>" + CAP + "</section>", "Nope Sans"),
    (one("bite.tex(d3.select(stage).append('g').node(), 'x', 0, 0); beat('A'); beat('B');"), "takes the <svg> itself"),
    ("<section data-concept='A'><pre\ndata-lang='python'>\na = 1\n</pre>" + CAP + "\n<script>\nfoo.bar();\n</script></section>", "bite.html:6: Can't find variable: foo"),
    ("<section data-concept='A'>\n<pre data-lang='nope'>a</pre>" + CAP + "</section>", "bite.html:2: Pygments has no language 'nope'"),
    ("<meta name='tags'><section data-concept='A'>" + CAP + "</section>", "the tags meta needs content"),
    ("<section data-concept='A'>" + TIKZ % ("\\node{a};\n\\end{tikzpicture}\n\\begin{tikzpicture}", "") + CAP + "</section>", "exactly one tikzpicture"),
    ("<section data-concept='A'><script type='text/tikz'>\n%% beat: x\n\\begin{tikzpicture}\n\\node{a};\n\\end{tikzpicture}\n</script>" + CAP + "</section>", "bite.html:2: a beat marker must be inside the tikzpicture"),
    ("<script>bite.scene(() => {});</script><section data-concept='A'>" + CAP + "</section>", "must run from a <script> inside a <section>"),
    ("<section>" + CAP + "</section>", "needs data-concept"),
    ("<section data-concept='A'><figcaption>a</figcaption></section>", "has no data-beat"),
    ("<p>a</p>", "needs at least one <section"),
    ("<section data-concept='A'><div>" + CAP + "</div></section>", "not a direct child"),
    ("<section data-concept='A'><script type='text/tikz'>\n\\begin{tikzpicture}\n\\node{a};\n\\end{tikzpicture}\n</script><figcaption data-beat='x'>a</figcaption></section>\n<script>\nlet y = 1;\nfoo( }\n</script>", "bite.html:8: Unexpected token"),
])
def test_bad_page_fails_build(home, body, expect):
    Image.new("RGB", (8, 8)).save(write(home, body) / "pic.png")
    assert expect in refused(home)


def test_a_slug_that_cannot_be_a_link_fails(home):
    write(home, html("<p>a</p>"), "My_Bite")
    assert "cannot be a bite:// link" in refused(home, "My_Bite")


def test_a_page_background_fails_the_build(home):
    write(home, "<style>body { background: white; }</style>" + html("<p>a</p>"))
    assert "mode and not in" in refused(home)


def test_images_and_sliders_keep_their_own_colors(home):
    white = io.BytesIO()
    Image.new("RGB", (90, 90), "white").save(white, "PNG")
    uri = "data:image/png;base64," + base64.b64encode(white.getvalue()).decode()
    built_page(home, html(f"<img src='{uri}'><svg viewBox='0 0 100 100' width='100'><image href='{uri}' width='90' height='90'/></svg><input type='range'>"))


def test_bytes_and_numbers_in_prose_are_not_colors(home):
    built_page(home, "<section data-concept='A'><figcaption data-beat='x'>Issue #123 is at 0x7ffe12.</figcaption></section>")


# ---------------------------------------------------------------- the page: beats and navigation

def test_replay_is_exact_from_any_direction(softmax_page):
    page = softmax_page
    page.evaluate("bite.go(1, { instant: true })")
    jumped = shot(page)
    page.evaluate("bite.go(2, { instant: true })")
    page.evaluate("bite.go(1)")
    page.wait_for_timeout(1500)
    backward = shot(page)
    page.evaluate("bite.go(0, { instant: true })")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(1500)
    forward = shot(page)
    page.keyboard.press("r")
    page.wait_for_timeout(1500)
    replayed = shot(page)
    for img in (backward, forward, replayed):
        assert ImageChops.difference(jumped, img).getbbox() is None
    page.evaluate("bite.go(0, { instant: true })")
    assert ImageChops.difference(jumped, shot(page)).getbbox() is not None


def test_hash_names_the_beat_and_opens_it(softmax_page):
    page = softmax_page
    page.keyboard.press("End")
    assert page.evaluate("location.hash") == "#softmax/normalize"
    page.evaluate("location.hash = '#softmax/exponentiate'")
    page.wait_for_function("document.querySelector('.bite-title').textContent.includes('Exponentiate')")


def test_the_jump_list_reaches_the_right_beat_and_a_caption_click_turns_no_page(softmax_page):
    page = softmax_page
    page.evaluate("bite.go(0)")
    page.click("figcaption.on", position={"x": 5, "y": 5})
    assert page.evaluate("location.hash") == "#softmax/scores"
    page.click(".bite-title")
    page.click(".bite-jump-beat >> nth=2")
    assert page.evaluate("location.hash") == "#softmax/normalize"
    page.evaluate("location.hash = '#softmax/nope'")
    page.wait_for_selector(".bite-toast")


def test_holding_a_key_never_breaks_the_page(softmax_page):
    page = softmax_page
    for i in range(130):
        page.keyboard.press("ArrowRight" if i % 2 else "r")
    assert page.evaluate("bite.error") is None
    assert page.evaluate("location.hash") == "#softmax/normalize"


def test_page_scales_as_a_whole(softmax_page):
    page = softmax_page
    page.set_viewport_size({"width": 640, "height": 400})
    page.wait_for_timeout(200)
    box = page.evaluate("(() => { const r = document.body.getBoundingClientRect(); return [r.x, r.y, r.width, r.height] })()")
    assert box == [0, 0, 640, 400]


def test_copy_gives_latex_source_as_text_and_as_html(softmax_page):
    # The selection starts inside the formula's rendered glyphs and ends after it, in the caption's text.
    plain, rich = softmax_page.evaluate("""() => {
        const f = document.querySelector('section.on figcaption.on'), k = f.querySelector('.katex');
        const r = document.createRange(); r.setStart(k.querySelector('.katex-html .mord').firstChild, 0); r.setEndAfter(f.lastChild);
        getSelection().removeAllRanges(); getSelection().addRange(r);
        const dt = new DataTransfer();
        k.dispatchEvent(new ClipboardEvent('copy', { clipboardData: dt, bubbles: true, cancelable: true }));
        return [dt.getData('text/plain'), dt.getData('text/html')];
    }""")
    tex = r"$\textcolor{score}{s} = (2.0,\ 1.0,\ 0.1,\ -1.0)$"
    assert plain == tex + ". A score can be negative." and tex in rich and "katex" not in rich and "<math" not in rich


def test_a_double_click_in_the_app_edits_the_caption_source_and_esc_puts_it_back(home, browse):
    write(home, EDITED)
    build(home)
    web = browse()
    web.dblclick("section.on figcaption.on")
    assert web.locator("figcaption textarea").count() == 0  # a page outside the app has no editor
    page = browse(app={})
    page.dblclick("section.on figcaption.on")
    box = page.locator("section.on figcaption.on textarea")
    assert box.input_value() == "The <em>softmax</em> of $\\textcolor{score}{s}$\nspans two lines."
    page.keyboard.press("Escape")
    assert page.locator("figcaption textarea").count() == 0 and "softmax" in page.inner_text("section.on figcaption.on")
    page.click(".bite-ask")  # a double-click while asking pins a question and edits nothing
    page.mouse.dblclick(*center(page, "section.on figcaption.on"))
    assert page.locator("figcaption textarea").count() == 0 and page.locator(".bite-q-edit").count() == 1
    page.click(".bite-q-no")
    page.click(".bite-ask")
    assert page.locator(".bite-q, .bite-q-edit").count() == 0 and not page.evaluate("document.documentElement.classList.contains('asking')")
    page.dblclick("section.on figcaption.on")
    box.fill("Now $x^2$ and <em>more</em>.")
    page.keyboard.press("Meta+Enter")
    assert page.evaluate("posted.find(([n]) => n === 'caption')") == ["caption", {"n": 0, "was": "The <em>softmax</em> of $\\textcolor{score}{s}$\nspans two lines.", "text": "Now $x^2$ and <em>more</em>."}]
    assert page.locator("section.on figcaption.on .katex").count() == 1 and page.inner_text("section.on figcaption.on em") == "more"
    assert page.evaluate("location.hash") == "#c/a"
    page.evaluate("() => { const post = window.biteApp.post; window.biteApp.post = async (n, b) => { if (n === 'caption') throw new Error('the build failed'); return post(n, b); }; }")
    page.dblclick("section.on figcaption.on")
    page.locator("section.on figcaption.on textarea").fill("A typo $\\frac{1$ to fix")
    page.keyboard.press("Meta+Enter")
    assert page.input_value("section.on figcaption.on textarea") == "A typo $\\frac{1$ to fix"  # kept to fix and save again
    page.click(".bite-next")  # a new beat closes the editor
    page.click(".bite-prev")
    assert page.locator("figcaption textarea").count() == 0
    page.evaluate("() => { const post = window.biteApp.post; window.biteApp.post = (n, b) => (n === 'caption' ? new Promise((_, no) => { window.fail = () => no(new Error('late failure')); }) : post(n, b)); }")  # a build still running
    page.dblclick("section.on figcaption.on")
    page.keyboard.press("Meta+Enter")
    page.dblclick("section.on figcaption.on")
    assert page.locator("figcaption textarea").count() == 0  # one save at a time
    page.click(".bite-next")  # the reader leaves the beat, and then the build fails
    page.evaluate("fail()")
    page.wait_for_selector(".bite-toast:has-text('late failure')")
    page.click(".bite-prev")
    assert page.locator("figcaption textarea").count() == 0
    page.dblclick("section.on figcaption.on")
    assert page.locator("section.on figcaption.on textarea").count() == 1


def test_copy_of_display_math_gives_double_dollars(home, browse):
    built_page(home, html("<p>a</p>").replace(">a</figcaption>", ">Before $$x^2 + y^2$$ after.</figcaption>"))
    plain = browse().evaluate("""() => {
        const f = document.querySelector('section.on figcaption.on'), k = f.querySelector('.katex-display');
        const r = document.createRange(); r.setStart(k.querySelector('.katex-html .mord').firstChild, 0); r.setEndAfter(f.lastChild);
        getSelection().removeAllRanges(); getSelection().addRange(r);
        const dt = new DataTransfer();
        k.dispatchEvent(new ClipboardEvent('copy', { clipboardData: dt, bubbles: true, cancelable: true }));
        return dt.getData('text/plain');
    }""")
    assert plain.startswith("$$x^2 + y^2$$") and plain.strip().endswith("after.")


def test_copy_of_everything_leaves_out_other_concepts_and_hidden_captions(home, browse):
    built_page(home, '<section data-concept="One"><div class="stage"><p>Seen stage</p></div><figcaption data-beat="A">First $x$ beat.</figcaption>'
                     '<figcaption data-beat="B">Hidden $y$ beat.</figcaption></section>'
                     '<section data-concept="Two"><svg class="stage" viewBox="0 0 640 400"><text x="20" y="40">STAGELABEL</text></svg>'
                     '<figcaption data-beat="C">Other $z$ concept.</figcaption></section>')
    page = browse()
    page.keyboard.press("End")  # every concept seen, so every one has a caption marked on
    page.keyboard.press("Home")
    plain, rich = page.evaluate("""() => {
        getSelection().selectAllChildren(document.body);
        const dt = new DataTransfer();
        document.body.dispatchEvent(new ClipboardEvent('copy', { clipboardData: dt, bubbles: true, cancelable: true }));
        return [dt.getData('text/plain'), dt.getData('text/html')];
    }""")
    assert re.search(r"Seen stage\n+First \$x\$ beat\.", plain) and "First <span>$x$</span> beat." in rich  # one line per block
    for gone in ("Hidden", "Other", "STAGELABEL", "Two", "data-source", "1/3"):  # other concepts and beats, the source, the bar
        assert gone not in plain and gone not in rich, gone


COPY_ALL = """() => {
    getSelection().selectAllChildren(document.body);
    const dt = new DataTransfer();
    document.body.dispatchEvent(new ClipboardEvent('copy', { clipboardData: dt, bubbles: true, cancelable: true }));
    return [dt.getData('text/plain'), dt.getData('text/html')];
}"""


def test_copy_without_math_also_keeps_only_what_the_reader_sees(home, browse):
    built_page(home, '<section data-concept="One"><div class="stage"><p>Plain words here.</p></div>'
                     '<figcaption data-beat="Alpha">No math.</figcaption><figcaption data-beat="Beta">Later.</figcaption></section>')
    page = browse(app={})
    page.keyboard.press("g")  # an open panel is the runtime's, and not copied either
    plain, rich = page.evaluate(COPY_ALL)
    assert "Plain words here." in plain and "No math." in plain
    for gone in ("1/2", "data-source", "Later", "Beta"):  # the bar, the source, a hidden caption, the open beat list
        assert gone not in plain and gone not in rich, gone


def test_copy_leaves_out_what_is_hidden_with_opacity(home, browse):
    scene = ("const g = d3.select(stage).append('circle').attr('cx', 320).attr('cy', 200).attr('r', 50).node(); bite.tex(stage, 'LATER', 320, 300);"
             "beat('A'); beat('B', t => t.from(stage, { opacity: 0 }));")
    built_page(home, one(scene))
    page = browse()
    plain, rich = page.evaluate(COPY_ALL)
    assert "LATER" not in plain and "LATER" not in rich
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(1500)
    assert "LATER" in page.evaluate(COPY_ALL)[0]


def test_the_caption_editor_of_a_long_landscape_caption_stays_in_the_window_and_esc_restores_the_columns(home, browse):
    built_page(home, captions(WORDS * 40))
    page = browse(app={})
    page.mouse.dblclick(*center(page, "section.on figcaption.on"))  # Playwright's own dblclick misses a two-column element
    bottom, scrolls = page.evaluate("(() => { const t = document.querySelector('.bite-cap-edit'); return [t.getBoundingClientRect().bottom, t.scrollHeight > t.clientHeight]; })()")
    assert bottom <= 800 - 44 and scrolls
    page.keyboard.press("Escape")
    assert caption_box(page)["two"] and caption_box(page)["size"] < 21


def test_a_question_pinned_in_portrait_says_portrait_and_shows_only_in_portrait(home, browse):
    example(home, "softmax")
    page = browse("softmax", size=(450, 800), app={})
    page.click(".bite-ask")
    ask_at(page, 225, 200, "here")
    [q] = stored(page)
    assert q["orientation"] == "portrait"
    assert browse("softmax", app={"draft": {q["id"]: q}}).locator(".bite-q").count() == 0
    assert browse("softmax", size=(450, 800), app={"draft": {q["id"]: q}}).locator(".bite-q.on").count() == 1


def test_code_marks_and_lines_are_addressable(softmax_page):
    page = softmax_page
    assert page.evaluate("bite.hl(document.querySelector('pre.code'), 'power').map(e => e.textContent).join('')") == "np.exp(s)"
    assert page.evaluate("bite.hl(document.querySelector('pre.code'), '2-3').map(e => e.textContent)") == [
        "    e = np.exp(s)", "    return e / e.sum()"]


def test_a_code_mark_takes_the_color_of_its_name(home, browse):
    built_page(home, LIST + html("<pre data-lang='python'>\n⟦score:a⟧ = ⟦other:b⟧\n</pre>"))
    tints = browse().evaluate("[...document.querySelectorAll('.mark')].map(m => getComputedStyle(m).backgroundColor)")
    assert tints == ["rgba(63, 95, 158, 0.2)", "rgba(0, 0, 0, 0.2)"]


def test_a_set_at_the_start_of_a_beat_stays_in_that_beat(home):
    built_page(home, one(RECT + "beat('A', t => t.from(r, { opacity: 0 })); beat('B', t => t.set(r, { attr: { fill: 'red' } }).to(r, { opacity: 0.9 }));"))
    a, b = [s.getpixel((640, 300)) for s in shots(home)]
    assert a == (0, 0, 255) and b[0] > 200 and b[2] < 60


@pytest.mark.parametrize("position", ["0", "'<'"])
def test_gsap_positions_are_relative_to_the_beat(home, position):
    built_page(home, one(RECT + f"beat('A', t => t.from(r, {{ opacity: 0 }})); beat('B', t => t.set(r, {{ attr: {{ fill: 'red' }} }}, {position}));"))
    a, b = [s.getpixel((640, 300)) for s in shots(home)]
    assert a == (0, 0, 255) and b == (255, 0, 0)


def test_an_onupdate_redraw_is_drawn_at_the_end_state(home):
    built_page(home, one("const c = d3.select(stage).append('circle').attr('r', 30).attr('cy', 200).attr('cx', 60); const p = { x: 60 };"
                         "beat('A'); beat('B', t => t.to(p, { x: 580, onUpdate: () => c.attr('cx', p.x) }));"))
    a, b = shots(home)
    assert ImageChops.difference(a.crop(STAGE), b.crop(STAGE)).getbbox()


def test_a_loop_beat_repeats_until_left(home, browse):
    body = one("const r = d3.select(stage).append('rect').attr('width', 50).attr('height', 50).node(); beat('A', t => t.to(r, { x: 500, duration: 0.3, ease: 'none' })); beat('B');")
    built_page(home, body.replace('data-beat="A"', 'data-beat="A" data-loop'))
    page = browse()
    page.evaluate("bite.go(0)")
    page.wait_for_timeout(700)
    xs = []
    for _ in range(12):
        xs.append(page.evaluate("gsap.getProperty('rect', 'x')"))
        page.wait_for_timeout(70)
    assert any(b < a for a, b in zip(xs, xs[1:])) and any(b > a for a, b in zip(xs, xs[1:]))
    page.keyboard.press("D")
    page.wait_for_function("location.search === '?mode=dark' && window.bite && bite.ready")
    xs = []
    for _ in range(12):
        xs.append(page.evaluate("gsap.getProperty('rect', 'x')"))
        page.wait_for_timeout(70)
    assert any(b < a for a, b in zip(xs, xs[1:])) and any(b > a for a, b in zip(xs, xs[1:]))
    page.evaluate("bite.go(1)")
    page.wait_for_timeout(50)
    assert {page.evaluate("gsap.getProperty('rect', 'x')") for _ in range(5)} == {500}


def test_random_numbers_do_not_depend_on_how_the_reader_arrives(home, browse):
    dots = "const r = d3.randomNormal(300, 80); d3.select(stage).append('svg').attr('viewBox', '0 0 640 400').selectAll('circle').data(d3.shuffle(d3.range(40))).join('circle').attr('r', 5).attr('cx', () => r()).attr('cy', d => Math.random() * 400)"
    noise = "new p5(s => { s.setup = () => { s.createCanvas(600, 400); s.noLoop(); }; s.draw = () => { for (let i = 0; i < 40; i++) s.circle(s.random(600), 400 * s.noise(i), 9); }; }, stage)"
    built_page(home, batch({"one": div(dots), "two": div(dots), "three": div(noise)}))
    page = browse()
    in_order = []
    for i in range(6):
        page.evaluate("i => bite.go(i, { instant: true })", i)
        in_order.append(shot(page))
    for i in (2, 4):
        page.goto((home / "t.bite/index.html").as_uri() + "?mode=light#" + page.evaluate("i => bite.beats[i].id", i))
        page.reload()
        page.wait_for_function("bite.ready")
        page.evaluate("i => bite.go(i, { instant: true })", i)
        assert ImageChops.difference(in_order[i], shot(page)).getbbox() is None
    assert ImageChops.difference(in_order[0].crop(STAGE), in_order[2].crop(STAGE)).getbbox()


def test_p5_pointer_is_in_canvas_pixels_at_any_window_size(home, browse):
    built_page(home, div("window.sketch = new p5(s => { s.setup = () => s.createCanvas(stage.clientWidth, stage.clientHeight); }, stage)"))
    page = browse(mode=None, size=(640, 400))
    page.wait_for_timeout(200)
    x, y = page.evaluate("(() => { const r = document.querySelector('canvas').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] })()")
    page.mouse.move(x, y)
    page.wait_for_timeout(100)
    got, want = page.evaluate("[sketch.mouseX, sketch.width / 2]")
    assert got == pytest.approx(want, abs=2)


def test_p5_draws_the_beat_even_when_frames_come_early(home, browse):
    example(home, "descent")
    page = browse("descent")
    right = []
    for i in (0, 1):
        page.evaluate("i => bite.go(i, { instant: true })", i)
        page.wait_for_timeout(300)
        right.append(shot(page).crop(STAGE))
    assert ImageChops.difference(*right).getbbox()
    page.evaluate("""(() => {  // frames 2 ms apart, as on a loaded machine
        const raf = window.requestAnimationFrame;
        let start, last, n = 0;  // from the first real frame on, so that time never runs back
        window.requestAnimationFrame = f => raf.call(window, t => { start ??= t; if (t !== last) { last = t; n++; } f(start + 2 * n); });
    })()""")
    for k in range(6):
        page.evaluate("i => bite.go(i, { instant: true })", k % 2)
        assert ImageChops.difference(right[k % 2], shot(page).crop(STAGE)).getbbox() is None, k


def test_p5_keeps_drawing_every_frame_when_a_sketch_sets_its_own_rate(home, browse):
    built_page(home, one("const p = { x: 0 }; window.sketch = new p5(s => { s.setup = () => { s.createCanvas(600, 400); s.frameRate(2); }; s.draw = () => { s.clear(); s.circle(p.x, 200, 90); }; }, stage);"
                         "beat('A', t => t.to(p, { x: 100 })); beat('B', t => t.to(p, { x: 500 }));", stage='<div class="stage"></div>'))
    page = browse()
    for i, x in ((0, 100), (1, 500), (0, 100)):
        page.evaluate("i => bite.go(i, { instant: true })", i)
        shot(page)
        assert page.evaluate("x => sketch.get(x, 200)[3]", x) == 255


# ---------------------------------------------------------------- the page: labels on an svg

@pytest.mark.parametrize("viewport", [(1280, 800), (640, 400)])
def test_svg_labels_sit_on_their_points(softmax_page, viewport):
    softmax_page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
    softmax_page.reload()
    softmax_page.wait_for_function("bite.ready")
    off = softmax_page.evaluate("""[...document.querySelectorAll('.bite-tex-abs')].map((t, i) => {
        const svg = document.querySelector('svg.stage'), bar = svg.querySelectorAll('rect')[i];
        const p = new DOMPoint(+bar.getAttribute('x') + bar.getAttribute('width') / 2, 375).matrixTransform(svg.getScreenCTM());
        const r = t.getBoundingClientRect();
        return Math.hypot(r.x + r.width / 2 - p.x, r.y + r.height / 2 - p.y);
    })""")
    assert len(off) == 4 and max(off) < 1


def test_svg_labels_are_placed_with_the_real_fonts_on_first_load(softmax_page):
    softmax_page.wait_for_timeout(500)
    layer, true = softmax_page.evaluate("[new DOMMatrix(document.querySelector('.bite-svg-layer').style.transform).a, document.querySelector('svg.stage').getScreenCTM().a]")
    assert layer == pytest.approx(true, abs=1e-4)


def test_a_moved_label_keeps_its_center_on_the_point(home, browse):
    built_page(home, one("window.tags = ['x_{i,j}', 'QK^T', '\\\\frac{a}{b}', 'e^x', 'LN'].map((s, i) => bite.tex(stage, s, 100, 60 * i + 60, { size: 18 }));"
                         "window.at = () => tags.map(t => { const r = t.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });"
                         "window.k = () => stage.getScreenCTM().a; beat('A'); beat('B', t => t.to(tags, { x: 200, y: 10 }));"))
    page = browse()
    page.evaluate("bite.go(0, { instant: true })")
    before = page.evaluate("at()")
    page.evaluate("bite.go(1, { instant: true })")
    after, k = page.evaluate("[at(), k()]")
    for (x0, y0), (x1, y1) in zip(before, after):
        assert (x1 - x0, y1 - y0) == pytest.approx((200 * k, 10 * k), abs=0.6)


def test_labels_follow_an_svg_that_the_scene_itself_makes_smaller(home, browse):
    built_page(home, one("const c = d3.select(stage).append('circle').attr('cx', 320).attr('cy', 200).attr('r', 9).node(); const l = bite.tex(stage, 'x', 320, 200);"
                         "section.querySelector('.side').innerHTML = '<p style=\"width:400px\">side</p>';" + OFF + "beat('A'); beat('B');",
                         stage='<svg class="stage" viewBox="0 0 640 400"></svg><div class="side"></div>'))
    page = browse()
    assert page.evaluate("off()") < 1


@pytest.mark.parametrize("tween", ["{ scale: .5, x: 200 }", "{ rotation: 30 }", "{ attr: { viewBox: '100 50 320 200' } }"])
def test_labels_follow_everything_that_happens_to_their_svg(home, browse, tween):
    built_page(home, one("const c = d3.select(stage).append('circle').attr('cx', 250).attr('cy', 150).attr('r', 9).node(); const l = bite.tex(stage, 'x', 250, 150);"
                         + OFF + f"beat('A'); beat('B', t => t.to(stage, {tween}));"))
    page = browse()
    page.evaluate("bite.go(1, { instant: true })")
    assert page.evaluate("off()") < 1
    page.evaluate("bite.go(0, { instant: true })")
    page.evaluate("bite.go(1)")
    page.wait_for_timeout(1000)
    assert page.evaluate("off()") < 1


@pytest.mark.parametrize("hidden", ["stage", "stage.parentElement"])
def test_labels_are_hidden_with_their_svg(home, hidden):
    built_page(home, one(f"bite.tex(stage, 'x', 320, 200, {{ size: 90 }}); beat('A'); beat('B', t => t.from({hidden}, {{ opacity: 0, duration: 0.01 }}));"))
    a, b = [ink(s.crop(STAGE)) for s in shots(home)]
    assert a == 0 and b > 500


# ---------------------------------------------------------------- day and night

@pytest.mark.parametrize("at, dark", [("2026-12-01T20:00:00Z", False), ("2026-12-02T06:00:00Z", True)])  # noon and 22:00 in Los Angeles
def test_day_is_white_and_night_is_black(home, browse, at, dark):
    page_source = built_page(home, one("beat('A'); beat('B');"))
    (home / "t.bite/index.html").write_text(re.sub(r'data-sun="[^"]+"', 'data-sun="34.05,-118.24"', page_source, count=1))
    page = browse(mode=None, at=at)
    assert page.evaluate("document.documentElement.classList.contains('dark')") is dark
    assert shot(page).getpixel((5, 5)) == ((0, 0, 0) if dark else (255, 255, 255))


@pytest.mark.parametrize("press", [lambda p: p.keyboard.press("D"), lambda p: p.click(".bite-moon")])
def test_switching_mode_keeps_the_beat_at_its_end_state(home, browse, press):
    example(home, "softmax")
    page = browse("softmax")
    page.keyboard.press("End")
    press(page)
    page.wait_for_function("location.search === '?mode=dark' && window.bite && bite.ready")
    assert page.evaluate("location.hash") == "#softmax/normalize"
    dark = shot(page)
    page.evaluate("bite.go(2, { instant: true })")
    assert ImageChops.difference(dark, shot(page)).getbbox() is None
    assert dark.getpixel((5, 5)) == (0, 0, 0)


@pytest.mark.parametrize("name", BEATS)
@pytest.mark.parametrize("mode", SEEN)
def test_every_tool_draws_clearly_in_both_modes(home, browse, name, mode):
    example(home, name)
    page = browse(name, mode)
    page.evaluate("bite.go(bite.beats.length - 1, { instant: true })")
    stage = shot(page).crop(STAGE)
    paper = SEEN[mode]["bg"]
    assert stage.getpixel((2, 2)) == paper
    assert sum(max(abs(a - b) for a, b in zip(px, paper)) > 100 for px in pixels(stage)) > 2000


def test_a_tikz_double_line_has_a_gap_in_both_modes(home, browse):
    built_page(home, tikz(r"\draw[double, double distance=20pt, line width=5pt] (0,0) -- (8,0);"))
    for mode, seen in SEEN.items():
        page = browse(mode=mode)
        x, y = page.evaluate("(() => { const r = document.querySelector('.stage').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        assert shot(page).getpixel((int(x), int(y))) == seen["bg"]


def test_stretchy_latex_takes_its_color(home, browse):
    built_page(home, LIST + html("<p>$\\textcolor{score}{\\sqrt{d}}$</p>"))
    page = browse(mode="dark")
    fill, color = page.evaluate("(() => { const s = document.querySelector('.katex svg'); return [getComputedStyle(s).fill, getComputedStyle(s.parentElement).color] })()")
    assert fill == color == "rgb(138, 180, 240)"


def test_color_names_reach_latex_js_p5_tikz_and_mpl(home, browse):
    tikz = "<section data-concept='T'><script type='text/tikz'>\\begin{tikzpicture}\\fill[score] (0,0) rectangle (4,3);\\end{tikzpicture}</script><figcaption data-beat='t'>$\\textcolor{score}{x}$</figcaption></section>"
    mpl = "<section data-concept='M'><script type='text/mpl'>ax.axis('off'); ax.fill_between([0, 1], [1, 1], color=score)</script><figcaption data-beat='m'>c</figcaption></section>"
    svg = one(RECT.replace("'blue'", "bite.color('score')") + "beat('A'); beat('B');")
    p5 = one("new p5(s => { s.setup = () => s.createCanvas(600, 400); s.draw = () => { s.fill(bite.color('score')); s.rect(0, 0, 600, 400); }; }, stage); beat('A'); beat('B');", stage='<div class="stage"></div>').replace("data-concept=\"C\"", "data-concept=\"P\"")
    built_page(home, LIST + tikz + mpl + svg + p5)
    for mode, seen in SEEN.items():
        page, rgb = browse(mode=mode), seen["score"]
        for i in (0, 1, 2, 4):
            page.evaluate("i => bite.go(i, { instant: true })", i)
            page.wait_for_timeout(100)
            assert sum(px == rgb for px in pixels(shot(page).crop(STAGE))) > 5000, (mode, i)
        page.evaluate("bite.go(0)")
        assert page.evaluate("getComputedStyle([...document.querySelectorAll('figcaption.on .katex-html .mord')].find(n => n.textContent === 'x')).color") == f"rgb{rgb}"


# ---------------------------------------------------------------- every tool against every way a mode can break it

# What each tool draws when nobody picks a color, one thing at a time, and how many pixels of which color it must show.
DEFAULTS = {
    "page": {
        "svg shape": (svg("d3.select(stage).append('rect').attr('width', 200).attr('height', 99)"), dict(ink=5000)),
        "svg text": (svg("d3.select(stage).append('text').attr('x', 300).attr('y', 200).attr('font-size', 40).text('label')"), dict(ink=300)),
        "svg in a div": (div("d3.select(stage).append('svg').attr('viewBox', '0 0 640 400').append('circle').attr('cx', 300).attr('cy', 200).attr('r', 90)"), dict(ink=5000)),
        "svg axis": (svg("d3.select(stage).append('g').attr('transform', 'translate(60,200)').call(d3.axisBottom(d3.scaleLinear([0, 9], [0, 500])))"), dict(ink=300)),
        "svg label": (svg("bite.tex(stage, '\\\\sqrt{x} + \\\\textcolor{score}{y}', 300, 200, { size: 60 })"), dict(ink=300, score=100)),
        "html text": (html("<div class='stage'><p>text text text text</p></div>"), dict(ink=100)),
        "html table": (html("<table border='1'><tr><td>a</td><td>b</td></tr></table>"), dict(ink=20)),
        "html controls": (html("<div><input type='range'><input type='checkbox' checked><select><option>a</option></select><button>b</button><hr><a href='x'>l</a><mark>m</mark></div>"), {}),
        "latex": (html("<p style='font-size:40px'>$\\textcolor{score}{\\sqrt{\\frac{a}{b}}} + \\overbrace{x}^{\\text{\\textcolor{score}{n}}} + \\widehat{xyz} + \\cancel{z} + \\begin{cases}1\\\\2\\end{cases} \\boxed{x} \\begin{array}{c|c}a&b\\\\\\hline c&d\\end{array}$</p>"), dict(ink=500, score=200)),
        "code": (html("<pre data-lang='python'>\n# comment\nclass A(B):\n    '''doc'''\n    def f(self, x: int = 3): return f'{x!r}' if x else None  # ⟦score:mark⟧\n?? $ err\n</pre>"), dict(ink=100)),
    },
    "p5": {
        "rect": (p5("s.rect(50, 50, 200, 200)"), dict(ink=30000)),
        "line": (p5("s.strokeWeight(8); s.line(50, 50, 400, 300)"), dict(ink=2000)),
        "text": (p5("s.textSize(60); s.text('label', 100, 200)"), dict(ink=500)),
        "outline": (p5("s.noFill(); s.strokeWeight(8); s.circle(300, 200, 200)"), dict(ink=2000)),
    },
    "three": {
        "grid": (three("world.add(new THREE.GridHelper(4, 4))"), dict(grid=300)),
        "arrow": (three("world.add(new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(), 2, undefined, .6, .6))"), dict(ink=200)),
        "color": (three("world.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial({ color: bite.color('score') })))"), dict(score=3000)),
        "instances": (three("const m = new THREE.InstancedMesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial(), 1); m.setMatrixAt(0, new THREE.Matrix4()); m.setColorAt(0, new THREE.Color(bite.color('score'))); world.add(m)"), dict(score=3000)),
        "vertices": (three("""const g = new THREE.PlaneGeometry(2, 2), c = new THREE.Color(bite.color('score'));
          g.setAttribute('color', new THREE.Float32BufferAttribute(Array(4).fill([c.r, c.g, c.b]).flat(), 3)); world.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true })))"""), dict(score=3000)),
        "lit": (three("world.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ color: bite.color('score') })), new THREE.AmbientLight('white', .6), new THREE.DirectionalLight('white', 3))"), {}),
    },
    "mpl": {
        "frame": (mpl("ax.set_xticks([]); ax.set_yticks([]); [s.set_linewidth(3) for s in ax.spines.values()]"), dict(ink=1500)),
        "ticks": (mpl("[s.set_visible(False) for s in ax.spines.values()]; ax.tick_params(labelbottom=False, labelleft=False, length=20, width=3)"), dict(ink=300)),
        "tick labels": (mpl("[s.set_visible(False) for s in ax.spines.values()]; ax.tick_params(length=0)"), dict(ink=300)),
        "axis label": (axes("ax.set_xlabel('label', fontsize=40)"), dict(ink=300)),
        "title": (bare("ax.set_title('title', fontsize=40)"), dict(ink=300)),
        "grid": (axes("ax.grid(True, lw=2)"), dict(grid=500)),
        "legend": (bare("ax.plot([], [], label='label'); ax.legend(fontsize=40, framealpha=1)"), dict(ink=300, grid=100, score=50)),
        "cycle": (bare("ax.plot([0, 1], lw=5)"), dict(score=1500)),
        "bars": (bare("ax.bar([0], [1])"), dict(score=20000)),
        "hatch": (bare("ax.bar([0], [1], fill=False, hatch='//')"), dict(ink=500)),
        "arrow": (bare("ax.annotate('', (.9, .9), (.1, .1), arrowprops=dict(arrowstyle='->', lw=4))"), dict(ink=500)),
        "box plot": (bare("ax.boxplot([[1, 2, 3, 9]], widths=.8, boxprops=dict(lw=3), whiskerprops=dict(lw=3))"), dict(ink=300)),
        "3d axes": (mpl("plt.close(fig); a = plt.figure(figsize=(8, 4.5)).add_subplot(projection='3d'); a.plot([0, 1], [0, 1], [0, 1], lw=4)"), dict(ink=100, score=200)),
        "face is never painted": (mpl("ax.set_facecolor('white'); fig.set_facecolor('white'); ax.plot([0, 1], lw=5)"), dict(score=1000, ink=300)),
        "image": (mpl("plt.colorbar(ax.imshow(np.random.default_rng().random((4, 4))))"), dict(ink=200)),
    },
    "tikz": {
        "text": (tikz(r"\node {$x<y$ and <>};"), dict(ink=500)),
        "line": (tikz(r"\draw[->, thick] (0,0) -- (4,2);"), dict(ink=300)),
        "fill": (tikz(r"\fill (0,0) circle (2);"), dict(ink=30000)),
        "pattern": (tikz(r"\fill[pattern=north east lines] (0,0) rectangle (4,2);"), dict(ink=500)),
        "help lines": (tikz(r"\draw[help lines] (0,0) grid (3,2);"), dict(grid=300)),
        "brace": (tikz(r"\draw[decorate, decoration={brace, amplitude=10pt}] (0,0) -- (3,0);"), dict(ink=100)),
        "plot frame": (tikz(r"\begin{axis}[ticks=none]\end{axis}"), dict(ink=500)),
        "plot ticks": (tikz(r"\begin{axis}[axis line style={draw=none}, yticklabels={}, xticklabels={}, major tick length=10pt, tick style={very thick}]\addplot[draw=none] {x};\end{axis}"), dict(ink=100)),
        "plot labels": (plot("xlabel=$x$ and label", r"\addplot[draw=none] {x};"), dict(ink=100)),
        "plot grid": (tikz(r"\begin{axis}[grid=major, axis line style={draw=none}, yticklabels={}, xticklabels={}, major tick length=0pt]\addplot[draw=none] {x};\end{axis}"), dict(grid=300)),
        "plot legend": (plot("legend entries={a}", r"\addplot {x};"), dict(grid=100, score=100)),
        "plot bars": (plot("ybar, bar width=40pt", r"\addplot coordinates {(1,2)(2,3)};"), dict(score=5000)),
    },
    "tints": {
        "ramp": (svg("d3.select(stage).selectAll('rect').data(d3.range(0, 1, .005)).join('rect').attr('x', d => d * 600).attr('width', 4).attr('height', 99).attr('fill', d3.interpolateRgb(bite.color('bg'), bite.color('score')))"), dict(score=500)),
        "opacity": (svg("d3.range(0, 1, .02).forEach((o, i) => d3.select(stage).append('rect').attr('x', 12 * i).attr('width', 9).attr('height', 99).attr('fill', bite.color('score')).attr('fill-opacity', o))"), {}),
        "wash": (svg("d3.select(stage).append('rect').attr('width', 99).attr('height', 99).attr('fill', bite.color('washy'))"), {}),
        "tikz tint": (tikz("\n".join(rf"\fill[score!{t}!bg] ({t / 10},0) rectangle ({t / 10 + .4},2);" for t in range(1, 60, 4))), {}),
        "mpl surface": (bare("from matplotlib.colors import LinearSegmentedColormap as L\ng = np.linspace(-3, 3, 80); X, Y = np.meshgrid(g, g)\nax.imshow(np.exp(-X**2 - Y**2), cmap=L.from_list('m', [bg, score]))"), dict(score=100)),
    },
}

# The same mistake in each tool: a color that only one mode's background shows. Each must fail the build.

LOST = {
    "svg black": svg("d3.select(stage).append('rect').attr('width', 200).attr('height', 99).attr('fill', 'black')"),
    "svg white line": svg("d3.select(stage).append('line').attr('x2', 600).attr('y2', 300).attr('stroke', 'white')"),
    "html black text": html("<p style='color:black'>text</p>"),
    "html white box": html("<div style='background:white;width:99px;height:99px'></div>"),
    "p5 white": p5("s.fill(255); s.noStroke(); s.rect(50, 50, 90, 90)"),
    "p5 background": p5("s.background(255)"),
    "canvas default": canvas("g.fillRect(9, 9, 99, 99)"),
    "three white": three("world.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial()))"),
    "three background": three("world.background = new THREE.Color('black')"),
    "three unlit": three("world.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ color: bite.color('score') })))"),
    "mpl black": mpl("ax.plot([0, 1], color='k')"),
    "mpl quiver": bare("ax.quiver([0, 1], [0, 1], [1, 1], [1, 0])"),
    "mpl table": bare("ax.table([['a', 'b']], loc='center')"),
    "mpl gray image": mpl("ax.imshow([[0, 1]], cmap='gray')"),
    "tikz black": tikz(r"\draw[black] (0,0) -- (3,2);"),
    "tikz white fill": tikz(r"\fill[white] (0,0) rectangle (3,2); \node {a};"),
    "pgfplots black": tikz(r"\begin{axis}\addplot[color=black] {x};\end{axis}"),
}


@pytest.mark.parametrize("tool", DEFAULTS)
def test_every_default_shows_in_both_modes(home, browse, tool):
    built_page(home, batch({name: body for name, (body, _) in DEFAULTS[tool].items()}))
    for mode, seen in SEEN.items():
        page = browse(mode=mode)
        for name, (_, expected) in DEFAULTS[tool].items():
            page.evaluate("id => bite.go(bite.beats.findIndex(b => b.id === id), { instant: true })", beat_id(name))
            stage = np.asarray(shot(page).crop((0, 0, 1280, 690))).astype(int)  # a one-line caption is under it
            for color, least in expected.items():
                assert (abs(stage - seen[color]).max(axis=2) < 40).sum() >= least, f"{tool} {name} in {mode}: {color}"


def test_a_color_only_one_mode_shows_fails_the_build(home):
    write(home, batch(LOST))
    stderr = refused(home)
    assert [name for name in LOST if f"{beat_id(name)}: something drawn" not in stderr] == []


# ---------------------------------------------------------------- any screen, and what the build shows

@pytest.mark.parametrize("size, portrait", [((1280, 800), False), ((900, 900), False), ((1700, 600), False), ((450, 800), True), ((393, 660), True), ((768, 1024), True)])
def test_the_page_fills_any_window_and_text_keeps_its_size_against_the_short_side(home, browse, size, portrait):
    example(home, "softmax")
    page = browse("softmax", size=size)
    k = min(size) / (450 if portrait else 800)
    box, bar, text = page.evaluate("""(() => { const r = n => { const b = document.querySelector(n).getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; };
        return [r('body'), r('.bite-bar'), document.querySelector('figcaption').getBoundingClientRect().height / document.querySelector('figcaption').offsetHeight]; })()""")
    assert box == pytest.approx([0, 0, *size], abs=0.6)
    assert bar[1] + bar[3] == pytest.approx(size[1], abs=0.6) and text == pytest.approx(k, abs=0.01)
    assert page.evaluate("document.documentElement.classList.contains('portrait')") is portrait


def test_in_portrait_the_caption_is_under_the_stage_and_nothing_leaves_the_window(home, browse):
    example(home, "softmax")
    page = browse("softmax", size=(450, 800))
    boxes = page.evaluate("['svg.stage', 'pre.code', 'figcaption.on', '.bite-bar'].map(n => { const b = document.querySelector(n).getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; })")
    for a, b in zip(boxes, boxes[1:]):
        assert a[3] <= b[1] + 1
    assert all(l >= 0 and r <= 450 and b <= 800.5 for l, t, r, b in boxes)


def captions(*texts, beats=None):
    """One concept per text, each with an svg stage and one caption, or one concept whose beats have these captions."""
    stage = '<svg class="stage" viewBox="0 0 640 400"><circle cx="320" cy="200" r="150"/></svg>'
    if beats:
        return f'<section data-concept="C">{stage}' + "".join(f'<figcaption data-beat="{b}">{x}</figcaption>' for b, x in zip(beats, texts)) + "</section>"
    return "".join(f'<section data-concept="C{k}">{stage}<figcaption data-beat="A">{x}</figcaption></section>' for k, x in enumerate(texts))


WORDS = "The model reads every token of the window and weighs it against the others. "  # 78 characters, about a sixth of a line


def caption_box(page):
    return page.evaluate("""(() => { const s = document.querySelector('section.on'), f = s.querySelector('figcaption.on'), box = f.parentElement;
      const r = n => n.getBoundingClientRect(); return { two: f.classList.contains('two'), size: parseFloat(getComputedStyle(f).fontSize),
      caption: [r(f).top, r(f).bottom, f.scrollWidth - f.clientWidth], box: [r(box).top, r(box).bottom], stage: r(s.querySelector('.stage')).height,
      section: s.clientHeight, bar: r(document.querySelector('.bite-bar')).top, scrolls: s.scrollHeight > s.clientHeight }; })()""")


def test_landscape_captions_take_one_column_then_two_then_a_smaller_font_and_never_scroll(home, browse):
    built_page(home, captions(WORDS, WORDS * 12, WORDS * 40))
    page = browse()
    short, mid, huge = [], [], []
    for into in (short, mid, huge):
        into.append(caption_box(page))
        page.keyboard.press("ArrowRight")
    (short,), (mid,), (huge,) = short, mid, huge
    assert not short["two"] and short["size"] == 21
    assert mid["two"] and mid["size"] == 21
    assert huge["two"] and huge["size"] < 21
    for c in (short, mid, huge):
        assert not c["scrolls"] and c["caption"][2] <= 0
        assert c["box"][1] <= c["bar"] + 0.5 and c["caption"][1] <= c["box"][1] + 0.5  # the whole caption shows
        assert c["stage"] >= c["section"] / 2 - 60  # the stage keeps half the section, less the caption margins
    assert huge["caption"][1] - huge["caption"][0] == pytest.approx(huge["box"][1] - huge["box"][0], abs=24)  # it fills its box


def test_a_concept_keeps_one_stage_size_whatever_its_caption(home, browse):
    built_page(home, captions(WORDS, WORDS * 40, beats="AB"))
    page = browse()
    a = caption_box(page)
    page.keyboard.press("ArrowRight")
    b = caption_box(page)
    assert a["stage"] == b["stage"] and a["size"] == 21 and b["size"] < 21


def test_portrait_scrolls_a_long_caption_keeps_labels_on_their_points_and_a_new_beat_starts_at_the_top(home, browse):
    scene = OFF + "const c = d3.select(stage).append('circle').attr('cx', 320).attr('cy', 200).attr('r', 6).node();" \
        "const l = bite.tex(stage, 'x', 320, 200); beat('A'); beat('B');"
    built_page(home, one(scene).replace('>c</figcaption>', f'>{WORDS * 30}</figcaption>', 1))
    page = browse(size=(450, 800))
    c = caption_box(page)
    assert c["scrolls"] and not c["two"] and c["size"] == 21
    assert page.evaluate("document.querySelector('section.on figcaption.on').textContent.length") == len(WORDS * 30)
    page.evaluate("document.querySelector('section.on').scrollTop = 300")
    page.wait_for_timeout(100)
    assert page.evaluate("off()") < 1
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.querySelector('section.on').scrollTop") == 0


def test_a_resized_window_rebuilds_the_scene_at_the_same_beat(home, browse):
    example(home, "descent")
    page = browse("descent", mode="light")
    page.keyboard.press("End")
    page.evaluate("window.old = true")
    page.set_viewport_size({"width": 450, "height": 800})
    page.wait_for_function("!window.old && window.bite && bite.ready")
    assert page.evaluate("[location.hash, location.search, document.querySelector('canvas').offsetWidth]") == ["#descent/converge", "?mode=light", 418]
    page.wait_for_timeout(600)
    page.evaluate("window.same = true")
    page.wait_for_timeout(600)
    assert page.evaluate("window.same") is True


def test_mpl_and_tikz_are_drawn_for_each_orientation(home, browse):
    built_page(home, batch({"one": mpl("ax.set_axis_off(); ax.text(.5, .5, 'PORTRAIT' if portrait else 'x', ha='center', fontsize=30)"),
                            "two": tikz(r"\ifportrait\fill (0,0) rectangle (1,3);\else\fill (0,0) rectangle (3,1);\fi")}))
    for size, tall in (((1280, 800), False), ((450, 800), True)):
        page = browse(size=size)
        page.evaluate("bite.go(1, { instant: true })")
        l, t, r, b = page.evaluate("(() => { const g = [...document.querySelectorAll('section.on .view')].find(v => v.offsetHeight).querySelector('svg').getBBox(); return [g.x, g.y, g.x + g.width, g.y + g.height]; })()")
        assert (b - t > r - l) is tall


TWO_VERSIONS = LIST + """<section data-concept="A"><svg class="stage" data-for="landscape" viewBox="0 0 8 4"></svg><svg class="stage" data-for="portrait" viewBox="0 0 4 8"></svg>
<figcaption data-beat="a" data-for="landscape">Wide.</figcaption><figcaption data-beat="a" data-for="portrait">Tall.</figcaption>
<script>bite.scene(({ stage, beat }) => { window.box = stage.getAttribute('viewBox'); beat('a'); })</script></section>
<section data-concept="B" data-for="landscape"><div class="stage">left</div><figcaption data-beat="b">One.</figcaption></section>
<section data-concept="B" data-for="portrait"><div class="stage">top</div><figcaption data-beat="b">Two.</figcaption><script>bite.scene(({ beat }) => beat('b'))</script></section>
<section data-concept="C"><script type="text/mpl" data-for="landscape">ax.set_axis_off(); ax.text(.5, .5, 'wide')</script>
<script type="text/mpl" data-for="portrait">ax.set_axis_off(); ax.text(.5, .5, 'tall')</script><figcaption data-beat="c">Three.</figcaption></section>"""


def test_an_element_for_one_orientation_is_only_in_that_one_and_the_window_decides(home, browse):
    assert built_page(home, TWO_VERSIONS).count('class="view ') == 4  # a block for one orientation holds no picture of the other
    seen = """[box, ...[...document.querySelectorAll('figcaption')].map(n => n.textContent), [...document.querySelectorAll('section')].map(s => s.dataset.concept).join(''),
        document.querySelectorAll('.bite-figure').length, [...document.querySelectorAll('.view')].every(v => (v.dataset.for === 'portrait') === (innerWidth < innerHeight))]"""
    page = browse()
    assert page.evaluate(seen) == ["0 0 8 4", "Wide.", "One.", "Three.", "ABC", 1, True]
    page.keyboard.press("End")
    page.evaluate("window.old = true")
    page.set_viewport_size({"width": 450, "height": 800})
    page.wait_for_function("!window.old && window.bite && bite.ready")
    assert page.evaluate("location.hash") == "#c/c"
    page.evaluate("bite.go(0, { instant: true })")
    assert page.evaluate(seen) == ["0 0 4 8", "Tall.", "Two.", "Three.", "ABC", 1, True]


@pytest.mark.parametrize("find, replace, expect", [
    ('data-for="portrait">Tall.', 'data-for="phone">Tall.', 'data-for="phone" is not landscape or portrait'),
    ('<figcaption data-beat="b">Two.', '<figcaption data-beat="other">Two.', "the beats differ: landscape has a/a, b/b, c/c, portrait has a/a, b/other, c/c"),
    ('<figcaption data-beat="b">One.', '<figcaption data-beat="other">One.', "the beats differ: landscape has a/a, b/other, c/c, portrait has a/a, b/b, c/c"),
])
def test_two_versions_that_do_not_fit_together_fail(home, find, replace, expect):
    write(home, TWO_VERSIONS.replace(find, replace))
    assert expect in refused(home)


def test_the_app_alone_has_the_link_button_and_it_asks_the_app_to_copy(home, browse):
    example(home, "softmax")
    assert browse("softmax").locator(".bite-link").count() == 0
    for size in ((1280, 800), (450, 800)):
        page = browse("softmax", size=size, app={})
        link, moon = page.evaluate("['.bite-link', '.bite-moon'].map(n => document.querySelector(n).getBoundingClientRect().x)")
        assert page.is_visible(".bite-prev") and link < moon
    page.click(".bite-link")
    assert ["copy", {}] in page.evaluate("posted")


def test_the_beat_count_is_whole_in_a_narrow_window_with_a_mouse(home, browse):
    built_page(home, html("<p>a</p>").replace('"C"', '"A concept with a name that is longer than the bar"'))
    page = browse(size=(450, 800), app={})
    count, title, link = page.evaluate("['.bite-title :last-child', '.bite-title', '.bite-link'].map(n => { const b = document.querySelector(n).getBoundingClientRect(); return [b.left, b.right]; })")
    assert page.inner_text(".bite-title :last-child") == "1/1" and count[0] < count[1] <= title[1] <= link[0]


def test_the_app_alone_has_ask_and_send_and_the_link_is_an_icon(home, browse):
    example(home, "softmax")
    web, app = browse("softmax"), browse("softmax", app={})
    assert web.locator(".bite-ask, .bite-send").count() == 0
    ask, send, title = app.evaluate("['.bite-ask', '.bite-send', '.bite-title'].map(n => document.querySelector(n).getBoundingClientRect().x)")
    assert ask < send < title and app.is_visible(".bite-ask") and app.is_visible(".bite-send")
    assert app.inner_text(".bite-link") == "" and app.locator(".bite-link svg").count() == 1


def ask_at(page, x, y, text=None):
    """Clicks the picture at (x, y) in ask mode, and submits the text if there is one."""
    page.mouse.click(x, y)
    if text is not None:
        page.fill(".bite-q-edit textarea", text)
        page.click(".bite-q-ok")


def stored(page, state="draft"):
    """The questions in one state folder, oldest first."""
    return sorted(page.evaluate(f"Object.values(files.{state})"), key=lambda q: q["id"])


def center(page, selector):
    return page.evaluate("n => { const b = document.querySelector(n).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }", selector)


def test_a_question_is_pinned_where_the_reader_clicks_on_its_beat_and_kept(home, browse):
    example(home, "softmax")
    page = browse("softmax", app={})
    page.click(".bite-ask")
    assert page.evaluate("document.querySelector('.bite-ask').classList.contains('on')")
    box = center(page, "svg.stage")
    ask_at(page, *box, "Why these four?")
    assert center(page, ".bite-q.on") == pytest.approx(box, abs=1)
    [q] = stored(page)
    assert q["beat"] == "softmax/scores" and q["text"] == "Why these four?" and q["target"] and re.fullmatch(r"[a-z0-9]+", q["id"])
    section = page.evaluate("(() => { const b = document.querySelector('section.on').getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })()")
    assert [q["x"], q["y"]] == pytest.approx([(box[0] - section[0]) / section[2], (box[1] - section[1]) / section[3]], abs=0.002)
    caption = page.evaluate("(() => { const b = document.querySelector('figcaption.on').getBoundingClientRect(); return [b.x + 10, b.y + 10]; })()")
    page.mouse.click(*caption)  # asks, and does not turn the page
    assert page.evaluate("location.hash") == "#softmax/scores" and page.is_visible(".bite-q-edit")
    page.keyboard.press("Escape")  # in the editor: a new question goes away
    page.click(".bite-ask")
    page.keyboard.press("ArrowRight")
    assert page.locator(".bite-q.on").count() == 0
    page.keyboard.press("ArrowLeft")
    assert page.locator(".bite-q.on").count() == 1 and len(stored(page)) == 1
    again = browse("softmax", app={"draft": {q["id"]: q}})
    assert again.locator(".bite-q.on").count() == 1


def test_a_question_names_the_text_or_the_kind_of_thing_clicked(home, browse):
    built_page(home, one("const g = d3.select(stage).append('g'); g.append('rect').attr('width', 200).attr('height', 200);"
                         "g.append('text').attr('x', 400).attr('y', 100).text('0.25'); g.append('text').attr('x', 500).attr('y', 100).text('0.50'); beat('A'); beat('B');"))
    page = browse(app={})
    page.click(".bite-ask")
    stage = page.locator("svg.stage").bounding_box()
    ask_at(page, stage["x"] + stage["width"] - 20, stage["y"] + stage["height"] - 20, "empty")  # the drawing itself, and its labels are not the answer
    for at, said in (("svg.stage rect", "rect"), ("svg.stage text >> nth=1", "0.50"), ("figcaption.on", "c")):
        page.wait_for_timeout(5)  # an id is the time in ms
        box = page.locator(at).bounding_box()
        ask_at(page, box["x"] + 3, box["y"] + box["height"] / 2, said)
    assert [(q["target"], q["text"]) for q in stored(page)] == [("svg", "empty"), ("rect", "rect"), ("0.50", "0.50"), ("c", "c")]


def test_cmd_click_asks_and_cancel_delete_and_the_corner_x_take_a_question_away(home, browse):
    example(home, "softmax")
    page = browse("softmax", app={})
    page.keyboard.down("q")  # the old key asks nothing, and nor does a plain click
    page.mouse.click(500, 300)
    page.keyboard.up("q")
    assert page.locator(".bite-q, .bite-q-edit").count() == 0
    cmd_click = lambda: page.click("svg.stage", modifiers=["Meta"], position={"x": 300, "y": 200})
    cmd_click()
    assert page.inner_text(".bite-q-no") == "Cancel"
    page.click(".bite-q-no")
    assert page.locator(".bite-q").count() == 0 and stored(page) == []
    cmd_click()
    page.fill(".bite-q-edit textarea", "first")
    page.click(".bite-q-ok")
    page.mouse.click(400, 300)  # not asking now: a click on the picture adds nothing
    assert page.locator(".bite-q").count() == 1
    page.click(".bite-q")
    assert page.inner_text(".bite-q-no") == "Delete" and page.input_value(".bite-q-edit textarea") == "first"
    page.fill(".bite-q-edit textarea", "second")
    page.keyboard.press("Meta+Enter")
    assert [q["text"] for q in stored(page)] == ["second"]
    page.click(".bite-q")
    page.click(".bite-q-no")
    assert stored(page) == [] and page.locator(".bite-q").count() == 0
    cmd_click()
    page.fill(".bite-q-edit textarea", "third")
    page.click(".bite-q-ok")
    page.click(".bite-q-x")
    assert stored(page) == [] and page.locator(".bite-q, .bite-q-edit").count() == 0


@pytest.mark.parametrize("size, at", [((1280, 800), (1250, 600)), ((1280, 800), (40, 60)), ((450, 800), (420, 560))])
def test_the_editor_stays_in_the_window_and_is_a_modal_in_portrait(home, browse, size, at):
    example(home, "softmax")
    page = browse("softmax", size=size, app={})
    page.click(".bite-ask")
    page.mouse.click(*at)
    l, t, r, b = page.evaluate("(() => { const b = document.querySelector('.bite-q-edit').getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; })()")
    assert 0 <= l and r <= size[0] and 0 <= t and b <= size[1] - 44
    assert page.evaluate("document.querySelector('.bite-q-edit').classList.contains('modal')") is (size[0] < size[1])


def test_a_failed_question_write_says_so_and_keeps_the_editor(home, browse):
    example(home, "softmax")
    page = browse("softmax", app={})
    page.evaluate("() => { const post = window.biteApp.post; window.biteApp.post = (n, b) => (b.op === 'write' ? Promise.reject(new Error('disk full')) : post(n, b)); }")
    page.click(".bite-ask")
    ask_at(page, 500, 300, "lost?")
    page.wait_for_selector(".bite-toast:has-text('disk full')")
    assert page.input_value(".bite-q-edit textarea") == "lost?" and stored(page) == []


def test_send_moves_every_draft_to_sent_and_a_sent_mark_waits_until_it_is_resolved(home, browse):
    example(home, "softmax")
    page = browse("softmax", app={})
    page.click(".bite-ask")
    ask_at(page, 500, 300, "a")
    page.wait_for_timeout(5)
    ask_at(page, 600, 300, "b")
    page.click(".bite-send")
    page.wait_for_selector(".bite-toast:has-text('Sent 2 questions')")
    assert [q["text"] for q in stored(page, "sent")] == ["a", "b"] and stored(page) == []
    assert page.locator(".bite-q.on.sent").count() == 2 and page.locator(".bite-q.sent .bite-q-x").count() == 0
    page.click(".bite-ask")
    page.click(".bite-q.sent >> nth=0")  # read only: no editor
    assert page.locator(".bite-q-edit").count() == 0
    page.click(".bite-send")
    page.wait_for_selector(".bite-toast:has-text('No questions to send')")
    first = stored(page, "sent")[0]["id"]
    page.evaluate(f"delete files.sent[{json.dumps(first)}]; bite.refreshQuestions()")  # what the app does after bites resolve
    page.wait_for_function("document.querySelectorAll('.bite-q.sent').length === 1")


def test_the_keys_list_shows_every_key_and_changes_them(home, browse):
    example(home, "softmax")
    page = browse("softmax")
    page.keyboard.press("k")
    assert page.is_visible(".bite-keys") and "Next beat" in page.inner_text(".bite-keys") and "Bites.app" not in page.inner_text(".bite-keys")
    next_row = ".bite-keys-row:has-text('Next beat') .bite-chip"
    page.click(f"{next_row} >> nth=0")
    page.keyboard.press("r")  # the replay key moves to next
    chips = lambda name: page.locator(f".bite-keys-row:has-text('{name}') .bite-chip").all_inner_texts()
    assert chips("Next beat") == ["↓", "Space", "PgDn", "R", "+"] and chips("Replay") == ["+"]
    page.keyboard.press("Escape")
    page.keyboard.press("ArrowRight")
    assert page.evaluate("location.hash") == "#softmax/scores"  # it took the place of →
    page.keyboard.press("r")
    assert page.evaluate("location.hash") == "#softmax/exponentiate"
    page.reload()
    page.wait_for_function("bite.ready")
    page.keyboard.press("r")
    assert page.evaluate("location.hash") == "#softmax/normalize"  # the browser keeps them
    page.keyboard.press("k")
    page.click(".bite-keys > .bite-chip")  # reset all
    page.keyboard.press("ArrowLeft")
    assert page.evaluate("location.hash") == "#softmax/exponentiate"
    page.click(".bite-keys-row:has-text('Day or night') .bite-chip >> nth=0")
    page.keyboard.press("Meta+d")
    assert page.wait_for_selector(".bite-toast:has-text('without')")
    app = browse("softmax", app={})
    app.keyboard.press("k")
    assert "Bites.app" in app.inner_text(".bite-keys") and app.inner_text(".bite-keys-row:has-text('Reopen Closed Tab') .bite-chip") == "⇧⌘T"
    app.click(".bite-keys-row:has-text('Reopen Closed Tab') .bite-chip")
    app.keyboard.press("Meta+Shift+Y")
    app.wait_for_function("posted.some(([n, b]) => b.op === 'menu')")
    assert app.evaluate("posted.find(([n, b]) => b.op === 'menu')[1]") == {"op": "menu", "id": "File/Reopen Closed Tab/0", "key": "y", "mods": ["shift", "command"]}
    assert app.inner_text(".bite-keys-row:has-text('Reopen Closed Tab') .bite-chip") == "⇧⌘Y"


def sent(bite: Path, **q) -> dict:
    """A question as Bites.app leaves it after send."""
    q = {"id": "k9", "beat": "softmax/exponentiate", "orientation": "landscape", "x": 0.5, "y": 0.25, "target": "$e^{s_i}$", "text": "Why e?", **q}
    (bite / "questions/sent").mkdir(parents=True, exist_ok=True)
    (bite / f"questions/sent/{q['id']}.json").write_text(json.dumps(q))
    return q


def listener(home, *slugs):
    """bites listen in the background, and a read of its next line that fails after 20 s instead of hanging."""
    env = {"BITES_HOME": str(home), "HOME": str(Path.home()), "PATH": "/usr/bin:/bin"}
    run = subprocess.Popen([CLI, "listen", *slugs], stdout=subprocess.PIPE, text=True, env=env)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(l) for l in run.stdout], daemon=True).start()
    run.next = lambda: lines.get(timeout=20)
    return run


def test_listen_prints_every_sent_question_once_and_keeps_listening(home):
    bite = example(home, "softmax")
    example(home, "sigmoid")  # never opened in the app: no questions folder
    sent(bite)
    listen = listener(home, "softmax", "sigmoid")
    first, text, resolve, _ = (listen.next() for _ in range(4))
    assert 'Question k9 about bite://softmax, at softmax/exponentiate, on "$e^{s_i}$", 50% across and 25% down the picture above the bar, in landscape' in first
    assert str(bite / ".build/shots/light landscape/softmax exponentiate.png") in first and (bite / ".build/shots/light landscape/softmax exponentiate.png").exists()
    assert text.strip() == "Why e?" and resolve.strip() == "When it is answered: bites resolve softmax k9"
    sent(bite, id="m2", text="And the sum?", orientation="portrait")
    nxt = listen.next()
    assert "Question m2" in nxt and str(bite / ".build/shots/light portrait/softmax exponentiate.png") in nxt  # k9 is not printed again
    assert listen.poll() is None
    listen.kill()


def test_listen_with_no_slug_hears_a_bite_made_after_it_started(home):
    listen = listener(home)
    time.sleep(1.5)
    sent(example(home, "softmax"), id="n1")
    assert "Question n1 about bite://softmax" in listen.next()
    listen.kill()


def test_resolve_takes_named_questions_or_all_and_refuses_an_unknown_id(home):
    a, b = example(home, "softmax"), example(home, "sigmoid")
    for bite, ids in ((a, ("k1", "k2", "k3")), (b, ("s1",))):
        for i in ids:
            sent(bite, id=i)
    names = lambda bite: sorted(p.stem for p in (bite / "questions/sent").glob("*.json"))
    r = bites(home, "resolve", "softmax", "k1", "zz")
    assert r.returncode != 0 and "no sent question zz" in r.stderr and names(a) == ["k1", "k2", "k3"]  # nothing goes
    assert bites(home, "resolve", "softmax", "k1").returncode == 0 and names(a) == ["k2", "k3"]
    assert bites(home, "resolve", "softmax").stdout.strip() == "resolved 2 questions" and names(a) == [] and names(b) == ["s1"]
    assert bites(home, "resolve").returncode != 0
    assert bites(home, "resolve", "--all").returncode == 0 and names(b) == []


@pytest.mark.parametrize("flags, size, labels", [
    ([], (1288, 464), 1),
    (["--orientation", "portrait"], (728, 704), 1),
    (["--mode", "both", "--orientation", "both"], (1288, 32 + 2 * (32 + 408) + 2 * (32 + 648)), 4),
])
def test_the_build_shows_the_views_it_is_asked_for(home, flags, size, labels):
    example(home, "sigmoid")
    out = bites(home, "build", "sigmoid", *flags).stdout
    assert out.count("beats shown") == labels
    w, h = Image.open(home / "sigmoid.bite/.build/grid.png").size
    assert (w, h) == (max(size[0], 640), size[1] + (8 if len(flags) < 4 else 0))


def test_a_named_mode_is_shown_whatever_the_hour(home):
    example(home, "sigmoid")
    for mode, seen in SEEN.items():
        bites(home, "build", "sigmoid", "--mode", mode)
        assert Image.open(home / "sigmoid.bite/.build/grid.png").getpixel((20, 100)) == seen["bg"]


# ---------------------------------------------------------------- Bites.app, built from this checkout, isolated home

LSREGISTER = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"


@pytest.fixture
def app(tmp_path):
    source = EXAMPLES.parent / "app"
    subprocess.run([source / "build.sh", tmp_path], check=True, capture_output=True)
    bundle = (tmp_path / "Bites.app").rename(tmp_path / "BitesTest.app")
    plist = bundle / "Contents/Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info["CFBundleIdentifier"] = "com.minh.bites.test"
    del info["CFBundleURLTypes"]  # the real app stays the only handler of bite://
    info["LSUIElement"] = True  # not in the Dock or the app switcher
    plist.write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "--sign", "-", bundle], check=True, capture_output=True)
    home = tmp_path / "home"
    (home / "bites").mkdir(parents=True)
    # The app runs ~/.local/bin/bites of its home, as setup.sh writes it: here, this checkout's CLI with a bare PATH.
    wrapper = home / ".local/bin/bites"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text(f'#!/bin/sh\nexport PATH=/usr/bin:/bin HOME="{Path.home()}" BITES_HOME="{home / "bites"}"\nexec "{CLI}" "$@"\n')
    wrapper.chmod(0o755)

    def pid():
        out = subprocess.run(["pgrep", "-f", str(bundle / "Contents/MacOS/Bites")], capture_output=True, text=True).stdout
        return int(out) if out else None

    def launch(*urls):
        # open returns once LaunchServices has the app running, so a later `send` reaches this instance.
        subprocess.run(["open", "-g", "-n", "-a", bundle, "--env", f"CFFIXED_USER_HOME={home}", *urls], check=True)

    def quit_app():
        os.kill(pid(), signal.SIGTERM)
        while pid():
            time.sleep(0.1)

    def send(*targets):
        subprocess.run(["open", "-g", "-a", bundle, *targets], check=True)

    def session(until):
        file, deadline, links = home / "Library/Application Support/Bites/session.json", time.time() + 10, None
        while time.time() < deadline:
            links = json.loads(file.read_text()) if file.exists() else None
            if links == until:
                break
            time.sleep(0.2)
        return links

    yield home, launch, quit_app, send, session
    if pid():
        quit_app()
    subprocess.run([LSREGISTER, "-u", bundle], capture_output=True)


def test_app_keeps_one_tab_per_bite_and_restores_tabs_in_order(app):
    home, launch, quit_app, send, session = app
    for name in ("softmax", "descent", "sigmoid"):
        example(home / "bites", name)
    launch()
    links = []
    for name in ("softmax", "descent", "sigmoid"):
        send(home / f"bites/{name}.bite")
        links.append(f"bite://{name}#{BEATS[name][0]}")
        assert session(links) == links
    send("bite://softmax#softmax/normalize")
    links[0] = "bite://softmax#softmax/normalize"
    assert session(links) == links
    quit_app()
    links = [links[2], links[0], links[1]]
    file = home / "Library/Application Support/Bites/session.json"
    file.write_text(json.dumps(["bite://deleted#a/b", *links]))  # restore drops the dead link and saves the rest
    launch()
    assert session(links) == links


def test_the_app_keeps_question_files_moves_them_on_send_redraws_on_resolve_and_changes_its_keys(app):
    home, launch, quit_app, send, session = app
    script = """<script>if (window.biteApp) addEventListener('load', async () => {
      await new Promise(r => { const t = setInterval(() => { if (bite.ready) { clearInterval(t); r(); } }, 50); });
      const report = (id, text) => biteApp.post('questions', { op: 'write', question: { id, beat: 'c/a', x: 0, y: 0, target: 'svg', text } });
      await biteApp.post('keys', { op: 'reset' });
      const { menu } = await biteApp.post('keys', { op: 'get' });
      const reopen = menu.find(m => m.title === 'Reopen Closed Tab');
      const moved = (await biteApp.post('keys', { op: 'menu', id: reopen.id, key: 'y', mods: ['shift', 'command'] })).find(m => m.id === reopen.id);
      const refused = await report('../x', '').then(() => null, e => String(e));
      await report('q1', 'Why?');
      const sent = await biteApp.post('questions', { op: 'send' });
      const redraw = bite.refreshQuestions;
      bite.refreshQuestions = async () => { await redraw(); if (!document.querySelector('.bite-q.sent')) await report('resolved', 'redrawn'); };
      await report('keys', JSON.stringify({ reopen, moved, refused, sent, listed: await biteApp.post('questions', { op: 'list' }),
        next: menu.filter(m => m.title === 'Show Next Tab').map(m => [m.key, m.mods.join(' ')]).sort() }));
    });</script>"""
    write(home / "bites", html(script), "files")
    build(home / "bites", "files")
    launch(home / "bites/files.bite")
    questions = home / "bites/files.bite/questions"

    def wait_for(path):
        deadline = time.time() + 20
        while not path.exists() and time.time() < deadline:
            time.sleep(0.2)
        return json.loads(path.read_text())

    got = json.loads(wait_for(questions / "draft/keys.json")["text"])
    assert got["refused"] and not (home / "bites/files.bite/x.json").exists() and not (questions / "x.json").exists()
    assert got["sent"] == 1 and [q["text"] for q in got["listed"]["sent"]] == ["Why?"] and (questions / "sent/q1.json").exists()
    assert (got["reopen"]["key"], got["reopen"]["mods"], got["moved"]["key"]) == ("t", ["shift", "command"], "y")
    assert got["next"] == [["]", "shift command"], ["right", "option command"]]
    r = bites(home / "bites", "resolve", "files", "q1")
    assert r.returncode == 0, r.stderr
    assert wait_for(questions / "draft/resolved.json")["text"] == "redrawn"


def test_the_app_edits_a_caption_through_the_cli_and_reloads_the_tab(app):
    home, launch, quit_app, send, session = app
    script = """<script>if (window.biteApp) addEventListener('load', async () => {
      await new Promise(r => { const t = setInterval(() => { if (bite.ready) { clearInterval(t); r(); } }, 50); });
      const f = document.querySelector('section.on figcaption.on');
      const report = text => biteApp.post('questions', { op: 'write', question: { id: 'done', beat: 'c/a', x: 0, y: 0, target: 'svg', text } });
      if (f.textContent.includes('edited')) return report(f.textContent);  // the tab reloaded with the new build
      await biteApp.post('caption', { n: Number(f.dataset.src), was: f.dataset.source, text: 'An edited caption with $x^2$.' });
    });</script>"""
    write(home / "bites", EDITED.replace("</section>", script + "</section>"), "files")
    build(home / "bites", "files")
    launch(home / "bites/files.bite")
    done, deadline = home / "bites/files.bite/questions/draft/done.json", time.time() + 60
    while not done.exists() and time.time() < deadline:
        time.sleep(0.2)
    assert json.loads(done.read_text())["text"].startswith("An edited caption with")
    assert ">An edited caption with $x^2$.</figcaption>" in (home / "bites/files.bite/bite.html").read_text()


def test_a_link_that_launches_the_app_wins_over_the_restored_session(app):
    home, launch, quit_app, send, session = app
    for name in ("softmax", "descent"):
        example(home / "bites", name)
    file = home / "Library/Application Support/Bites/session.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps(["bite://descent#descent/step", "bite://softmax#softmax/scores"]))
    launch("bite://softmax#softmax/normalize")
    links = ["bite://descent#descent/step", "bite://softmax#softmax/normalize"]
    assert session(links) == links
