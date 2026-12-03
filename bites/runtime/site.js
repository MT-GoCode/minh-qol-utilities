// The published site around a bite: the list of bites, its search, and reload when the bite is published again.
// In a snapshot the list and the pages are in the file itself, and ?b= says which bite is open.
import Fuse from './vendor/node_modules/fuse.js';

const me = document.currentScript, snapshot = document.getElementById('bites');
const at = path => new URL(`../${path}`, me.src).href;  // me is at lib/ of the site
const current = snapshot ? window.snapshotBite : me.dataset.slug;
const load = async () => (snapshot ? JSON.parse(snapshot.textContent).bites : (await fetch(at('bites.json'), { cache: 'no-store' })).json());

// Questions on the site: this browser keeps them, per bite, each with the version of the page it was asked on, so the
// agent knows when the page has changed since. Ping sends every bite's questions with this device's id, then forgets
// them: the agent has them. The number in the key is the format, so a new format starts empty.
if (!snapshot && current) {
  const KEY = 'bites-questions-1', all = () => JSON.parse(localStorage.getItem(KEY) ?? '{}');
  const keep = mine => localStorage.setItem(KEY, JSON.stringify(mine));
  if (!localStorage.getItem('bites-device')) localStorage.setItem('bites-device', crypto.randomUUID());
  window.biteQuestions = {
    load: async () => all()[current] ?? [],
    save: async list => {
      const mine = all();
      mine[current] = list.map(q => ({ version: me.dataset.version, ...q }));
      if (!list.length) delete mine[current];
      keep(mine);
    },
    send: async () => {
      const questions = Object.entries(all()).flatMap(([slug, list]) => list.map(q => ({ ...q, slug })));
      if (!questions.length) return 0;
      const device = { id: localStorage.getItem('bites-device'), agent: navigator.userAgent };
      const r = await fetch(at('api/ping'), { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ device, questions }) });
      if (!r.ok) throw new Error(`The questions were not sent: ${r.status} ${await r.text()}`);
      keep({});
      return questions.length;
    },
  };
}

const style = document.createElement('style');
style.textContent = `
  .bite-site { position: fixed; inset: 0 auto 0 0; z-index: 20; display: flex; flex-direction: column; width: min(320px, 100vw); box-sizing: border-box; padding: 64px 12px 12px;
    background: var(--bg, Canvas); color: var(--ink, CanvasText); border-right: 1px solid var(--grid, GrayText); font: 15px/1.4 'Inter', system-ui, sans-serif; }
  .bite-site[hidden] { display: none; }
  .bite-site input { font: inherit; padding: 8px 10px; border: 1px solid var(--grid, GrayText); border-radius: 8px; background: none; color: inherit; }
  .bite-site nav { flex: 1; overflow: auto; margin-top: 8px; }
  .bite-site button { display: block; width: 100%; padding: 8px 10px; border: 0; border-radius: 8px; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; }
  .bite-site button:hover, .bite-site button[aria-current] { outline: 1px solid var(--grid, GrayText); }
  .bite-site small { display: block; opacity: .6; }
  .bite-burger { position: fixed; left: 12px; top: 12px; z-index: 21; width: 40px; height: 40px; border: 0; border-radius: 8px; background: none; color: var(--ink, CanvasText); font-size: 20px; opacity: .6; cursor: pointer; }`;
const make = (tag, cls, parent) => parent.appendChild(Object.assign(document.createElement(tag), { className: cls }));
const root = document.documentElement;
root.append(style);
const panel = make('aside', 'bite-site', root), burger = make('button', 'bite-burger', root);
const search = Object.assign(make('input', '', panel), { type: 'search', placeholder: 'Search' }), nav = make('nav', '', panel);
burger.textContent = '☰';
burger.ariaLabel = 'All bites';

function open(slug) {
  location.assign(snapshot ? `?b=${slug}` : at(`${slug}/`));
}

let bites = [];
function show() {
  const words = search.value.trim();
  const found = words ? new Fuse(bites, { keys: ['title', 'slug', 'tags'] }).search(words).map(r => r.item) : bites;
  nav.replaceChildren(...found.map(b => {
    const item = document.createElement('button');
    item.append(b.title, Object.assign(document.createElement('small'), { textContent: new Date(b.edited * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) }));
    if (b.slug === current) item.ariaCurrent = 'page';
    item.addEventListener('click', () => open(b.slug));
    return item;
  }));
}
const toggle = async hidden => { panel.hidden = hidden; if (!hidden) { bites = await load(); show(); } };
burger.addEventListener('click', () => toggle(!panel.hidden));
search.addEventListener('input', show);
document.addEventListener('keydown', e => { if (e.key === 'Escape') toggle(true); });
toggle(Boolean(current));

// The page of this address is fetched first, because the list can be new while the page is still the old one.
async function refresh() {
  const mine = (await load()).find(b => b.slug === current);
  if (!mine || mine.version === me.dataset.version) return;
  const page = await (await fetch(location.pathname, { cache: 'reload' })).text();
  if (page.includes(`data-version="${mine.version}"`)) location.reload();
}
if (!snapshot && current) setInterval(() => { if (!document.hidden) refresh(); }, 10000);
