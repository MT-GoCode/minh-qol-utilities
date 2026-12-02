import base64
import io
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from bites.code import highlight

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
CLI = Path(sys.executable).with_name("bites")
BEATS = {
    "softmax": ["softmax/scores", "softmax/exponentiate", "softmax/normalize"],
    "residual": ["residual-stream/attention-reads", "residual-stream/attention-adds", "residual-stream/mlp"],
    "sigmoid": ["sigmoid/curve", "sigmoid/derivative"],
    "rotation": ["rotation/basis", "rotation/rotate"],
    "descent": ["descent/bowl", "descent/step", "descent/converge"],
}


def bites(home: Path, *args: str) -> subprocess.CompletedProcess:
    env = {"BITES_HOME": str(home), "HOME": str(Path.home()), "PATH": "/usr/bin:/bin"}
    return subprocess.run([CLI, *args], capture_output=True, text=True, env=env)


def copy(home: Path, name: str) -> Path:
    return Path(shutil.copytree(EXAMPLES / f"{name}.bite", home / f"{name}.bite"))


@pytest.fixture
def home(tmp_path):
    return tmp_path


# ---------------------------------------------------------------- units

def test_highlight_marks_cross_tokens_and_lines():
    out = highlight("python", "\nx = ⟦a:foo(1)\ny⟧ + 2\n", 10)
    text = re.sub(r"<[^>]+>", "", out).replace("&#x27;", "'")
    assert text == "x = foo(1)y + 2"
    marked = "".join(re.findall(r'data-mark="a"><span[^>]*>([^<]*)</span>', out))
    assert marked == "foo(1)y"
    assert out.count('<span class="line">') == 2


# ---------------------------------------------------------------- build each example

def ink(img: Image.Image) -> int:
    """Pixels that differ from the paper background."""
    flat = Image.new("RGB", img.size, "#faf9f5")
    return sum(ImageChops.difference(img, flat).convert("L").point(lambda v: v > 12 and 255).histogram()[1:])


STAGE, CAPTION = (0, 0, 1280, 590), (0, 595, 1280, 750)


@pytest.mark.parametrize("name", BEATS)
def test_example_builds_and_shows_every_beat(home, name):
    bite = copy(home, name)
    r = bites(home, "build", name)
    assert r.returncode == 0, r.stderr
    assert json.loads((bite / ".build/meta.json").read_text())["beats"] == BEATS[name]
    shots = [Image.open(bite / ".build/shots" / f"{b.replace('/', ' ')}.png").convert("RGB") for b in BEATS[name]]
    for shot in shots:
        assert ink(shot.crop(STAGE)) > 1000
        assert ink(shot.crop(CAPTION)) > 1000
    for a, b in zip(shots, shots[1:]):
        assert ImageChops.difference(a.crop(STAGE), b.crop(STAGE)).getbbox()
    grid = Image.open(bite / ".build/grid.png").convert("RGB")
    for k, shot in enumerate(shots):
        tile = grid.crop((k * 648, 32, k * 648 + 640, 432))
        assert ImageChops.difference(tile, shot.resize((640, 400), Image.LANCZOS)).getbbox() is None


def test_rebuild_shows_only_changed_beats_and_show_prints_a_picture(home):
    bite = copy(home, "sigmoid")
    assert "2 of 2 beats shown" in bites(home, "build", "sigmoid").stdout
    src = bite / "bite.html"
    src.write_text(src.read_text().replace("Its slope is", "The slope is"))
    assert "1 of 2 beats shown" in bites(home, "build", "sigmoid").stdout
    assert Image.open(bite / ".build/grid.png").size == (640, 432)
    out = bites(home, "build", "sigmoid", "--show").stdout
    jpeg = Image.open(io.BytesIO(base64.b64decode(out.removeprefix("data:image/jpeg;base64,"), validate=True)))
    assert jpeg.size == (1288, 432)


