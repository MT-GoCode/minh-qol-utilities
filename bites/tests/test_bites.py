import io
import json
import re
import shutil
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
    return subprocess.run([CLI, *args], capture_output=True, text=True, env={"BITES_HOME": str(home), "HOME": str(Path.home()), "PATH": "/usr/bin:/bin"})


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

@pytest.mark.parametrize("name", BEATS)
def test_example_builds_and_checks(home, name):
    bite = copy(home, name)
    r = bites(home, "build", name)
    assert r.returncode == 0, r.stderr
    meta = json.loads((bite / ".build/meta.json").read_text())
    assert meta["beats"] == BEATS[name]
    assert len(list((bite / ".build").glob("shot-*.png"))) == len(BEATS[name])
    grids = [Path(l.removeprefix("grid: ")) for l in r.stdout.splitlines() if l.startswith("grid: ")]
    assert len(grids) == 1 and grids[0].exists()
    assert f"bite://{name}" in r.stdout


def test_cache_recompiles_only_changed_blocks(home):
    bite = copy(home, "residual")
    assert "1 blocks compiled, 0 cached" in bites(home, "build", "residual").stdout
    src = bite / "bite.html"
    src.write_text(src.read_text().replace("Attention reads a normalized copy of it.", "Attention reads a normalized copy."))
    assert "0 blocks compiled, 1 cached" in bites(home, "build", "residual").stdout
    src.write_text(src.read_text().replace("{Attention}", "{Self-attention}"))
    assert "1 blocks compiled, 0 cached" in bites(home, "build", "residual").stdout
    assert len(list((bite / ".build/cache").glob("*.json"))) == 1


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
    if "TikZ" in expect or "mpl" in expect or "mark" in expect:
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


def test_code_marks_and_lines_are_addressable(softmax_page):
    page = softmax_page
    assert page.evaluate("bite.hl(document.querySelector('pre.code'), 'exp').map(e => e.textContent).join('')") == "np.exp(s)"
    assert page.evaluate("bite.hl(document.querySelector('pre.code'), '2-3').map(e => e.textContent)") == [
        "    e = np.exp(s)", "    return e / e.sum()"]


# ---------------------------------------------------------------- Bites.app

@pytest.mark.skipif(not (Path.home() / "Applications/Bites.app").exists(), reason="Bites.app is not installed")
def test_open_twice_gives_one_tab():
    real = Path.home() / "bites"
    slug = f"zz-test-{time.time_ns()}"
    bite = Path(shutil.copytree(EXAMPLES / "sigmoid.bite", real / f"{slug}.bite"))
    session = Path.home() / "Library/Application Support/Bites/session.json"
    try:
        assert bites(real, "build", slug).returncode == 0
        for target in (slug, f"bite://{slug}#sigmoid/derivative"):
            assert bites(real, "open", target).returncode == 0
        link = f"bite://{slug}#sigmoid/derivative"
        links, deadline = [], time.time() + 10
        while time.time() < deadline and link not in links:
            time.sleep(0.2)
            links = json.loads(session.read_text()) if session.exists() else []
        assert link in links
        assert sum(l.startswith(f"bite://{slug}") for l in links) == 1
    finally:
        shutil.rmtree(bite)
