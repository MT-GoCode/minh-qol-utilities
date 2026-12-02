// The bite runtime: concepts, beats, navigation and the small helpers a bite calls.
(() => {
  const scenes = new Map();
  const slug = s => s.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const fail = msg => { throw new Error(`bite: ${msg}`); };
  const el = (tag, cls, text = '') => Object.assign(document.createElement(tag), { className: cls, textContent: text });
  const root = document.documentElement;

  const bite = window.bite = { ready: false, error: null, beats: [] };

  // Day or night where the page was built, unless ?mode= says otherwise.
  const query = new URLSearchParams(location.search), asked = query.get('mode');
  const dark = asked ? asked === 'dark' : SunCalc.getPosition(new Date(), ...root.dataset.sun.split(',').map(Number)).altitude < 0;
  root.classList.toggle('dark', dark);
  // Text keeps one size against the short side of the window, and the page fills the rest.
  const portrait = innerWidth < innerHeight, SHORT = portrait ? 450 : 800;
  root.classList.toggle('portrait', portrait);
  // A reload recolors and resizes everything, canvases included. 'still' lands on the end state of the beat.
  const address = changes => {
    const q = new URLSearchParams(query);
    q.delete('still');
    Object.entries(changes).forEach(([k, v]) => q.set(k, v));
    return location.pathname + (String(q) && `?${q}`);
  };
  const reload = changes => location.replace(address({ ...changes, still: '' }) + location.hash);
  const switchMode = () => reload({ mode: dark ? 'light' : 'dark' });

  const listed = name => getComputedStyle(root).getPropertyValue(`--${name}`).trim();
  bite.color = name => listed(name) || fail(`no color named "${name}"`);

  const showError = msg => {
    if (bite.error) return;
    bite.error = String(msg);
    document.body.prepend(el('div', 'bite-error', bite.error));
  };
  window.addEventListener('error', e => showError(e.message));

  bite.scene = fn => {
    const section = document.currentScript?.closest('section');
    if (!section) fail('bite.scene must run from a <script> inside a <section>');
    if (scenes.has(section)) fail(`concept "${section.dataset.concept}" has two bite.scene calls`);
    scenes.set(section, fn);
  };

  // \textcolor{name}{...} takes a name from the color list.
  const TEX = {
    throwOnError: true,
    macros: {
      '\\textcolor': '\\htmlStyle{color: var(--#1)}{#2}',
      // KaTeX's own would take a list name as a css color and drop it.
      ...Object.fromEntries(['\\color', '\\colorbox', '\\fcolorbox'].map(c => [c, '\\useTextcolor'])),
    },
    trust: c => c.command === '\\htmlStyle' || fail(`LaTeX ${c.command} is not allowed`),
    strict: code => (code === 'htmlExtension' ? 'ignore' : 'warn'),
  };
  const renderTex = (src, display) => {
    const span = el('span', 'bite-tex');
    katex.render(src, span, { ...TEX, displayMode: display });
    checkColors(span);
    return span;
  };
  bite.texEl = (src, { display = false } = {}) => renderTex(src, display);

  // Math for an <svg> lives in an HTML layer that follows the svg on every frame, so (x, y) and font size are
  // SVG user units, whatever moves, zooms or hides the svg. A <foreignObject> cannot do this: WebKit paints
  // its content without the viewBox scale.
  const layers = new Map();
  function svgLayer(svg) {
    if (!layers.has(svg)) {
      layers.set(svg, el('div', 'bite-svg-layer'));
      svg.closest('section').append(layers.get(svg));
      place(svg);
    }
    return layers.get(svg);
  }
  function place(svg) {
    const host = svg.closest('section'), m = svg.getScreenCTM(), h = host.getBoundingClientRect(), k = h.width / host.offsetWidth;
    let opacity = 1;
    for (let n = svg; n !== host; n = n.parentElement) opacity *= getComputedStyle(n).opacity;
    Object.assign(layers.get(svg).style, {
      opacity, visibility: getComputedStyle(svg).visibility,
      transform: `matrix(${[m.a, m.b, m.c, m.d, m.e - h.left, m.f - h.top].map(v => v / k)})`,
    });
  }

  // A label centered on (x, y): SVG user units for an <svg> parent, CSS pixels for any other element.
  bite.tex = (parent, src, x, y, { size = 20, display = false } = {}) => {
    if (parent instanceof SVGElement && !(parent instanceof SVGSVGElement)) fail('bite.tex takes the <svg> itself, not an element inside it');
    if (/^(canvas|img|input)$/i.test(parent.tagName)) fail(`bite.tex cannot put a label in a <${parent.tagName.toLowerCase()}>. Put it in the stage`);
    const layer = parent instanceof SVGElement ? svgLayer(parent) : parent;
    if (getComputedStyle(layer).position === 'static') layer.style.position = 'relative';
    const tag = el('div', 'bite-tex-abs');
    Object.assign(tag.style, { left: `${x}px`, top: `${y}px`, fontSize: `${size}px` });
    tag.append(renderTex(src, display));
    layer.append(tag);
    gsap.set(tag, { xPercent: -50, yPercent: -50 });  // not in CSS: GSAP would turn it into pixels and drop it on a move
    return tag;
  };

  // '3-5' or '4' selects code lines; any other string selects the marked region with that name.
  bite.hl = (code, sel) => {
    const m = /^(\d+)(?:-(\d+))?$/.exec(sel);
    const found = m
      ? [...code.querySelectorAll('.line')].slice(+m[1] - 1, +(m[2] || m[1]))
      : [...code.querySelectorAll(`.mark[data-mark="${sel}"]`)];
    if (!found.length || (m && found.length !== (m[2] || m[1]) - m[1] + 1)) fail(`bite.hl found nothing for "${sel}"`);
    return found;
  };

  bite.toast = msg => {
    const t = el('div', 'bite-toast', msg);
    document.body.append(t);
    setTimeout(() => t.remove(), 1500);
  };

  const concepts = [];
  // A gap between beats: without it a beat's end is the next label's time, and a t.set() there shows early.
  const GAP = 0.01;

  function layout(section) {
    const name = section.dataset.concept || fail('every <section> needs data-concept="Name"');
    const captions = [...section.querySelectorAll(':scope > figcaption')];
    if (!captions.length) fail(`concept "${name}" has no <figcaption data-beat="...">`);
    captions.forEach(c => c.dataset.beat || fail(`a caption in "${name}" has no data-beat`));
    if ([name, ...captions.map(c => c.dataset.beat)].some(n => n.includes('$'))) fail(`a concept or beat name in "${name}" holds math, and names are plain text`);
    const area = el('div', 'bite-stage-area');
    const capBox = el('div', 'bite-captions');
    [...section.children].forEach(c => {
      if (c.tagName === 'FIGCAPTION') capBox.append(c);
      else if (c.tagName !== 'SCRIPT') area.append(c);
    });
    section.append(area, capBox);
    const [frames, extra] = section.querySelectorAll('.bite-frames');
    if (extra) fail(`concept "${name}" has two blocks with beats`);
    if (frames && scenes.has(section)) fail(`concept "${name}" has both beat frames and a bite.scene`);
    return { name, section, captions, beatNames: captions.map(c => c.dataset.beat), frames, tl: null };
  }

  const placeLabels = () => layers.forEach((_, svg) => { if (svg.closest('section.on')) place(svg); });
  gsap.ticker.add(placeLabels);

  const stageSize = c => [...c.section.querySelectorAll('.stage')].map(s => `${getComputedStyle(s).width} ${getComputedStyle(s).height}`).join();

  function buildTimeline(c) {
    const tl = gsap.timeline({ paused: true });
    const names = [];
    const mark = name => {
      if (names.length) tl.to({}, { duration: GAP });
      names.push(name);
      tl.addLabel(name);
    };
    if (scenes.has(c.section)) {
      Math.random.seed(concepts.indexOf(c) + 1);  // the same numbers whichever way the reader arrives
      scenes.get(c.section)({
        section: c.section, stage: c.section.querySelector('.stage:not(.bite-figure)'), portrait,
        // Each beat gets its own timeline, so GSAP positions ('<', 0) are relative to the beat.
        beat: (name, add) => {
          mark(name);
          if (!add) return;
          const t = gsap.timeline();
          add(t);
          if (t.getChildren(false).some(c => c.startTime() < 0)) fail(`beat "${name}" has a tween that starts before the beat`);
          if (t.getChildren().some(c => c.repeat() === -1)) fail(`beat "${name}" never ends: use data-loop on its caption, not repeat: -1`);
          tl.add(t);
        },
      });
    } else if (c.frames) {
      const frames = [...c.frames.children];
      gsap.set(frames, { autoAlpha: 0 });
      frames.forEach((f, k) => {
        mark(f.dataset.beat);
        tl.set(f, { autoAlpha: 1 });
        if (k) tl.set(frames[k - 1], { autoAlpha: 0 });
      });
    } else {
      c.beatNames.forEach(mark);
    }
    if (JSON.stringify(names) !== JSON.stringify(c.beatNames)) {
      fail(`concept "${c.name}": animation beats [${names.join(', ')}] do not match captions [${c.beatNames.join(', ')}]`);
    }
    if (c.section.querySelector('svg canvas')) fail(`concept "${c.name}": a canvas is inside an <svg>, which shows none. Use <div class="stage">`);
    checkMath(c.section);
    c.size = stageSize(c);
    c.tl = tl;
  }

  // The build opens the page at the sizes it vouches for. In any other window what is too big scrolls.
  const checking = query.has('check');
  function checkFit(b, c) {
    if (b.caption.offsetHeight > b.caption.parentElement.clientHeight || b.caption.scrollWidth > b.caption.clientWidth) fail(`the caption of "${b.name}" is too long for its box`);
    for (const pre of c.section.querySelectorAll('pre.code')) {
      if (pre.scrollHeight > pre.clientHeight || pre.scrollWidth > pre.clientWidth) fail(`a code block in "${c.name}" is too big for the stage`);
    }
  }

  let cur = -1, shown = null, playing = null, title, jump;

  function go(i, { instant = false } = {}) {
    i = Math.max(0, Math.min(bite.beats.length - 1, i));
    const b = bite.beats[i], c = b.concept;
    concepts.forEach(x => x.section.classList.toggle('on', x === c));
    c.captions.forEach(x => x.classList.toggle('on', x === b.caption));
    if (!c.tl) buildTimeline(c);
    if (checking) checkFit(b, c);
    const next = bite.beats[i + 1];
    const start = c.tl.labels[b.name];
    const end = next && next.concept === c ? c.tl.labels[next.name] - GAP / 2 : c.tl.duration();
    const loop = b.caption.hasAttribute('data-loop');
    if (loop && end - start < GAP) fail(`beat "${b.name}" loops and nothing in it moves`);
    if (playing) playing.kill();
    // false: run callbacks too, so an onUpdate redraw sees every seek.
    c.tl.pause().seek(start, false);
    if (instant) {
      c.tl.seek(end, false);
      placeLabels();
      if (checking && stageSize(c) !== c.size) fail(`in "${b.name}" the stage changes size, and labels and canvases do not. Hide things with opacity, not display`);
    } else {
      playing = c.tl.tweenFromTo(start, end, { repeat: loop ? -1 : 0 });
    }
    cur = i;
    title.replaceChildren(el('span', '', `${c.name} · ${b.name}`), el('span', '', `${i + 1}/${bite.beats.length}`));
    if (shown === b.id) return;  // WebKit allows 100 replaceState calls per 10 s
    shown = b.id;
    history.replaceState(null, '', `${address({})}#${b.id}`);
    window.webkit?.messageHandlers.bite?.postMessage(b.id);
  }
  bite.go = go;

  function makeBar() {
    const nav = el('nav', 'bite-bar');
    const btn = (cls, text, on) => { const b = el('button', cls, text); b.addEventListener('click', on); nav.append(b); return b; };
    btn('bite-prev', '‹', () => go(cur - 1));
    title = btn('bite-title', '', () => toggleJump());
    btn('bite-next', '›', () => go(cur + 1));
    btn('bite-replay', '↻', () => go(cur));
    const native = window.webkit?.messageHandlers.copy;  // the app copies a bite:// link
    if (native || navigator.clipboard) {
      btn('bite-link', 'link', async () => {
        if (native) return native.postMessage('');
        await navigator.clipboard.writeText(location.origin + location.pathname + location.hash);
        bite.toast('Link copied');
      });
    }
    btn('bite-moon', '☾', switchMode);
    document.body.append(nav);
    jump = el('div', 'bite-jump');
    concepts.forEach(c => {
      jump.append(el('div', 'bite-jump-concept', c.name));
      bite.beats.filter(b => b.concept === c).forEach(b => {
        const item = el('button', 'bite-jump-beat', b.name);
        item.addEventListener('click', () => { toggleJump(false); go(b.index); });
        jump.append(item);
      });
    });
    document.body.append(jump);
  }
  const toggleJump = (show = !jump.classList.contains('on')) => jump.classList.toggle('on', show);

  function onKey(e) {
    if (e.repeat || e.metaKey || e.ctrlKey || e.altKey || e.target.closest('input, textarea, select, [contenteditable]')) return;
    const act = {
      ArrowRight: () => go(cur + 1), ArrowDown: () => go(cur + 1), ' ': () => go(cur + 1), PageDown: () => go(cur + 1),
      ArrowLeft: () => go(cur - 1), ArrowUp: () => go(cur - 1), PageUp: () => go(cur - 1),
      r: () => go(cur), g: () => toggleJump(), d: switchMode, Escape: () => toggleJump(false),
      Home: () => go(0), End: () => go(bite.beats.length - 1),
    }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (act) { e.preventDefault(); act(); }
  }

  // A quick drag of one finger turns the page. A long press still selects text, and an element that handles
  // its own drags (touch-action none, as OrbitControls sets it) keeps them.
  let touch = null;
  const ownDrag = n => n.closest('input, select, textarea, .bite-jump, .bite-site') ||
    (function up(e) { return e && (getComputedStyle(e).touchAction === 'none' || up(e.parentElement)); })(n);
  function onTouchStart(e) {
    const t = e.touches[0];
    touch = e.touches.length === 1 && !ownDrag(e.target) ? { x: t.clientX, y: t.clientY, time: e.timeStamp } : null;
  }
  function onTouchEnd(e) {
    if (!touch || !getSelection().isCollapsed || e.timeStamp - touch.time > 600) return;  // a long press starts a selection at about 500 ms
    const dx = e.changedTouches[0].clientX - touch.x, dy = e.changedTouches[0].clientY - touch.y;
    const move = Math.abs(dx) > Math.abs(dy) ? dx : dy;
    if (Math.abs(move) > 40) go(cur + (move < 0 ? 1 : -1));  // 40 px: well past the few pixels a tap moves
  }

  // auto-render skips SVG text and leaves unbalanced math as plain text, so any delimiter left is a defect.
  function checkMath(root) {
    const prose = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: n => n.parentElement.closest('pre, code, script, style, .katex') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
    });
    for (let n; (n = prose.nextNode());) {
      if (/\$|\\[([]/.test(n.data)) fail(`unrendered math near "${n.data.trim().slice(0, 60)}" (in an svg, use bite.tex)`);
    }
  }

  function checkColors(root) {
    root.querySelectorAll('.katex [style*="var(--"]').forEach(n => bite.color(/var\(--([^)]*)\)/.exec(n.getAttribute('style'))[1]));
  }

  function fit() {
    const k = Math.min(innerWidth, innerHeight) / SHORT;
    Object.assign(document.body.style, { width: `${innerWidth / k}px`, height: `${innerHeight / k}px`, transform: `scale(${k})` });
  }
  const loaded = `${innerWidth} ${innerHeight}`;
  let settle;
  function onResize() {
    fit();
    clearTimeout(settle);
    settle = setTimeout(() => {
      if (`${innerWidth} ${innerHeight}` !== loaded && document.activeElement.type !== 'search') reload({});
    }, 250);  // after the last of a window drag's events
  }

  async function init() {
    fit();
    window.addEventListener('resize', onResize);
    document.querySelectorAll('[data-for]').forEach(n => {
      if (!['landscape', 'portrait'].includes(n.dataset.for)) fail(`data-for="${n.dataset.for}" is not landscape or portrait`);
      if ((n.dataset.for === 'portrait') !== portrait) n.remove();
    });
    const raw = document.querySelector('script[type^="text/"]:not([type="text/javascript"]), pre[data-lang]:not(.code)');
    if (raw) fail(`the build did not recognize this block: ${raw.outerHTML.slice(0, 80)}`);
    renderMathInElement(document.body, {
      delimiters: [{ left: '$$', right: '$$', display: true }, { left: '$', right: '$', display: false }],
      ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code', 'option', 'svg'],
      ...TEX,
      errorCallback: (msg, err) => { throw err; },
    });
    checkMath(document.body);
    checkColors(document.body);
    // A mark named like a color takes that color. A hex with alpha, because GSAP cannot tween color-mix().
    document.querySelectorAll('pre.code .mark').forEach(m => {
      m.style.backgroundColor = `${listed(m.dataset.mark) || bite.color('ink')}33`;
    });
    const sections = [...document.querySelectorAll('body > section')];
    if (!sections.length) fail('a bite needs at least one <section data-concept="...">');
    if (document.querySelectorAll('section').length !== sections.length) fail('a <section> is inside another element (a missing </section>?)');
    if (document.querySelectorAll('figcaption').length !== document.querySelectorAll('body > section > figcaption').length) fail('a <figcaption> is not a direct child of a <section>');
    sections.forEach(s => concepts.push(layout(s)));
    concepts.forEach(c => c.captions.forEach((caption, k) => {
      bite.beats.push({ concept: c, name: c.beatNames[k], caption, index: bite.beats.length, id: `${slug(c.name)}/${slug(c.beatNames[k])}` });
    }));
    const ids = bite.beats.map(b => b.id);
    const dup = ids.find((id, k) => ids.indexOf(id) !== k);
    if (dup) fail(`two beats share the link name "${dup}"`);
    makeBar();
    document.addEventListener('keydown', onKey);
    document.addEventListener('touchstart', onTouchStart, { passive: true });
    document.addEventListener('touchend', onTouchEnd, { passive: true });
    document.querySelectorAll('.bite-captions').forEach(box => box.addEventListener('click', () => {
      if (getSelection().isCollapsed) go(cur + 1);
    }));
    const fromHash = () => {
      const id = decodeURIComponent(location.hash.slice(1)), i = ids.indexOf(id);
      if (id && i < 0) bite.toast(`This bite has no beat "${id}"`);
      return Math.max(0, i);
    };
    window.addEventListener('hashchange', () => go(fromHash()));
    await Promise.all([...document.fonts].map(f => f.load()));  // layout is measured before text is first shown
    // A reloaded page lands on the end state, and a loop keeps looping.
    const first = fromHash();
    go(first, { instant: query.has('still') && !bite.beats[first].caption.hasAttribute('data-loop') });
    bite.ready = true;
  }

  // Library defaults that one of the modes hides.
  const create = p5.prototype.createCanvas;
  p5.prototype.createCanvas = function (...args) {
    const canvas = create.apply(this, args);
    this.stroke(bite.color('ink'));
    this.fill(bite.color('ink'));
    this._renderer._strokeSet = false;  // p5 outlines text once a stroke is set
    this.frameRate(1000);  // p5 skips a frame that comes early and then shows the beat before
    this.frameRate = () => this;
    this.randomSeed(0);
    this.noiseSeed(0);
    return canvas;
  };
  THREE.WebGLRenderer = class extends THREE.WebGLRenderer {
    constructor(options) { super({ antialias: true, alpha: true, ...options }); }
  };
  THREE.GridHelper = class extends THREE.GridHelper {
    constructor(size, divisions, center = bite.color('grid'), lines = center) { super(size, divisions, center, lines); }
  };
  THREE.ArrowHelper = class extends THREE.ArrowHelper {
    constructor(dir, origin, length, color = bite.color('ink'), ...head) { super(dir, origin, length, color, ...head); }
  };

  // p5 measures the pointer in screen pixels, and the page is scaled.
  const pointer = p5.prototype._updateNextMouseCoords;
  p5.prototype._updateNextMouseCoords = function (e) {
    pointer.call(this, e);
    const k = document.body.getBoundingClientRect().width / document.body.offsetWidth;
    this._setProperty('mouseX', this.mouseX / k);
    this._setProperty('mouseY', this.mouseY / k);
  };

  // 'load', because before it p5 puts off a sketch's setup.
  window.addEventListener('load', () => init().catch(e => {
    showError(e.message);
    reportError(e);
  }));
})();