def test_cache_recompiles_only_changed_blocks(home):
    bite = copy(home, "residual")
    assert "1 blocks compiled, 0 cached" in bites(home, "build", "residual").stdout
    src = bite / "bite.html"
    src.write_text(src.read_text().replace("Attention reads a normalized copy of it.", "Attention reads a normalized copy."))
    assert "0 blocks compiled, 1 cached" in bites(home, "build", "residual").stdout
    src.write_text(src.read_text().replace("{Attention}", "{Self-attention}"))
    assert "1 blocks compiled, 0 cached" in bites(home, "build", "residual").stdout
    assert len(list((bite / ".build/cache").glob("*.json"))) == 1


def built_page(home: Path, body: str):
    bite = home / "t.bite"
    bite.mkdir(exist_ok=True)
    (bite / "bite.html").write_text("<title>t</title>" + body)
    r = bites(home, "build", "t")
    assert r.returncode == 0, r.stderr
    return (bite / "index.html").read_text()


def test_tikz_beats_share_a_frame_and_hold_only_their_parts(home):
    page = built_page(home, r"""<section data-concept="T"><script type='text/tikz' id="x">
\begin{tikzpicture}[scale=1.3]
  \node[draw] (a) {A};
%% beat: One
  \draw[green] (0,0) -- (1,1);
%% beat: Two
  \begin{scope}[on background layer]\fill[red, fill opacity=0.5] (-3,-3) rectangle (4,4);\end{scope}
\end{tikzpicture}</script><figcaption data-beat="One">a</figcaption><figcaption data-beat="Two">b</figcaption></section>""")
    frames = re.findall(r"<div data-beat=.*?</svg></div>", page, re.S)
    assert len(frames) == 2
    boxes = [re.search(r"viewBox='([^']+)'", f).group(1) for f in frames]
    assert boxes[0] == boxes[1]
    assert "#f00" not in frames[0] and "#f00" in frames[1]
    assert "#0f0" in frames[0] and "#0f0" in frames[1]


def test_two_tikz_blocks_do_not_share_ids(home):
    block = r"<section data-concept='C%d'><script type='text/tikz'>\begin{tikzpicture}\node{%s};\end{tikzpicture}</script><figcaption data-beat='B'>c</figcaption></section>"
    page = built_page(home, block % (1, "abc") + block % (2, r"\textsf{abc}"))
    svgs = re.findall(r'<div class="stage bite-figure">(<svg.*?</svg>)', page, re.S)
    ids = [set(re.findall(r"""\bid=["']([^"']+)""", s)) for s in svgs]
    assert len(ids) == 2 and all(ids) and not ids[0] & ids[1]
    for s, own in zip(svgs, ids):
        assert set(re.findall(r"""(?:href=["']#|url\(#)([^"')]+)""", s)) <= own


# ---------------------------------------------------------------- each defect fails the build exactly

def line_of(bite: Path, text: str) -> int:
    return next(i for i, l in enumerate((bite / "bite.html").read_text().splitlines(), 1) if text in l)


@pytest.mark.parametrize("name, find, replace, expect", [
    ("softmax", 'data-beat="Normalize"', 'data-beat="Normalise"', "do not match captions"),
    ("softmax", "⟦exp:np.exp(s)⟧", "⟦np.exp(s)⟧", "a mark is ⟦name:text⟧"),
    ("softmax", "const total =", "const total = undefinedThing +", "undefinedThing"),
    ("softmax", "$e^{s_i}$", "$e^{s_i$", "unrendered math"),
    ("softmax", "<title>Softmax turns scores into probabilities</title>", "", "needs a <title>"),
    ("residual", r"\draw[->] (ln1) -- (attn);", r"\drawx[->] (ln1) -- (attn);", "TikZ: Undefined control sequence"),
    ("sigmoid", "s = 1 / (1 + np.exp(-x))", "s = 1 / (1 + np.exq(-x))", "mpl: AttributeError"),
    ("rotation", "beat('Rotate'", "beat('Spin'", "do not match captions"),
    ("softmax", "⟦exp:np.exp(s)⟧", "⟦exp:np.exp(s)", "an unclosed or nested"),
    ("softmax", "bite.hl(code, 'sum')", "bite.hl(code, 'nope')", "bite.hl found nothing"),
    ("softmax", "const svg = d3.select(stage);", "const svg = d3.select(stage); svg.append('text').text('$x^2$');", "unrendered math"),
    ("softmax", "The four bars now add to exactly 1.", "The four bars now add to exactly 1. " * 12, "too long for its box"),
    ("softmax", "<pre data-lang=", "<img src='https://example.com/a.png'><pre data-lang=", "must be standalone"),
    ("softmax", '<pre data-lang="python">', '<pre data-lang = "python">', "did not recognize this block"),
    ("sigmoid", "s = 1 / (1 + np.exp(-x))", "s = 1 / (1 + np.exp(-x)", "mpl: SyntaxError"),
    ("sigmoid", 'label=r"$\\sigma(x)$"', 'label="\U00013000"', "mpl: UserWarning"),
])
def test_defect_fails_build(home, name, find, replace, expect):
    bite = copy(home, name)
    src = bite / "bite.html"
    line = line_of(bite, find)
    assert find in src.read_text()
    src.write_text(src.read_text().replace(find, replace))
    r = bites(home, "build", name)
    assert r.returncode != 0
    assert expect in r.stderr, r.stderr
    if any(k in expect for k in ("TikZ", "mpl: A", "mpl: S", "mark", "nested")):
        assert f"bite.html:{line}:" in r.stderr, r.stderr


