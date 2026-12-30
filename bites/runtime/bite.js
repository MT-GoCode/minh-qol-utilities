// The bite runtime: concepts, beats, navigation and the small helpers a bite calls.
(() => {
  Math.random.seed(0);  // the libraries drew numbers while they loaded
  const scenes = new Map();
  const slug = s => s.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const fail = msg => { throw new Error(`bite: ${msg}`); };
  // Every element the runtime makes for its own controls (the bar, panels, marks, editors, toasts) has the class
  // bite-ui, which copy leaves out.
  const el = (tag, cls, text = '') => Object.assign(document.createElement(tag), { className: cls, textContent: text });
  const root = document.documentElement;

  const bite = window.bite = { ready: false, error: null, beats: [] };
  // What holds the page sets this before the page runs: Bites.app, or the card in a chat (card.html). It keeps the
  // reader's questions and edits.
  const app = window.biteApp;
  // Only the card sets this: {beat, still, captions, say}. A page in a card has no address, so the card keeps its place.
  const chat = app?.chat;

  const query = new URLSearchParams(location.search);
  // Text keeps one size against the short side of the window, and the page fills the rest.
  const portrait = innerWidth < innerHeight, SHORT = portrait ? 450 : 800;
  root.classList.toggle('portrait', portrait);
  // A reload resizes everything, canvases included. 'still' lands on the end state of the beat.
  const address = changes => {
    const q = new URLSearchParams(query);
    q.delete('still');
    Object.entries(changes).forEach(([k, v]) => q.set(k, v));
    return location.pathname + (String(q) && `?${q}`);
  };
  const reload = changes => (chat ? app.post('reload') : location.replace(address({ ...changes, still: '' }) + location.hash));

  const listed = name => getComputedStyle(root).getPropertyValue(`--${name}`).trim();
  bite.color = name => listed(name) || fail(`no color named "${name}"`);

  const showError = msg => {
    if (bite.error) return;
    bite.error = String(msg);
    document.body.prepend(el('div', 'bite-error bite-ui', bite.error));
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
  const MATH = {
    delimiters: [{ left: '$$', right: '$$', display: true }, { left: '$', right: '$', display: false }],
    ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code', 'option', 'svg'],
    ...TEX,
    errorCallback: (msg, err) => { throw err; },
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
  // The WebKit in Bites.app leaves the page's own scale out of getScreenCTM's a to d, and not out of e and f. fit()
  // measures what is missing: 1 in a browser that has it.
  let unseen = 1;
  function screenCTM(svg) {
    const m = svg.getScreenCTM();
    return new DOMMatrix([m.a * unseen, m.b * unseen, m.c * unseen, m.d * unseen, m.e, m.f]);
  }
  function svgLayer(svg) {
    if (!layers.has(svg)) {
      layers.set(svg, el('div', 'bite-svg-layer'));
      svg.closest('section').append(layers.get(svg));
      place(svg);
    }
    return layers.get(svg);
  }
  function place(svg) {
    const host = svg.closest('section'), m = screenCTM(svg), h = host.getBoundingClientRect(), k = h.width / host.offsetWidth;
    let opacity = 1;
    for (let n = svg; n !== host; n = n.parentElement) opacity *= getComputedStyle(n).opacity;
    Object.assign(layers.get(svg).style, {
      opacity, visibility: getComputedStyle(svg).visibility,
      // The layer scrolls with the section's content, and the svg's screen position already moved by the scroll.
      transform: `matrix(${[m.a, m.b, m.c, m.d, (m.e - h.left) / k + host.scrollLeft, (m.f - h.top) / k + host.scrollTop].map((v, i) => (i < 4 ? v / k : v))})`,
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

  // Copy gives each formula as its LaTeX source, $...$ or $$...$$, in the text and in the HTML, so an app that pastes
  // HTML (Notes, Slack, Docs) gets the source too. A selection that starts or ends inside a formula takes all of it.
  document.addEventListener('copy', e => {
    const sel = getSelection();
    if (sel.isCollapsed || e.target.closest?.('textarea, input')) return;
    const range = sel.getRangeAt(0), math = n => { const e = n.nodeType === 1 ? n : n.parentElement; return e.closest('.katex-display') ?? e.closest('.katex'); };
    if (math(range.startContainer)) range.setStartBefore(math(range.startContainer));
    if (math(range.endContainer)) range.setEndAfter(math(range.endContainer));
    const copied = el('div');
    copied.append(range.cloneContents());
    copied.querySelectorAll('.katex-display, .katex').forEach(k => {
      const tex = k.querySelector('annotation').textContent;
      k.replaceWith(k.classList.contains('katex-display') ? `$$${tex}$$` : `$${tex}$`);
    });
    // innerText needs the copy laid out: it keeps line breaks and leaves out hidden text (other beats' captions).
    copied.style.cssText = 'position: fixed; left: -99999px; top: 0';
    document.body.append(copied);
    // Only what the reader sees is copied. Laid out off screen, the copy keeps the rules that hide other beats' captions,
    // the panels and the other mode's figures, but not those on body > section, so other concepts go by their mark.
    copied.querySelectorAll('section:not(.on), .bite-ui').forEach(n => n.remove());
    [...copied.querySelectorAll('*')].filter(n => !n.checkVisibility({ visibilityProperty: true, opacityProperty: true })).forEach(n => n.remove());
    copied.querySelectorAll('[data-source]').forEach(n => { n.removeAttribute('data-source'); n.removeAttribute('data-src'); });
    e.clipboardData.setData('text/plain', copied.innerText);
    e.clipboardData.setData('text/html', copied.innerHTML);
    copied.remove();
    e.preventDefault();
  });

  // A toast stays as long as it takes to read: 60 ms a character (about 200 words a minute), at least 1.5 s.
  bite.toast = msg => {
    document.querySelector('.bite-toast')?.remove();
    const t = el('div', 'bite-toast bite-ui', msg);
    document.body.append(t);
    setTimeout(() => t.remove(), Math.max(1500, msg.length * 60));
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

  // A caption takes the room its text needs. In landscape the caption box is at most half the section, a caption of
  // more than 4 lines (32.55 px each at the base size) flows into two columns, and one that still does not fit gets a
  // smaller font, to a quarter pixel. In portrait the section scrolls instead. Runs once per concept, when it is first
  // shown, before its scene measures the stage. The build refuses a caption that needs a font under SMALLEST on the
  // screen, macOS's small system font size (NSFont.smallSystemFontSize), because no one reads it.
  const LINES = 4, SMALLEST = 11;
  function fitCaptions(c) {
    if (portrait) return;
    const box = c.section.querySelector('.bite-captions'), room = c.section.clientHeight / 2;
    box.style.maxHeight = `${room}px`;
    c.room = room;
    const fits = f => f.offsetHeight <= room && [f, ...f.querySelectorAll('.katex-display')].every(n => n.scrollWidth <= n.clientWidth);
    for (const f of c.captions) {
      if (f.offsetHeight > LINES * parseFloat(getComputedStyle(f).lineHeight) + 1) f.classList.add('two');
      if (fits(f)) continue;
      let lo = 0, hi = parseFloat(getComputedStyle(f).fontSize);
      while (hi - lo > 0.25) {
        f.style.fontSize = `${(lo + hi) / 2}px`;
        if (fits(f)) lo = (lo + hi) / 2; else hi = (lo + hi) / 2;
      }
      f.style.fontSize = `${lo}px`;
      const seen = lo * innerHeight / SHORT;
      if (checking && seen < SMALLEST) fail(`the caption of "${f.dataset.beat}" needs a ${seen.toFixed(2)}px font to fit a landscape window. Split it into more beats, or break a wide formula into lines`);
    }
  }

  // The build opens the page at the sizes it vouches for.
  const checking = query.has('check');
  function checkFit(c) {
    for (const pre of c.section.querySelectorAll('pre.code')) {
      if (pre.scrollHeight > pre.clientHeight || pre.scrollWidth > pre.clientWidth) fail(`a code block in "${c.name}" is too big for the stage`);
    }
  }

  let cur = -1, shown = null, playing = null, title, jump, keysPanel;
  const onBeat = [];

  function go(i, { instant = false } = {}) {
    if (!leave()) return;
    i = Math.max(0, Math.min(bite.beats.length - 1, i));
    const b = bite.beats[i], c = b.concept;
    concepts.forEach(x => x.section.classList.toggle('on', x === c));
    c.captions.forEach(x => x.classList.toggle('on', x === b.caption));
    if (!c.tl) {
      fitCaptions(c);
      buildTimeline(c);
    }
    if (bite.beats[cur] !== b) c.section.scrollTop = 0;
    if (checking) checkFit(c);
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
    onBeat.forEach(f => f(b));
    title.replaceChildren(el('span', '', `${c.name} · ${b.name}`), el('span', '', `${i + 1}/${bite.beats.length}`));
    // WebKit allows 100 replaceState calls per 10 s, and the check steps through every beat faster.
    if (shown === b.id || checking) return;
    shown = b.id;
    if (!chat) history.replaceState(null, '', `${address({})}#${b.id}`);
    app?.post('bite', b.id);
  }
  bite.go = go;

  const ICON = {
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    full: '<path d="M8 3H3v5M16 3h5v5M21 16v5h-5M3 16v5h5"/>',
    keys: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h0M10 10h0M14 10h0M18 10h0M7 14h10"/>',
  };
  const icon = name => `<svg viewBox="0 0 24 24">${ICON[name]}</svg>`;

  function makeBar() {
    const nav = el('nav', 'bite-bar bite-ui'), left = el('div', 'bite-side left'), right = el('div', 'bite-side right');
    const btn = (parent, cls, label, face, on) => {
      const b = el('button', cls);
      b.innerHTML = face;
      b.title = b.ariaLabel = label;
      b.addEventListener('click', on);
      parent.append(b);
      return b;
    };
    nav.append(left);
    btn(nav, 'bite-prev', 'Previous beat', '‹', () => go(cur - 1));
    title = btn(nav, 'bite-title', 'List of beats', '', () => toggle(jump));
    btn(nav, 'bite-next', 'Next beat', '›', () => go(cur + 1));
    btn(nav, 'bite-replay', 'Replay the beat', '↻', () => go(cur));
    nav.append(right);
    if (chat) btn(right, 'bite-full', 'Full screen', icon('full'), () => leave() && app.post('full').catch(e => bite.toast(e.message)));
    else btn(right, 'bite-keys-open', 'Keys', icon('keys'), () => toggle(keysPanel));
    if (app && !chat) btn(right, 'bite-link', 'Copy the link to this beat', icon('link'), () => app.post('copy'));  // a bite:// link
    if (app) {
      askButton = btn(left, 'bite-ask', 'Ask a question: then click on the picture (or ⌘-click it)', '?', () => setAsking(!asking));
      btn(left, 'bite-send', 'Send to the agent', icon('send'), () => send().catch(e => bite.toast(e.message)));
      if (chat) btn(left, 'bite-edit', 'Edit the caption', icon('edit'), () => editCaption(bite.beats[cur].caption));  // a phone has no double-click
    }
    document.body.append(nav);
    jump = el('div', 'bite-jump bite-panel bite-ui');
    concepts.forEach(c => {
      jump.append(el('div', 'bite-panel-head', c.name));
      bite.beats.filter(b => b.concept === c).forEach(b => {
        const item = el('button', 'bite-jump-beat', b.name);
        item.addEventListener('click', () => { toggle(jump, false); go(b.index); });
        jump.append(item);
      });
    });
    keysPanel = el('div', 'bite-keys bite-panel bite-ui');
    document.body.append(jump, keysPanel);
  }
  // One panel at a time.
  const toggle = (panel, show = !panel.classList.contains('on')) => {
    [jump, keysPanel].forEach(p => p.classList.toggle('on', p === panel && show));
    if (panel === keysPanel && show) drawKeys();
  };

  // Every key a reader has, in one table. A reader can change them: the app or the browser keeps the changes.
  let COMMANDS;
  const commands = () => [
    { id: 'next', name: 'Next beat', keys: ['ArrowRight', 'ArrowDown', ' ', 'PageDown'], run: () => go(cur + 1) },
    { id: 'back', name: 'Previous beat', keys: ['ArrowLeft', 'ArrowUp', 'PageUp'], run: () => go(cur - 1) },
    { id: 'first', name: 'First beat', keys: ['Home'], run: () => go(0) },
    { id: 'last', name: 'Last beat', keys: ['End'], run: () => go(bite.beats.length - 1) },
    { id: 'replay', name: 'Replay the beat', keys: ['r'], run: () => go(cur) },
    { id: 'jump', name: 'List of beats', keys: ['g'], run: () => toggle(jump) },
    ...(chat ? [] : [{ id: 'keys', name: 'This list of keys', keys: ['k'], run: () => toggle(keysPanel) }]),  // a card has nowhere to keep them
    { id: 'close', name: 'Close a list, stop asking', keys: ['Escape'], run: () => { toggle(jump, false); if (asking) setAsking(false); } },
  ];
  const keyOf = e => (e.key.length === 1 ? e.key.toLowerCase() : e.key);
  const NAMES = { ' ': 'Space', ArrowRight: '→', ArrowLeft: '←', ArrowUp: '↑', ArrowDown: '↓', PageDown: 'PgDn', PageUp: 'PgUp', Escape: 'Esc' };
  const keyName = k => NAMES[k] ?? (k.length === 1 ? k.toUpperCase() : k);
  let custom = {}, menu = [], capture = null;
  const keysOf = c => custom[c.id] ?? c.keys;
  const saveKeys = () => (app ? app.post('keys', { op: 'page', value: custom }) : localStorage.setItem('bites-keys', JSON.stringify(custom)));

  // The app's own keys, as {key, mods}: key is a lowercase letter, a digit, a sign, or left right up down.
  const SIGN = { BracketLeft: '[', BracketRight: ']', Comma: ',', Period: '.', Slash: '/', Semicolon: ';', Quote: "'", Minus: '-',
    Equal: '=', Backquote: '`', Backslash: '\\', ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
  const codeKey = code => (/^Key.$/.test(code) ? code[3].toLowerCase() : /^Digit.$/.test(code) ? code[5] : SIGN[code]);
  const MODS = [['control', '⌃', 'ctrlKey'], ['option', '⌥', 'altKey'], ['shift', '⇧', 'shiftKey'], ['command', '⌘', 'metaKey']];
  const comboName = ({ key, mods }) => MODS.filter(([m]) => mods.includes(m)).map(([, s]) => s).join('') +
    ({ left: '←', right: '→', up: '↑', down: '↓' }[key] ?? key.toUpperCase());

  function drawKeys() {
    const chip = (text, then) => {
      const b = el('button', 'bite-chip', text);
      b.addEventListener('click', () => {
        b.textContent = 'press a key';
        capture = async e => {
          capture = null;
          if (e.key !== 'Escape') await then(e);
          drawKeys();
        };
      });
      return b;
    };
    const row = (name, chips) => {
      const r = el('div', 'bite-keys-row');
      r.append(el('span', '', name), ...chips);
      keysPanel.append(r);
    };
    keysPanel.replaceChildren(el('div', 'bite-panel-head', 'Keys'), el('div', 'bite-keys-hint', 'Click a key to change it. Backspace takes it away.'));
    COMMANDS.forEach(c => row(c.name, [...keysOf(c), null].map(k => chip(k ? keyName(k) : '+', e => setKey(c, k, e)))));
    if (app) {
      keysPanel.append(el('div', 'bite-panel-head', 'Bites.app'));
      const titles = [...new Set(menu.map(m => m.title))];
      titles.forEach(t => row(t, menu.filter(m => m.title === t).map(m => chip(comboName(m), e => setMenuKey(m, e)))));
    }
    const reset = el('button', 'bite-chip', 'Reset all');
    reset.addEventListener('click', async () => {
      custom = {};
      saveKeys();
      if (app) menu = await app.post('keys', { op: 'reset' });
      drawKeys();
    });
    keysPanel.append(reset);
  }

  // A page key is one key with no ⌘ ⌃ ⌥. It moves from any command that had it.
  function setKey(c, old, e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return bite.toast('A page key is one key, without ⌘ ⌃ ⌥');
    const key = e.key === 'Backspace' ? null : keyOf(e);
    COMMANDS.forEach(o => { if (key && o !== c && keysOf(o).includes(key)) custom[o.id] = keysOf(o).filter(k => k !== key); });
    const keys = keysOf(c).filter(k => k !== old && k !== key);
    custom[c.id] = key ? [...keys, key] : keys;
    saveKeys();
  }

  // An app key needs ⌘ or ⌃, so that it never takes a key that a page uses.
  async function setMenuKey(m, e) {
    const key = codeKey(e.code);
    if (!(e.metaKey || e.ctrlKey) || !key) return bite.toast('An app key is ⌘ or ⌃ with a letter, a digit, a sign or an arrow');
    menu = await app.post('keys', { op: 'menu', id: m.id, key, mods: MODS.filter(([, , flag]) => e[flag]).map(([m]) => m) });
  }

  // Questions, in the app and the card. In the app each is a file beside the bite, and its folder is its state: the reader pins drafts on
  // the picture of a beat, and send moves them to sent, where the agent's listener reads them. A sent question stays
  // on the picture, read only, until the agent resolves it and the app calls bite.refreshQuestions.
  let drafts = [], sent = [], asking = false, editor = null, askButton;
  const marks = new Map();  // 'draft:<id>' or 'sent:<id>' -> its mark, so a send gives a question its sent mark
  const ask = (op, body = {}) => app.post('questions', { op, ...body });
  const setAsking = on => {
    asking = on;
    askButton.classList.toggle('on', on);
    root.classList.toggle('asking', on);
  };
  bite.refreshQuestions = async () => {
    ({ draft: drafts, sent } = await ask('list'));
    draw();
  };

  // The marks follow both lists, and the question being written, which is in neither yet. x and y are fractions of
  // the section's scroll size, so a mark keeps its spot in a section that scrolls.
  function draw() {
    const shown = new Map([...drafts, ...(editor?.fresh ? [editor.q] : [])].map(q => [`draft:${q.id}`, q])
      .concat(sent.map(q => [`sent:${q.id}`, q]))
      // A spot is a fraction of one orientation's page, and the other lays the beat out differently.
      .filter(([, q]) => q.orientation === (portrait ? 'portrait' : 'landscape') && bite.beats.some(b => b.id === q.beat)));
    marks.forEach((m, key) => { if (!shown.has(key)) { m.remove(); marks.delete(key); } });
    shown.forEach((q, key) => {
      if (!marks.has(key)) marks.set(key, mark(q, key.startsWith('sent')));
      const m = marks.get(key), section = m.parentElement, on = q.beat === bite.beats[cur]?.id;
      m.classList.toggle('on', on);
      const inside = (at, size) => `${Math.max(22, Math.min(at * size, size - 22))}px`;  // 22: half a mark and its ×. Past the edge they would make the section scroll
      if (on) Object.assign(m.style, { left: inside(q.x, section.scrollWidth), top: inside(q.y, section.scrollHeight) });
    });
  }

  function mark(q, waiting) {
    const m = el('div', `bite-q bite-ui${waiting ? ' sent' : ''}`, '?');
    if (waiting) m.title = `Sent: ${q.text}`;
    else {
      const x = el('button', 'bite-q-x', '×');
      x.title = x.ariaLabel = 'Delete';
      m.append(x);
    }
    m.addEventListener('click', e => {
      e.stopPropagation();
      if (waiting) return;
      if (e.target.classList.contains('bite-q-x')) drop(q.id);
      else if (editor?.q.id !== q.id && leave()) edit(drafts.find(o => o.id === q.id), false);
    });
    bite.beats.find(b => b.id === q.beat).concept.section.append(m);
    return m;
  }

  // What the reader clicked, for the agent: the TeX of math, the words of a text, or else the kind of thing. Never the
  // text of a container, which runs together every label in it.
  function target(n) {
    const tex = n.closest('.katex')?.querySelector('annotation')?.textContent;
    if (tex) return `$${tex}$`;
    const text = n.closest('figcaption, text, .bite-tex-abs, pre .line, p, li, td, th, label')?.textContent.trim().replace(/\s+/g, ' ');
    return text ? text.slice(0, 120) : n.tagName.toLowerCase();
  }

  // Closes the open editor, and says whether it did. What is typed lives only in its box, so an editor with changed text
  // stays, and what would close it does not happen.
  function leave() {
    if (saving) {  // the text is out of its box, and comes back if the save fails
      bite.toast('Wait: the caption is being saved');
      return false;
    }
    if ([...document.querySelectorAll('.bite-q-edit textarea, .bite-cap-edit')].some(t => t.value !== t.defaultValue)) {
      bite.toast('Submit or cancel your text first');
      return false;
    }
    closeEditor();
    closeCaption?.();
    return true;
  }

  // Where in an svg the click was, in the svg's own units. The window's size changes the layout, and not these.
  function spot({ target: n, clientX, clientY }) {
    const svg = n.closest('svg');
    if (!svg || n.closest('.katex')) return '';
    const p = new DOMPoint(clientX, clientY).matrixTransform(screenCTM(svg).inverse()), box = svg.getAttribute('viewBox');
    return ` at (${+p.x.toPrecision(3)}, ${+p.y.toPrecision(3)}) in its svg${box ? `, viewBox ${box}` : ''}`;
  }

  function pin(section, e) {
    if (!leave()) return;
    const r = section.getBoundingClientRect(), k = r.width / section.offsetWidth;
    const x = ((e.clientX - r.left) / k + section.scrollLeft) / section.scrollWidth, y = ((e.clientY - r.top) / k + section.scrollTop) / section.scrollHeight;
    edit({ id: Date.now().toString(36), beat: bite.beats[cur].id, orientation: portrait ? 'portrait' : 'landscape', x, y, target: target(e.target) + spot(e), text: '' }, true);
  }

  function edit(q, fresh) {
    const box = el('div', 'bite-q-edit bite-ui'), text = el('textarea'), row = el('div', 'bite-q-row');
    const no = el('button', 'bite-q-no', 'Cancel'), ok = el('button', 'bite-q-ok', 'Submit');
    text.defaultValue = q.text;
    text.placeholder = 'Your question';
    const submit = async () => {
      if (!text.value.trim()) return;
      const next = { ...q, text: text.value.trim() };
      try { await ask('write', { question: next }); } catch (e) { return bite.toast(e.message); }  // the editor stays open
      drafts = drafts.some(o => o.id === q.id) ? drafts.map(o => (o.id === q.id ? next : o)) : [...drafts, next];
      closeEditor();
    };
    ok.addEventListener('click', submit);
    no.addEventListener('click', closeEditor);
    text.addEventListener('keydown', e => {
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit();
      if (e.key === 'Escape') closeEditor();
    });
    row.append(no, ok);
    box.append(text, row);
    editor = { q, fresh, box };
    draw();
    if (portrait) {
      const back = el('div', 'bite-q-back bite-ui');
      back.addEventListener('click', leave);
      box.classList.add('modal');
      document.body.append(back, box);
    } else {
      const section = marks.get(`draft:${q.id}`).parentElement, W = section.scrollWidth, H = section.scrollHeight;
      section.append(box);
      const x = q.x * W, y = q.y * H, w = box.offsetWidth, h = box.offsetHeight;
      // Under the mark, or over it when the section ends first, and never past either side.
      Object.assign(box.style, { left: `${Math.max(8, Math.min(x - 22, W - w - 8))}px`, top: `${y + 22 + h <= H - 8 ? y + 22 : Math.max(8, y - 22 - h)}px` });
    }
    text.focus();
  }

  // An open editor closes. A new question that was never submitted goes away with it.
  function closeEditor() {
    if (!editor) return;
    editor.box.remove();
    editor = null;
    document.querySelector('.bite-q-back')?.remove();
    draw();
  }

  async function drop(id) {
    if (drafts.some(q => q.id === id)) {
      try { await ask('delete', { id }); } catch (e) { return bite.toast(e.message); }
    }
    drafts = drafts.filter(q => q.id !== id);
    if (editor?.q.id === id) closeEditor();
    draw();
  }

  async function send() {
    if (!leave()) return;
    const n = await ask('send');
    if (!n) return bite.toast('Nothing to send');
    await bite.refreshQuestions();
    bite.toast(`Sent ${n} to the agent`);
  }

  async function startQuestions() {
    await bite.refreshQuestions();
    onBeat.push(draw);
    // Capture: a click that asks is not also a click on the bite.
    document.addEventListener('click', e => {
      const section = e.target.closest('body > section.on');
      if (!(asking || e.metaKey) || !section || e.target.closest('.bite-ui')) return;  // a click on a control is the control's
      e.preventDefault();
      e.stopPropagation();
      pin(section, e);
    }, true);
  }

  // A caption's source, as in bite.html, in a text box. Save (Cmd-Enter) shows the new text at once and gives it to the
  // app, which writes bite.html and builds, or to the card, which keeps it to send. Both then load the page again.
  // Cancel (Esc), or a failed build, puts the caption back.
  function editCaption(f) {
    if (!leave()) return;
    const was = f.dataset.source, shown = f.innerHTML, look = [f.className, f.getAttribute('style')], text = el('textarea', 'bite-cap-edit bite-ui');
    const row = el('div', 'bite-q-row bite-cap-row bite-ui'), no = el('button', 'bite-q-no', 'Cancel'), ok = el('button', 'bite-q-ok', 'Save');
    row.append(no, ok);
    const restore = () => {
      closeCaption = null;
      f.innerHTML = shown;
      f.className = look[0];
      if (look[1] === null) f.removeAttribute('style'); else f.setAttribute('style', look[1]);
    };
    text.defaultValue = was;
    f.classList.remove('two');  // one column and the base size while the source is in the box
    f.style.fontSize = '';
    f.replaceChildren(text, row);
    // In landscape the box is at most half the section, and the text box scrolls inside it.
    text.style.height = `${Math.min(text.scrollHeight + 4, portrait ? Infinity : bite.beats[cur].concept.room - row.offsetHeight - 8)}px`;  // 8: the row's margin
    text.focus();
    const save = async () => {
      saving = true;
      try {
        f.innerHTML = text.value;
        if (f.querySelector('section, figcaption')) fail('A caption cannot hold a section or a figcaption');
        renderMathInElement(f, MATH);
        checkMath(f);
        checkColors(f);
        await app.post('caption', { n: Number(f.dataset.src), beat: bite.beats[cur].id, was, text: text.value });
        closeCaption = null;
      } catch (err) {
        if (closeCaption === restore) {  // still on this beat: the typed text stays, to fix and save again
          f.replaceChildren(text, row);
          text.focus();
        }
        bite.toast(err.message);
      } finally {
        saving = false;
      }
    };
    ok.addEventListener('click', save);
    no.addEventListener('click', restore);
    text.addEventListener('keydown', e => {
      if (e.key === 'Escape') restore();
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) save();
    });
    closeCaption = restore;
  }
  let closeCaption = null, saving = false;  // one save at a time

  function onKey(e) {
    if (e.repeat || e.metaKey || e.ctrlKey || e.altKey || e.target.closest('input, textarea, select, [contenteditable], .bite-q-row')) return;
    const c = COMMANDS.find(o => keysOf(o).includes(keyOf(e)));
    if (c) { e.preventDefault(); c.run(); }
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
    const probe = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    document.body.append(probe);
    unseen = k / probe.getScreenCTM().a;
    probe.remove();
  }
  const loaded = `${innerWidth} ${innerHeight}`;
  let settle;
  function onResize() {
    fit();
    clearTimeout(settle);
    settle = setTimeout(() => {
      if (editor || closeCaption) onResize();  // text that is being typed is not in the page a reload gives
      else if (`${innerWidth} ${innerHeight}` !== loaded) reload({});
    }, 250);  // after the last of a window drag's events
  }

  async function init() {
    fit();
    window.addEventListener('resize', onResize);
    chat?.captions.forEach(({ n, text }) => {  // the reader's edits, which bite.html does not have yet
      const f = document.querySelector(`figcaption[data-src="${n}"]`);
      f.innerHTML = f.dataset.source = text;
    });
    document.querySelectorAll('[data-for]').forEach(n => {
      if (!['landscape', 'portrait'].includes(n.dataset.for)) fail(`data-for="${n.dataset.for}" is not landscape or portrait`);
      if ((n.dataset.for === 'portrait') !== portrait) n.remove();
    });
    const raw = document.querySelector('script[type^="text/"]:not([type="text/javascript"]), pre[data-lang]:not(.code)');
    if (raw) fail(`the build did not recognize this block: ${raw.outerHTML.slice(0, 80)}`);
    renderMathInElement(document.body, MATH);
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
    COMMANDS = commands();
    if (app) ({ page: custom, menu } = await app.post('keys', { op: 'get' }));
    else custom = JSON.parse(localStorage.getItem('bites-keys') ?? '{}');
    makeBar();
    // A bite still shows when its questions cannot be read, with the reason over it.
    if (app) await startQuestions().catch(e => showError(`questions: ${e.message}`));
    // A key that the keys list waits for goes to it alone.
    window.addEventListener('keydown', e => {
      if (!capture || ['Meta', 'Control', 'Alt', 'Shift'].includes(e.key)) return;  // a modifier waits for its key
      e.preventDefault();
      e.stopImmediatePropagation();
      capture(e);
    }, true);
    document.addEventListener('keydown', onKey);
    if (app) document.addEventListener('dblclick', e => {
      const f = e.target.closest('figcaption.on[data-src]');
      if (asking || e.metaKey || !f || f.querySelector('textarea')) return;  // a double-click that asks pins, and edits nothing
      getSelection().removeAllRanges();
      editCaption(f);
    });
    const fromHash = () => {
      const id = chat ? chat.beat : decodeURIComponent(location.hash.slice(1)), i = ids.indexOf(id);
      if (id && i < 0) bite.toast(`This bite has no beat "${id}"`);
      return Math.max(0, i);
    };
    if (!chat) window.addEventListener('hashchange', () => go(fromHash()));
    await Promise.all([...document.fonts].map(f => f.load()));  // layout is measured before text is first shown
    // A reloaded page lands on the end state, and a loop keeps looping.
    const first = fromHash();
    go(first, { instant: (chat ? chat.still : query.has('still')) && !bite.beats[first].caption.hasAttribute('data-loop') });
    if (chat?.say) bite.toast(chat.say);
    bite.ready = true;
  }

  // Library defaults that the black background hides. A page has only the libraries its bite uses.
  if (window.p5) {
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
    // p5 measures the pointer in screen pixels, and the page is scaled.
    const pointer = p5.prototype._updateNextMouseCoords;
    p5.prototype._updateNextMouseCoords = function (e) {
      pointer.call(this, e);
      const k = document.body.getBoundingClientRect().width / document.body.offsetWidth;
      this._setProperty('mouseX', this.mouseX / k);
      this._setProperty('mouseY', this.mouseY / k);
    };
  }
  if (window.THREE) {
    THREE.WebGLRenderer = class extends THREE.WebGLRenderer {
      constructor(options) { super({ antialias: true, alpha: true, ...options }); }
    };
    THREE.GridHelper = class extends THREE.GridHelper {
      constructor(size, divisions, center = bite.color('grid'), lines = center) { super(size, divisions, center, lines); }
    };
    THREE.ArrowHelper = class extends THREE.ArrowHelper {
      constructor(dir, origin, length, color = bite.color('ink'), ...head) { super(dir, origin, length, color, ...head); }
    };
  }

  // 'load', because before it p5 puts off a sketch's setup.
  window.addEventListener('load', () => init().catch(e => {
    showError(e.message);
    reportError(e);
  }));
})();