# ---------------------------------------------------------------- the built page behaves

@pytest.fixture
def softmax_page(home):
    copy(home, "softmax")
    assert bites(home, "build", "softmax").returncode == 0
    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto((home / "softmax.bite/index.html").as_uri())
        page.wait_for_function("bite.ready")
        yield page
        browser.close()


def shot(page) -> Image.Image:
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    return Image.open(io.BytesIO(page.screenshot())).convert("RGB")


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


def test_copy_gives_latex_source(softmax_page):
    copied = softmax_page.evaluate("""() => {
        const k = document.querySelector('figcaption.on .katex');
        const r = document.createRange(); r.selectNode(k);
        getSelection().removeAllRanges(); getSelection().addRange(r);
        const dt = new DataTransfer();
        k.dispatchEvent(new ClipboardEvent('copy', { clipboardData: dt, bubbles: true, cancelable: true }));
        return dt.getData('text/plain');
    }""")
    assert copied == r"$s = (2.0,\ 1.0,\ 0.1,\ -1.0)$"


def test_clicks_and_jump_list_reach_the_right_beat(softmax_page):
    page = softmax_page
    page.evaluate("bite.go(0)")
    page.click("figcaption.on", position={"x": 5, "y": 5})
    assert page.evaluate("location.hash") == "#softmax/exponentiate"
    page.click(".bite-title")
    page.click(".bite-jump-beat >> nth=2")
    assert page.evaluate("location.hash") == "#softmax/normalize"
    page.evaluate("location.hash = '#softmax/nope'")
    page.wait_for_selector(".bite-toast")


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


def test_code_marks_and_lines_are_addressable(softmax_page):
    page = softmax_page
    assert page.evaluate("bite.hl(document.querySelector('pre.code'), 'exp').map(e => e.textContent).join('')") == "np.exp(s)"
    assert page.evaluate("bite.hl(document.querySelector('pre.code'), '2-3').map(e => e.textContent)") == [
        "    e = np.exp(s)", "    return e / e.sum()"]


def test_a_failed_build_keeps_the_last_good_page(home):
    bite = copy(home, "softmax")
    assert bites(home, "build", "softmax").returncode == 0
    good = (bite / "index.html").read_text()
    src = bite / "bite.html"
    src.write_text(src.read_text().replace("const total =", "const total = nope +"))
    assert bites(home, "build", "softmax").returncode != 0
    assert (bite / "index.html").read_text() == good
    assert not (bite / ".index.html").exists()


def shots(home: Path, name="t"):
    return [Image.open(p).convert("RGB") for p in sorted((home / f"{name}.bite/.build/shots").glob("*.png"))]


def one(scene: str, beats="AB", stage='<svg class="stage" viewBox="0 0 640 400"></svg>') -> str:
    caps = "".join(f'<figcaption data-beat="{b}">c</figcaption>' for b in beats)
    return f'<section data-concept="C">{stage}{caps}<script>bite.scene(({{ section, stage, beat }}) => {{ {scene} }});</script></section>'


RECT = "const r = d3.select(stage).append('rect').attr('width', 640).attr('height', 400).attr('fill', 'blue').node();"


def test_a_set_at_the_start_of_a_beat_stays_in_that_beat(home):
    built_page(home, one(RECT + "beat('A', t => t.from(r, { opacity: 0 })); beat('B', t => t.set(r, { attr: { fill: 'red' } }).to(r, { opacity: 0.9 }));"))
    a, b = [s.getpixel((640, 300)) for s in shots(home)]
    assert a == (0, 0, 255) and b[0] > 200 and b[2] < 60


def test_an_onupdate_redraw_is_drawn_at_the_end_state(home):
    built_page(home, one("const c = d3.select(stage).append('circle').attr('r', 30).attr('cy', 200).attr('cx', 60); const p = { x: 60 };"
                         "beat('A'); beat('B', t => t.to(p, { x: 580, onUpdate: () => c.attr('cx', p.x) }));"))
    a, b = shots(home)
    assert ImageChops.difference(a.crop(STAGE), b.crop(STAGE)).getbbox()


def test_mpl_style_does_not_reach_other_svgs(home):
    mpl = "<section data-concept='M'><script type='text/mpl'>ax.plot([0, 1])</script><figcaption data-beat='B'>c</figcaption></section>"
    page = built_page(home, one("d3.select(stage).append('path').attr('stroke-linecap', 'round');", beats="") .replace("</section>", "<figcaption data-beat='A'>c</figcaption></section>").replace("});</script>", "beat('A'); });</script>") + mpl)
    with sync_playwright() as p:
        browser = p.webkit.launch()
        tab = browser.new_page()
        tab.goto((home / "t.bite/index.html").as_uri())
        tab.wait_for_function("bite.ready")
        assert tab.evaluate("getComputedStyle(document.querySelector('.stage path')).strokeLinecap") == "round"
        browser.close()


def test_svg_labels_are_placed_with_the_real_fonts_on_first_load(home):
    copy(home, "softmax")
    assert bites(home, "build", "softmax").returncode == 0
    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto((home / "softmax.bite/index.html").as_uri())
        page.wait_for_function("bite.ready")
        page.wait_for_timeout(500)
        layer, true = page.evaluate("[new DOMMatrix(document.querySelector('.bite-svg-layer').style.transform).a, document.querySelector('svg.stage').getScreenCTM().a]")
        browser.close()
    assert layer == pytest.approx(true, abs=1e-4)


@pytest.mark.parametrize("position", ["0", "'<'"])
def test_gsap_positions_are_relative_to_the_beat(home, position):
    built_page(home, one(RECT + f"beat('A', t => t.from(r, {{ opacity: 0 }})); beat('B', t => t.set(r, {{ attr: {{ fill: 'red' }} }}, {position}));"))
    a, b = [s.getpixel((640, 300)) for s in shots(home)]
    assert a == (0, 0, 255) and b == (255, 0, 0)


def test_a_later_mpl_frame_replaces_the_earlier_one(home):
    built_page(home, "<section data-concept='M'><script type='text/mpl'>\nax.axis('off')\nwith beat('A'): ax.plot([0, 1], color='#ff0000', lw=9)\n"
                     "ax.clear(); ax.axis('off')\nwith beat('B'): ax.plot([1, 0], color='#0000ff', lw=9)\n</script>"
                     "<figcaption data-beat='A'>a</figcaption><figcaption data-beat='B'>b</figcaption></section>")
    a, b = [set(s.getdata()) for s in shots(home)]
    assert (255, 0, 0) in a and (255, 0, 0) not in b and (0, 0, 255) in b


def test_p5_pointer_is_in_canvas_pixels_at_any_window_size(home):
    built_page(home, one("window.sketch = new p5(s => { s.setup = () => s.createCanvas(stage.clientWidth, stage.clientHeight); }, stage); beat('A'); beat('B');",
                         stage='<div class="stage"></div>'))
    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(viewport={"width": 640, "height": 400})
        page.goto((home / "t.bite/index.html").as_uri())
        page.wait_for_function("bite.ready")
        page.wait_for_timeout(200)
        x, y = page.evaluate("(() => { const r = document.querySelector('canvas').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] })()")
        page.mouse.move(x, y)
        page.wait_for_timeout(100)
        got, want = page.evaluate("[sketch.mouseX, sketch.width / 2]")
        browser.close()
    assert got == pytest.approx(want, abs=2)


CAP = "<figcaption data-beat='x'>a</figcaption>"
TIKZ = "<script type='text/tikz'>\n\\begin{tikzpicture}\n%s\n\\end{tikzpicture}\n%s</script>"


@pytest.mark.parametrize("body, expect", [
    (one("beat('A', t => t.to('.stage', { opacity: 0.9 })); beat('B', t => t.to('.stage', { opacity: 0.5 }, '-=0.5'));"), "starts before the beat"),
    ("<section data-concept='A'>" + CAP + "\n<script>\nbite.scene(() => {\n  foo.bar();\n});\n</script></section>", "bite.html:4: Can't find variable: foo"),
    ("<section data-concept='A'>" + CAP + CAP + "</section>", "share the link name"),
    ("<section data-concept='A'><figcaption data-beat='x'>$$" + "a + " * 80 + "b$$</figcaption></section>", "too long for its box"),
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
    (one("bite.tex(d3.select(stage).append('g').node(), 'x', 0, 0); beat('A'); beat('B');"), "takes the <svg> itself"),
    ("<section data-concept='A'><script type='text/tikz'>\n\\begin{tikzpicture}\n\\node{a};\n\\end{tikzpicture}\n</script><figcaption data-beat='x'>a</figcaption></section>\n<script>\nlet y = 1;\nfoo( }\n</script>", "bite.html:8: Unexpected token"),
])
def test_bad_page_fails_build(home, body, expect):
    bite = home / "t.bite"
    bite.mkdir()
    (bite / "bite.html").write_text("<title>t</title>" + body)
    Image.new("RGB", (8, 8)).save(bite / "pic.png")
    r = bites(home, "build", "t")
    assert r.returncode != 0 and expect in r.stderr, r.stderr


def test_print_in_mpl_is_harmless(home):
    bite = copy(home, "sigmoid")
    src = bite / "bite.html"
    src.write_text(src.read_text().replace("x = np.linspace(-6, 6, 400)", "x = np.linspace(-6, 6, 400); print('hi')"))
    assert bites(home, "build", "sigmoid").returncode == 0


def test_ls_matches_all_words_and_open_needs_a_built_bite(home):
    copy(home, "softmax")
    assert bites(home, "build", "softmax").returncode == 0
    assert "softmax" in bites(home, "ls", "softmax", "attention").stdout
    assert bites(home, "ls", "softmax", "zebra").stdout == ""
    r = bites(home, "open", "bite://missing#a/b")
    assert r.returncode != 0 and "does not exist" in r.stderr


def test_page_scales_as_a_whole(softmax_page):
    page = softmax_page
    page.set_viewport_size({"width": 640, "height": 400})
    page.wait_for_timeout(200)
    box = page.evaluate("(() => { const r = document.body.getBoundingClientRect(); return [r.x, r.y, r.width, r.height] })()")
    assert box == [0, 0, 640, 400]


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
        copy(home / "bites", name)
        assert bites(home / "bites", "build", name).returncode == 0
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


def test_a_link_that_launches_the_app_wins_over_the_restored_session(app):
    home, launch, quit_app, send, session = app
    for name in ("softmax", "descent"):
        copy(home / "bites", name)
        assert bites(home / "bites", "build", name).returncode == 0
    file = home / "Library/Application Support/Bites/session.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps(["bite://descent#descent/step", "bite://softmax#softmax/scores"]))
    launch("bite://softmax#softmax/normalize")
    links = ["bite://descent#descent/step", "bite://softmax#softmax/normalize"]
    assert session(links) == links
