'use strict';
// AGX dashboard: a chat-first shell. The sidebar lists the agents, the
// projects and saved chats; the main pane is the chat, the crew overview, or
// one project's working view. Everything is built once and the 4-second
// refresh patches only what changed, so typed text, open panels and scroll
// positions survive it. Each project's view is kept after it is built, so
// switching projects does not lose a half-typed message or a draft plan.

const TOKEN = document.querySelector('meta[name="agx-token"]').content;
const HDR = {'Content-Type': 'application/json', 'X-AGX-Token': TOKEN};
const AGENTS = ['claude', 'agy'];
const NAME = {claude: 'Claude', agy: 'agy'};
const STATE = {working: 'Working', idle: 'Idle', done: 'Done', nocommit: 'No commit',
  stopped: 'Stopped', error: 'Error', waiting: 'Waiting for the project', limit: 'Plan used up', stuck: 'Needs you'};
const WIDE = matchMedia('(min-width: 961px)');

let DATA = [], MODELS = {}, SET = {}, CYCLE = null, BUSY = false, TICKING = false, LOADED = false;
let WHO = (document.querySelector('meta[name="agx-who"]') || {}).content || '';      // the name to greet: the page brings it, so the opening knows it at once
if (WHO.startsWith('__AGX')) WHO = '';
let VIEW = 'chat';           // chat | images | crew | api | proj
let SEL = null;              // project in the address (#/p/name)
const CHAT = {};             // project -> [{who, text, err, pending}]
const PROJ = new Map();      // project -> {el, q, planDirty, editing, mode, agent}
const ROWS = new Map();      // project -> sidebar link

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}
function setHTML(el, html) { if (el && el._html !== html) { el.innerHTML = html; el._html = html; return true; } return false; }
function setText(el, t) { if (el && el.textContent !== t) el.textContent = t; }
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + 's')}`;
const short = (s, n) => (s && s.length > n ? s.slice(0, n - 1) + '…' : s || '');
const byName = n => DATA.find(p => p.name === n);
const ic = n => `<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const hush = key => key.slice(0, 4) + '•'.repeat(5) + key.slice(-4);           // a key that is not to be read
const av = (who, on) => {
  const k = AGENTS.includes(who) ? who : '';
  return `<span class="av${k ? ' a-' + k : ''}${on ? ' on' : ''}" aria-hidden="true">${k ? NAME[k][0].toUpperCase() : (who || '?')[0].toUpperCase()}</span>`;
};
const whoName = w => NAME[w] || (w ? w[0].toUpperCase() + w.slice(1) : 'Agent');
// Browser storage is a per-viewer convenience only; it may be missing.
const STORE = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* full or blocked */ } },
};
// "2026-10-10 15:25:52" -> "12 min ago"
function ago(s) {
  if (!s) return '';
  const t = new Date(String(s).replace(' ', 'T'));
  if (isNaN(t)) return s;
  const m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  if (m < 48 * 60) return `${Math.round(m / 60)} h ago`;
  if (m < 7 * 1440) return `${Math.round(m / 1440)} d ago`;
  return t.toLocaleDateString([], {day: 'numeric', month: 'short'});      // "340 d ago" reads worse than a date
}

async function post(body) {
  const r = await fetch('/action', {method: 'POST', headers: HDR, body: JSON.stringify(body)});
  if (r.status === 401 || r.status === 403) {
    const j = await r.json().catch(() => ({}));
    return {ok: false, msg: j.msg || 'Not signed in. Reload the page.'};
  }
  return r.json();
}
// A toast may carry one action ({label, run}), such as Undo; Ctrl+Z does the same while it shows.
function toast(m, bad, act) {
  const t = $('#toast');
  t.textContent = m; t.className = bad ? 'err' : ''; t.style.display = 'block';
  clearTimeout(toast._t);
  toast._undo = null;
  if (act) {
    toast._undo = () => { clearTimeout(toast._t); t.style.display = 'none'; toast._undo = null; act.run(); };
    const b = document.createElement('button');
    b.className = 'toast-act'; b.textContent = act.label; b.addEventListener('click', toast._undo);
    t.append(b);
  }
  toast._t = setTimeout(() => { t.style.display = 'none'; toast._undo = null; }, act ? 8000 : 6500);
}

// One server action at a time. Only action buttons lock; navigation, panels
// and chat stay usable while an action runs.
function lockActions(on) { $$('button[data-act]').forEach(b => { b.disabled = on; }); }
async function act(a, p, x) {
  if (BUSY) { toast('One action at a time. Wait for the last one to finish.', true); return null; }
  BUSY = true; lockActions(true);
  let j = null;
  try {
    j = await post(Object.assign({action: a, project: p}, x || {}));
    toast(j.msg || (j.ok ? 'Done' : 'Failed'), !j.ok);
  } catch (e) { toast('Request failed: ' + e, true); }
  BUSY = false; lockActions(false); tick();
  return j;
}
function runAct(a, p) {
  if (a === 'stop_all' && !confirm('Stop every agent and turn off the timers?')) return;
  if (a === 'push' && !confirm('Push this branch to GitHub? This publishes the commits.')) return;
  if (a === 'commit') {
    const m = prompt('Commit message. Leave it blank and one is written from the diff.', '');
    if (m === null) return;
    act('commit', p, {text: m});
    return;
  }
  act(a, p);
}

// ---------------------------------------------------------------- routing
// #/ chat · #/c/<id> a saved chat · #/images · #/crew · #/api · #/p/<crew repo>
// #/projects · #/project/<slug> · #/routines · #/compare · #/remote · #/phone · #/computer
function route() {
  const raw = location.hash.slice(1) || '/';
  if (raw.startsWith('/p/')) { VIEW = 'proj'; SEL = decodeURIComponent(raw.slice(3)); }
  else if (raw === '/projects') VIEW = 'projects';
  else if (raw.startsWith('/project/')) {
    VIEW = 'project';
    const slug = decodeURIComponent(raw.slice(9));
    if (PJ.cur !== slug) { PJ.cur = slug; loadProject(slug); } else loadProject(slug, true);
  }
  else if (raw === '/routines') VIEW = 'routines';
  else if (raw === '/compare') VIEW = 'compare';
  else if (raw === '/ctf') VIEW = 'ctf';
  else if (raw === '/workers') VIEW = 'workers';
  else if (raw === '/remote') VIEW = 'remote';
  else if (raw === '/phone') VIEW = 'phone';
  else if (raw === '/computer') VIEW = 'computer';
  else if (raw === '/crew') VIEW = 'crew';
  else if (raw === '/images') VIEW = 'images';
  else if (raw === '/api') VIEW = 'api';
  else if (raw === '/os') VIEW = 'os';
  else {
    VIEW = 'chat';
    if (raw.startsWith('/c/')) openChat(decodeURIComponent(raw.slice(3)));
  }
  ['chat', 'images', 'crew', 'api', 'proj', 'projects', 'project', 'routines', 'compare', 'ctf', 'workers', 'remote', 'phone', 'computer', 'os'].forEach(v => { $('#view-' + v).hidden = v !== VIEW; });
  const nav = VIEW === 'project' ? 'projects' : VIEW;
  $$('.nav').forEach(a => a.classList.toggle('on', a.dataset.nav === nav));
  closeMenu(); closeModal();
  if (!WIDE.matches) setSide(false);
  if (VIEW === 'chat') { wsRefresh(); if (deckOn()) { deckClock(); hudFetch(); } }
  if (VIEW === 'images') loadGallery(true);
  if (VIEW === 'api') { renderApi(); wsRefresh(); }
  if (VIEW === 'os') { osLoad(); osConnectStream(); } else osCloseStream();
  if (VIEW === 'projects') { renderProjects(); loadProjects(); }
  if (VIEW === 'routines') { renderRoutines(); loadRoutines(); }
  if (VIEW === 'remote') rcLoad();
  if (VIEW === 'phone') phLoad();
  if (VIEW === 'computer') pcLoad();
  if (VIEW === 'workers') wkLoad();
  if (VIEW === 'ctf') ctfLoad(); else ctfStopPoll();
  if (VIEW === 'compare') { wsRefresh(); renderComparePicked(); }
  if (LOADED) { renderSideProjects(); if (VIEW === 'proj') renderDetail(); }
  renderSideChats();
  railInd();
  viewIn();
  if (WIDE.matches) { const b = typeBox(); if (b) b.focus({preventScroll: true}); else if (document.activeElement) document.activeElement.blur(); }
}
// The box this page is for typing in, if it has one that can be seen.
const TYPE_BOX = {chat: '#wsq', project: '#pjq', compare: '#cmpq', ctf: '#ctfnote', workers: '#wktasks', remote: '#rcq'};
function typeBox() {
  const b = TYPE_BOX[VIEW] && $(TYPE_BOX[VIEW]);
  return b && !b.disabled && b.offsetParent ? b : null;
}
function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }

// The sidebar folds away on a wide screen and slides over on a narrow one.
// The chat panel's width: dragged at its edge, kept in this browser.
const PANEL = {min: 200, max: 480, own: 248};
function setPanel(px, keep) {
  const w = Math.round(Math.max(PANEL.min, Math.min(PANEL.max, innerWidth * .45, px || PANEL.own)));
  document.documentElement.style.setProperty('--panelw', w + 'px');
  $('#sidegrip').setAttribute('aria-valuenow', w);
  if (keep) STORE.set('agx.panelw', w);
  return w;
}
{
  const grip = $('#sidegrip'), html = document.documentElement;
  let from = null, w = setPanel(+STORE.get('agx.panelw', 0));
  grip.addEventListener('pointerdown', e => {
    if (e.button) return;
    from = {x: e.clientX, w}; grip.setPointerCapture(e.pointerId); grip.classList.add('on'); html.toggleAttribute('data-sizing', true); e.preventDefault();
  });
  grip.addEventListener('pointermove', e => { if (from) w = setPanel(from.w + e.clientX - from.x); });
  const end = () => { if (!from) return; from = null; grip.classList.remove('on'); html.removeAttribute('data-sizing'); setPanel(w, true); };
  grip.addEventListener('pointerup', end);
  grip.addEventListener('pointercancel', end);
  grip.addEventListener('dblclick', () => { w = setPanel(0, true); });
  grip.addEventListener('keydown', e => {
    const step = {ArrowLeft: -16, ArrowRight: 16}[e.key];
    if (step) { e.preventDefault(); w = setPanel(w + step, true); }
  });
}
function setSide(open) {
  if (!open) closeMenu();
  if (WIDE.matches) {
    document.body.classList.toggle('side-closed', !open);
    STORE.set('agx.sideClosed', !open);
    const f = $('#foldbtn');                   // say what the button will do now, not what it did
    if (f) {
      f.setAttribute('aria-label', open ? 'Fold the panel (Ctrl+B)' : 'Unfold the panel (Ctrl+B)');
      f.setAttribute('aria-expanded', open ? 'true' : 'false');
      f.dataset.tip = open ? 'Fold · Ctrl B' : 'Unfold · Ctrl B';
    }
  } else {
    const was = document.body.classList.contains('side-open');
    if (open && !was) trapOn($('#side'));     // remember the opener before anything moves
    document.body.classList.toggle('side-open', open);
    $('#sidescrim').hidden = !open;
    if (open && !was) requestAnimationFrame(() => { if (trapTop() === $('#side')) focusInside($('#side')); });
    if (!open) trapOff($('#side'));
  }
}
function sideIsOpen() {
  return WIDE.matches ? !document.body.classList.contains('side-closed') : document.body.classList.contains('side-open');
}

// The chat icon is the panel's button, like Ctrl+B: it shows your chats, and hides them again. The chat you are in stays open.
// From another page it goes to the chat, with the list there.
$('.rail [data-nav="chat"]').addEventListener('click', e => {
  if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  const sec = $('.side-sec[data-sec="chats"]'), folded = sec.classList.contains('folded'), here = VIEW === 'chat';
  const open = !here || folded || !sideIsOpen();
  if (folded) DO.fold(sec.querySelector('.fold'));
  if (here) { e.preventDefault(); setSide(open); if (WIDE.matches) $('#wsq').focus({preventScroll: true}); }
  else addEventListener('hashchange', () => setSide(true), {once: true});           // after the page's own handler, which closes a drawer
});

// ---------------------------------------------------------------- words
function working(p) {
  return AGENTS.filter(a => p.agents[a] && p.agents[a].state === 'working' && p.agents[a].running);
}
function statusText(p) {
  const w = working(p);
  if (p.status === 'running') return w.length > 1 ? 'Both working' : w.length ? `${NAME[w[0]]} working` : 'Working';
  if (p.status === 'stalled') return 'Claimed, nobody working';
  if (p.status === 'waiting') return `${p.tasks.todo} waiting`;
  if (p.status === 'paused') return 'Paused';
  return 'No work left';
}
const statusPill = p => (p.status === 'running' ? 'ok' : p.status === 'stalled' ? 'warn' : '');
// The model an agent will run on, by its friendly name.
function modelName(a) {
  const id = SET['model_' + a];
  if (!id) return 'default model';
  const m = (MODELS[a] || []).find(x => x.id === id);
  return m ? m.label : id;
}
// Where each agent is now, across every project.
function agentNow(a) {
  const on = DATA.filter(p => working(p).includes(a));
  let last = null;
  DATA.forEach(p => {
    const s = p.agents[a];
    if (s && (!last || (s.updated || '') > (last.s.updated || ''))) last = {p: p.name, s};
  });
  let line;
  if (on.length > 1) line = `Working on ${on.length} projects`;
  else if (on.length) line = `Working · ${on[0].name}`;
  else if (last) line = `${STATE[last.s.state] || last.s.state} · ${ago(last.s.updated)}`;
  else line = 'Never run';
  return {on, last, line};
}
// A PROGRESS.md line: "- 2026-09-12 09:39 | agy | text", or "- claude: text".
function parseProg(line) {
  let m = line.match(/^-\s*(\d{4}-\d\d-\d\d(?:\s+\d\d:\d\d)?)\s*\|\s*([^|]+?)\s*\|\s*(.*)$/);
  if (m) return {at: m[1], who: m[2].trim().toLowerCase(), text: m[3]};
  m = line.match(/^-\s*(claude|agy)\s*:\s*(.*)$/i);
  if (m) return {at: '', who: m[1].toLowerCase(), text: m[2]};
  return {at: '', who: '', text: line.replace(/^-\s*/, '')};
}

// ---------------------------------------------------------------- sidebar
function renderSideAgents() {                  // only while one works: an idle agent is the Crew page's news
  setHTML($('#sideagents'), AGENTS.map(a => [a, agentNow(a)]).filter(x => x[1].on.length).map(([a, n]) =>
    `<button class="ragent t-${a} working" data-do="goAgent" data-agent="${a}"
        aria-label="${NAME[a]}: ${esc(n.line)}" data-tip="${NAME[a]} · ${esc(n.line)}">${av(a, true)}</button>`).join(''));
}
function renderSideProjects() {
  const box = $('#sideprojects');
  if (!DATA.length) {
    ROWS.clear();
    setHTML(box, '<p class="side-empty">No projects yet. Press + to add one.</p>');
    return;
  }
  if (box._html) { box.innerHTML = ''; box._html = null; }
  const seen = new Set();
  DATA.forEach((p, i) => {                     // the server sorts: working first
    seen.add(p.name);
    let a = ROWS.get(p.name);
    if (!a) {
      a = document.createElement('a');
      a.href = '#/p/' + encodeURIComponent(p.name);
      a.innerHTML = '<span class="sdot"></span><span class="nm"></span><span class="cnt"></span>';
      ROWS.set(p.name, a);
    }
    a.className = `srow s-${p.status}${VIEW === 'proj' && SEL === p.name ? ' on' : ''}`;
    setText($('.nm', a), p.name);
    setText($('.cnt', a), p.tasks.todo ? String(p.tasks.todo) : '');
    a.title = statusText(p);
    a.setAttribute('aria-label', `${p.name}, ${statusText(p)}`);
    if (box.children[i] !== a) box.insertBefore(a, box.children[i] || null);
  });
  for (const [n, a] of ROWS) if (!seen.has(n)) { a.remove(); ROWS.delete(n); }
}
function renderBadge() {
  const on = DATA.reduce((n, p) => n + working(p).length, 0);
  const stalled = DATA.filter(p => p.status === 'stalled').length;
  const b = $('#crewbadge');
  b.hidden = !on && !stalled;
  b.className = 'nav-badge' + (on ? '' : ' warn');
  setText(b, String(on || stalled));
  b.title = on ? plural(on, 'agent') + ' working' : plural(stalled, 'project') + ' need you';
}

// ---------------------------------------------------------------- crew
// Every sweep keeps time with the page, not with its element: a working
// agent's card drawn again (its "ago" text changed) picks up at the same
// angle instead of jumping back, and all sweeps turn together.
function syncSweeps() {
  if (!document.getAnimations) return;
  document.getAnimations().forEach(a => { if (a.animationName === 'borderangle' && a.startTime !== 0) a.startTime = 0; });
}
// The last scheduled cycle, one chip per project: a planning meeting (and how
// many tasks it agreed), work, nothing to do, or the problem it hit.
function renderCycle() {
  const el = $('#crewcycle'), c = CYCLE;
  if (!el) return;
  el.hidden = !(c && c.projects && c.projects.length);
  if (el.hidden) return;
  const when = new Date(c.at * 1000).toLocaleString([], {weekday: 'short', hour: '2-digit', minute: '2-digit'});
  const chip = p => {
    const what = p.problem ? 'problem' : p.did === 'meeting' ? `meeting → ${plural(p.made || 0, 'task')}`
      : p.did === 'nothing' ? 'nothing to do' : `worked · ${p.waiting} waiting`;
    return `<span class="cy${p.problem ? ' bad' : p.did === 'meeting' && p.made ? ' ok' : ''}"${p.problem ? ` title="${esc(p.problem)}"` : ''}><b>${esc(p.name)}</b>${esc(what)}</span>`;
  };
  setHTML(el, `<span class="cy-k">${c.done ? 'Last auto cycle' : 'Auto cycle running'} · ${esc(when)}</span>${c.projects.map(chip).join('')}`);
}
function renderCrew() {
  if (!DATA.length) {
    setHTML($('#now'), 'No repos yet');
    setHTML($('#nowsub'), `Press <b>Add repo</b><span class="roomy">, or run <code>bash ${esc((WS.state && WS.state.dir) || '~/agx')}/add-project.sh /path/to/repo</code></span>.`);
  } else {
    const crew = [];
    DATA.forEach(p => working(p).forEach(a => crew.push({a, p: p.name, t: p.agents[a].task})));
    const done = DATA.reduce((n, p) => n + p.tasks.done, 0);
    const left = DATA.reduce((n, p) => n + p.tasks.todo, 0);
    const fail = DATA.reduce((n, p) => n + ((p.work || {}).failed || 0), 0);
    let lead, sub = '';
    if (!crew.length) lead = 'Nobody is working right now';
    else if (crew.length === 1) {
      lead = `<span class="t-${crew[0].a}">${NAME[crew[0].a]}</span> is on ${esc(crew[0].p)}`;
      sub = crew[0].t ? esc(crew[0].t) + ' · ' : '';
    } else lead = `${crew.length} agents working`;
    const bits = [`${left} waiting`, `${done} done`];
    if (fail) bits.push(`<span class="is-bad">${plural(fail, 'run')} without a commit</span>`);
    setHTML($('#now'), lead);
    setHTML($('#nowsub'), sub + bits.join(' · '));
  }
  renderCycle();
  crewControls();
  setHTML($('#crewagents'), AGENTS.map(a => {
    const n = agentNow(a), on = n.on.length > 0, s = n.last && n.last.s;
    const bad = s && (s.state === 'error' || s.state === 'nocommit');
    const pill = on ? ['ok', 'Working'] : bad ? ['bad', STATE[s.state]] : s && (s.state === 'limit' || s.state === 'stuck') ? ['warn', STATE[s.state]] : ['', s ? (STATE[s.state] || s.state) : 'Never run'];
    const task = on ? n.on.map(p => `${p.name}: ${p.agents[a].task || 'working'}`).join(' · ')
      : s ? (s.task || '—') : 'Has not run yet.';
    if (!on && modelGone(a) && !(s && s.note)) {             // it says so itself, once a run, in a log nobody reads
      return `<div class="acard">
      <div class="acard-h">${av(a, false)}<b class="t-${a}">${NAME[a]}</b><span class="pill bad">Cannot start</span></div>
      <p class="acard-task">Its model <code>${esc(SET['model_' + a])}</code> is gone, so it cannot run.</p>
      <button class="btn sm primary" data-do="openModels">Pick a new model</button></div>`;
    }
    return `<div class="acard${on ? ' on' : ''}">
      <div class="acard-h">${av(a, on)}<b class="t-${a}">${NAME[a]}</b><span class="pill ${pill[0]}">${esc(pill[1])}</span></div>
      <p class="acard-task">${taskText(task)}</p>
      <p class="acard-meta">${esc((s && s.note) || modelName(a))}${n.last ? ` · last in ${esc(n.last.p)} ${esc(ago(n.last.s.updated))}` : ''}</p></div>`;
  }).join(''));
  renderQueue(); renderFeed();
}
// The team buttons say what they can do now: with no repos there is nothing to cycle or run
// (Add repo leads instead); Stop all is red only while an agent is working, but stays usable,
// since a stuck process may not show as working.
function crewControls() {
  const empty = !DATA.length, busy = DATA.some(p => working(p).length);
  const put = (el, k, v) => { if (el[k] !== v) el[k] = v; };               // write only what changed
  put($('.crew-cols'), 'hidden', empty);
  $$('.crew-actions [data-act="cycle"], .crew-actions [data-act="team"]').forEach(b => {
    put(b, 'disabled', empty);
    put(b, 'title', empty ? 'Add a repo first' : '');
  });
  const flip = (sel, cls, on) => { const e = $(sel); if (e.classList.contains(cls) !== on) e.classList.toggle(cls, on); };
  flip('.crew-actions [data-act="cycle"]', 'primary', !empty);
  flip('.crew-actions [data-do="openAdd"]', 'primary', empty);
  flip('.crew-actions [data-act="stop_all"]', 'danger', busy);
  $$('.crew-actions [data-act]').forEach(b => { b.hidden = empty; });        // nothing to run or to stop yet
}
// All waiting / in-progress tasks, across projects.
// A task as people read it: `names` in the code face, and three dots where the runner cut the line short.
function taskText(s) {
  s = String(s || '');
  if (s.length >= 160 && /[\w,(`]$/.test(s)) s = s.replace(/[\s,;:]+\S*$/, '') + '…';
  return esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/`/g, '');
}
function renderQueue() {
  const rows = [];
  DATA.forEach(p => (p.all_tasks || []).forEach(t => {
    if (t.state === ' ' || t.state === '~') rows.push({p: p.name, text: t.text, doing: t.state === '~'});
  }));
  rows.sort((a, b) => b.doing - a.doing);
  setHTML($('#tasklist'), rows.length ? rows.slice(0, 40).map(r => `<a class="qrow${r.doing ? ' doing' : ''}"
      href="#/p/${encodeURIComponent(r.p)}" title="${esc(r.text)}"><span class="sdot"></span><span class="qt">${taskText(r.text)}</span>
      <span class="tag">${esc(r.p)}</span></a>`).join('')
    : '<p class="lempty">No tasks waiting. Open a project and hold a meeting to plan some.</p>');
}
// What the crew is doing and has done, newest first.
function renderFeed() {
  const rows = [];
  DATA.forEach(p => working(p).forEach(a => rows.push({k: 0, a, p: p.name, t: p.agents[a].task || 'working', at: '~'})));
  DATA.forEach(p => (p.progress || []).forEach(l => {
    const e = parseProg(l);
    rows.push({k: 1, a: e.who, p: p.name, t: e.text, at: e.at});
  }));
  rows.sort((x, y) => x.k - y.k || (y.at || '').localeCompare(x.at || ''));
  setHTML($('#feed'), rows.length ? rows.slice(0, 12).map(r => `<div class="frow">${av(r.a, r.k === 0)}<div>
      <div class="fh${r.k ? '' : ' is-ok'}">${r.k === 0 ? `${whoName(r.a)} working in ${esc(r.p)}`
        : `${esc(whoName(r.a))} in ${esc(r.p)}${r.at ? ' · ' + esc(ago(r.at)) : ''}`}</div>
      <div class="ft">${taskText(r.t)}</div></div></div>`).join('')
    : '<p class="lempty">Nothing has happened yet.</p>');
}
// The model chosen for an agent is no longer in its own list (agy renames them): it refuses to start.
function modelGone(a) {
  const id = SET['model_' + a], list = MODELS[a] || [];
  return !!id && list.length > 1 && !list.some(m => m.id === id);
}
function renderModels() {
  const box = $('#models');
  const sig = JSON.stringify(MODELS);
  if (box._sig !== sig) {
    box._sig = sig;
    box.innerHTML = AGENTS.map(a => `<div class="mrow">
      <label for="m-${a}" class="t-${a}">${NAME[a]}</label>
      <select id="m-${a}" data-agent="${a}">
        <option value="">Its default model</option>
        ${(MODELS[a] || []).map(m => `<option value="${esc(m.id)}">${esc(m.label)}${m.note ? ', ' + esc(m.note) : ''}</option>`).join('')}
      </select></div>`).join('');
  }
  AGENTS.forEach(a => {
    const s = $('#m-' + a), cur = SET['model_' + a] || '';
    if (!s || document.activeElement === s || s.value === cur) return;
    // A saved model the CLI no longer lists still shows, instead of a blank box.
    if (cur && ![...s.options].some(o => o.value === cur)) s.add(new Option(cur + ' (saved, not listed now)', cur));
    s.value = cur;
  });
  const n = $('#note');
  if (document.activeElement !== n && !n._dirty && n.value !== (SET.session_note || '')) n.value = SET.session_note || '';
}

// ---------------------------------------------------------------- one project
function agentStrip(p) {
  return AGENTS.map(a => {
    const s = p.agents[a], on = !!(s && s.running && s.state === 'working');
    const st = s ? (STATE[s.state] || s.state) : 'Never run';
    const bad = s && (s.state === 'error' || s.state === 'nocommit');
    return `<div class="astrip${on ? ' on' : ''}">${av(a, on)}
      <div><b class="t-${a}">${NAME[a]}</b><span class="st${bad ? ' is-bad' : ''}">${esc(st)}${s && s.updated && !on ? ' · ' + esc(ago(s.updated)) : ''}</span></div>
      <span class="tk" title="${esc(s && s.task)}">${esc((s && s.task) || modelName(a))}</span></div>`;
  }).join('');
}
function threadHTML(p) {
  const prog = (p.progress || []).map(parseProg);
  let h = '';
  if (prog.length) {
    h += '<p class="tsep">Recent work</p>' + prog.map(e => `<div class="tmsg">${av(e.who)}<div>
      <div class="tby"><span class="t-${esc(e.who)}">${esc(whoName(e.who))}</span>${e.at ? `<time>${esc(e.at)}</time>` : ''}</div>
      <div class="tbody">${mdLite(e.text)}</div></div></div>`).join('');
  }
  working(p).forEach(a => {
    h += `<div class="tmsg live">${av(a, true)}<div>
      <div class="tby"><span class="t-${a}">${NAME[a]}</span><small>working now</small></div>
      <div class="tbody">${esc(p.agents[a].task || '')}<br><span class="dots"><i></i><i></i><i></i></span></div></div></div>`;
  });
  const chat = CHAT[p.name] || [];
  if (chat.length) {
    h += '<p class="tsep">This session</p>' + chat.map(m => m.who === 'you'
      ? `<div class="tmsg you"><div class="tbody">${esc(m.text)}</div></div>`
      : `<div class="tmsg${m.err ? ' err' : ''}">${av(m.who)}<div>
          <div class="tby"><span class="t-${m.who}">${esc(whoName(m.who))}</span>${m.pending ? '<small>reading the project…</small>' : ''}</div>
          <div class="tbody">${m.pending ? '<span class="dots"><i></i><i></i><i></i></span>' : m.err ? esc(m.text) : mdLite(m.text)}</div></div></div>`).join('');
  }
  return h || `<p class="tempty">No history yet. Run an agent, or ask about ${esc(p.name)} below.</p>`;
}
function progressCard(p) {
  const t = p.tasks, w = p.work || {}, tot = t.done + t.doing + t.todo;
  const pct = n => (tot ? (n / tot * 100).toFixed(1) : 0) + '%';
  return `<div class="big">${t.done}<small>of ${tot} tasks done</small></div>
    <div class="meterbar" role="img" aria-label="${t.done} done, ${t.doing} in progress, ${t.todo} left">
      <span class="d" style="width:${pct(t.done)}"></span><span class="w" style="width:${pct(t.doing)}"></span></div>
    <div class="kv">
      <span>In progress</span><b>${t.doing}</b>
      <span>Waiting</span><b>${t.todo}</b>
      <span class="t-claude">Claude runs</span><b>${w.claude || 0}</b>
      <span class="t-agy">agy runs</span><b>${w.agy || 0}</b>
      ${w.failed ? `<span>Without a commit</span><b class="is-bad">${w.failed}</b>` : ''}
      <span>Graph memory</span>${p.graph.up ? `<b>${plural(p.graph.facts, 'fact')}</b>` : '<b class="is-bad">offline</b>'}
    </div>`;
}
function taskItems(list) {
  return list.map(x => {
    const cls = x.state === 'x' ? 'done' : x.state === '~' ? 'doing' : '';
    const what = x.state === 'x' ? 'Done: ' : x.state === '~' ? 'In progress: ' : '';
    return `<li class="${cls}"><span class="m" aria-hidden="true"></span><span><span class="sr">${what}</span>${taskText(x.text)}</span></li>`;
  }).join('');
}
function gitHTML(p) {
  const g = p.github || {};
  if (!g.connected) return `<p class="gitline">Not connected to GitHub. Work stays on this machine, on <b>${esc(g.branch || '?')}</b>.</p>`;
  const repo = g.web.replace(/^https?:\/\/(www\.)?github\.com\//, '');
  const bits = [];
  if (g.ahead) bits.push(`<span class="is-warn">${plural(g.ahead, 'commit')} to push</span>`);
  if (g.behind) bits.push(`<span class="is-warn">${g.behind} behind GitHub</span>`);
  if (g.dirty) bits.push(`<span class="is-warn">${plural(g.dirty, 'uncommitted file')}</span>`);
  return `<p class="gitline"><a href="${esc(g.web)}" target="_blank" rel="noopener">${esc(repo)}</a> on <b>${esc(g.branch)}</b> —
      ${bits.length ? bits.join(', ') : 'in sync with GitHub'}.</p>`
    + (g.dirty || g.ahead ? `<div class="gitline"><div class="row">
        ${g.dirty ? `<button data-act="commit">Commit ${plural(g.dirty, 'file')}</button>` : ''}
        ${g.ahead ? `<button class="primary" data-act="push">Push ${plural(g.ahead, 'commit')}</button>` : ''}</div></div>` : '')
    + (p.commits.length ? `<ol class="commits">${p.commits.map(c => `<li title="${esc(c)}">${esc(c)}</li>`).join('')}</ol>` : '');
}
function filesHTML(p) {
  const btns = arr => arr.map(x => `<button class="file" data-file="${esc(x.file)}" data-label="${esc(x.label)}">${ic('file')}<span>${esc(x.label)}</span></button>`).join('');
  const out = (p.talks.length ? `<h3>Planning meetings</h3>${btns(p.talks)}` : '')
    + (p.logs.length ? `<h3>Work logs</h3>${btns(p.logs)}` : '');
  return out || '<p class="hint">No meetings or logs yet.</p>';
}
function makeProject(name) {
  const n = esc(name);
  const el = document.createElement('article');
  el.className = 'proj';
  el.dataset.p = name;
  el.dataset.tab = 'thread';
  el.innerHTML = `
    <header class="vbar pbar">
      <button class="ibtn menu" data-do="toggleSide" aria-label="Open sidebar">${ic('panel')}</button>
      <div class="ptitle"><h1>${n}</h1><span class="pill" data-k="state"></span></div>
      <div class="pacts" role="group" aria-label="Agents on ${n}">
        <button class="b-claude" data-act="run_claude" aria-label="Run Claude">${ic('play')}<span class="lbl">Claude</span></button>
        <button class="b-agy" data-act="run_agy" aria-label="Run agy">${ic('play')}<span class="lbl">agy</span></button>
        <button class="primary" data-act="run_both" aria-label="Run both">${ic('play')}<span class="lbl">Both</span></button>
        <button data-act="meet" aria-label="Hold a planning meeting">${ic('people')}<span class="lbl">Meeting</span></button>
        <button class="ibtn danger" data-act="stop" aria-label="Stop agents on ${n}" data-tip="Stop">${ic('stop')}</button>
      </div>
    </header>
    <div class="ptabs"><div class="seg" role="radiogroup" aria-label="Show">
      <button role="radio" aria-checked="true" data-do="ptab" data-tab="thread">Agents</button>
      <button role="radio" aria-checked="false" data-do="ptab" data-tab="work">Work</button></div></div>
    <div class="pgrid">
      <div class="pthread">
        <div class="tscroll" data-k="scroll"><div class="tinner">
          <div class="pmeta" data-k="meta"></div>
          <div class="agentstrip" data-k="agents"></div>
          <div class="thread" data-k="thread" aria-live="polite"></div>
        </div></div>
        <div class="pdock">
          <div class="composer">
            <label for="q-${n}" class="sr">Message for ${n}</label>
            <textarea id="q-${n}" class="chat-in" data-k="q" rows="1"></textarea>
            <div class="c-tools">
              <div class="seg" role="radiogroup" aria-label="Mode">
                <button role="radio" aria-checked="true" data-do="pmode" data-mode="ask">Ask</button>
                <button role="radio" aria-checked="false" data-do="pmode" data-mode="task">Add task</button></div>
              <div class="seg" role="radiogroup" aria-label="Who answers" data-k="whoseg">
                <button role="radio" aria-checked="true" data-do="pwho" data-agent="claude">Claude</button>
                <button role="radio" aria-checked="false" data-do="pwho" data-agent="agy">agy</button></div>
              <button class="c-chip" data-do="explain" data-k="explain">What happened?</button>
              <span class="grow"></span>
              <button class="c-send" data-do="pSend" aria-label="Send">${ic('up')}</button>
            </div>
          </div>
        </div>
      </div>
      <aside class="ppanel" aria-label="Work on ${n}">
        <section class="pcard"><div class="pcard-h"><h2>Progress</h2></div><div data-k="stats"></div></section>
        <section class="pcard"><div class="pcard-h"><h2>Tasks</h2><button data-do="newTask">${ic('plus')}Add</button></div>
          <p class="hint" data-k="tasks_none"></p><ol class="tlist" data-k="tasks_open"></ol>
          <details class="donebox" data-k="donebox"><summary data-k="donesum"></summary><ol class="tlist" data-k="tasks_done"></ol></details></section>
        <section class="pcard"><div class="pcard-h"><h2>Plan</h2><button data-do="editPlan" aria-expanded="false">Edit</button></div>
          <div class="plantext" data-k="plan"></div>
          <div class="editor" data-k="editor" hidden>
            <label for="plan-${n}" class="hint">PLAN.md — the agents obey it above everything else.</label>
            <textarea id="plan-${n}" data-k="plan_ta" rows="12"></textarea>
            <div class="row"><button class="primary" data-do="savePlan">Save plan</button></div>
          </div></section>
        <section class="pcard"><div class="pcard-h"><h2>Repository</h2></div><div data-k="gh"></div></section>
        <section class="pcard files"><div class="pcard-h"><h2>Records</h2></div><div data-k="files"></div>
          <div class="graphrow" style="margin-top:12px"><button data-act="graphify">${ic('graph')}Build graph</button><span data-k="graphlink"></span></div></section>
      </aside>
    </div>`;
  const q = {};
  el.querySelectorAll('[data-k]').forEach(x => { q[x.dataset.k] = x; });
  const c = {el, q, planDirty: false, editing: false, mode: 'ask', agent: 'claude', name};
  q.plan_ta.addEventListener('input', () => { c.planDirty = true; });
  q.q.addEventListener('input', () => grow(q.q));
  syncPMode(c);
  return c;
}
function syncPMode(c) {
  const ask = c.mode === 'ask';
  c.q.whoseg.hidden = !ask; c.q.explain.hidden = !ask;
  c.q.q.placeholder = ask ? `Ask ${NAME[c.agent]} about ${c.name}…` : `Add a task to ${c.name}'s backlog…`;
}
function updateProject(c, p, forceBottom) {
  const q = c.q;
  setText(q.state, statusText(p));
  q.state.className = 'pill ' + statusPill(p);
  const g = p.github || {};
  setHTML(q.meta, `<span title="${esc(p.path)}">${esc(p.path.replace(/^\/home\/[^/]+/, '~'))}</span>
    <span>${ic('branch')}${esc(g.branch || '?')}</span>
    ${g.connected ? `<span>${ic('ext')}<a href="${esc(g.web)}" target="_blank" rel="noopener">GitHub</a></span>` : ''}
    ${p.next_task ? `<span>Next: ${esc(short(p.next_task, 70))}</span>` : ''}`);
  setHTML(q.agents, agentStrip(p));
  const sc = q.scroll, near = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 90;
  if ((setHTML(q.thread, threadHTML(p)) && near) || forceBottom) sc.scrollTop = sc.scrollHeight;
  setHTML(q.stats, progressCard(p));
  const all = p.all_tasks || [], open = all.filter(x => x.state !== 'x'), done = all.filter(x => x.state === 'x');
  setText(q.tasks_none, all.length ? (open.length ? '' : 'Nothing waiting. A meeting plans the next tasks.')
    : 'No tasks yet. Hold a meeting, or add one.');
  q.tasks_none.hidden = !!open.length;
  setHTML(q.tasks_open, taskItems(open));
  q.donebox.hidden = !done.length;
  setText(q.donesum, `${p.tasks.done} done`);
  setHTML(q.tasks_done, taskItems(done.slice().reverse()));
  setHTML(q.plan, p.plan ? esc(p.plan)
    : 'No plan yet, so the agents decide for themselves. Edit it to tell them what you want.');
  q.plan.classList.toggle('none', !p.plan);
  setHTML(q.gh, gitHTML(p));
  setHTML(q.files, filesHTML(p));
  setHTML(q.graphlink, p.codegraph.built
    ? `<a class="btn" href="/graph?p=${encodeURIComponent(p.name)}" target="_blank" rel="noopener">${ic('ext')}View graph · ${p.codegraph.nodes} nodes</a>` : '');
  // The plan editor follows the file until you start typing in it.
  if (!c.planDirty && document.activeElement !== q.plan_ta && q.plan_ta.value !== (p.plan_raw || '')) {
    q.plan_ta.value = p.plan_raw || '';
  }
  if (BUSY) lockActions(true);
}
function renderDetail() {
  const box = $('#detail'), p = SEL && byName(SEL);
  if (!p) {
    PROJ.forEach(c => c.el.remove());
    setHTML(box, `<header class="vbar"><button class="ibtn menu" data-do="toggleSide" aria-label="Open sidebar">${ic('panel')}</button>
      <div class="vtitle"><b>${esc(SEL || 'Project')}</b></div></header>
      <p class="lempty">${LOADED ? 'There is no project by that name.' : 'Loading…'} <a href="#/crew">See the crew</a>.</p>`);
    return;
  }
  let c = PROJ.get(p.name), fresh = false;
  if (!c) { c = makeProject(p.name); PROJ.set(p.name, c); fresh = true; }
  if (box.firstElementChild !== c.el) { box.replaceChildren(c.el); box._html = null; fresh = true; }
  updateProject(c, p, fresh);
}

// ---------------------------------------------------------------- overlays
// ---------------------------------------------------------------- dialogs hold the keyboard
// Whatever covers the page (a dialog, the settings panel, the sidebar on a phone) goes on this stack.
// The top one has focus, the rest of the page is inert, and closing it puts focus back where it was.
const TRAP = [];
let inerted = [];
const CAN_FOCUS = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),'
  + 'textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])';
const focusables = el => $$(CAN_FOCUS, el).filter(x => x.getClientRects().length && getComputedStyle(x).visibility !== 'hidden');
const trapTop = () => TRAP.length ? TRAP[TRAP.length - 1].el : null;
// The control to go back to; how to find it again if a refresh has rebuilt it.
function focusMark() {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const sel = el.id ? '#' + CSS.escape(el.id) : el.dataset && el.dataset.do
    ? `[data-do="${el.dataset.do}"]` + ['i', 'id', 'p'].filter(k => el.dataset[k] != null).map(k => `[data-${k}="${CSS.escape(el.dataset[k])}"]`).join('') : '';
  return {el, sel};
}
function setInert() {
  inerted.forEach(x => { x.inert = false; });
  inerted = [];
  for (let el = trapTop(); el && el !== document.body; el = el.parentElement) {
    for (const x of el.parentElement.children) {
      // the toast stays usable (Undo); a panel's own scrim stays clickable to close it
      if (x !== el && !x.inert && !x.matches('script,#toast,.scrim,.keys-scrim')) { x.inert = true; inerted.push(x); }
    }
  }
}
function focusInside(el, preferred) {
  const f = preferred || focusables(el)[0];
  if (f) { f.focus(); return; }
  el.tabIndex = -1; el.focus();               // nothing to press: the dialog itself takes the keyboard
}
function trapOn(el) {
  if (trapTop() === el) return;
  TRAP.push({el, back: focusMark()});
  setInert();
}
function trapOff(el) {
  const i = TRAP.findIndex(t => t.el === el);
  if (i < 0) return;
  const [gone] = TRAP.splice(i, 1);
  setInert();
  const back = gone.back;
  if (!back) return;
  const to = back.el.isConnected && back.el.getClientRects().length ? back.el : back.sel ? $(back.sel) : null;
  if (to && !to.closest('[inert]')) to.focus({preventScroll: true});
  else if (trapTop()) focusInside(trapTop());
}
function trapTab(e) {
  const top = trapTop(), f = focusables(top);
  if (!f.length) { e.preventDefault(); focusInside(top); return; }
  const first = f[0], last = f[f.length - 1], at = document.activeElement;
  if (!top.contains(at) || (e.shiftKey && (at === first || at === top))) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
  else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
}
function closeTop() {
  const top = trapTop();
  if (top.classList.contains('modal')) closeModal();
  else if (top.id === 'keyspanel') toggleKeys();
  else setSide(false);
}

function openModal(id) {
  const m = $('#' + id), open = $$('.modal').find(x => !x.hidden);
  if (open && open !== m) {                  // one dialog replaces another: keep the way back
    open.hidden = true;
    const t = TRAP.find(x => x.el === open);
    m.hidden = false;
    if (t) t.el = m;
    setInert();
  } else { m.hidden = false; trapOn(m); }
  focusInside(m, $('input,select,textarea', m) || $('.ibtn', m));
}
function closeModal() { $$('.modal').forEach(m => { if (!m.hidden) { m.hidden = true; trapOff(m); } }); }
async function openFile(f, label) {
  const c = $('#ovc');
  c.innerHTML = '<pre>Loading…</pre>';
  setText($('#ovt'), label);
  openModal('ov');
  try {
    const r = await fetch('/file?p=' + encodeURIComponent(f));
    $('pre', c).textContent = await r.text();
  } catch (e) { $('pre', c).textContent = 'Could not load it: ' + e; }
}

// ---------------------------------------------------------------- ask the agents
function rerenderProject(n) {
  const c = PROJ.get(n), p = byName(n);
  if (c && p) updateProject(c, p, true);
}
async function converse(n, agent, question, body) {
  const pending = {who: agent, text: '', pending: true};
  (CHAT[n] = CHAT[n] || []).push({who: 'you', text: question || 'What happened in the logs?'}, pending);
  rerenderProject(n);
  try {
    const j = await post(body);
    pending.text = j.reply || j.msg || 'No reply.';
    pending.err = !j.ok;
  } catch (e) { pending.text = 'Request failed: ' + e; pending.err = true; }
  pending.pending = false;
  rerenderProject(n);
}
async function pSend(n) {
  const c = PROJ.get(n), t = c && c.q.q;
  if (!t || !t.value.trim()) { if (t) t.focus(); return; }
  const text = t.value.trim();
  if (c.mode === 'task') {
    const j = await act('add_task', n, {text});
    if (j && j.ok && t.value.trim() === text) { t.value = ''; grow(t); }
    return;
  }
  t.value = ''; grow(t);
  converse(n, c.agent, text, {action: 'chat', project: n, agent: c.agent, text});
}

// ---------------------------------------------------------------- add a project
async function scanRepos() {
  const box = $('#scanlist');
  box.innerHTML = '<p class="hint" style="margin-top:16px">Looking through ~/Projects and your home folder…</p>';
  try {
    const j = await post({action: 'scan'});
    const f = j.found || [];
    if (!f.length) { box.innerHTML = '<p class="hint" style="margin-top:16px">No new git repos found. Everything is already added.</p>'; return; }
    const mine = f.filter(x => x.yours), other = f.filter(x => !x.yours);
    const row = x => `<div class="found${x.yours ? '' : ' theirs'}">
      <b>${esc(x.name)}</b>
      <span class="meta">${esc(x.branch)} branch, ${plural(+x.commits || 0, 'commit')}, ${x.owner ? 'owner ' + esc(x.owner) : 'local only'}</span>
      <span class="meta code">${esc(x.path)}</span>
      <button data-do="addProject" data-path="${esc(x.path)}">Add</button></div>`;
    box.innerHTML = (mine.length ? `<h3>Your repos</h3>${mine.map(row).join('')}` : '')
      + (other.length ? `<h3>Cloned from other people</h3>${other.map(row).join('')}` : '');
  } catch (e) { box.innerHTML = '<p class="hint">The scan failed: ' + esc(String(e)) + '</p>'; }
}
async function addProject(path) {
  await act('add_project', null, {path});
  if (!$('#m-add').hidden) scanRepos();
}

// ---------------------------------------------------------------- chat
// Chat with the free models (providers.py picks the model for each size),
// ask about an image, manage API keys, and make images where a provider has
// proved it can. Chats are kept in this browser only.
const WS = {task: '', tier: 'big', model: '', log: [], image: null, busy: false, stick: true, state: null, sites: [],
  tools: STORE.get('agx.tools', true),
  perm: ['auto', 'ask', 'plan'].includes(STORE.get('agx.perm', 'auto')) ? STORE.get('agx.perm', 'auto') : 'auto',
  rows: new Map(), id: null, project: null, mode: STORE.get('agx.mode', 'chat') === 'image' ? 'image' : 'chat'};
// Image mode: which engine draws, the shape, and whether a fast model first
// adds detail to the prompt. Kept per browser.
const IMG = Object.assign({engine: 'auto', aspect: '1:1', enhance: false}, STORE.get('agx.img', {}));
const ASPECT_NAME = {'1:1': 'Square', '16:9': 'Wide', '9:16': 'Tall', '4:3': '4:3', '3:4': '3:4', '3:2': '3:2', '2:3': '2:3'};
const IDEAS = ['A neon ramen stall on a rainy night, cinematic', 'Minimal logo for a coffee brand called Ember',
  'Isometric tiny hacker room, soft light, 3D render', 'Watercolour mountains at dawn',
  'Product photo of matte black headphones on slate'];
let GALLERY = null;          // the server's images, newest first, once loaded
let ASSIST = {skills: [], memory: []};   // skills, memory and search, from agent.py
async function loadAssistant() {
  try { const j = await post({action: 'assistant'}); if (j.ok) { ASSIST = j; renderAssistant(); } } catch (e) { /* later */ }
}
function renderAssistant() {
  const box = $('#assist');
  if (!box) return;
  const cat = ASSIST.mcp_catalog || [];
  const crews = ASSIST.crews || {};
  setHTML(box, `<p class="hint">In <b>Auto</b> mode the assistant searches the web (${esc(ASSIST.search || 'Wikipedia')}), drives Chrome,
      remembers things, runs non-dangerous commands, and loads skills without asking. Use <b>Shift+Tab</b> (or the header pill) to switch to Ask or Plan.
      ${ASSIST.sandbox ? '' : `<span class="is-warn">Code cannot be run in a sandbox yet: ${esc(ASSIST.no_sandbox || 'install the package bubblewrap')}</span>`}</p>
    <h4 class="as-h">Memory</h4>
    ${(ASSIST.memory || []).length ? `<ol class="mem">${ASSIST.memory.map((m, k) => `<li><span>${esc(m)}</span>
      <button class="ibtn xs" data-do="memForget" data-k="${k + 1}" aria-label="Forget this">${ic('x')}</button></li>`).join('')}</ol>`
      : '<p class="hint">Nothing yet. Tell the assistant "remember that…" or add a line here.</p>'}
    <div class="row"><input type="text" id="memadd" placeholder="I prefer Python and use Arch with kitty"><button data-do="memAdd">Remember</button></div>
    <h4 class="as-h">Skills <small>type / in the chat</small></h4>
    <div class="skills">${(ASSIST.skills || []).map(k => `<button class="skill" data-do="useSkill" data-skill="${esc(k.name)}">
      <b>/${esc(k.name)}</b><span>${esc(k.description)}</span></button>`).join('')}</div>
    ${cat.length ? `<h4 class="as-h">MCP Servers <small>${cat.filter(c => c.installed).length} installed</small></h4>
      <div class="mcp-grid">${cat.map(c => `<div class="mcp-pill${c.installed ? ' on' : ''}">
        <div class="mcp-meta"><b>${esc(c.title)}</b><small>${esc(c.category)}${c.runtime_ready ? '' : ' · needs ' + esc(c.command)}</small></div>
        <button class="btn sm ${c.installed ? 'plain' : ''}" data-do="${c.installed ? 'mcpRemove' : 'mcpInstall'}" data-id="${esc(c.id)}">${c.installed ? 'Remove' : 'Install'}</button>
      </div>`).join('')}</div>` : ''}
    ${crews.presets ? `<h4 class="as-h">Multi-Agent Crews <small>${crews.native_crewai ? 'CrewAI ready' : 'Built-in pipeline'}</small></h4>
      <div class="as-crews">${Object.entries(crews.presets).map(([k, roles]) => `<span class="crew-chip"><b>${esc(k)}</b>: ${esc(roles.join(' → '))}</span>`).join('')}</div>` : ''}`);
}
// Typing / at the start of the box lists the skills and /img.
function slashItems(q) {
  const items = [{name: 'img', description: 'draw a picture'}].concat(ASSIST.skills || []);
  return items.filter(x => ('/' + x.name).startsWith(q)).slice(0, 9);
}
function renderSlash() {
  const v = $('#wsq').value, m = $('#slashmenu');
  const show = /^\/[\w-]*$/.test(v) && WS.mode === 'chat';
  const items = show ? slashItems(v) : [];
  m.hidden = !items.length;
  if (items.length) setHTML(m, items.map(x => `<button class="mm-item" data-do="slashPick" data-name="${esc(x.name)}">
    <span>/${esc(x.name)}</span><small>${esc(x.description)}</small></button>`).join(''));
}
function closeSlash() { const m = $('#slashmenu'); if (m) m.hidden = true; }
// What a reply says while the model works; rotated every few seconds.
const VERB = ['Thinking', 'Routing', 'Reasoning', 'Weaving', 'Distilling', 'Untangling', 'Cross-checking',
  'Composing', 'Decoding', 'Synthesizing', 'Mulling', 'Calibrating', 'Sketching', 'Connecting dots'];
// One clock for every live counter and verb on the page.
setInterval(() => {
  const now = Date.now();
  $$('[data-t0]').forEach(x => { const v = String(Math.floor((now - +x.dataset.t0) / 1000)); if (x.textContent !== v) x.textContent = v; });
  $$('[data-verb]').forEach(x => {
    const t0 = +((x.closest('.wmsg') || x).querySelector('[data-t0]') || {dataset: {}}).dataset.t0 || now;
    const v = VERB[Math.floor((now - t0) / 2600) % VERB.length] + '…';
    if (x.textContent !== v) x.textContent = v;
  });
}, 250);
const TIER_NOTE = {small: 'fast and cheap', big: 'strongest reasoning', vision: 'understands images'};
let CHATS = STORE.get('agx.chats', []);       // [{id, title, at, log}]
// What one send may carry. ws_state reports the server's numbers; these are the same until it answers.
const LIM = {turns: 16, msg: 20000, total: 60000};
// "nvidia/nvidia/nemotron-…" reads badly; show the model, then where it runs.
const via = (prov, model) => `${model} via ${prov}`;
const viaRef = ref => { const i = (ref || '').indexOf('/'); return i < 0 ? ref : via(ref.slice(0, i), ref.slice(i + 1)); };
const viaShort = ref => { const i = (ref || '').indexOf('/'); return i < 0 ? ref : via(ref.slice(0, i), ref.slice(ref.lastIndexOf('/') + 1)); };

async function wsRefresh() {
  try {
    const j = await post({action: 'ws_state'});
    if (!j.ok) { toast(j.msg || 'The models did not load.', true); return; }
    WS.state = j;
    if (j.limits) Object.assign(LIM, {turns: j.limits.turns, msg: j.limits.message_chars, total: j.limits.total_chars});
    renderWsState(); renderTok();
  } catch (e) { toast('Models: ' + e, true); }
}
function renderWsState() {
  const s = WS.state;
  const guest = !s.setup && s.guest && !CHATS.length;         // before the first chat: what goes out, and to whom
  $('#firstrun').hidden = !s.setup && !guest;
  setText($('#firstrun span'), guest ? 'Ready, no key needed. The shared free models may keep what you type.'
    : 'One step left: AGX needs a model to talk to. A free key takes a minute.');
  setText($('#firstrun button'), guest ? 'Use my own key' : 'Add a key');
  $('#firstrun button').classList.toggle('primary', !guest);
  setHTML($('#tiers'), ['small', 'big', 'vision'].map(t => {
    const v = s.tiers[t] || {};
    return `<div><span>${t[0].toUpperCase() + t.slice(1)}</span>${v.provider
      ? `<span class="code">${esc(via(v.provider, v.model))}</span>` : '<span class="none">Nothing available</span>'}</div>`;
  }).join(''));
  renderTasks();
  renderModelPicker();
  renderWhy();
  const box = $('#provs');
  for (const r of s.providers) {
    let row = WS.rows.get(r.id);
    if (!row) { row = makeProvRow(r); WS.rows.set(r.id, row); box.appendChild(row.el); }
    updateProvRow(row, r);
  }
  renderEngines();
  renderImgMenu();
  setImgCount(s.image_count);
  if (VIEW === 'api') renderApi();
  syncSend();
}
// Each kind of work, plus Auto: as rows in the model menu and as starter
// chips under an empty chat. Active when chosen and no exact model is pinned.
function renderTasks() {
  const tasks = (WS.state && WS.state.tasks) || [];
  const active = id => !WS.model && WS.task === id;
  const auto = (WS.state && WS.state.tiers[WS.tier]) || {};
  const item = (id, label, sub) => `<button class="mm-item" role="radio" aria-checked="${active(id)}" data-do="task"
    data-task="${esc(id)}"><span>${esc(label)}</span><small>${esc(sub)}</small>${ic('check')}</button>`;
  setHTML($('#mmtasks'), item('', 'Auto', auto.provider ? 'by size · ' + via(auto.provider, auto.model) : 'by size')
    + tasks.map(t => item(t.id, t.label, t.provider ? via(t.provider, t.model) : 'no free model now')).join(''));
  const chip = (id, label) => `<button class="chip${active(id) ? ' on' : ''}" role="radio" aria-checked="${active(id)}"
    data-do="task" data-task="${esc(id)}">${esc(label)}</button>`;
  if (WS.mode === 'image') {
    $('#starters').setAttribute('role', 'group');
    setHTML($('#starters'), IDEAS.map(t => `<button class="chip idea" data-do="imgIdea">${esc(t)}</button>`).join(''));
  } else {
    $('#starters').setAttribute('role', 'radiogroup');
    setHTML($('#starters'), chip('', 'Auto') + tasks.map(t => chip(t.id, t.label)).join(''));
  }
}
function renderWhy() {
  const s = WS.state, line = $('#taskwhy');
  let mode = 'Auto', pill = 'Auto', size = '';
  if (WS.mode === 'image') {
    const e = engineById(IMG.engine);
    pill = `${e ? e.label : 'Auto'} · ${ASPECT_NAME[IMG.aspect] || IMG.aspect}`;
    setText($('#chatmode'), 'Image · ' + (e ? `${e.label}, ${e.note}` : 'best free engine, falls back on its own'));
    setHTML($('#cmodel'), esc(pill));
    $('#cmode').title = pill;
    return;
  }
  if (!s) { setText(line, 'Checking which models are available…'); return; }
  $('#sizewrap').hidden = !!(WS.model || WS.task);
  if (WS.model) {
    const m = (s.models || []).find(x => x.provider + '|' + x.model === WS.model);
    const [prov, model] = WS.model.split('|');
    setHTML(line, `Pinned to <b>${esc(via(prov, model))}</b>${m && m.resting ? ', which is resting — it may fall back' : ''}. Pick a kind of work above to unpin.`);
    mode = via(prov, model); pill = model;
  } else if (WS.task) {
    const t = (s.tasks || []).find(x => x.id === WS.task);
    setHTML(line, t && t.provider ? `Using <b>${esc(via(t.provider, t.model))}</b>. ${esc(t.why)}` : (t ? esc(t.why) : ''));
    mode = t && t.provider ? via(t.provider, t.model) : 'no model free';
    pill = t ? t.label : 'Task';
  } else {
    const v = s.tiers[WS.tier] || {};
    setHTML(line, v.provider
      ? `<b>${esc(WS.tier[0].toUpperCase() + WS.tier.slice(1))}</b>, ${TIER_NOTE[WS.tier]}: <b>${esc(via(v.provider, v.model))}</b> now.`
      : 'Nothing can answer at this size. Add a key or start Ollama.');
    mode = v.provider ? via(v.provider, v.model) : 'nothing free';
    pill = WS.tier[0].toUpperCase() + WS.tier.slice(1); size = ' model';
  }
  setText($('#chatmode'), mode);
  setHTML($('#cmodel'), esc(pill) + (size ? `<i>${size}</i>` : ''));
  $('#cmode').title = mode;
}
// Every model a ready provider offers, grouped by provider, so a specific one
// (say NVIDIA's newest GLM) can be picked by name.
function renderModelPicker() {
  const sel = $('#wsmodel'), list = WS.state.models || [];
  const groups = {};
  list.forEach(m => { (groups[m.label] = groups[m.label] || []).push(m); });
  setHTML(sel, '<option value="">Follow the kind of work</option>'
    + Object.entries(groups).map(([label, ms]) => `<optgroup label="${esc(label)} (${ms.length})">${ms.map(m =>
      `<option value="${esc(m.provider + '|' + m.model)}">${esc(m.model)} (${esc(m.tiers.join(', '))})${m.resting
        ? `, resting ${Math.ceil(m.resting / 60)} min` : ''}</option>`).join('')}</optgroup>`).join(''));
  if (WS.model && !list.some(m => m.provider + '|' + m.model === WS.model)) WS.model = '';
  if (sel.value !== WS.model) sel.value = WS.model;
  const cloud = (WS.state.providers || []).some(r => !r.local && r.ready);
  const hint = $('#cloudhint');
  hint.hidden = cloud;
  setText(hint, 'Only models on this machine are listed. A free NVIDIA key (build.nvidia.com) adds GLM-5.x, '
    + 'Kimi K3 and Qwen3 Coder 480B. Paste it under Providers.');
}
function makeProvRow(r) {
  const el = document.createElement('details');
  el.className = 'prov';
  el.dataset.prov = r.id;
  el.innerHTML = `<summary><b>${esc(r.label)}</b><span class="pill" data-k="pill"></span></summary>
    <div class="in">
      <p class="hint">${esc(r.blurb)}.${r.local ? '' : ` <a href="${esc(r.signup)}" target="_blank" rel="noopener">${r.cli ? 'Install opencode' : r.anon ? 'About it' : 'Get a key'}</a>`}</p>
      <div class="row">
        ${r.env ? `<input type="password" autocomplete="off" spellcheck="false" data-k="key"
          placeholder="Paste ${esc(r.env)}${r.prefix ? ' (starts ' + esc(r.prefix) + ')' : ''}" aria-label="${esc(r.label)} API key">
        <button data-do="keySave">Save key</button>` : ''}
        <button data-do="keyTest">Test</button>
      </div>
      <div class="tres" data-k="res"></div>
    </div>`;
  const q = {};
  el.querySelectorAll('[data-k]').forEach(x => { q[x.dataset.k] = x; });
  return {el, q};
}
function updateProvRow(row, r) {
  const t = r.test;
  const pill = r.local ? (r.ready ? ['ok', 'Running'] : ['warn', 'Not running'])
    : r.cli ? (r.ready ? (t && !t.ok ? ['bad', 'Test failed'] : ['ok', 'Free, no key']) : ['warn', 'Install opencode'])
    : r.cooling ? ['warn', `Resting ${r.cooling}s`]
    : r.anon ? (t ? (t.ok ? ['ok', 'Free, works'] : ['bad', 'Test failed']) : ['ok', 'Free, no key'])
    : !r.has_key ? ['', 'No key']
    : t && t.ok ? ['ok', 'Works'] : t ? ['bad', 'Test failed'] : ['', 'Key saved'];
  const pc = 'pill ' + pill[0];
  if (row.q.pill.className !== pc) row.q.pill.className = pc;
  setText(row.q.pill, pill[1]);
  let html = '';
  if (t) {
    html = `<div>${t.ok ? 'Tested' : 'Failed'} ${esc(t.at || '')}: ${esc(t.msg)}</div>`;
    if (t.tiers && Object.keys(t.tiers).length) {
      html += '<div class="tt">' + ['small', 'big', 'vision'].map(x => `${x}: ${esc(t.tiers[x] || 'none')}`).join(', ') + '</div>';
    }
  }
  const rc = 'tres' + (t && !t.ok ? ' bad' : '');
  if (row.q.res.className !== rc) row.q.res.className = rc;
  setHTML(row.q.res, html);
}
const engineById = id => ((WS.state && WS.state.images) || []).find(e => e.id === id);
function setImgCount(n) {
  if (typeof n !== 'number') return;
  setText($('#imgcount'), n ? String(n) : '');
}
// Every image engine and whether it can draw right now.
function renderEngines() {
  const list = (WS.state && WS.state.images) || [];
  setHTML($('#imgengines'), list.map(e => {
    const pill = !e.ready ? ['', 'Needs a key'] : e.resting ? ['warn', `Resting ${Math.ceil(e.resting / 60)} min`] : ['ok', 'Ready'];
    return `<div class="eng"><div><b>${esc(e.label)}</b><small>${esc(e.note)} · ${esc(e.provider)}</small></div>
      <span class="pill ${pill[0]}">${pill[1]}</span></div>`;
  }).join('') + '<p class="hint">Switch the composer to <b>Image</b> to draw. Auto uses the first ready engine and falls back on its own.</p>');
}
// The image options menu: engine, shape, enhance.
function renderImgMenu() {
  const list = (WS.state && WS.state.images) || [];
  const first = list.find(e => e.ready && !e.resting);
  const item = (id, label, sub, off) => `<button class="mm-item" role="radio" aria-checked="${IMG.engine === id}"
    data-do="imgEngine" data-engine="${esc(id)}"${off ? ' disabled' : ''}><span>${esc(label)}</span><small>${esc(sub)}</small>${ic('check')}</button>`;
  setHTML($('#imengines'), item('auto', 'Auto', first ? `best ready engine · ${first.label} now` : 'no engine ready')
    + list.map(e => item(e.id, e.label, e.ready ? (e.resting ? `resting ${Math.ceil(e.resting / 60)} min · ${e.note}` : e.note)
      : 'needs a key', !e.ready)).join(''));
  const aspects = (WS.state && WS.state.aspects) || Object.keys(ASPECT_NAME);
  setHTML($('#imaspects'), aspects.map(a => {
    const [w, h] = a.split(':').map(Number), k = 18 / Math.max(w, h);
    return `<button class="asp" role="radio" aria-checked="${IMG.aspect === a}" data-do="imgAspect" data-aspect="${a}">
      <i style="width:${(w * k).toFixed(1)}px;height:${(h * k).toFixed(1)}px"></i><span>${esc(ASPECT_NAME[a] || a)}</span></button>`;
  }).join(''));
  $('#imenhance').checked = !!IMG.enhance;
}
function saveImg() { STORE.set('agx.img', IMG); renderImgMenu(); renderWhy(); }
// Chat or Image: what the composer makes, plus Auto / Plan / Ask permission mode.
const PERM_ORDER = ['auto', 'plan', 'ask'];
const PERM_META = {
  auto: {short: 'Auto', icon: 'bolt', pill: 'Auto mode', tip: 'Auto mode · runs non-dangerous commands & browser actions automatically · Shift+Tab'},
  plan: {short: 'Plan', icon: 'plan', pill: 'Plan mode', tip: 'Plan mode · read-only exploration and planning · Shift+Tab'},
  ask:  {short: 'Ask',  icon: 'ask', pill: 'Ask mode',  tip: 'Ask mode · confirms browser clicks, code & shell commands · Shift+Tab'},
};
function setPerm(mode) {
  WS.perm = PERM_ORDER.includes(mode) ? mode : 'auto';
  STORE.set('agx.perm', WS.perm);
  const m = PERM_META[WS.perm];
  const comp = $('#composer'), cp = $('#cperm'), hp = $('#chatperm');
  if (comp) comp.dataset.perm = WS.perm;
  if (cp) {
    cp.dataset.perm = WS.perm;
    cp.dataset.tip = m.tip;
    cp.hidden = WS.mode === 'image';
    setText($('#cperml'), m.short);
    $('use', cp).setAttribute('href', '#i-' + m.icon);
    cp.setAttribute('aria-label', `${m.pill}. Press to change it`);
  }
  if (hp) {
    hp.dataset.perm = WS.perm;
    hp.dataset.tip = m.tip;
    hp.hidden = WS.mode === 'image';
    setText($('span', hp), m.pill);
    hp.setAttribute('aria-label', `${m.pill}. Press to change the mode`);       // the words are hidden on a phone
  }
}
function setMode(mode) {
  WS.mode = mode === 'image' ? 'image' : 'chat';
  STORE.set('agx.mode', WS.mode);
  $$('#cmodeseg button').forEach(b => b.setAttribute('aria-checked', String(b.dataset.mode === WS.mode)));
  const img = WS.mode === 'image';
  $('#composer').classList.toggle('imgmode', img);
  $('#cmode').setAttribute('aria-controls', img ? 'imgmenu' : 'modemenu');
  $('#cattach').dataset.tip = img ? 'Remix a picture' : 'Attach an image';
  setPerm(WS.perm);
  renderChatProject();               // the placeholder and greeting, for this mode and project
  closeMenu();
  renderTasks();
  renderWhy();
  if (WS.image) setAttachHint();
  syncSend();
}

// A small, safe Markdown renderer: fenced code (with Copy and a live HTML
// preview), headings, links, tables, quotes, rules, nested and task lists,
// inline code, bold, italic and strikethrough. Everything is escaped first.
function mdInline(src) {
  src = String(src).replace(/【\s*(https?:\/\/[^\s】]+)\s*】/g, (_, u) => {
    let h = u; try { h = new URL(u).hostname.replace(/^www\./, ''); } catch (e) { /* keep the URL */ }
    return `[${h}](${u})`;
  });
  const codes = [], lit = [];
  // \* \_ \` and friends are literal characters, not formatting
  let h = esc(String(src).replace(/\\([\\`*_{}\[\]()#+\-.!|~>])/g, (_, c) => { lit.push(c); return `\u0001${lit.length - 1}\u0001`; }))
    .replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  h = h.replace(/\[([^\]]+)\]\((https?:\/\/(?:[^\s()]|\([^\s()]*\))+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?])/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>')
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/(^|[^*\w])\*([^*\n<]+)\*(?!\w)/g, '$1<em>$2</em>')
    .replace(/(^|[^_\w])_([^_\n<]+)_(?!\w)/g, '$1<em>$2</em>')
    .replace(/~~(.+?)~~/g, '<s>$1</s>');
  return h.replace(/\u0000(\d+)\u0000/g, (_, n) => `<code>${codes[+n]}</code>`)
    .replace(/\u0001(\d+)\u0001/g, (_, n) => esc(lit[+n]));
}
function mdList(items) {
  let html = '';
  const stack = [];
  items.forEach(it => {
    while (stack.length && it.indent < stack[stack.length - 1].indent) html += `</li></${stack.pop().tag}>`;
    const top = stack[stack.length - 1];
    if (!top || it.indent > top.indent) { stack.push({indent: it.indent, tag: it.tag}); html += `<${it.tag}>`; }
    else html += '</li>';
    html += `<li${it.task ? ' class="task"' : ''}>${it.task ? `<span class="tick${it.done ? ' on' : ''}" aria-label="${it.done ? 'done' : 'to do'}"></span>` : ''}${mdInline(it.text)}`;
  });
  while (stack.length) html += `</li></${stack.pop().tag}>`;
  return html;
}
function mdBlocks(chunk) {
  const lines = chunk.split('\n'), para = [];
  let out = '', i = 0;
  const flush = () => { if (para.length) { out += `<p>${para.map(mdInline).join('<br>')}</p>`; para.length = 0; } };
  const cells = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  while (i < lines.length) {
    const l = lines[i];
    let m;
    if (!l.trim()) { flush(); i++; continue; }
    if ((m = l.match(/^\s*(#{1,6})\s+(.+?)\s*#*\s*$/))) {
      flush();
      const lv = Math.min(4, m[1].length + 1);
      out += `<h${lv} class="mdh">${mdInline(m[2])}</h${lv}>`; i++; continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flush(); out += '<hr>'; i++; continue; }
    if (/^\s*>/.test(l)) {
      flush();
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ''));
      out += `<blockquote>${mdBlocks(q.join('\n'))}</blockquote>`; continue;
    }
    if (/\|/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      flush();
      const head = cells(l), align = cells(lines[i + 1]).map(c => (/^:-+:$/.test(c) ? 'center' : /-:$/.test(c) ? 'right' : ''));
      i += 2;
      const rows = [];
      while (i < lines.length && /\|/.test(lines[i]) && lines[i].trim()) rows.push(cells(lines[i++]));
      const td = (t, k, tag) => `<${tag}${align[k] ? ` style="text-align:${align[k]}"` : ''}>${mdInline(t || '')}</${tag}>`;
      out += `<div class="mdtable"><table><thead><tr>${head.map((c, k) => td(c, k, 'th')).join('')}</tr></thead>
        <tbody>${rows.map(r => `<tr>${head.map((_, k) => td(r[k], k, 'td')).join('')}</tr>`).join('')}</tbody></table></div>`;
      continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) {
      flush();
      const items = [];
      while (i < lines.length) {
        const x = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
        if (x) {
          const t = x[3].match(/^\[([ xX])\]\s+(.*)$/);
          items.push({indent: x[1].replace(/\t/g, '    ').length, tag: /\d/.test(x[2]) ? 'ol' : 'ul',
            text: t ? t[2] : x[3], task: !!t, done: !!(t && t[1] !== ' ')});
          i++;
        } else if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && items.length) {
          items[items.length - 1].text += ' ' + lines[i++].trim();      // a wrapped item
        } else if (!lines[i].trim() && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i + 1] || '')) {
          i++;                                   // a blank line between items: still one list (1. 2. 3., not 1. 1. 1.)
        } else break;
      }
      out += mdList(items); continue;
    }
    para.push(l); i++;
  }
  flush();
  return out;
}
// Languages the sandbox can compile or run (agent.py LANGS), by fence name.
const RUNNABLE = {python: 'python', py: 'python', python3: 'python', javascript: 'javascript', js: 'javascript',
  node: 'javascript', bash: 'bash', sh: 'bash', shell: 'bash', c: 'c', cpp: 'cpp', 'c++': 'cpp', cc: 'cpp',
  java: 'java', go: 'go', golang: 'go', rust: 'rust', rs: 'rust'};
const decode64 = b => { try { return decodeURIComponent(escape(atob(b || ''))); } catch (e) { return ''; } };
// Mermaid blocks become diagrams once the reply is complete (loaded on first use).
let MERMAID = null;
async function renderMermaid() {
  const arts = $$('#wslog .artifact[data-lang="mermaid"]:not([data-drawn])');
  if (!arts.length) return;
  if (window.S?.offline) return;               // offline mode: keep Mermaid code readable without external CDN requests
  if (!MERMAID) {
    try {
      MERMAID = (await import('https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.esm.min.mjs')).default;
      MERMAID.initialize({startOnLoad: false, theme: 'dark', securityLevel: 'strict', fontFamily: 'inherit'});
    } catch (e) { return; }                  // offline: the code stays readable
  }
  for (const art of arts) {
    art.dataset.drawn = '1';
    try {
      const {svg} = await MERMAID.render('mmd' + Math.random().toString(36).slice(2), decode64(art.dataset.code));
      const v = document.createElement('div');
      v.className = 'art-diagram'; v.innerHTML = svg;
      $('.art-view', art).before(v);
      art.classList.add('has-diagram');
    } catch (e) { /* not valid Mermaid: leave the code */ }
  }
}
// ---------------------------------------------------------------- colour for code
// A small lexer, no library: comments, strings, numbers, keywords, a few literals. A language it
// does not know stays plain, and everything it prints goes through esc(), so code can never become markup.
const HL_KW = {
  py: 'and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case',
  js: 'async await break case catch class const continue debugger default delete do else enum export extends finally for from function if implements import in instanceof interface let new of private protected public readonly return static super switch this throw try type typeof var void while with yield',
  sh: 'if then else elif fi for while until do done case esac in function select return exit export local readonly unset source alias',
  c: 'auto break case catch char class const continue default delete do double else enum explicit extern float for friend goto if inline int long namespace new operator private protected public register return short signed sizeof static struct switch template this throw try typedef typename union unsigned using virtual void volatile while',
  java: 'abstract as break case catch class const continue default do else enum extends final finally for fun if implements import in instanceof interface is namespace new object override package private protected public return static super switch this throw throws try using val var void when while',
  go: 'break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var',
  rust: 'as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait type unsafe use where while',
  sql: 'ADD ALL ALTER AND AS ASC BETWEEN BY CASE COLUMN CREATE DEFAULT DELETE DESC DISTINCT DROP ELSE END EXISTS FROM FULL GROUP HAVING IN INDEX INNER INSERT INTO IS JOIN KEY LEFT LIKE LIMIT NOT ON OR ORDER OUTER PRIMARY REFERENCES RIGHT SELECT SET TABLE THEN UNION UNIQUE UPDATE VALUES VIEW WHEN WHERE WITH',
};
const HL_LIT = /^(?:true|false|null|None|True|False|undefined|nil|NaN|TRUE|FALSE|NULL)$/;
const HL_LANG = {py: 'py', python: 'py', python3: 'py', js: 'js', javascript: 'js', jsx: 'js', mjs: 'js', ts: 'js', typescript: 'js', tsx: 'js',
  json: 'json', jsonc: 'json', sh: 'sh', bash: 'sh', zsh: 'sh', shell: 'sh', console: 'sh', c: 'c', h: 'c', cpp: 'c', cc: 'c', 'c++': 'c',
  java: 'java', cs: 'java', csharp: 'java', kotlin: 'java', scala: 'java', go: 'go', golang: 'go', rust: 'rust', rs: 'rust', sql: 'sql',
  css: 'css', scss: 'css', html: 'html', htm: 'html', xml: 'html', svg: 'html', diff: 'diff', patch: 'diff'};
const HL_RE = (() => {
  const dq = String.raw`"(?:[^"\\\n]|\\.)*"?`, sq = String.raw`'(?:[^'\\\n]|\\.)*'?`, ch = String.raw`'(?:\\.|[^'\\\n])'`;
  const num = String.raw`\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\b`;
  const blk = String.raw`/\*[\s\S]*?(?:\*/|$)`, line = String.raw`//[^\n]*`, hash = String.raw`#[^\n]*`, word = String.raw`[A-Za-z_$][\w$]*`;
  const tpl = String.raw`\x60(?:[^\x60\\]|\\.)*\x60?`, raw = String.raw`\x60[^\x60]*\x60?`;
  const make = (c, s, extra) => new RegExp(`(?<c>${c})|${extra || ''}(?<s>${s})|(?<n>${num})|(?<w>${word})`, 'g');
  return {
    py: make(hash, String.raw`(?:[rbfuRBFU]{0,2})(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$))|${dq}|${sq}`),
    js: make(`${line}|${blk}`, `${dq}|${sq}|${tpl}`),
    sh: make(hash, `${dq}|${sq}`),
    c: make(`${line}|${blk}`, `${dq}|${ch}`),
    java: make(`${line}|${blk}`, `${dq}|${ch}`),
    go: make(`${line}|${blk}`, `${dq}|${ch}|${raw}`),
    rust: make(`${line}|${blk}`, `${dq}|${ch}`),
    sql: make(`--[^\n]*|${blk}`, `${sq}|${dq}`),
    json: make('(?!)', dq, String.raw`(?<k>"(?:[^"\\\n]|\\.)*"(?=\s*:))|`),
    css: new RegExp(String.raw`(?<c>${blk})|(?<s>${dq}|${sq})|(?<k>@[\w-]+)|(?<n>#[\da-fA-F]{3,8}\b|\b\d+(?:\.\d+)?(?:px|em|rem|%|vh|vw|s|ms|deg|fr)?\b)`, 'g'),
    html: new RegExp(String.raw`(?<c><!--[\s\S]*?(?:-->|$))|(?<t><\/?[A-Za-z][^<>]*>?)`, 'g'),
  };
})();
const HL_SET = Object.fromEntries(Object.entries(HL_KW).map(([k, v]) => [k, new Set(v.split(' '))]));
function hl(code, lang) {
  code = String(code);
  const key = HL_LANG[String(lang || '').toLowerCase()];
  if (!key || code.length > 60000) return esc(code);
  const span = (c, t) => `<span class="tok-${c}">${esc(t)}</span>`;
  if (key === 'diff') {
    return code.split('\n').map(l => {
      const c = /^\+(?!\+\+)/.test(l) ? 'add' : /^-(?!--)/.test(l) ? 'del' : /^@@/.test(l) ? 'c' : '';
      return c ? span(c, l) : esc(l);
    }).join('\n');
  }
  const re = HL_RE[key], kw = HL_SET[key];
  let out = '', at = 0, m;
  re.lastIndex = 0;
  while ((m = re.exec(code))) {
    if (!m[0]) { re.lastIndex++; continue; }
    if (m.index > at) out += esc(code.slice(at, m.index));
    at = m.index + m[0].length;
    const g = m.groups;
    if (g.t != null) {                       // an html tag: its name and its quoted values
      out += esc(m[0]).replace(/^(&lt;\/?)([\w:-]+)/, '$1<span class="tok-k">$2</span>')
        .replace(/(=\s*)(&quot;.*?&quot;|&#39;.*?&#39;)/g, '$1<span class="tok-s">$2</span>');
    } else if (g.c != null) out += span('c', m[0]);
    else if (g.s != null) out += span('s', m[0]);
    else if (g.k != null) out += span(key === 'json' ? 'f' : 'k', m[0]);
    else if (g.n != null) out += span('n', m[0]);
    else if (g.w != null) {
      const w = m[0];
      out += HL_LIT.test(w) ? span('l', w) : kw && kw.has(key === 'sql' ? w.toUpperCase() : w) ? span('k', w) : esc(w);
    }
  }
  return out + esc(code.slice(at));
}
function mdLite(src) {
  const blocks = String(src).split(/```/);
  let out = '';
  blocks.forEach((chunk, i) => {
    if (i % 2) {                             // inside a fenced code block
      const nl = chunk.indexOf('\n');
      const lang = (nl >= 0 ? chunk.slice(0, nl) : '').trim().toLowerCase();
      const code = (nl >= 0 ? chunk.slice(nl + 1) : chunk).replace(/\n$/, '');
      const runnable = /^(html|svg|xml|htm)$/.test(lang) ||
        (!lang && /<(!doctype|html|svg|body|div|canvas|script|style|h[1-6]|p|ul|table)[\s>]/i.test(code));
      const label = lang ? lang.toUpperCase() : (runnable ? 'HTML' : 'CODE');
      let b64 = ''; try { b64 = btoa(unescape(encodeURIComponent(code))); } catch (e) { b64 = ''; }
      const exec = RUNNABLE[lang];
      out += `<div class="artifact" data-code="${b64}" data-run="${runnable ? 1 : 0}" data-lang="${esc(exec || lang)}" data-hl="${esc(lang)}">
        <div class="art-bar"><span class="art-lang">${esc(label)}</span>
          ${runnable && b64 ? '<button class="art-btn" data-do="artRun">Preview</button>' : ''}
          ${exec && b64 ? `<button class="art-btn run" data-do="artExec" title="Run in the sandbox: no network, 20 s">${ic('play')}Run</button>` : ''}
          ${lang === 'mermaid' ? '<button class="art-btn" data-do="artToggle">Code</button>' : ''}
          <button class="art-btn" data-do="artCopy">${ic('copy')}Copy</button></div>
        <div class="art-view"><pre><code>${hl(code, lang)}</code></pre></div></div>`;
      return;
    }
    out += mdBlocks(chunk);
  });
  return out || '<p></p>';
}
function ratio(a) { const [w, h] = String(a || '1:1').split(':'); return `${+w || 1}/${+h || 1}`; }
function genHTML(m, i) {
  const meta = m.meta || {};
  const by = `<div class="by">${m.err ? 'Could not draw it' : 'AGX'}${m.pending ? `<small>drawing${m.engineLabel ? ' with ' + esc(m.engineLabel) : ''}</small>`
    : meta.engine_label ? `<small>${esc(meta.engine_label)} · ${meta.width}×${meta.height} · ${meta.seconds} s</small>` : ''}</div>`;
  let pic;
  if (m.pending) {
    pic = `<figure class="gimg pending" style="aspect-ratio:${ratio(m.aspect)}"><span class="gload">${ic('image')}
      <span>${m.remix ? 'Reading the picture, then drawing' : 'Drawing'} · <span data-tick>${Math.round((Date.now() - (m.t0 || Date.now())) / 1000)}</span> s</span></span></figure>`;
  } else if (m.image) {
    pic = `<figure class="gimg" style="aspect-ratio:${meta.width ? meta.width + '/' + meta.height : ratio(m.aspect)}">
      <img src="${esc(m.image)}" alt="${esc(m.prompt || 'Drawn image')}" data-do="openImg" data-i="${i}" loading="lazy"></figure>`;
  } else pic = m.err ? `<div class="body">${esc(m.content)}</div>`
    : m.imgGone ? '<p class="note">The image was not kept in history.</p>' : '';
  const acts = m.image && !m.pending ? `<div class="wacts">
      <a class="btn art-btn" href="${esc(m.image)}" download>${ic('download')}Save</a>
      <button data-do="imgVary" data-i="${i}">${ic('dice')}Vary</button>
      <button data-do="imgRemix" data-i="${i}">${ic('wand')}Remix</button>
      <button data-do="imgAsk" data-i="${i}">${ic('eye')}Ask about it</button>
      <button data-do="imgCopy" data-i="${i}">${ic('copy')}Prompt</button></div>`
    : m.err && !m.pending ? `<div class="wacts"><button data-do="imgRetry" data-i="${i}">${ic('cycle')}Try again</button></div>` : '';
  const enh = meta.final_prompt && meta.final_prompt !== meta.prompt
    ? `<p class="note">${meta.remix ? 'Redrawn as' : 'Enhanced to'}: ${esc(meta.final_prompt)}</p>` : '';
  return `<div class="wmsg ai gen${m.err ? ' err' : ''}" data-i="${i}"><span class="av agx" aria-hidden="true">${ic('ai')}</span><div>
    ${pic}${enh}<div class="mfoot">${by}${acts}</div></div></div>`;
}
// The line a reply shows before its first word: a morphing X, a verb with a
// light running through it, the model once known, and the seconds so far.
function thinkHTML(m) {
  return `<div class="think"><span class="xspin" aria-hidden="true"></span><span class="shim"${m.status ? '' : ' data-verb'}>${esc(m.status || VERB[0])}…</span>
    <small>${m.model ? esc(viaShort(m.model)) + ' · ' : ''}<span data-t0="${m.t0 || Date.now()}">0</span>s · Esc to stop</small></div>`;
}
const TOOL_ICON = {web_search: 'search', read_url: 'ext', browser: 'globe', remember: 'ai', use_skill: 'file', run_code: 'play',
  computer: 'monitor', draw: 'image', run_command: 'term', read_file: 'file', write_file: 'pen', edit_file: 'pen', list_files: 'folder', make_dir: 'folder',
  find_files: 'search', search_files: 'search', search_chats: 'chat', knowledge_search: 'search', project_note: 'note', remind: 'bell', heard: 'chat2', command_output: 'term', stop_command: 'stop', todo: 'check'};
const toolText = s => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>');           // commands in a label read as code, not with their backticks
function toolLabel(t) {
  const a = t.args || {};
  if (t.name === 'browser') {
    const v = {open: 'Opening', click: 'Clicking', type: 'Typing', scroll: 'Scrolling', read: 'Reading', screenshot: 'Looking at',
      select: 'Choosing', press: 'Pressing a key', back: 'Going back', find: 'Finding'}[a.action] || 'Browsing';
    let host = '';
    try { host = a.url ? new URL(/^https?:/.test(a.url) ? a.url : 'https://' + a.url).hostname : ''; } catch (e) { /* not a url */ }
    return `${v}${host ? ' ' + host : a.action === 'screenshot' ? ' the page' : ''}…`;
  }
  if (t.name === 'web_search') return `Searching “${short(a.query || '', 60)}”…`;
  if (t.name === 'read_url') { try { return `Reading ${new URL(a.url).hostname}…`; } catch (e) { return 'Reading a page…'; } }
  if (t.name === 'computer') return ({status: 'Checking the computer', screenshot: 'Taking a screenshot', lock: 'Locking the screen',
    volume: `Setting the volume to ${a.value}%`, brightness: `Setting the brightness to ${a.value}%`, mute: 'Muting',
    unmute: 'Turning the sound on', play: 'Playing', pause: 'Pausing',
    play_pause: 'Play / pause', next: 'Next track', previous: 'Previous track', cancel: 'Calling it off',
    sleep: 'Putting it to sleep', reboot: 'Restarting', poweroff: 'Shutting down'}[a.after ? '' : a.action]
    || (a.after ? 'Setting that for later' : 'Using the computer')) + '…';
  if (t.name === 'remember') return 'Remembering…';
  if (t.name === 'draw') return 'Drawing…';
  if (t.name === 'use_skill') return `Loading the ${a.name || ''} skill…`;
  return t.name + '…';
}
// The assistant's checklist, as it ticks things off.
function todoHTML(items) {
  if (!items || !items.length) return '';
  return `<ul class="todo" aria-label="Checklist">${items.map(t => `<li class="${esc(t.status)}">${t.status === 'done' ? ic('check') : '<i></i>'}<span>${esc(t.text)}</span></li>`).join('')}</ul>`;
}
function toolsHTML(m) {
  const tools = m.tools || [], shots = tools.filter(t => t.media);
  return `<div class="tools">${tools.map(t => `<span class="tchip${t.running ? ' run' : ''}${t.err ? ' bad' : ''}">
      ${ic(TOOL_ICON[t.name] || 'ai')}<span>${toolText(t.label)}</span></span>`).join('')}</div>`
    + (shots.length ? `<div class="tshots">${shots.slice(-4).map(t => `<a${t.name === 'draw' ? ' class="drawn"' : ''} href="${esc(t.media)}" target="_blank" rel="noopener"
      title="${esc(t.label)}"><img src="${esc(t.media)}" alt="${esc(t.label)}" loading="lazy"></a>`).join('')}</div>` : '');
}
// The pages an answer was read from, under the answer.
function sourcesHTML(m) {
  const srcs = [], seen = new Set(), host = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u; } };
  (m.tools || []).forEach(t => (t.sources || []).forEach(x => { if (x.url && !seen.has(x.url)) { seen.add(x.url); srcs.push(x); } }));
  return srcs.length && !m.streaming ? `<div class="srcs"><span>Sources</span>${srcs.slice(0, 6).map(x =>
    `<a href="${esc(x.url)}" target="_blank" rel="noopener" title="${esc(x.title)}">${esc(host(x.url))}</a>`).join('')}</div>` : '';
}
// A browser step waiting for the user: Yes / Always (this site, this chat) / No.
const ANSWERED = {y: 'Allowed', a: 'Allowed on this site for this chat', n: 'Not allowed', none: 'No answer'};
function asksHTML(m) {
  return (m.asks || []).map(a => `<div class="askcard${a.answer ? ' done' : ''}" data-aid="${esc(a.aid)}">
    <div class="ask-q">${ic(a.code ? 'pen' : 'globe')}<span>${esc(a.question)}</span></div>
    ${a.code && a.said ? `<pre class="ask-pre" tabindex="0" aria-label="What it wants to do">${esc(a.said)}</pre>` : a.desktop ? `<pre class="ask-pre ask-desktop" tabindex="0" aria-label="Exactly what will happen">${esc(a.said)}</pre>`
      : a.said ? `<div class="ask-said">“${esc(a.said)}”${a.submit ? ' ⏎' : ''}</div>` : ''}
    ${a.answer ? `<div class="ask-ans ${a.answer === 'n' || a.answer === 'none' ? 'no' : 'yes'}">${ic(a.answer === 'n' || a.answer === 'none' ? 'x' : 'check')}${esc(ANSWERED[a.answer] || a.answer)}</div>`
      : `<div class="ask-row"><button class="btn sm primary" data-do="wsAnswer" data-aid="${esc(a.aid)}" data-ans="y">${ic('check')}Yes</button>
      ${a.desktop || a.code ? '' : `<button class="btn sm" data-do="wsAnswer" data-aid="${esc(a.aid)}" data-ans="a">${a.label ? 'Always for ' + esc(a.label) : 'Always on ' + esc(a.site || 'this site')}</button>`}
      <button class="btn sm ghost" data-do="wsAnswer" data-aid="${esc(a.aid)}" data-ans="n">${ic('x')}No</button></div>`}
  </div>`).join('');
}
const lastOf = role => { for (let k = WS.log.length - 1; k >= 0; k--) if (WS.log[k].role === role) return k; return -1; };
function msgHTML(m, i) {
  if (m.role === 'assistant' && m.kind === 'gen') return genHTML(m, i);
  if (m.role === 'user') {
    const edit = m.kind === 'text' && m.content && !WS.busy
      ? `<div class="wacts you-acts">${i === lastOf('user') ? `<button data-do="editMsg" data-i="${i}">${ic('pen')}Edit</button>` : ''}
        <button data-do="copyMsg" data-i="${i}">${ic('copy')}Copy</button></div>` : '';
    return `${edit ? '<div class="youwrap">' : ''}<div class="wmsg you${m.kind === 'gen' ? ' gen' : ''}" data-i="${i}">${m.kind === 'gen' ? `<span class="ytag">${ic(m.image ? 'wand' : 'image')}${m.image ? 'Remix' : 'Image'}</span>` : m.skill ? `<span class="ytag">${ic('file')}${esc(m.skill)} skill</span>` : ''}${m.content ? `<div class="body">${esc(m.content)}</div>` : ''}${m.files ? `<div class="ufiles">${m.files.map(f =>
      `<span class="fchip">${ic('doc')}<b>${esc(f.name)}</b><small>${esc(fsize(f.size || 0))}</small></span>`).join('')}</div>` : ''}
      ${m.image ? `<img src="${esc(m.image)}" alt="Attached image">` : m.imgGone ? '<p class="note">An image was attached (not kept in history).</p>' : ''}</div>${edit ? edit + '</div>' : ''}`;
  }
  const ext = m.image ? (m.image.match(/^data:image\/(\w+)/) || [, 'png'])[1].replace('jpeg', 'jpg') : '';
  const body = m.streaming && !m.content ? thinkHTML(m)
    : m.err ? esc(m.content) : m.content ? (m.streaming ? caretIn(mdLite(m.content)) : mdLite(m.content)) : '';
  const last = i === lastOf('assistant');
  const meta = [m.model ? `<span title="${esc(viaRef(m.model))}">${esc(viaShort(m.model))}</span>` : '', m.tier ? esc(m.tier) : '', m.secs ? m.secs + ' s' : ''].filter(Boolean).join(' · ');
  return `<div class="wmsg ai${m.err ? ' err' : ''}" data-i="${i}"><span class="av agx${m.streaming ? ' busy' : ''}" aria-hidden="true">${ic('ai')}</span><div>
    ${m.tools && m.tools.length ? toolsHTML(m) : ''}${m.asks && m.asks.length ? asksHTML(m) : ''}
    ${todoHTML(m.todo)}
    ${body ? `<div class="body${m.streaming && !m.content ? ' thinking' : ''}">${body}</div>` : ''}
    ${m.stopped ? '<p class="note">Stopped.</p>' : m.note && m.content ? `<p class="note">${esc(m.note)}</p>` : ''}
    ${m.image ? `<img src="${esc(m.image)}" alt="Made image">` : m.imgGone ? '<p class="note">The image was not kept in history.</p>' : ''}
    ${sourcesHTML(m)}
    <div class="mfoot"><div class="by">${m.err ? 'Error' : 'AGX'}${meta && !(m.streaming && !m.content) ? `<small>${meta}</small>` : ''}</div>
    ${!m.streaming && !m.pending ? `<div class="wacts">
      ${m.content && !m.err ? `<button data-do="copyMsg" data-i="${i}">${ic('copy')}Copy</button>` : ''}
      ${last && !WS.busy && m.plan && m.content && !m.err ? `<button data-do="planGo">${ic('check')}Carry it out</button>` : ''}
      ${m.changed && !WS.busy ? `<button data-do="undoFiles" data-i="${i}">${ic('back')}Undo its changes</button>` : ''}
      ${last && !WS.busy ? `<button data-do="retryMsg" data-i="${i}">${ic('cycle')}${m.err ? 'Try again' : 'Regenerate'}</button>` : ''}
      ${m.kind === 'gen' && m.image ? `<a class="btn art-btn" href="${esc(m.image)}" download="agx-image.${ext}">Save image</a>` : ''}</div>` : ''}</div>
  </div></div>`;
}
// The caret of a reply still being written sits at the end of its last line, not on a line of its own.
function caretIn(html) {
  const c = '<span class="caret"></span>', at = html.search(/<\/(?:p|li|h[1-6])>\s*(?:<\/[ou]l>\s*)*$/);
  return at < 0 ? html + c : html.slice(0, at) + c + html.slice(at);
}
// The first message: the chat box glides from the home down to its place while the glass frosts over.
function boxGlide(was) {
  const el = $('.cwrap'), dy = was.top - el.getBoundingClientRect().top;
  if (Math.abs(dy) < 24 || document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  el.animate([{transform: `translateY(${dy}px)`}, {transform: 'none'}], {duration: 520, easing: 'cubic-bezier(.65,0,.2,1)'});
}
function renderWsLog() {
  const el = $('#wslog'), seen = WS.rendered || 0;
  const home = WS.log.length === 0, was = !home && $('#chat').classList.contains('is-empty') ? $('.cwrap').getBoundingClientRect() : null;
  $('#chat').classList.toggle('is-empty', home);
  $('#chatmore').hidden = home;
  if ($('#view-chat').classList.contains('home') !== home) {
    $('#view-chat').classList.toggle('home', home);
    if (home && typeof hudFetch === 'function') { deckClock(); hudFetch(); }
    if (typeof wallPlay === 'function') { wallPlay(); homeShade(); }
  }
  el.innerHTML = WS.log.map(msgHTML).join('');
  if (was) boxGlide(was);
  $$('[data-i]', el).forEach(x => { if (+x.dataset.i >= seen && x.parentNode === el) x.classList.add('enter'); });
  $$('.youwrap', el).forEach(x => { const m = x.querySelector('[data-i]'); if (m && +m.dataset.i >= seen) x.classList.add('enter'); });
  WS.rendered = WS.log.length;
  const c = CHATS.find(x => x.id === WS.id);
  setText($('#chattitle'), c ? c.title : 'New chat');
  renderTok();
  stickBottom();
  renderMermaid();
}
// While a reply streams, only its own message is redrawn, so a preview open
// higher up the chat keeps running.
function renderWsMsg(i) {
  const old = $(`#wslog > [data-i="${i}"]`);
  if (!old) { renderWsLog(); return; }
  old.outerHTML = msgHTML(WS.log[i], i);
  stickBottom();
  if (!WS.log[i].streaming) renderMermaid();
}
function stickBottom() { if (WS.stick) { const s = $('#chatscroll'); s.scrollTop = s.scrollHeight; } syncToBottom(); }
if (window.ResizeObserver) new ResizeObserver(() => { if (WS.stick && WS.log.length) stickBottom(); }).observe($('#wslog'));
function syncToBottom() {
  const s = $('#chatscroll'), far = s.scrollHeight - s.scrollTop - s.clientHeight > 160;
  $('#tobottom').hidden = !(far && WS.log.length);
}
// The earlier turns a send could carry, as the model reads them.
const chatTurns = () => WS.log.filter(m => !m.err && !m.pending && m.kind === 'text' && (m.content || m.files))
  .map(m => ({role: m.role, content: [withFiles(m.content, m.files)].concat((m.also || []).map(t => '(added while you worked:) ' + t)).join('\n\n')}));
// The newest turns that fit what one send may carry, next to the message going out. The server keeps
// the last LIM.turns of them, each cut at LIM.msg, all together under LIM.total.
function fitHistory(turns, sent) {
  let room = LIM.total - Math.min(sent.length, LIM.msg);
  const out = [];
  for (let k = turns.length - 1; k >= 0 && out.length < LIM.turns - 1; k--) {
    const n = Math.min(turns[k].content.length, LIM.msg);
    if (n > room) break;
    room -= n; out.unshift(turns[k]);
  }
  while (out.length && out[0].role === 'assistant') out.shift();    // the model starts from a question
  return out;
}
// What the next send would carry, to the same rules: an estimate at about 4 characters a token.
function renderTok() {
  const el = $('#tokline'), turns = chatTurns(), draft = withFiles($('#wsq').value.trim(), WS.files);
  const kept = fitHistory(turns, draft), left = turns.length - kept.length;
  const chars = kept.reduce((n, m) => n + Math.min(m.content.length, LIM.msg), 0) + Math.min(draft.length, LIM.msg);
  const over = draft.length > LIM.msg;
  const send = $('#composer .c-send');
  if (!chars) { el.textContent = ''; el.className = 'c-tok'; el.removeAttribute('title'); send.removeAttribute('title'); return; }
  const k = n => (n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(/\.0$/, '') + 'k' : String(n));
  el.textContent = `~${k(Math.ceil(chars / 4))} / ${k(Math.round(LIM.total / 4))}${over ? ' · too long' : left ? ' · trimmed' : ''}`;
  el.className = 'c-tok' + (over ? ' bad' : left ? ' warn' : chars < LIM.total * .6 ? ' low' : '');
  el.title = `About ${Math.ceil(chars / 4).toLocaleString()} tokens go with your next message (an estimate at 4 characters each). `
    + `One send carries up to ${LIM.total.toLocaleString()} characters.`
    + (left ? ` ${plural(left, 'earlier message')} ${left === 1 ? 'is' : 'are'} left out to fit.` : '')
    + (over ? ` This message alone is ${draft.length.toLocaleString()} characters, over the ${LIM.msg.toLocaleString()} one message may hold.` : '');
  send.title = WS.busy ? 'Stop' : `Send · about ${el.textContent.slice(1)} tokens`;
}
// Chats are saved on the AGX machine (state/chats), shared with the agx
// terminal client; this browser keeps a copy for speed.
let CHATS_LOADED = false;
async function loadChats() {
  try {
    const j = await post({action: 'chat_list'});
    if (!j.ok) return;
    const server = (j.chats || []).filter(c => !DELQ.has(c.id)), ids = new Set(server.map(c => c.id));
    for (const c of CHATS) {                   // chats only this browser had: keep them
      if (!ids.has(c.id) && c.log && c.log.length) {
        post({action: 'chat_save', chat: {id: c.id, title: c.title, at: c.at, log: c.log, source: 'web'}});
        server.push({id: c.id, title: c.title, at: c.at, source: 'web'});
      }
    }
    CHATS = server.map(x => Object.assign({}, CHATS.find(c => c.id === x.id) || {}, x)).sort((a, b) => (b.at || 0) - (a.at || 0));
    CHATS_LOADED = true;
    renderSideChats();
    if (location.hash.startsWith('#/c/') && !WS.id) route();
  } catch (e) { /* offline: the browser's copy still works */ }
}
function saveChat(keepAt) {
  const kept = u => typeof u === 'string' && u.startsWith('/media/');
  const log = WS.log.filter(m => !m.streaming && !m.pending).map(m => ({role: m.role, content: m.content, model: m.model,
    tier: m.tier, kind: m.kind, err: m.err, stopped: m.stopped || undefined, note: m.note, prompt: m.prompt, aspect: m.aspect, meta: m.meta, skill: m.skill, files: m.files, t: m.t, also: m.also,
    tools: m.tools && m.tools.map(t => ({name: t.name, label: t.label, err: t.err, sources: t.sources})),
    image: kept(m.image) ? m.image : undefined, imgGone: !!((m.image && !kept(m.image)) || m.imgGone)}));
  if (!log.length) return;
  chatId();
  let c = CHATS.find(x => x.id === WS.id);
  if (!c) {
    const first = log.find(m => m.role === 'user');
    c = {id: WS.id, title: short((first && (first.content || (first.files || []).map(f => f.name).join(', '))) || 'Image chat', 60)};
    CHATS.unshift(c);
  }
  if (WS.todo) c.todo = WS.todo;
  c.log = log; if (!keepAt || !c.at) c.at = Date.now();
  if (WS.project) c.project = WS.project;
  CHATS.sort((a, b) => b.at - a.at);
  STORE.set('agx.chats', CHATS.slice(0, 40));
  post({action: 'chat_save', chat: {id: c.id, title: c.title, at: c.at, log, source: c.source || 'web',
    project: c.project || undefined, todo: WS.todo && WS.todo.length ? WS.todo : undefined}}).catch(() => {});
  renderSideChats();
  setText($('#chattitle'), c.title);
}
// A chat from agx: its pictures are files in state/images, served as /media/.
function fromStore(m) {
  m = Object.assign({}, m);
  if (m.image && !/^(\/media\/|data:)/.test(m.image)) {
    const f = m.image.split('/').pop();
    m.image = /^\d{8}-\d{6}-[0-9a-f]{6}\.(png|jpg|webp)$/.test(f) ? '/media/' + f : undefined;
  }
  if (m.kind === 'image') m.kind = m.role === 'assistant' ? 'gen' : 'text';
  if (Array.isArray(m.tools) && m.tools.length && typeof m.tools[0] === 'string') m.tools = m.tools.map(t => ({name: '', label: t}));
  return m;
}
function openChat(id) {
  if (WS.id === id) return;
  const c = CHATS.find(x => x.id === id);
  if (!c && !CHATS_LOADED) return;              // the list is still loading
  if (!c || WS.busy) { history.replaceState(null, '', WS.id ? '#/c/' + WS.id : '#/'); return; }
  WS.id = id; WS.todo = (CHATS.find(x => x.id === id) || {}).todo || null;
  WS.project = c.project || null;
  renderChatProject();
  const show = log => { WS.log = log.map(fromStore); WS.stick = true; WS.rendered = WS.log.length; renderWsLog(); };
  if (c.log) { show(c.log); return; }
  WS.log = []; renderWsLog();
  post({action: 'chat_get', id}).then(j => {
    if (j.ok && WS.id === id) { c.log = (j.chat && j.chat.log) || []; show(c.log); }
  });
}
function dayLabel(t) {
  const d = new Date(t), today = new Date(); today.setHours(0, 0, 0, 0);
  const days = Math.floor((today - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5);
  return days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : days < 7 ? 'This week' : 'Earlier';
}
// Pinned chats (this browser only) sit above the rest; the panel's search box
// narrows both to titles that contain what you type.
const PINS = new Set(STORE.get('agx.pins', []));
// A phone chat runs on for weeks under its first message ("hi"): the latest thing asked in it says more.
function chatLabel(c) {
  const title = (c.title || '').trim(), last = (c.last || '').trim();
  if (last && (c.source === 'whatsapp' || c.source === 'telegram' || title.length <= 4)) return last;
  return title || last || 'Untitled';
}
const CHAT_FROM = {cli: 'Terminal', telegram: 'Telegram', whatsapp: 'WhatsApp', web: 'Web'};
// The home screen: the last few chats, one tap from carrying on.
function renderDeckRecent() {
  const box = $('#deckrecent');
  if (!box) return;
  const list = CHATS.filter(c => c.id !== WS.id && !DELQ.has(c.id)).slice(0, 3);
  box.hidden = !list.length;
  setHTML(box, list.length ? `<p class="dr-h">Pick up where you left off</p><div class="dr-list">${list.map(c => {
    const icon = c.project ? 'folder' : c.source === 'cli' ? 'term' : c.source === 'telegram' ? 'send' : c.source === 'whatsapp' ? 'phone' : 'chat';
    return `<a class="dr-item" href="#/c/${encodeURIComponent(c.id)}">${ic(icon)}<span class="dr-t">${esc(chatLabel(c))}</span>
      <span class="dr-m">${esc(CHAT_FROM[c.source] || 'Web')} · ${esc(rel(c.at))}</span></a>`; }).join('')}</div>` : '');
}
function chatRow(c, n = 1) {
  const pinned = PINS.has(c.id);
  return `<div class="chatrow${pinned ? ' pinned' : ''}">
      <a class="srow${VIEW === 'chat' && WS.id === c.id ? ' on' : ''}" href="#/c/${encodeURIComponent(c.id)}" title="${esc(c.title)}">
        ${c.project ? `<span class="chat-ic" title="In ${esc(projName(c.project))}">${ic('folder')}</span>` : c.source === 'cli' ? `<span class="chat-ic" title="From the terminal">${ic('term')}</span>` : c.source === 'telegram' ? `<span class="chat-ic" title="From Telegram">${ic('send')}</span>` : c.source === 'whatsapp' ? `<span class="chat-ic" title="From WhatsApp">${ic('phone')}</span>` : (c.log || []).some(m => m.kind === 'gen') ? `<span class="chat-ic">${ic('image')}</span>` : `<span class="chat-ic">${ic('chat')}</span>`}<span class="nm">${esc(chatLabel(c))}</span>${n > 1 ? `<span class="nm-n" title="${n} chats with this name. Search for it to see each one.">${n}</span>` : ''}</a>
      <button class="ibtn pin" data-do="pinChat" data-id="${esc(c.id)}" aria-pressed="${pinned}" aria-label="${pinned ? 'Unpin' : 'Pin'} chat ${esc(c.title)}">${ic('pin')}</button>
      <button class="ibtn x" data-do="delChat" data-id="${esc(c.id)}" aria-label="Delete chat ${esc(c.title)}">${ic('x')}</button></div>`;
}
// Search covers what was said, not only titles: the title filter answers at once, then the
// server's full-text search (agent.search_chats) adds chats that only mention it inside.
const CHATQ = {q: '', ids: new Map(), t: 0, seq: 0};
function chatSearch() {
  const q = ($('#chatq') ? $('#chatq').value : '').trim();
  clearTimeout(CHATQ.t);
  if (q.length < 2) { CHATQ.q = ''; CHATQ.ids = new Map(); renderSideChats(); return; }
  renderSideChats();
  const seq = ++CHATQ.seq;
  CHATQ.t = setTimeout(async () => {
    const j = await post({action: 'chat_search', q, limit: 60});
    if (seq !== CHATQ.seq) return;               // a newer search is on its way
    CHATQ.q = q.toLowerCase();
    CHATQ.res = j.results || [];
    CHATQ.ids = new Map(CHATQ.res.map(r => [r.id, r.snippet || '']));
    renderSideChats();
  }, 220);
}
function renderSideChats() {
  const q = ($('#chatq') ? $('#chatq').value : '').trim().toLowerCase();
  const inside = CHATQ.q === q ? CHATQ.ids : new Map();
  const hit = c => !q || (c.title || '').toLowerCase().includes(q) || (c.last || '').toLowerCase().includes(q) || inside.has(c.id);
  const pins = CHATS.filter(c => PINS.has(c.id) && hit(c));
  $('#pinsec').hidden = !pins.length;
  setHTML($('#sidepins'), pins.map(chatRow).join(''));
  const known = new Set(CHATS.map(c => c.id));    // older chats past the loaded list still turn up
  const older = q ? (CHATQ.res || []).filter(r => inside.has(r.id) && !known.has(r.id))
    .map(r => ({id: r.id, title: r.title || 'Untitled', project: r.project, at: Date.parse(r.when) || 0})) : [];
  // Ten chats in a row with one name (a routine, a test run again and again) read as one row with a count;
  // a search lists each of them.
  const rows = [];
  CHATS.filter(c => !PINS.has(c.id) && hit(c)).concat(older).forEach(c => {
    const g = dayLabel(c.at || Date.now()), key = chatLabel(c), prev = rows[rows.length - 1];
    if (!q && prev && prev.key === key && prev.g === g) prev.n++;
    else rows.push({c, g, key, n: 1});
  });
  const rest = rows.slice(0, q ? 60 : 30);
  let group = '';
  setHTML($('#sidechats'), rest.length ? rest.map(({c, g, n}) => {
    const head = g !== group ? `<p class="side-day">${g}</p>` : '';
    group = g;
    return head + chatRow(c, n);
  }).join('') : `<p class="side-empty">${q ? `No chats mention “${esc(q)}”.` : 'Your chats show up here.'}</p>`);
  renderDeckRecent();
}
// A deleted chat leaves the list at once but stays on the server for a few seconds, so Undo is a real undo.
const DELQ = new Map();
function purgeChat(id) {
  const d = DELQ.get(id);
  if (!d) return;
  clearTimeout(d.t); DELQ.delete(id);
  fetch('/action', {method: 'POST', headers: HDR, body: JSON.stringify({action: 'chat_delete', id}), keepalive: true}).catch(() => {});
}
function deleteChat(id) {
  const open = WS.id === id;
  if (DELQ.has(id)) return;
  if (open && WS.busy) { toast('Wait for the reply first.', true); return; }
  DELQ.set(id, {chat: CHATS.find(c => c.id === id), t: setTimeout(() => purgeChat(id), 8000)});
  CHATS = CHATS.filter(c => c.id !== id);
  STORE.set('agx.chats', CHATS);
  if (open) newChat();
  renderSideChats();
  toast('Chat deleted', false, {label: 'Undo', run: () => undeleteChat(id, open)});
}
function undeleteChat(id, open) {
  const d = DELQ.get(id);
  if (!d) return;
  clearTimeout(d.t); DELQ.delete(id);
  if (d.chat) { CHATS.push(d.chat); CHATS.sort((a, b) => (b.at || 0) - (a.at || 0)); STORE.set('agx.chats', CHATS); renderSideChats(); }
  else loadChats();
  if (open) go('#/c/' + encodeURIComponent(id));
}
addEventListener('pagehide', () => [...DELQ.keys()].forEach(purgeChat));
// The open chat as a file: Markdown to read, or JSON to keep every field.
function exportChat(kind) {
  const c = CHATS.find(x => x.id === WS.id) || {title: 'Chat'};
  const log = WS.log.filter(m => !m.err && !m.pending && !m.streaming && (m.content || m.image || m.files));
  const day = new Date().toLocaleDateString('en-CA'), title = c.title || 'Chat';
  const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'chat';
  let text, type;
  if (kind === 'json') {
    text = JSON.stringify({app: 'AGX', id: c.id || null, title, exported: new Date().toISOString(), messages: log.map(m => ({
      role: m.role, content: m.content || '', model: m.model || undefined, secs: m.secs || undefined,
      files: m.files ? m.files.map(f => ({name: f.name, size: f.size})) : undefined,
      tools: m.tools && m.tools.length ? m.tools.map(t => t.label) : undefined, stopped: m.stopped || undefined}))}, null, 2) + '\n';
    type = 'application/json';
  } else {
    const md = [`# ${title}`, '', `*Exported from AGX on ${day} · ${plural(log.length, 'message')}*`, ''];
    log.forEach(m => {
      md.push(m.role === 'user' ? '## You' : `## AGX${m.model ? ' · ' + viaRef(m.model) : ''}`, '',
        m.content || (m.image ? '*(a picture)*' : ''));
      if (m.files) md.push('', 'Attached: ' + m.files.map(f => f.name).join(', '));
      if (m.stopped) md.push('', '*(stopped)*');
      md.push('');
    });
    text = md.join('\n'); type = 'text/markdown';
  }
  const a = document.createElement('a'), url = URL.createObjectURL(new Blob([text], {type: type + ';charset=utf-8'}));
  a.href = url; a.download = `agx-${slug}-${day}.${kind === 'json' ? 'json' : 'md'}`;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
  toast(kind === 'json' ? 'Saved as JSON' : 'Saved as Markdown');
}
function newChat() {
  if (WS.busy) { toast('Wait for the reply first.', true); return; }
  WS.log = []; WS.id = null; WS.todo = null; WS.rendered = 0; WS.project = null; WS.sites = [];
  renderWsLog(); renderChatProject();
  go('#/');
  $('#wsq').focus();
}
// A new chat inside a project, optionally sending its first question.
function startProjectChat(slug, text) {
  if (WS.busy) { toast('Wait for the reply first.', true); return; }
  WS.log = []; WS.id = null; WS.todo = null; WS.rendered = 0; WS.project = slug;
  renderWsLog(); renderChatProject(); setMode('chat');
  go('#/');
  const t = $('#wsq');
  if (text) { t.value = text; grow(t); syncSend(); $('#pjq').value = ''; grow($('#pjq')); wsSend(); } else t.focus();
}
function stopGen() {
  if (WS.ctrl) { WS.ctrl.abort(); WS.stopped = true; }
}
// The chat's id, from its first message on: files changed in it can be put back by it.
function chatId() {
  if (!WS.id) {
    WS.id = Date.now().toString(36);
    if (VIEW === 'chat') history.replaceState(null, '', '#/c/' + WS.id);
  }
  return WS.id;
}
// Said while AGX works: it takes it along at its next step.
async function steer(ta) {
  const text = ta.value.trim();
  const j = await post({action: 'ws_steer', run: WS.run, text}).catch(() => null);
  if (!j || !j.ok) { toast('It has just finished. Send that as a new message.', true); return; }
  if (ta.value.trim() === text) { ta.value = ''; grow(ta); }
  syncSend();
}
async function wsSend() {
  if (WS.busy && WS.ctrl && WS.run && $('#wsq').value.trim()) { steer($('#wsq')); return; }
  if (WS.busy && WS.ctrl) { stopGen(); return; }
  if (WS.busy) { toast('Wait for the reply first.', true); return; }
  const ta = $('#wsq'), text = ta.value.trim(), image = WS.image && WS.image.url, files = WS.files.slice();
  if (!text && !image && !files.length) { ta.focus(); return; }
  micStop();
  const cmd = text.match(/^\/(img|image|imagine|draw)\b\s*([\s\S]*)$/i);
  if (WS.mode === 'image' || cmd) { imgSend(cmd ? cmd[2].trim() : text); return; }
  let ask = text, skill = '';
  const sm = text.match(/^\/([\w-]+)\s+([\s\S]+)$/);
  if (sm && (ASSIST.skills || []).some(x => x.name === sm[1])) { skill = sm[1]; ask = sm[2].trim(); }
  const sent = withFiles(ask, files);
  if (sent.length > LIM.msg) {           // the server would cut it silently, so say so first and keep the draft
    toast(`That message is ${sent.length.toLocaleString()} characters; one message may hold ${LIM.msg.toLocaleString()}. `
      + (files.length ? 'Attach less, or ask about a part of it.' : 'Shorten it, or send it in parts.'), true);
    return;
  }
  closeMenu(); closeSlash();
  const history = fitHistory(chatTurns(), sent);
  const pending = {role: 'assistant', content: '', kind: 'text', streaming: true, t0: Date.now()};
  WS.log.push({role: 'user', content: ask, image, kind: 'text', skill: skill || undefined, files: files.length ? files : undefined, t: Date.now()}, pending);
  const at = WS.log.length - 1;
  ta.value = '';
  grow(ta);
  unattach();
  WS.files = []; renderFiles();
  WS.stick = true;
  renderWsLog();
  WS.busy = true; WS.stopped = false;
  WS.ctrl = new AbortController();
  const chat = chatId();
  WS.run = WS.tools && !image && !WS.model && !WS.task ? chat + '.' + Date.now().toString(36) : null;
  pending.plan = WS.perm === 'plan' || undefined;
  syncSend();
  const msgs = history.concat([{role: 'user', content: sent}]);
  _voiceStreamReset();
  // Stream one attempt; return true if any text arrived. A model that answers
  // nothing or a dropped connection is not a dead end — we fall back to Auto.
  const once = async body => {
    pending.content = ''; pending.model = null; pending.err = false; pending.status = pending.note = undefined; once.err = null;
    let got = false;
    try {
      const r = await fetch('/stream', {method: 'POST', headers: HDR, body: JSON.stringify(body), signal: WS.ctrl.signal});
      if (!r.ok || !r.body) throw new Error('HTTP ' + r.status);
      const reader = r.body.getReader(), dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const {value, done} = await reader.read();
        if (done) break;
        buf += dec.decode(value, {stream: true});
        let nl;
        while ((nl = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
          if (!line) continue;
          let j; try { j = JSON.parse(line); } catch (e) { continue; }
          if (j.model) { pending.model = j.model; pending.status = undefined; renderWsMsg(at); }
          else if (j.delta) { pending.content += j.delta; got = true; _voiceFeedDelta(j.delta); paint(at); }
          else if (j.status) { pending.status = j.status; renderWsMsg(at); }       // what is being waited for
          else if (j.at) WS.log[at - 1].t = j.at;                                  // the server's clock: a phone's may be off
          else if (j.note) pending.note = j.note;                                  // said under the finished reply
          else if (j.tool) {
            (pending.tools = pending.tools || []).push({name: j.tool.name, label: toolLabel(j.tool), running: true});
            renderWsMsg(at);
          } else if (j.tool_done) {
            const t = (pending.tools || []).find(x => x.running && x.name === j.tool_done.name);
            if (t) Object.assign(t, {running: false, label: j.tool_done.summary, err: !!j.tool_done.error,
              sources: j.tool_done.sources, media: j.tool_done.media});
            if (j.tool_done.todo) WS.todo = pending.todo = j.tool_done.todo;
            if (j.tool_done.changed) pending.changed = (pending.changed || 0) + 1;
            renderWsMsg(at);
          } else if (j.heard) {                // what you said meanwhile
            const u = WS.log[at - 1];
            (u.also = u.also || []).push(j.heard);
            (pending.tools = pending.tools || []).push({name: 'heard', label: j.heard});
            renderWsMsg(at);
          } else if (j.ask) {                  // the browser wants to click or type: Yes / Always / No
            (pending.asks = pending.asks || []).push(Object.assign({}, j.ask));
            renderWsMsg(at);
          } else if (j.asked) {
            const a = (pending.asks || []).find(x => x.aid === j.asked.aid);
            if (a) a.answer = j.asked.answer || 'none';
            if (j.asked.answer === 'a' && j.asked.site && !WS.sites.includes(j.asked.site)) WS.sites.push(j.asked.site);
            renderWsMsg(at);
          }
        }
      }
    } catch (e) { once.err = e.name === 'AbortError' ? null : e; }     // a network drop is told apart below
    return got;
  };
  const project = WS.project || undefined;
  let got = await once({tier: WS.tier, task: WS.task, model: WS.model, image, messages: msgs, skill, tools: WS.tools, project, chat, run: WS.run || undefined,
    sites: WS.sites, mode: WS.perm, voice_mode: VOICE.live});
  const unreachable = () => once.err instanceof TypeError;       // fetch could not reach the server at all
  if (!got && !WS.stopped && !unreachable()) {             // empty, errored or dropped: retry once on Auto
    _voiceStreamReset();
    renderWsMsg(at);
    got = await once({tier: image ? 'vision' : 'big', task: '', model: '', image, messages: msgs, project, chat, run: WS.run || undefined,
      sites: WS.sites, mode: WS.perm, voice_mode: VOICE.live});
  }
  if (WS.stopped) {
    pending.stopped = true;
    if (!got) pending.content = '';
  } else if (!got) {
    pending.content = unreachable()
      ? 'Can’t reach AGX right now. Check that it is running, then press Regenerate to send this again.'
      : WS.state && WS.state.setup ? 'AGX has no model it can use right now. Add a free key in Settings, under Providers: NVIDIA (build.nvidia.com) or Groq (console.groq.com). opencode and Ollama work without one.'
      : 'No model could answer just now. Give it another go, or switch models under Models & keys.';
    pending.err = true;
  }
  pending.streaming = false;
  pending.secs = ((Date.now() - pending.t0) / 1000).toFixed(1);
  if (paint.q) { cancelAnimationFrame(paint.q); paint.q = 0; }   // a late repaint would undo the final one
  WS.busy = false; WS.ctrl = null; WS.run = null;
  syncSend();
  renderWsLog();
  saveChat();
  if (!pending.stopped && !pending.err && pending.content) _voiceFlushRemainder(pending.content);
  else _voiceOnQueueDone();
}
// Streaming can deliver hundreds of pieces a second; repaint once a frame.
function paint(i) {
  if (paint.q) return;
  paint.q = requestAnimationFrame(() => { paint.q = 0; renderWsMsg(i); });
}
// Draw (or remix) a picture into the chat. The server saves it, so the chat
// keeps its address and the gallery shows it too.
async function imgSend(prompt, over) {
  if (WS.busy) { toast('Wait for the last one to finish.', true); return; }
  const o = Object.assign({engine: IMG.engine, aspect: IMG.aspect, enhance: IMG.enhance, seed: null,
    remix: WS.image ? WS.image.url : null}, over || {});
  if (!prompt && !o.remix) { $('#wsq').focus(); toast('Describe the picture first.', true); return; }
  closeMenu();
  const e = engineById(o.engine);
  WS.log.push({role: 'user', kind: 'gen', content: prompt || 'Redraw it', image: o.remix || undefined});
  const pending = {role: 'assistant', kind: 'gen', pending: true, aspect: o.remix ? '1:1' : o.aspect, prompt,
    remix: !!o.remix, t0: Date.now(), engineLabel: e ? e.label : ''};
  WS.log.push(pending);
  const at = WS.log.length - 1;
  if (!over || !('remix' in over)) { $('#wsq').value = ''; grow($('#wsq')); unattach(); }
  WS.stick = true;
  if (VIEW !== 'chat') go(WS.id ? '#/c/' + WS.id : '#/');
  renderWsLog();
  WS.busy = true; syncSend();
  const timer = setInterval(() => {
    const t = $(`#wslog > [data-i="${at}"] [data-tick]`);
    if (t) t.textContent = Math.round((Date.now() - pending.t0) / 1000);
  }, 500);
  try {
    const j = await post({action: 'ws_image', prompt, engine: o.engine, aspect: o.aspect, enhance: o.enhance,
      seed: o.seed, remix: o.remix});
    if (j.ok) Object.assign(pending, {image: j.image.url, meta: j.image, model: j.image.model, aspect: j.image.aspect});
    else Object.assign(pending, {content: j.msg || 'No engine could draw it.', err: true});
  } catch (err) { Object.assign(pending, {content: 'Request failed: ' + err, err: true}); }
  clearInterval(timer);
  pending.pending = false;
  pending.retry = {prompt, o};
  WS.busy = false; syncSend();
  renderWsMsg(at);
  saveChat();
  if (pending.image) { GALLERY = null; setImgCount((+$('#imgcount').textContent || 0) + 1); }
}
function setAttachHint() {
  if (!WS.image) return;
  setText($('#attach .hint'), WS.mode === 'image'
    ? `${WS.image.name} — will be remixed. Describe what should change.`
    : `${WS.image.name} — questions about it go to a vision model.`);
}
// Attach a picture that is already on the server (a drawn one).
function attachURL(url, name) {
  WS.image = {url, name};
  const a = $('#attach');
  $('img', a).src = url;
  a.hidden = false;
  setAttachHint();
  syncSend();
}

// ---------------------------------------------------------------- gallery
async function loadGallery(force) {
  if (GALLERY && !force) { renderGallery(); return; }
  if (!GALLERY) setHTML($('#gallery'), `<div class="gcols">${['1/1', '16/9', '3/4', '4/3', '1/1', '9/16', '3/2', '16/9']
    .map(r => `<div class="gtile skel" style="aspect-ratio:${r}"></div>`).join('')}</div>`);
  try {
    const j = await post({action: 'ws_gallery'});
    GALLERY = j.images || [];
  } catch (e) { GALLERY = GALLERY || []; toast('Images: ' + e, true); }
  setImgCount(GALLERY.length);
  renderGallery();
}
function renderGallery() {
  const n = GALLERY.length;
  setText($('#galsub'), n ? `${plural(n, 'image')} · drawn here, in the terminal and through the API` : 'Everything AGX has drawn');
  if (!n) {
    setHTML($('#gallery'), `<div class="gempty">${ic('image')}<h2>Nothing drawn yet</h2>
      <p>Describe one in the chat box, or run <code>agx img "a fox"</code></p>
      <button class="btn primary" data-do="newImage">${ic('image')}Make the first one</button></div>`);
    return;
  }
  setHTML($('#gallery'), `<div class="gcols">${GALLERY.map((m, k) => `<button class="gtile" data-do="galOpen" data-k="${k}"
      aria-label="${esc(short(m.prompt, 90))}" style="aspect-ratio:${m.width || 1}/${m.height || 1}">
      <img src="${esc(m.url)}" alt="" loading="lazy">
      <span class="gcap"><span>${esc(short(m.prompt, 110))}</span><small>${esc(m.engine_label || m.engine)} · ${esc(ago(m.at))}</small></span>
    </button>`).join('')}</div>`);
}
// The lightbox shows one picture from the gallery or the chat.
let LB = null;
function openLightbox(m, from) {
  LB = {m, from};
  $('#lbimg').src = m.url;
  $('#lbimg').alt = m.prompt || 'Image';
  setText($('#m-img-t'), m.remix ? 'Remix' : 'Image');
  setText($('#lbprompt'), m.prompt || '');
  const rows = [['Engine', m.engine_label || m.engine], ['Model', m.model], ['Size', m.width ? `${m.width} × ${m.height}` : ''],
    ['Seed', m.seed], ['Took', m.seconds != null ? m.seconds + ' s' : ''], ['Made', [m.at, m.source ? 'from the ' + (m.source === 'cli' ? 'terminal' : m.source) : ''].filter(Boolean).join(' · ')],
    ['Change', m.remix], ['Drawn from', m.final_prompt && m.final_prompt !== m.prompt ? m.final_prompt : '']];
  setHTML($('#lbmeta'), rows.filter(r => r[1]).map(r => `<dt>${esc(r[0])}</dt><dd>${esc(r[1])}</dd>`).join(''));
  setHTML($('#lbacts'), `<a class="btn primary" href="${esc(m.url)}" download>${ic('download')}Download</a>
    <a class="btn" href="${esc(m.url)}" target="_blank" rel="noopener">${ic('ext')}Full size</a>
    <button data-do="lbVary">${ic('dice')}Vary</button>
    <button data-do="lbRemix">${ic('wand')}Remix</button>
    <button data-do="lbAsk">${ic('eye')}Ask about it</button>
    <button data-do="lbPrompt">${ic('pen')}Use prompt</button>
    ${m.id ? `<button class="danger" data-do="lbDelete">${ic('trash')}Delete</button>` : ''}`);
  openModal('m-img');
}

// ---------------------------------------------------------------- API & terminal
const API_TAB = {cur: STORE.get('agx.apitab', 'curl')};
function codeBlock(code, lang) {
  let b64 = ''; try { b64 = btoa(unescape(encodeURIComponent(code))); } catch (e) { b64 = ''; }
  return `<div class="artifact" data-code="${b64}"><div class="art-bar"><span class="art-lang">${esc(lang)}</span>
    <button class="art-btn" data-do="artCopy">${ic('copy')}Copy</button></div>
    <div class="art-view"><pre><code>${esc(code)}</code></pre></div></div>`;
}
function renderApi() {
  const box = $('#apidoc'), base = location.origin + '/v1', s = WS.state;
  const tok = TOKEN, masked = hush(tok);
  const tokFile = (s && s.token_file) || '~/agx/state/token', hdr = `-H "Authorization: Bearer $(cat ${tokFile})"`;
  const ex = {
    curl: ['bash', `# chat, streamed, best free model with fallback
curl ${base}/chat/completions ${hdr} \\
  -H "Content-Type: application/json" \\
  -d '{"model":"agx/auto","stream":true,"messages":[{"role":"user","content":"Explain DNS in 3 lines"}]}'

# an image, saved and returned as a link
curl ${base}/images/generations ${hdr} \\
  -H "Content-Type: application/json" \\
  -d '{"prompt":"a red fox in snow, golden hour","aspect":"16:9","response_format":"url"}'`],
    python: ['python', `import os
from openai import OpenAI   # pip install openai

agx = OpenAI(base_url="${base}",
             api_key=open(os.path.expanduser("${tokFile}")).read().strip())

# any model from /v1/models; agx/* names pick and fall back on their own
for chunk in agx.chat.completions.create(model="agx/code", stream=True,
        messages=[{"role": "user", "content": "Write a Python port scanner"}]):
    print(chunk.choices[0].delta.content or "", end="")

img = agx.images.generate(model="flux-fast", prompt="isometric tiny server room",
                          size="1344x768", response_format="url")
print(img.data[0].url)`],
    js: ['javascript', `const r = await fetch("${base}/chat/completions", {
  method: "POST",
  headers: {"Authorization": "Bearer " + AGX_TOKEN, "Content-Type": "application/json"},
  body: JSON.stringify({model: "agx/auto", messages: [{role: "user", content: "hi"}]}),
});
console.log((await r.json()).choices[0].message.content);`],
    agx: ['bash', `agx                                 # chat in the terminal (/img draws, /see reads a picture)
agx "why is my build slow?"          # one answer
git diff | agx -m code "review this"
agx img "neon ramen stall" -a 16:9   # draws inline in kitty
agx see screenshot.png "what is wrong here?"
agx remix photo.jpg "make it night"
agx models · agx status · agx gallery · agx crew
agx task SignFlow "fix the login bug" · agx run SignFlow both
# from another machine on your tailnet
AGX_URL=https://<this-machine>.ts.net AGX_TOKEN=<token> agx`],
    opencode: ['json', `// ~/.config/opencode/opencode.json — AGX as a provider inside opencode
{
  "$schema": "https://opencode.ai/config.json",
  "provider": {
    "agx": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "AGX",
      "options": {
        "baseURL": "${base}",
        "apiKey": "{file:${tokFile}}"
      },
      "models": {
        "agx/auto": {"name": "AGX auto"},
        "agx/code": {"name": "AGX code"},
        "agx/reason": {"name": "AGX reasoning"}
      }
    }
  }
}`],
  };
  if (!ex[API_TAB.cur]) API_TAB.cur = 'curl';
  const tabs = [['curl', 'curl'], ['python', 'Python'], ['js', 'JavaScript'], ['agx', 'Terminal'], ['opencode', 'opencode']];
  const routes = [['GET', '/v1/models', 'Every model and image engine you can name'],
    ['POST', '/v1/chat/completions', 'Chat, streamed or not. image_url parts go to a vision model'],
    ['POST', '/v1/images/generations', 'Draw: prompt, model, size or aspect, n, seed, response_format'],
    ['POST', '/v1/images/edits', 'Remix a picture (JSON: image as a data: URL or /media/ path, prompt)'],
    ['GET', '/v1/images', 'The gallery, newest first'],
    ['GET', '/v1/health', 'Which providers and engines are ready'],
    ['POST', '/action', 'The dashboard itself: run agents, add tasks, meetings (X-AGX-Token)']];
  const t = (s && s.tasks) || [], tiers = (s && s.tiers) || {};
  const now = (p, m) => (p ? `<span class="code">${esc(via(p, m))}</span>` : '<span class="none">nothing free now</span>');
  const aliases = [['agx/auto', 'Best free model, falls back on its own', now((tiers.big || {}).provider, (tiers.big || {}).model)]]
    .concat(t.filter(x => x.id !== 'vision').map(x => [`agx/${x.id}`, x.label, now(x.provider, x.model)]))
    .concat(['small', 'vision'].map(k => [`agx/${k}`, k === 'small' ? 'Fastest' : 'Reads pictures', now((tiers[k] || {}).provider, (tiers[k] || {}).model)]));
  const engines = ((s && s.images) || []).map(e => [e.id, `${e.label} · ${e.note}`, e.ready ? (e.resting ? '<span class="none">resting</span>' : '<span class="is-ok">ready</span>') : '<span class="none">needs a key</span>']);
  const html = `
    <div class="api-hero"><h1>One endpoint for every model</h1>
      <p>AGX speaks the OpenAI API. Point any app, script or SDK at it and it routes to the best free model here,
      falling back when one is busy. Images, vision and tools of your own work through the same key.</p></div>
    <section class="api-card conn">
      <div class="kvrow"><span>Base URL</span><code id="apibase">${esc(base)}</code>
        <button class="art-btn" data-do="copyText" data-copy="${esc(base)}">${ic('copy')}Copy</button></div>
      <div class="kvrow"><span>API key</span><code id="apitok" data-shown="0">${esc(masked)}</code>
        <button class="art-btn" data-do="showToken">${ic('eye')}Show</button>
        <button class="art-btn" data-do="copyText" data-copy="${esc(tok)}">${ic('copy')}Copy</button></div>
      <p class="hint">The same token the dashboard uses (<code>${esc(tokFile)}</code>). Anyone with it can use your
        models and keys, so keep it private. Remote use goes over your tailnet (<code>bash scripts/tailnet.sh on</code>).</p>
    </section>
    <section class="api-card">
      <div class="seg tabs" role="tablist">${tabs.map(([k, l]) => `<button role="tab" aria-selected="${API_TAB.cur === k}" data-do="apiTab" data-tab="${k}">${l}</button>`).join('')}</div>
      ${codeBlock(ex[API_TAB.cur][1], ex[API_TAB.cur][0])}
    </section>
    <div class="api-grid">
      <section class="api-card"><h2>Endpoints</h2>
        <div class="routes">${routes.map(([m, path, d]) => `<div class="route"><span class="verb v-${m.toLowerCase()}">${m}</span>
          <code>${esc(path)}</code><p>${esc(d)}</p></div>`).join('')}</div></section>
      <section class="api-card"><h2>Model names</h2>
        <div class="aliases">${aliases.map(([id, d, n]) => `<div class="alias"><code>${esc(id)}</code><span>${esc(d)}</span>${n}</div>`).join('')}
          <div class="alias"><code>provider/model</code><span>Any exact model, e.g. opencode/big-pickle</span><span class="code">${plural(((s && s.models) || []).length, 'model')}</span></div></div>
        <h2 class="sub">Image engines</h2>
        <div class="aliases">${engines.map(([id, d, n]) => `<div class="alias"><code>${esc(id)}</code><span>${esc(d)}</span>${n}</div>`).join('')}</div>
      </section>
    </div>`;
  setHTML(box, html);
}

function readURL(file) {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result); r.onerror = () => rej(r.error);
    r.readAsDataURL(file);
  });
}
// Phone photos run to several megabytes; models see 1600px just as well.
async function shrink(file) {
  const url = await readURL(file);
  const img = await new Promise((res, rej) => {
    const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('not an image')); i.src = url;
  });
  const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
  if (scale === 1 && file.size <= 2.5e6) return url;
  const c = document.createElement('canvas');
  c.width = Math.round(img.naturalWidth * scale); c.height = Math.round(img.naturalHeight * scale);
  const g = c.getContext('2d');
  g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height);
  g.drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL('image/jpeg', 0.9);
}
async function attachFile(file) {
  if (!file) return;
  if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) { toast('Attach a PNG, JPEG, WebP or GIF image.', true); return; }
  try {
    WS.image = {url: await shrink(file), name: file.name || 'Pasted image'};
  } catch (e) { toast('Could not read the image: ' + e, true); return; }
  const a = $('#attach');
  $('img', a).src = WS.image.url;
  a.hidden = false;
  setAttachHint();
  if (WS.mode === 'image') $('#wsq').placeholder = 'What should change in this picture?';
  syncSend();
}
function unattach() {
  WS.image = null; $('#attach').hidden = true; $('#attach img').removeAttribute('src');
  if (WS.mode === 'image') $('#wsq').placeholder = 'Describe an image…';
  syncSend();
}
function syncSend() {
  document.documentElement.toggleAttribute('data-busy', !!WS.busy);      // the chat box's edge runs while AGX works
  const b = $('#composer .c-send'), stop = !!(WS.busy && WS.ctrl) && !(WS.run && $('#wsq').value.trim());      // words typed meanwhile are sent
  const some = !!($('#wsq').value.trim() || WS.image || (WS.files || []).length);
  $('#composer').classList.toggle('ready', some || !!WS.busy);          // talk gives way to send
  b.disabled = !stop && ((WS.busy && !WS.run) || !some);
  if (b.classList.contains('stop') !== stop) {
    b.classList.toggle('stop', stop);
    b.innerHTML = `<svg class="i"><use href="#i-${stop ? 'stop' : 'up'}"/></svg>`;
    b.setAttribute('aria-label', stop ? 'Stop' : 'Send');
  }
}
async function wsCall(btn, body, after) {
  const label = btn.innerHTML;
  btn.disabled = true; btn.textContent = 'Working…';
  try {
    const j = await post(body);
    toast(j.msg || (j.ok ? 'Done' : 'Failed'), !j.ok);
    if (after) after(j);
  } catch (e) { toast('Request failed: ' + e, true); }
  btn.disabled = false; btn.innerHTML = label;
  await wsRefresh();
}
function closeMenu() {
  const open = $$('#modemenu,#imgmenu,#chatmenu').filter(m => !m.hidden);
  if (!open.length) return;
  open.forEach(m => { m.hidden = true; });
  ['#cmode', '#chatmore'].forEach(b => $(b).setAttribute('aria-expanded', 'false'));
}
// Settings, Profile: the chosen name; without one the field shows the account's, greyed.
function whoField(name) {
  const i = $('#whoname');
  if (document.activeElement !== i && i.value === (i.dataset.was || '')) i.value = i.dataset.was = name;      // not while it is being edited
  i.placeholder = WHO;
}
$('#whoform').addEventListener('submit', async e => {
  e.preventDefault();
  const i = $('#whoname');
  await wsCall($('button', e.target), {action: 'ws_name', name: i.value}, j => { if (j.ok) i.value = i.dataset.was = j.name; });
  tick();
});
function toggleKeys() {
  const panel = $('#keyspanel'), open = panel.hidden;
  closeMenu();
  if (open) trapOn(panel);
  panel.hidden = !open;
  $('#keysscrim').hidden = !open;
  if (open) { focusInside(panel); wsRefresh(); loadAssistant(); }
  else trapOff(panel);
}
function grow(t) { if (!t || t.tagName !== 'TEXTAREA') return; t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; }

// ---------------------------------------------------------------- times
// Epoch seconds (routines) or milliseconds (projects) -> "in 3 h" / "5 min ago".
const asMs = t => (t < 1e12 ? t * 1000 : t);
function rel(t) {
  if (!t) return '';
  const d = asMs(t) - Date.now(), m = Math.round(Math.abs(d) / 60000);
  if (m < 1) return d > 0 ? 'in a moment' : 'just now';
  if (d < 0 && m >= 7 * 1440) return new Date(asMs(t)).toLocaleDateString([], {day: 'numeric', month: 'short'});
  const s = m < 60 ? `${m} min` : m < 36 * 60 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} d`;
  return d > 0 ? `in ${s}` : `${s} ago`;
}
// -> "today 08:00", "tomorrow 08:00", "Mon 19 Oct 08:00"
function stamp(t) {
  const d = new Date(asMs(t)), hm = d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const day = n => new Date(Date.now() + n * 864e5).toDateString();
  if (d.toDateString() === day(0)) return `today ${hm}`;
  if (d.toDateString() === day(1)) return `tomorrow ${hm}`;
  if (d.toDateString() === day(-1)) return `yesterday ${hm}`;
  return `${d.toLocaleDateString([], {weekday: 'short', day: 'numeric', month: 'short'})} ${hm}`;
}
const kb = n => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const projName = slug => { const p = (PJ.list || []).find(x => x.slug === slug); return p ? p.name : slug; };
const due = r => r.enabled && r.next_run && asMs(r.next_run) <= Date.now() + 30e3;
const RT_STATUS = {ok: ['ok', 'Done'], error: ['bad', 'Failed'], empty: ['warn', 'No answer'], stopped: ['warn', 'Stopped']};
const rtPill = s => { const [k, t] = RT_STATUS[s] || ['', s || '']; return `<span class="pill ${k}">${esc(t)}</span>`; };

// ---------------------------------------------------------------- projects
// The projects agx opens (agx project <name>): goal, notes, files, chats.
const PJ = {list: null, cur: null, data: null, editing: false};
async function loadProjects() {
  const j = await post({action: 'ws_projects'}).catch(() => null);
  if (!j || !j.ok) return;
  PJ.list = j.projects;
  renderProjects(); renderNavCounts(); renderChatProject();
}
function renderProjects() {
  const box = $('#projgrid');
  if (!PJ.list) { setHTML(box, '<div class="pjcard skel"></div>'.repeat(3)); return; }
  setHTML(box, PJ.list.map(p => `<a class="pjcard" href="#/project/${encodeURIComponent(p.slug)}">
      <span class="pc-top"><span class="pc-ic">${ic('folder')}</span><b>${esc(p.name)}</b></span>
      <p class="pc-goal${p.goal ? '' : ' none'}">${esc(p.goal || 'No goal yet. Open it and set one.')}</p>
      <span class="pc-meta"><span title="Chats">${ic('chat2')}${p.chats}</span><span title="Notes">${ic('note')}${p.notes}</span>
        <span title="Files">${ic('file')}${p.files}</span><span class="grow"></span><small>${esc(rel(p.updated))}</small></span></a>`).join('')
    + `<button class="pjcard pnew" data-do="newProject"><span class="pc-ic">${ic('plus')}</span><b>New project</b>
        <small>Or in the terminal: <code>agx project &lt;name&gt; "goal"</code></small></button>`);
}
async function loadProject(slug, quiet) {
  if (!quiet) { PJ.data = null; PJ.editing = false; renderProject(); }
  const j = await post({action: 'ws_project', slug}).catch(() => null);
  if (PJ.cur !== slug || !j) return;
  PJ.data = j.ok ? j : {missing: true};
  renderProject();
}
function rtRows(list, compact) {
  return list.map(r => `<div class="rrow${r.enabled ? '' : ' off'}${r.running ? ' running' : ''}">
      <span class="rr-ic">${r.running ? '<span class="xspin"></span>' : ic('repeat')}</span>
      <span class="rr-main"><b>${esc(r.name)}</b><small>${esc(r.schedule)}${!r.enabled ? ' · paused' : r.running ? '' : due(r) ? ' · due now' : r.next_run ? ` · next ${esc(stamp(r.next_run))}` : ''}</small></span>
      ${r.running ? '<span class="pill ok">Running</span>' : r.last_status ? rtPill(r.last_status) : ''}
      ${compact ? `<a class="btn sm" href="#/routines">Open</a>` : ''}</div>`).join('');
}
function renderProject() {
  const d = PJ.data, page = $('#pjpage');
  page.classList.toggle('loading', !d);
  if (!d) {
    setText($('#pjname'), ''); setText($('#pjtitle'), 'Project'); setText($('#pjsub'), '');
    return;
  }
  if (d.missing) {
    setText($('#pjtitle'), 'Project');
    setHTML($('#pjchats'), `<p class="empty">There is no project called <b>${esc(PJ.cur)}</b>. <a href="#/projects">See your projects</a>.</p>`);
    return;
  }
  const p = d.project;
  setText($('#pjtitle'), p.name);
  setText($('#pjsub'), `${plural(p.chats, 'chat')} · ${plural(p.notes, 'note')} · ${plural(p.files, 'file')}`);
  setText($('#pjname'), p.name);
  if (!PJ.editing) {
    const g = $('#pjgoaltext');
    setText(g, p.goal || 'No goal yet. Set one and the assistant works towards it.');
    g.classList.toggle('none', !p.goal);
  }
  setHTML($('#pjchats'), d.chats.length ? d.chats.map(c => `<a class="lrow" href="#/c/${encodeURIComponent(c.id)}">
      <span class="lr-ic">${ic(c.source === 'cli' ? 'term' : 'chat2')}</span>
      <span class="lr-main"><b>${esc(c.title)}</b><small>${plural(c.messages || 0, 'message')} · ${c.source === 'cli' ? 'terminal' : 'web'}</small></span>
      <small class="lr-at">${esc(rel(c.at))}</small></a>`).join('')
    : '<p class="empty">No chats yet. Ask something above.</p>');
  setHTML($('#pjroutines'), d.routines.length ? rtRows(d.routines, true)
    : `<p class="empty">Nothing runs on its own here yet. <button class="linkish" data-do="rtNewForProject">Add a routine</button>, say a daily check that adds a note.</p>`);
  setHTML($('#pjnotes'), d.notes.length ? d.notes.slice().reverse().map(n => `<li><p>${esc(n.text)}</p>${n.at ? `<small>${esc(ago(n.at))}</small>` : ''}</li>`).join('')
    : '<li class="empty">Notes keep what was decided and done, so the next session picks up from there.</li>');
  const k = d.knowledge || {};
  const ragEl = $('#pjragst');
  if (ragEl) setText(ragEl, k.chunks ? `${plural(k.docs || 0, 'doc')} indexed · ${k.chunks} chunks` : 'not indexed yet');
  setHTML($('#pjfiles'), d.files.length ? `<ul class="flist">${d.files.map(f => `<li><button class="lrow" data-do="projFile" data-path="${esc(f.path)}">
      <span class="lr-ic">${ic('file')}</span><span class="lr-main"><b>${esc(f.path)}</b></span><small class="lr-at">${kb(f.size)}</small></button></li>`).join('')}</ul>`
    : '<p class="empty">No files yet. Ask for something above, or let AGX work in a folder you already have.</p>');
  setText($('#pjfolder'), d.folder.replace(/^\/home\/[^/]+/, '~'));
}
function goalEdit(on) {
  PJ.editing = on;
  $('.pj-goal-show').hidden = on;
  $('.pj-goal-edit').hidden = !on;
  if (on) { const t = $('#pjgoalin'); t.value = (PJ.data && PJ.data.project.goal) || ''; grow(t); t.focus(); }
}
// A chat in a project: the assistant gets the goal, notes and files.
function renderChatProject() {
  const tag = $('#chatproj'), p = WS.project;
  tag.hidden = !p;
  if (p) { tag.href = '#/project/' + encodeURIComponent(p); setHTML(tag, ic('folder') + esc(projName(p))); }
  const info = p && (PJ.list || []).find(x => x.slug === p), h = new Date().getHours();
  const hi = h < 5 ? 'Up late' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
  setText($('#greeth'), p ? projName(p) : WHO ? `${hi}, ${WHO}` : hi);
  wxRender();                                 // it steps aside for a project's goal and for the image mode's line
  if (WS.mode === 'image') {
    $('#wsq').placeholder = WS.image ? 'What should change in this picture?' : 'Describe an image…';
    setText($('#greetp'), 'Describe a picture and AGX draws it with the best free engine. Attach one to remix it.');
    return;
  }
  $('#wsq').placeholder = p ? `Ask inside ${projName(p)}…` : 'Message AGX…';
  $('#gauges').hidden = !!p || !HUD.d;
  if (!p) { if (typeof hudRender === 'function') hudRender(); return; }
  setText($('#greetp'), info && info.goal ? info.goal : 'Ask anything. AGX reads this project\'s goal, notes and files, and keeps notes as it goes.');
}

// ---------------------------------------------------------------- routines
const RT = {list: null, projects: [], templates: [], edit: null, rep: null};
async function loadRoutines() {
  const j = await post({action: 'ws_routines'}).catch(() => null);
  if (!j || !j.ok) return;
  RT.list = j.routines; RT.projects = j.projects; RT.templates = j.templates || [];
  renderRoutines(); renderNavCounts();
}
function renderNavCounts() {
  if (PJ.list) setText($('#projcount'), PJ.list.length ? String(PJ.list.length) : '');
  if (!RT.list) return;
  const on = RT.list.filter(r => r.enabled).length, running = RT.list.filter(r => r.running).length;
  setText($('#rtcount'), running ? '' : on ? String(on) : '');
  const b = $('#rtbadge');
  b.hidden = !running; setText(b, String(running)); b.title = plural(running, 'routine') + ' running';
}
function renderRoutines() {
  const list = RT.list;
  if (!list) { setHTML($('#rtlist'), '<div class="rcard skel"></div>'.repeat(3)); return; }
  const on = list.filter(r => r.enabled), runs = list.reduce((n, r) => n + (r.runs || 0), 0);
  const running = list.filter(r => r.running);
  const next = on.filter(r => r.next_run).sort((a, b) => a.next_run - b.next_run)[0];
  setText($('#rthead'), running.length ? `${running.map(r => r.name).join(', ')} ${running.length > 1 ? 'are' : 'is'} running`
    : next && due(next) ? `${next.name} is due now` : next ? `Next up: ${next.name}, ${stamp(next.next_run)}`
    : list.length ? 'Nothing scheduled' : 'Put AGX on a schedule');
  setText($('#rtsub'), list.length
    ? `${on.length} on${list.length - on.length ? ` · ${list.length - on.length} paused` : ''}${runs ? ` · ${plural(runs, 'run')} so far` : ''} · a missed one runs when the computer is back`
    : 'A prompt and a time in plain words: every day at 8am, weekdays at 9:30, every 2 hours.');
  if (!list.length) {
    const ideas = rtIdeas();
    setHTML($('#rtlist'), `<div class="rt-empty">
      <p>Try one of these:</p>
      <div class="rt-ideas">${ideas.map((x, k) => `<button class="rt-idea" data-do="rtIdea" data-k="${k}">
        <b>${esc(x.name)}</b><small>${esc(x.when)}</small><span>${esc(x.about || x.prompt)}</span></button>`).join('')}</div></div>`);
    return;
  }
  const soon = r => (asMs(r.next_run) - Date.now() < 864e5 ? ` · ${rel(r.next_run)}` : '');      // later than that, the date says it
  setHTML($('#rtlist'), list.map(r => `<article class="rcard${r.enabled ? '' : ' off'}${r.running ? ' running' : ''}${r.reminder ? ' mind' : ''}" data-slug="${esc(r.slug)}">
      <button class="switch" role="switch" aria-checked="${r.enabled}" data-do="rtToggle" aria-label="${r.enabled ? 'Pause' : 'Turn on'} ${esc(r.name)}"><i></i></button>
      <div class="rc-main">
        <div class="rc-top"><h3>${esc(r.reminder ? r.prompt : r.name)}</h3>
          <span class="rc-when"${r.reminder ? ' title="Reminder"' : ''}>${ic(r.reminder ? 'bell' : 'clock')}${esc(r.next_run ? r.schedule.replace(/^once, .*/, 'once') : r.schedule)}</span>
          ${r.project ? `<a class="projtag" href="#/project/${encodeURIComponent(r.project)}">${ic('folder')}${esc(projName(r.project))}</a>` : ''}</div>
        ${r.reminder ? '' : `<p class="rc-prompt">${esc(r.prompt)}</p>`}
        <p class="rc-meta">
          ${r.running ? '<span class="pill ok">Running now</span>'
            : due(r) ? '<span title="It starts within a minute while the dashboard service runs">Due now</span>'
            : r.enabled && r.next_run ? `<span>Next <b>${esc(stamp(r.next_run))}</b>${esc(soon(r))}</span>`
            : r.manual ? '<span>Runs when you press Run now</span>' : `<span>${r.passed ? 'Done' : 'Paused'}</span>`}
          ${r.reminder ? ''
            : r.last_run ? `<span class="sep">Last ${rtPill(r.last_status)} ${esc(rel(r.last_run))}</span>` : '<span class="sep">Not run yet</span>'}
          ${r.runs && !r.reminder ? `<span class="sep">${plural(r.runs, 'run')}</span>` : ''}</p>
      </div>
      <div class="rc-acts">
        ${r.reminder ? '' : `<button class="btn sm" data-do="rtRun" aria-label="Run now" data-tip="Run now" ${r.running ? 'disabled' : ''}>${r.running ? '<span class="xspin"></span><span>Running</span>' : ic('play') + '<span>Run now</span>'}</button>
        ${r.runs ? `<button class="btn sm" data-do="rtReports" aria-label="Reports" data-tip="Reports">${ic('doc')}<span>Reports</span></button>` : ''}`}
        <button class="ibtn" data-do="rtEdit" aria-label="Edit ${esc(r.name)}" data-tip="Edit">${ic('pen')}</button>
        <button class="ibtn" data-do="rtDelete" aria-label="Delete ${esc(r.name)}" data-tip="Delete">${ic('trash')}</button>
      </div></article>`).join(''));
}
const RT_IDEAS = [
  {name: 'Morning brief', when: 'every day at 8am', prompt: 'Search the news for what happened overnight in AI and tech. Summarise the five biggest stories with links.'},
  {name: 'Paper watch', when: 'weekdays at 9:30', prompt: 'Find new arXiv papers on a topic I care about from the last day and summarise the three best, with links.'},
  {name: 'Weekend plan', when: 'every friday at 18:00', prompt: 'Check the weather for my city this weekend and suggest a plan for Saturday and Sunday.'},
];
function rtIdeas() {
  return RT_IDEAS.concat((RT.templates || []).map(t => ({name: t.name, when: t.schedule, prompt: t.prompt, about: t.about})));
}
const RT_EG = ['every day at 8am', 'weekdays at 9:30', 'every 2 hours', 'on the 1st at 10am', 'tomorrow at 7pm', 'manual'];
function rtOpen(r, preset) {
  RT.edit = r ? r.slug : null;
  setText($('#m-rt-t'), r ? `Edit ${r.name}` : 'New routine');
  $('#rtname').value = r ? r.name : (preset && preset.name) || '';
  $('#rtname').readOnly = !!r;
  $('#rtwhen').value = r ? (r.manual ? 'manual' : r.schedule) : (preset && preset.when) || '';
  $('#rtprompt').value = r ? r.prompt : (preset && preset.prompt) || '';
  const sel = $('#rtproj');
  sel.innerHTML = '<option value="">None</option>' + RT.projects.map(p => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join('');
  sel.value = (r && r.project) || (preset && preset.project) || '';
  setHTML($('#rteg'), RT_EG.map(x => `<button class="chip idea" data-do="rtEg">${esc(x)}</button>`).join(''));
  openModal('m-rt');
  if (r) $('#rtwhen').focus();
  rtParse();
}
async function rtParse() {
  const v = $('#rtwhen').value.trim(), out = $('#rtwhenp');
  clearTimeout(rtParse.t);
  if (!v) { out.className = 'rt-when'; setHTML(out, 'Say it in plain words. The shortest gap is 15 minutes.'); return; }
  rtParse.t = setTimeout(async () => {
    const j = await post({action: 'ws_routine_parse', schedule: v, slug: RT.edit || ''}).catch(() => null);
    if (!j || $('#rtwhen').value.trim() !== v) return;
    out.className = 'rt-when ' + (j.ok ? 'ok' : 'bad');
    setHTML(out, j.ok ? `${ic('check')}<span><b>${esc(j.schedule)}</b>${j.next_run ? ` · ${j.schedule.startsWith('once') ? rel(j.next_run) : 'first run ' + esc(stamp(j.next_run))}` : j.passed ? ' · this has passed' : ' · only when you press Run now'}</span>`
      : `${ic('x')}<span>${esc(j.msg)}</span>`);
  }, 220);
}
async function rtReports(slug, file) {
  const r = (RT.list || []).find(x => x.slug === slug);
  RT.rep = slug;
  setText($('#m-rep-t'), r ? `${r.name} · reports` : 'Reports');
  if (!file) {
    openModal('m-rep');
    setHTML($('#replist'), '<p class="hint">Loading…</p>'); setHTML($('#repbody'), '');
    const j = await post({action: 'ws_routine_reports', slug}).catch(() => null);
    if (!j || !j.ok || RT.rep !== slug) return;
    if (!j.reports.length) { setHTML($('#replist'), '<p class="hint">No reports yet.</p>'); return; }
    setHTML($('#replist'), j.reports.map((x, k) => `<button class="rep-item${k ? '' : ' on'}" data-do="repOpen" data-rep="${esc(x.file)}">
        <b>${esc(stamp(x.at))}</b>${rtPill(x.status)}</button>`).join(''));
    file = j.reports[0].file;
  }
  $$('#replist .rep-item').forEach(b => b.classList.toggle('on', b.dataset.rep === file));
  const j = await post({action: 'ws_routine_reports', slug, file}).catch(() => null);
  if (!j || !j.ok || RT.rep !== slug) return;
  const lines = j.text.split('\n'), meta = (lines[2] || '').trim();
  const body = lines.slice(lines[3] === '' ? 4 : 3).join('\n');
  setHTML($('#repbody'), `<p class="rep-meta">${esc(meta)}</p><div class="wmsg"><div class="body">${mdLite(body)}</div></div>`);
}

// ---------------------------------------------------------------- go to (ctrl+k)
const K = {items: [], at: 0};
// Everything AGX can do, one search away: actions on this computer and the
// page, every page (with its Alt key), then projects, routines, crew repos
// and chats. Live values (volume, free space, what's playing) ride along.
function kItems() {
  const d = HUD.d || {}, vol = d.volume || {}, m = d.media;
  const alt = h => (($(`.rail .nav[href="${h}"]`) || document.body).getAttribute('aria-keyshortcuts') || '').replace('+', ' ');
  const act = (k, sub, icon, run, key = '') => ({g: 'Actions', k, sub, icon, go: run, key});
  const page = (k, sub, icon, hash) => ({g: 'Pages', k, sub, icon, hash, key: alt(hash)});
  const fake = data => ({dataset: data});
  const inChat = run => () => { if (VIEW !== 'chat') go(WS.id ? '#/c/' + WS.id : '#/'); run(); };
  const out = [
    act('New chat', 'start fresh', 'pen', () => newChat(), 'Ctrl Shift O'),
    act('Switch Auto / Plan / Ask mode', PERM_META[WS.perm].pill, 'sliders', inChat(() => DO.cyclePerm()), 'Shift Tab'),
    act('Draw a picture', 'the chat box in image mode', 'wand', () => DO.newImage()),
    act('Attach a file', 'pictures, code, text or PDFs', 'plus', inChat(() => DO.pickImage())),
    act('Talk instead of typing', CAN_REC ? 'dictate into chat box' : 'needs microphone access', 'mic', inChat(() => DO.mic())),
    act('Live Voice mode', 'hands-free AGX live voice conversation', 'pulse', inChat(() => DO.liveVoice())),
    act('Take a screenshot', 'of the desktop, into the chat', 'camera', inChat(() => DO.qaShot({}))),
    act('Lock the screen', 'this computer', 'lock', () => DO.qaLock()),
    act('Run the crew', 'one auto cycle now, asks first', 'pulse', () => DO.qaCrew()),
    act('Free up space', d.disk ? gb(d.disk.free) + ' free now' : 'caches and the trash', 'broom', () => DO.qaSpace()),
    act(m && m.status === 'Playing' ? 'Pause' : 'Play', m && m.title ? m.title + (m.artist ? ' · ' + m.artist : '') : 'music', m && m.status === 'Playing' ? 'pause' : 'play', () => DO.hudOp(fake({op: 'play'}))),
    act('Next track', m && m.title ? 'after ' + m.title : 'music', 'next', () => DO.hudOp(fake({op: 'next'}))),
    act('Volume up', vol.pct != null ? 'now ' + vol.pct + '%' : '', 'vol', () => DO.hudVol(fake({op: 'volume', step: '10'}))),
    act('Volume down', vol.pct != null ? 'now ' + vol.pct + '%' : '', 'minus', () => DO.hudVol(fake({op: 'volume', step: '-10'}))),
    act(vol.muted ? 'Unmute' : 'Mute', 'sound', 'mute', () => DO.hudOp(fake({op: 'mute'}))),
    act('Brighter', d.brightness != null ? 'screen now ' + d.brightness + '%' : 'screen', 'sun', () => DO.hudVol(fake({op: 'brightness', step: '10'}))),
    act('Dimmer', d.brightness != null ? 'screen now ' + d.brightness + '%' : 'screen', 'moon', () => DO.hudVol(fake({op: 'brightness', step: '-10'}))),
    act('Glass on the wallpaper', 'look', 'palette', () => DO.setLook(fake({bg: 'glass'}))),
    act('Plain black', 'look', 'palette', () => DO.setLook(fake({bg: 'black'}))),
    act('Accent from the wallpaper', 'look', 'palette', () => DO.setAccent(fake({acc: 'wall'}))),
    act('Accent: terminal blue', 'look, as agx draws it', 'palette', () => DO.setAccent(fake({acc: 'term'}))),
    act('Accent: mono', 'look, like the desktop bar', 'palette', () => DO.setAccent(fake({acc: 'mono'}))),
    act('Settings', 'look, models and keys', 'key', () => toggleKeys()),
    act('Show or hide the sidebar', 'chats and projects', 'panel', () => setSide(!sideIsOpen()), 'Ctrl B'),
    act('Keyboard shortcuts', 'every key AGX knows', 'grid', () => openModal('m-keys'), '?'),
    act('Play the opening again', 'reloads the page', 'ai', () => { location.href = location.pathname + '?intro' + location.hash; }),
    act('New project', 'a goal, notes and files', 'folder', () => DO.newProject()),
    act('New routine', 'work on a schedule', 'repeat', () => { go('#/routines'); rtOpen(null); }),
    page('Chat', 'the home deck', 'chat', '#/'),
    page('Projects', 'goals, notes and files', 'folder', '#/projects'),
    page('Images', 'everything AGX drew', 'image', '#/images'),
    page('Compare models', 'one prompt, side by side', 'columns', '#/compare'),
    page('Crew', 'Claude and agy at work', 'pulse', '#/crew'),
    page('Routines', 'work on a schedule', 'repeat', '#/routines'),
    page('Computer', 'health and controls', 'monitor', '#/computer'),
    page('Phone', 'WhatsApp and Telegram', 'phone', '#/phone'),
    page('CTF solver', 'paste a challenge, get the flag', 'target', '#/ctf'),
    page('Remote', 'steer an agx terminal', 'term', '#/remote'),
    page('Workers', 'agents that each work in their own copy of a repo', 'branch2', '#/workers'),
    page('API & terminal', 'one endpoint for every model', 'code', '#/api'),
    page('Command Center', 'supervisor, 12 specialist agents, workspaces & DAG workflows', 'chip', '#/os'),
  ];
  (PJ.list || []).forEach(p => out.push({g: 'Projects', k: p.name, sub: 'project', icon: 'folder', hash: '#/project/' + encodeURIComponent(p.slug)}));
  (RT.list || []).forEach(r => out.push({g: 'Routines', k: r.name, sub: 'routine · ' + r.schedule, icon: 'repeat', hash: '#/routines'}));
  DATA.forEach(p => out.push({g: 'Crew repos', k: p.name, sub: 'crew repo', icon: 'branch', hash: '#/p/' + encodeURIComponent(p.name)}));
  CHATS.slice(0, 60).forEach(c => out.push({g: 'Chats', k: c.title || 'Untitled chat', sub: 'chat' + (c.project ? ' · ' + projName(c.project) : ''),
    icon: c.project ? 'folder' : 'chat2', hash: '#/c/' + encodeURIComponent(c.id)}));
  return out;
}
function kOpen() {
  openModal('m-k');
  const q = $('#kq'); q.value = ''; kRender(); q.focus();
}
function kRender() {
  const q = $('#kq').value.trim().toLowerCase(), words = q.split(/\s+/).filter(Boolean);
  const all = kItems().map(x => {
    const hay = (x.k + ' ' + x.sub).toLowerCase(), name = x.k.toLowerCase();
    if (!words.every(w => hay.includes(w))) return null;
    return [x, !q ? 0 : name.startsWith(q) ? 0 : name.includes(q) ? 1 : 2];
  }).filter(Boolean);
  all.sort((a, b) => a[1] - b[1]);
  K.items = all.slice(0, 90).map(x => x[0]);
  K.at = Math.min(K.at, Math.max(0, K.items.length - 1));
  if (q !== K.q) { K.at = 0; K.q = q; }
  let g = null;                               // with nothing typed, the groups get headings
  setHTML($('#klist'), K.items.length ? K.items.map((x, i) => {
    const head = !q && x.g !== g ? `<p class="k-g">${esc(g = x.g)}</p>` : '';
    return `${head}<button class="k-item${i === K.at ? ' on' : ''}" role="option"
      aria-selected="${i === K.at}" data-do="kPick" data-i="${i}">${ic(x.icon)}<b>${esc(x.k)}</b><small>${esc(x.sub)}</small>${x.key
        ? `<span class="k-key">${x.key.split(' ').map(k => `<kbd>${esc(k)}</kbd>`).join('')}</span>` : ''}</button>`;
  }).join('') : '<p class="k-none">Nothing matches. Try a page, a chat or something to do, like “lock” or “volume”.</p>');
  const on = $('#klist .k-item.on'); if (on) on.scrollIntoView({block: 'nearest'});
}
function kPick(i) {
  const x = K.items[i];
  if (!x) return;
  closeModal();
  if (x.hash) go(x.hash); else x.go();
}

// ---------------------------------------------------------------- workers
// Agents that each work in their own git worktree. Nothing reaches the repository until Keep.
const WK = {repo: STORE.get('agx.wkRepo') || '', branches: [], jobs: [], open: '', diff: null, sure: '', msg: '', timer: 0, known: false, seq: 0};
async function wkLoad() {
  clearTimeout(WK.timer);
  const mine = ++WK.seq;                       // a slow answer for an earlier request must not overwrite a newer one
  if (!WK.known) {
    WK.known = true;
    const r = await post({action: 'ws_workers_repos'});
    const list = (r.repos || []);
    setHTML($('#wkrepos'), list.map(x => `<option value="${esc(x.path)}">${esc(x.name)}</option>`).join(''));
    if (!WK.repo && list[0]) WK.repo = list[0].path;
    if (mine !== WK.seq) return;
  }
  $('#wkrepo').value = WK.repo;
  if (!WK.repo) { WK.msg = ''; WK.branches = []; WK.jobs = []; wkRender(); return; }
  const asked = WK.repo;
  const r = await post({action: 'ws_workers_list', repo: asked});
  if (mine !== WK.seq || asked !== WK.repo) return;
  if (!r.ok) { WK.msg = r.msg ? r.msg.charAt(0).toUpperCase() + r.msg.slice(1) + (/[.!?]$/.test(r.msg) ? '' : '.') : 'Could not read that repository.'; WK.branches = []; WK.jobs = []; wkRender(); return; }
  WK.msg = ''; WK.branches = r.branches; WK.jobs = r.jobs; WK.agents = r.agents || [];
  wkRender();
  if (VIEW === 'workers' && WK.jobs.some(j => j.state === 'running' || j.state === 'stopping')) WK.timer = setTimeout(wkLoad, 2500);
}
function wkAgents() {                 // the "Run with" choice and the list of registered command-line agents
  const sel = $('#wkagent'), keep = sel.value, list = WK.agents || [];
  sel.innerHTML = '<option value="">AGX models</option>' + list.map(a => `<option value="${esc(a.name)}"${a.found ? '' : ' disabled'}>${esc(a.name)}${a.found ? '' : ' (not found on this computer)'}</option>`).join('');
  sel.value = list.some(a => a.name === keep && a.found) ? keep : '';
  $('#wkultra').disabled = !!sel.value; if (sel.value) $('#wkultra').checked = false;
  $('#wkagentrow').hidden = !list.length;
  setHTML($('#wkaglist'), list.map(a => `<div class="wk-row"><code class="grow">${esc(a.name)}: ${esc(a.command)}</code><button class="btn sm" data-do="wkAgentRemove" data-name="${esc(a.name)}" aria-label="Remove ${esc(a.name)}">Remove</button></div>`).join(''));
}
function wkRender() {
  wkAgents();
  const job = WK.jobs[0], running = !!job && (job.state === 'running' || job.state === 'stopping'), stopping = !!job && job.state === 'stopping';
  $('#wkgo').disabled = running || !WK.repo;
  $('#wkgo').title = running ? 'Workers are already running' : '';
  setHTML($('#wkjob'), !job ? '' : `<div class="wk-jobbox"><div class="wk-h"><b>${stopping ? 'Stopping the workers…' : running ? 'Workers are running' : 'Last run'}</b>
      <span class="wk-state">${job.tasks.length} task${job.tasks.length === 1 ? '' : 's'}</span><span class="grow"></span>
      ${running ? `<button class="btn sm danger" data-do="wkStop" data-job="${esc(job.id)}"${stopping ? ' disabled' : ''}>${stopping ? 'Stopping…' : 'Stop'}</button>` : ''}</div>
    ${job.tasks.map((t, i) => { const r = job.results[i], n = r ? (r.files || []).length : 0;
      const label = r && r.status === 'cancelled' ? 'stopped' : r && r.status === 'timeout' ? 'ended at the time limit' : r && r.status === 'crashed' ? 'crashed' : '';
      const st = !r ? `<span class="wk-state"><span class="xspin" aria-hidden="true"></span> ${stopping ? 'stopping…' : esc((job.live || [])[i] && !(job.live[i] || '').startsWith('pid=') ? job.live[i] : 'working…')}</span>`
        : n ? `<span class="wk-state ${r.status === 'done' ? 'ok' : 'bad'}">${n} file${n === 1 ? '' : 's'} kept${label ? ' · ' + label : ''}${r.error && !label ? ' · ' + esc(r.error) : ''}</span>`
        : `<span class="wk-state ${label === 'stopped' ? '' : 'bad'}">${label ? esc(label) + ' · nothing to keep' : esc(r.error || 'no files changed')}</span>`;
      return `<div class="wk-h"><span>${esc(t)}</span>${st}</div>`; }).join('')}</div>`);
  const err = $('#wkrepoerr');                   // a bad path is the field's problem, said under the field
  err.hidden = !WK.msg; setHTML(err, WK.msg ? ic('alert') + `<span>${esc(WK.msg)}</span>` : '');
  $('#wkrepo').setAttribute('aria-invalid', String(!!WK.msg));
  const none = WK.msg || job ? ''
    : !WK.repo ? `<div class="wk-empty"><p><b>Pick a repository to start.</b> Any git repository inside your home folder works.</p></div>`
    : !WK.branches.length ? `<div class="wk-empty"><ol class="wk-how">
        <li><b>Write the tasks</b><span>One per line. Up to four run at the same time.</span></li>
        <li><b>Each worker gets its own copy</b><span>A branch and a folder of its own, so they never step on each other or on you.</span></li>
        <li><b>Review, then keep</b><span>Read each change here. Nothing reaches your repository until you press Keep.</span></li></ol></div>` : '';
  setHTML($('#wklist'), none + WK.branches.map(b => {
    const sure = WK.sure === b.name, open = WK.open === b.name;
    return `<div class="wk-item" data-name="${esc(b.name)}"><div class="wk-h"><b>${esc(b.branch)}</b>
      <span class="wk-state">${b.files.length} file${b.files.length === 1 ? '' : 's'} changed</span><span class="grow"></span>
      <button class="btn sm" data-do="wkDiff" data-name="${esc(b.name)}" aria-expanded="${open}">${open ? 'Hide changes' : 'Review changes'}</button>
      <button class="btn sm ${sure ? 'danger' : 'primary'}" data-do="wkKeep" data-name="${esc(b.name)}"${b.files.length ? '' : ' disabled title="Nothing to keep"'}>${sure ? 'Confirm merge' : 'Keep'}</button>
      <button class="btn sm ghost" data-do="wkRemove" data-name="${esc(b.name)}">Discard</button></div>
      <p class="wk-files">${esc(b.files.slice(0, 8).join(' · ') + (b.files.length > 8 ? ` · +${b.files.length - 8} more` : ''))}</p>
      ${open && WK.diff ? `<pre class="ask-pre wk-diff" tabindex="0" aria-label="Changes made by ${esc(b.branch)}">${wkPatch(WK.diff.patch)}</pre>${WK.diff.truncated ? '<p class="hint">Only the start of a long change is shown.</p>' : ''}` : ''}
      ${sure ? `<p class="hint" role="status">Merges ${esc(b.branch)} into the branch you have checked out, then removes the worker's copy.</p>` : ''}</div>`;
  }).join(''));
}
function wkPatch(p) {
  return (p || 'No changes.').split('\n').map(l => {
    const c = l.startsWith('@@') ? 'wk-hunk' : l.startsWith('+') && !l.startsWith('+++') ? 'wk-add' : l.startsWith('-') && !l.startsWith('---') ? 'wk-del' : '';
    return c ? `<span class="${c}">${esc(l)}</span>` : esc(l);
  }).join('\n');
}
async function wkSetRepo() {
  const v = $('#wkrepo').value.trim();
  if (v === WK.repo) return;
  WK.repo = v; WK.open = ''; WK.diff = null; WK.sure = '';
  STORE.set('agx.wkRepo', v);
  wkLoad();
}
$('#wkrepo').addEventListener('change', wkSetRepo);
$('#wkrepo').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); wkSetRepo(); } });

// ---------------------------------------------------------------- compare models
const CMP = {picks: [], cols: [], running: false, ctrl: null};
function cmpModels() { return (WS.state && WS.state.models) || []; }
function renderComparePicked() {
  const picks = CMP.picks;
  setHTML($('#cmppicked'), picks.length
    ? picks.map((p, i) => `<span class="cmp-chip">${esc(p.split('|')[1])}<button data-do="cmpUnpick" data-i="${i}" aria-label="Remove">${ic('x')}</button></span>`).join('')
    : '<span class="cmp-auto">Automatic mix of your models</span>');
}
function renderComparePicker() {
  const list = cmpModels(), picks = new Set(CMP.picks);
  setHTML($('#cmppicklist'), list.length
    ? list.map(m => { const id = m.provider + '|' + m.model, on = picks.has(id);
        return `<button class="cmp-opt${on ? ' on' : ''}" data-do="cmpToggle" data-id="${esc(id)}" ${!on && picks.size >= 4 ? 'disabled' : ''}>
          <span class="cmp-opt-dot"></span><b>${esc(m.model)}</b><small>${esc(m.label)}</small></button>`; }).join('')
    : '<p class="hint">No models ready. Add a key under Chat → Models &amp; keys.</p>');
}
function renderCompareCols() {
  const box = $('#cmpcols');
  if (!CMP.cols.length) { return; }
  setHTML(box, `<div class="cmp-grid" style="--n:${CMP.cols.length}">${CMP.cols.map((c, i) => `
    <section class="cmp-col${c.empty ? ' empty' : ''}" data-i="${i}">
      <header><span class="cmp-col-dot ${c.done ? (c.empty ? 'bad' : 'ok') : 'run'}"></span>
        <b title="${esc(c.model || '')}">${esc((c.model || c.start).split('/').pop())}</b>
        <small>${esc(c.label)}</small>
        ${c.done ? `<span class="cmp-col-meta">${c.empty ? 'no answer' : c.secs + 's · ~' + c.tokens + ' tok'}</span>`
          : '<span class="cmp-col-meta"><span class="xspin"></span></span>'}</header>
      <div class="cmp-body md">${c.empty && c.done ? `<p class="cmp-none">${esc(c.note || 'This model did not answer. Try Compare again.')}</p>`
        : c.text ? (c.done ? mdLite(c.text) : caretIn(mdLite(c.text))) : '<span class="dots"><i></i><i></i><i></i></span>'}</div>
    </section>`).join('')}</div>`);
}
async function runCompare() {
  if (CMP.running) { CMP.ctrl.abort(); return; }
  const text = $('#cmpq').value.trim();
  if (!text) { $('#cmpq').focus(); return; }
  $('#cmpempty')?.remove();
  CMP.cols = [];
  CMP.running = true;
  CMP.ctrl = new AbortController();
  setText($('#cmprun'), 'Stop');
  const body = {compare: true, picks: CMP.picks, n: 3, messages: [{role: 'user', content: text}]};
  try {
    const r = await fetch('/stream', {method: 'POST', headers: HDR, body: JSON.stringify(body), signal: CMP.ctrl.signal});
    if (!r.ok || !r.body) throw new Error('HTTP ' + r.status);
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      buf += dec.decode(value, {stream: true});
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
        if (!line) continue;
        let j; try { j = JSON.parse(line); } catch (e) { continue; }
        if (j.cols) { CMP.cols = j.cols.map(c => ({label: c.label, start: c.provider + '/' + c.model, model: '', text: ''})); }
        else if (j.error) { toast(j.error, true); }
        else if (typeof j.col === 'number') {
          const c = CMP.cols[j.col]; if (!c) continue;
          if (j.model) c.model = j.model;
          if (j.delta) c.text += j.delta;
          if (j.note) c.note = j.note;
          if (j.done) { c.done = true; c.secs = j.secs; c.tokens = j.tokens; c.empty = j.empty; }
        }
        renderCompareCols();
      }
    }
  } catch (e) { if (!CMP.ctrl.signal.aborted) toast('Compare failed: ' + e, true); }
  CMP.cols.forEach(c => { if (!c.done) { c.done = true; c.empty = !c.text.trim(); } });
  CMP.running = false; CMP.ctrl = null;
  setText($('#cmprun'), 'Compare');
  renderCompareCols();
}

// ---------------------------------------------------------------- events
// ---------------------------------------------------------------- remote control (#/remote)
// An agx terminal that ran /rc shows up here: follow what it does, answer its
// questions, send it your next message. The same hub feeds Telegram.
const RCS = {list: [], cur: null, since: 0, events: [], gen: 0};
const RC_FROM = {terminal: 'in the terminal', telegram: 'from Telegram', web: 'from the web app', phone: 'from the phone'};
const rcFrom = f => RC_FROM[f] || 'from ' + (f || 'the phone');
async function rcPost(body) {
  try {
    const r = await fetch('/rc', {method: 'POST', headers: HDR, body: JSON.stringify(body)});
    return r.ok ? await r.json() : {error: 'HTTP ' + r.status};
  } catch (e) { return {error: 'offline'}; }
}
async function rcList() {
  const j = await rcPost({op: 'list'});
  RCS.list = j.sessions || [];
  const b = $('#rcbadge');
  if (b) { b.hidden = !RCS.list.length; b.textContent = RCS.list.length || ''; }
  return RCS.list;
}
async function rcLoad() {
  await rcList();
  if (!RCS.list.some(x => x.id === RCS.cur)) RCS.cur = null;
  if (!RCS.cur && RCS.list.length) { rcOpen(RCS.list[0].id); return; }
  rcRender();
}
function rcOpen(id) {
  RCS.cur = id; RCS.since = 0; RCS.events = []; RCS.gen++;
  rcRender();
  rcFeed(RCS.gen);
}
// Long-poll the session's news while this page shows it.
async function rcFeed(gen) {
  while (gen === RCS.gen && VIEW === 'remote' && RCS.cur) {
    const j = await rcPost({op: 'feed', id: RCS.cur, since: RCS.since, wait: 20});
    if (gen !== RCS.gen) return;
    if (j.error) {
      if (j.error === 'gone') { RCS.cur = null; await rcLoad(); return; }
      await new Promise(r => setTimeout(r, 3000));
      continue;
    }
    const s = RCS.list.find(x => x.id === RCS.cur);
    if (s && j.session) Object.assign(s, j.session);
    (j.events || []).forEach(e => { RCS.events.push(e); RCS.since = Math.max(RCS.since, e.seq); });
    rcRender();
  }
}
function rcRender() {
  const box = $('#rcsessions'), feed = $('#rcfeed'), cur = RCS.list.find(x => x.id === RCS.cur);
  $('#view-remote').classList.toggle('is-empty', !RCS.list.length);
  $('#rcstop').hidden = !(cur && cur.busy);
  $('#rcform').hidden = !cur;
  box.innerHTML = RCS.list.map(x => `<button class="rcs${x.id === RCS.cur ? ' on' : ''}" data-do="rcPick" data-id="${esc(x.id)}">
      ${ic('term')}<span><b>${esc(x.name)}</b><small>${esc(x.cwd || '')}</small></span>
      ${x.busy ? '<i class="dot busy" title="working"></i>' : '<i class="dot" title="waiting for you"></i>'}</button>`).join('');
  if (!cur) {
    feed.innerHTML = `<div class="rc-empty">${ic('term')}<h2>Nothing on remote control yet</h2>
      <p>Type <code>/rc</code> in agx, then follow and steer it from here.</p>
      <p class="note">On your phone: <code>bash scripts/tailnet.sh link</code>, or the Telegram bot.</p></div>`;
    return;
  }
  const answered = {};
  RCS.events.forEach(e => { if (e.type === 'asked') answered[e.aid] = e; });
  const stick = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 80;
  let tools = [];
  const out = [];
  const flush = () => { if (tools.length) { out.push(`<div class="tools">${tools.join('')}</div>`); tools = []; } };
  RCS.events.forEach(e => {
    if (e.type === 'tool') {
      tools.push(`<span class="tchip${e.error ? ' bad' : ''}">${ic('ai')}<span>${esc(e.summary || '')}</span></span>`);
      if (e.media) tools.push(`<a class="rc-shot" href="${esc(e.media)}" target="_blank" rel="noopener"><img src="${esc(e.media)}" alt="screenshot" loading="lazy"></a>`);
      return;
    }
    flush();
    if (e.type === 'user') out.push(`<div class="wmsg you"><div class="body">${esc(e.text || '')}</div>
      <small class="rc-from">${e.from === 'terminal' ? 'typed in the terminal' : esc(rcFrom(e.from))}</small></div>`);
    else if (e.type === 'reply') out.push(`<div class="wmsg ai"><span class="av agx" aria-hidden="true">${ic('ai')}</span><div>
      <div class="by">agx${e.model ? `<small>${esc(viaRef(e.model))}</small>` : ''}</div><div class="body md">${mdLite(e.text || '')}</div></div></div>`);
    else if (e.type === 'ask') {
      const a = answered[e.aid];
      out.push(`<div class="askcard${a ? ' done' : ''}" data-aid="${esc(e.aid)}"><div class="ask-q">${ic('term')}<span>${esc(e.question || '')}</span></div>
        ${e.preview ? `<pre class="ask-pre">${esc(e.preview)}</pre>` : ''}
        ${a ? `<div class="ask-ans ${a.answer === 'n' ? 'no' : 'yes'}">${ic(a.answer === 'n' ? 'x' : 'check')}${esc(ANSWERED[a.answer] || a.answer)}${a.from ? ' · ' + esc(rcFrom(a.from)) : ''}</div>`
          : `<div class="ask-row"><button class="btn sm primary" data-do="rcAnswer" data-aid="${esc(e.aid)}" data-ans="y">${ic('check')}Yes</button>
          <button class="btn sm" data-do="rcAnswer" data-aid="${esc(e.aid)}" data-ans="a">Always</button>
          <button class="btn sm ghost" data-do="rcAnswer" data-aid="${esc(e.aid)}" data-ans="n">${ic('x')}No</button></div>`}</div>`);
    }
    else if (e.type === 'error') out.push(`<p class="note bad">${esc(e.error || '')}</p>`);
    else if (e.type === 'opened') out.push(`<p class="rc-mark">remote control on · ${esc(new Date(e.at * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}))}</p>`);
  });
  flush();
  if (cur.busy) out.push(`<div class="think"><span class="xspin" aria-hidden="true"></span><span class="shim">Working…</span></div>`);
  feed.innerHTML = out.join('') || '<p class="rc-mark">Connected. Waiting for something to happen…</p>';
  if (stick) feed.scrollTop = feed.scrollHeight;
}
async function rcSend() {
  const t = $('#rcq'), text = t.value.trim();
  if (!text || !RCS.cur) return;
  t.value = ''; grow(t);
  const j = await rcPost({op: 'send', id: RCS.cur, text, from: 'web'});
  if (j.error) { toast(j.error === 'gone' ? 'That session has ended' : j.error, true); rcLoad(); }
}

// ---------------------------------------------------------------- computer (#/computer)
// Live readings of this machine (polled while the page is open) and a few
// fixed controls. A slider being dragged is never overwritten by a poll.
const PC = {d: null, hud: null, gen: 0, drag: null, shotAt: 0};
const SEGS = 28;
const gb = n => n >= 1e12 ? (n / 1e12).toFixed(1) + ' TB' : n >= 1e9 ? (n / 1e9).toFixed(n >= 1e11 ? 0 : 1) + ' GB' : Math.round(n / 1e6) + ' MB';
const dur = s => { const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min`; };
function meter(key, label, icon, pct, value, note, level) {
  const lit = pct == null ? 0 : Math.max(pct > 0 ? 1 : 0, Math.round(pct * SEGS / 100));
  let segs = '';
  for (let i = 0; i < SEGS; i++) segs += `<i${i < lit ? ' class="on"' : ''}></i>`;
  return `<div class="pm${level ? ' ' + level : ''}" data-k="${key}"><span class="pm-k">${ic(icon)}${label}</span>
    <span class="pm-bar" role="meter" aria-label="${label}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct == null ? 0 : pct}">${segs}</span>
    <span class="pm-v"><b>${esc(value)}</b>${note ? `<small>${esc(note)}</small>` : ''}</span></div>`;
}
// What the voice is doing and the window it would see, in plain words. The runtime checks (sandbox, uv,
// docker) are the Command Center's System tab's business, not this page's.
const HUD_SAYS = {idle: 'Voice: ready', listening: 'Voice: listening', thinking: 'Voice: thinking', speaking: 'Voice: speaking',
  error: 'Voice: something went wrong'};
function pcHudRender() {
  const el = $('#pchud'), h = PC.hud;
  if (!el || !h) return;
  const v = h.voice || {}, hy = h.hyprland || {};
  const st = v.state || 'idle', busy = st !== 'idle' && st !== 'error';
  el.hidden = st === 'idle';                     // nothing to say: no card (the chat box has the voice button)
  const w = hy.window, win = w ? `Looking at ${w.title || w.class || 'a window'}` : '';
  const traces = (h.traces || []).slice(0, 3).map(t =>
    `<div>${esc(t.kind || 'trace')} · ${esc(t.name || t.detail || '')}${t.ms ? ` (${Math.round(t.ms)} ms)` : ''}</div>`
  ).join('');
  setHTML(el, `<div class="pc-hud-top">
      <span class="pc-orb ${esc(st)}" aria-hidden="true"></span>
      <div class="pc-hud-title">${esc(HUD_SAYS[st] || 'Voice: ' + st)}<small>${esc(v.detail || win)}</small></div>
      <div class="pc-hud-acts">
        <button class="btn sm" data-do="hudTalk">Talk</button>
        ${busy ? '<button class="btn sm" data-do="hudBarge">Stop</button>' : ''}
      </div>
    </div>
    ${traces ? `<div class="pc-hud-traces">${traces}</div>` : ''}`);
}
function pcRender() {
  const d = PC.d;
  if (!d) return;
  setText($('#pchost'), d.host);
  setText($('#pcsub'), [d.os, d.desktop, 'up ' + dur(d.uptime), d.wifi ? `Wi-Fi ${d.wifi.ssid}` : ''].filter(Boolean).join(' · '));
  const rows = [];
  const b = d.battery;
  if (b) {
    const t = b.minutes ? `${dur(b.minutes * 60)} ${b.status === 'Charging' ? 'to full' : 'left'}` : b.status;
    rows.push(meter('bat', 'Battery', 'battery', b.pct, b.pct + '%', t + (b.watts ? ` · ${b.watts} W` : ''),
      b.status === 'Discharging' && b.pct <= 15 ? 'bad' : b.status === 'Discharging' && b.pct <= 30 ? 'warn' : ''));
  }
  if (d.cpu != null) rows.push(meter('cpu', 'CPU', 'chip', d.cpu, d.cpu + '%', `${d.cores} cores · load ${d.load[0]}`,
    d.cpu >= 90 ? 'bad' : d.cpu >= 70 ? 'warn' : ''));
  const mp = d.mem.total ? Math.round(100 * d.mem.used / d.mem.total) : 0;
  rows.push(meter('mem', 'Memory', 'grid', mp, gb(d.mem.used), 'of ' + gb(d.mem.total), mp >= 90 ? 'bad' : mp >= 75 ? 'warn' : ''));
  const dp = d.disk.total ? Math.round(100 * d.disk.used / d.disk.total) : 0;
  rows.push(meter('disk', 'Disk', 'disk', dp, dp + '% used', gb(d.disk.free) + ' free', dp >= 95 ? 'bad' : dp >= 85 ? 'warn' : ''));
  if (d.temp != null) rows.push(meter('temp', 'Heat', 'temp', Math.min(100, d.temp), d.temp + '°C', 'CPU package',
    d.temp >= 90 ? 'bad' : d.temp >= 80 ? 'warn' : ''));
  if (d.wifi && d.wifi.signal != null) rows.push(meter('wifi', 'Wi-Fi', 'wifi', d.wifi.signal, d.wifi.signal + '%', d.wifi.ssid, d.wifi.signal < 30 ? 'warn' : ''));
  setHTML($('#pcmeters'), rows.join(''));
  setHTML($('#pcprocs'), d.procs.length ? 'Busy now' + d.procs.map(p => `<span class="proc">${esc(p.name)} <b>${p.cpu.toFixed(0)}%</b></span>`).join('')
    : 'Nothing is working hard right now.');
  const v = $('#pcvol'), br = $('#pcbri');
  if (PC.drag !== 'volume' && d.volume.pct != null) { v.value = d.volume.pct; slideFill(v); setText($('#pcvolv'), d.volume.pct + '%'); }
  v.disabled = d.volume.pct == null;
  $('#pcmute').setAttribute('aria-pressed', String(!!d.volume.muted));
  if (PC.drag !== 'brightness' && d.brightness != null) { br.value = d.brightness; slideFill(br); setText($('#pcbriv'), d.brightness + '%'); }
  br.disabled = d.brightness == null;
  const m = d.media;
  setHTML($('#pcnow'), m && m.title ? `<b>${esc(m.title)}</b>${m.artist ? ' · ' + esc(m.artist) : ''}` : 'Nothing playing');
  setHTML($('#pcplay'), ic(m && m.status === 'Playing' ? 'pause' : 'play'));
  const shot = $('#pcshot');
  shot.hidden = !d.shot;
  if (d.shot && d.shot !== PC.shotAt) {
    PC.shotAt = d.shot;
    $('img', shot).src = '/shot.png?t=' + d.shot;
    setText($('#pcshotat'), 'Screenshot · ' + new Date(d.shot * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}));
  }
  pcHudRender();
}
function slideFill(el) { el.style.setProperty('--p', ((el.value - el.min) / (el.max - el.min) * 100) + '%'); }
async function pcFetch() {
  const [j, h] = await Promise.all([
    post({action: 'ws_computer'}).catch(() => null),
    post({action: 'ws_hud_state'}).catch(() => null),
  ]);
  if (h && h.ok) PC.hud = h;
  if (j && j.ok) { PC.d = j; pcRender(); }
  else if (h && h.ok) pcHudRender();
}
async function pcLoad() {
  const gen = ++PC.gen;
  spLoad();
  while (gen === PC.gen && VIEW === 'computer') {
    await pcFetch();
    await new Promise(r => setTimeout(r, 3000));
  }
}

// Free up space: caches AGX can empty, root-owned ones with the command to
// run, and the biggest folders in home (shown, never deleted from here). The
// scan runs on the server; poll until it is done.
const SP = {d: null, gen: 0};
async function spLoad(rescan) {
  const gen = ++SP.gen;
  let body = {action: 'ws_space', rescan: !!rescan};
  while (gen === SP.gen && VIEW === 'computer') {
    const j = await post(body).catch(() => null);
    body = {action: 'ws_space'};
    if (j && j.ok) { SP.d = j; spRender(); if (!j.busy) return; }
    await new Promise(r => setTimeout(r, 1500));
  }
}
function spRender() {
  const d = SP.d, items = d.items || [];
  $('#spscan').disabled = d.busy;
  if (!d.at) {
    setText($('#spsum'), '');
    return setHTML($('#spbody'), `<p class="hint sp-wait"><span class="xspin" aria-hidden="true"></span>Looking for space you can get back…</p>`);
  }
  const gets = i => i.saves != null ? i.saves : i.key === 'journal' ? Math.max(0, i.bytes - 200e6) : i.bytes;
  const total = items.reduce((n, i) => n + gets(i), 0);
  setText($('#spsum'), total >= 1e8 ? `about ${gb(total)} can go` : '');
  const rows = items.map(i => {
    const tag = i.tool ? `<code>${esc(i.tool)}</code>` : '';
    const act = i.cmd
      ? `<div class="sp-cmd"><code>${esc(i.cmd)}</code><button class="ibtn" data-do="copyText" data-copy="${esc(i.cmd)}" aria-label="Copy the command" data-tip="Copy">${ic('copy')}</button></div>`
      : `<button class="btn sm" data-do="spClean" data-key="${esc(i.key)}" data-label="${esc(i.label)}" data-size="${esc(gb(i.bytes))}">${ic('trash')}Empty</button>`;
    return `<li class="sp-row${i.cmd ? ' root' : ''}"><span class="sp-what"><b>${esc(i.label)}</b>${tag}<small>${esc(i.path)}${i.cmd ? ' · needs your password' : ''}</small></span>
      <span class="sp-size"><b>${esc(gb(gets(i)))}</b>${gets(i) !== i.bytes ? `<small>of ${esc(gb(i.bytes))}</small>` : ''}</span>${act}</li>`;
  }).join('');
  const big = d.big || [], top = big.length ? big[0].bytes : 1;
  const bigs = big.map(b => `<li><span>${esc(b.name)}</span><i style="--w:${Math.max(2, Math.round(100 * b.bytes / top))}%"></i><b>${esc(gb(b.bytes))}</b></li>`).join('');
  setHTML($('#spbody'), (rows ? `<ul class="sp-list">${rows}</ul>`
    : '<p class="hint">No caches worth emptying right now.</p>') +
    (bigs ? `<h3 class="sp-sub">Biggest folders in your home</h3><ol class="sp-big">${bigs}</ol>
      <p class="hint">AGX never deletes these. They're here so you can see where the space went.</p>` : ''));
}

// What the phone ran on this computer (newest first), from the activity log.
const AL_HOW = {'auto-run': 'auto-run', 'always': 'you said always', 'you said yes': 'you said yes'};
function alRender(rows) {
  const el = $('#phlog');
  if (!el) return;
  if (!rows || !rows.length) return setHTML(el, '<li class="al-none">Nothing has run from your phone yet.</li>');
  setHTML(el, rows.map(r => `<li class="al-row ${r.ok ? 'ok' : 'no'}">
    <span class="al-ic">${ic(r.kind === 'power' ? 'power' : 'term')}</span>
    <code title="${esc(r.what)}">${esc(short(r.what, 90))}</code><small>${r.ok ? '' : 'not run · '}${esc(AL_HOW[r.how] || r.how || '')}</small>
    <time>${esc(PH_WHEN(r.at))}</time></li>`).join(''));
}
// sliders: send while dragging (throttled), and once more on release
let pcSlideT = 0;
document.addEventListener('input', e => {
  const t = e.target;
  if (!t.matches || !t.matches('#pcvol, #pcbri')) return;
  PC.drag = t.dataset.op;
  slideFill(t);
  setText($(t.id === 'pcvol' ? '#pcvolv' : '#pcbriv'), t.value + '%');
  const now = Date.now();
  if (now - pcSlideT > 150) { pcSlideT = now; post({action: 'ws_computer_do', op: t.dataset.op, value: +t.value}); }
});
document.addEventListener('change', async e => {
  const t = e.target;
  if (!t.matches || !t.matches('#pcvol, #pcbri')) return;
  await post({action: 'ws_computer_do', op: t.dataset.op, value: +t.value});
  PC.drag = null;
});

// ---------------------------------------------------------------- phone (#/phone)
// Link WhatsApp by scanning a QR drawn here (the gateway hands over the code's
// module grid), see the Telegram bot, and the kinds of message you can send.
const PH = {d: null, gen: 0};
const PH_DEMO = [
  ['me', 'lock', '21:04'],
  ['agx', '🔒 Locked.', '21:04'],
  ['me', '```py\nn = int(input())\nprint(n * n)\n```\ninput:\n12', '21:05'],
  ['agx', '▶ *Python* · 0.1 s ✓\n```\n144\n```', '21:05'],
  ['me', 'battery', '21:08'],
  ['agx', '🔋 64% (Discharging)\n💾 27G free, 95% used\n🌡 51.0°C', '21:08'],
];
// WhatsApp's own marks: *bold*, ```blocks```
function waLite(t) {
  return esc(t).replace(/```[a-z+]*\n?([\s\S]*?)\n?```\n?/g, (_, c) => `<pre>${c}</pre>`).replace(/\*([^*\n]+)\*/g, '<b>$1</b>');
}
function phDemo() {
  setHTML($('#phchat'), PH_DEMO.map(([who, t, at]) =>
    `<div class="pb ${who}">${waLite(t)}<small>${at}</small></div>`).join(''));
}
function qrSvg(rows) {
  const n = rows.length;
  let path = '';
  rows.forEach((r, y) => { for (let x = 0; x < n; x++) if (r[x] === '1') path += `M${x} ${y}h1v1h-1z`; });
  return `<svg viewBox="0 0 ${n} ${n}" role="img" aria-label="WhatsApp link code"><path d="${path}" fill="#000"/></svg>`;
}
const PH_WHEN = s => new Date(s * 1000).toLocaleString([], {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
async function phFetch() {
  const j = await post({action: 'ws_phone'}).catch(() => null);
  if (!j || !j.ok) return null;
  PH.d = j;
  const wa = j.whatsapp || {};
  const lost = !!wa.unlinked_at && !wa.linked && wa.state !== 'pairing';      // it was linked once: that needs you. Never set up does not
  $('#phonedot').hidden = !lost;
  const g = $('#greetphone');
  if (g) g.hidden = !lost;
  bootLine('phone', wa.state === 'online' ? 'online' : wa.linked ? (wa.state || 'off') : wa.unlinked_at ? 'unlinked' : 'not set up',
    wa.state === 'online' || !wa.linked && !wa.unlinked_at ? 'ok' : 'warn');
  if (j.disk) bootLine('disk', `${gb(j.disk.free)} free`, j.disk.free < 20e9 ? 'bad' : j.disk.pct >= 95 ? 'warn' : 'ok');
  const gd = $('#greetdisk'), dk = j.disk;
  if (gd && dk) {
    gd.hidden = !(dk.free < 20e9 || dk.pct >= 98);       // a big disk at 97% with 30 GB left is fine
    setHTML($('span', gd), `<b>Disk ${dk.pct}% full</b>, ${esc(gb(dk.free))} left. Free up space`);
  }
  return j;
}
async function phLoad() {
  phDemo();
  const gen = ++PH.gen;
  while (gen === PH.gen && VIEW === 'phone') {
    if (await phFetch()) phRender();
    const st = PH.d && PH.d.whatsapp && PH.d.whatsapp.state;
    await new Promise(r => setTimeout(r, st === 'pairing' || st === 'connecting' ? 1200 : 4000));
  }
}
// Each line says one thing: what it is, how it is, and the one button that changes it. The body under it is only for what
// you still have to do.
function phHead(k, lamp, state, act, body) {
  $(`#ph${k}lamp`).className = 'lamp ' + lamp;
  setHTML($(`#ph${k}state`), state);
  setHTML($(`#ph${k}do`), act || '');
  const el = $(`#ph${k}body`);
  el.hidden = !body;
  setHTML(el, body || '');
}
function phRender() {
  const wa = PH.d.whatsapp || {}, tg = PH.d.telegram || {}, link = `<button class="btn sm primary" data-do="phPair">${ic('phone')}Link</button>`;
  if (!wa.deps) {
    phHead('wa', 'warn', 'not set up', '', '<p>Run <code>agx whatsapp setup</code> in a terminal once, then link it here.</p>');
  } else if (wa.state === 'online') {
    phHead('wa', 'ok', wa.me ? '<span class="wide">connected as </span>' + esc(wa.me) : 'connected', `<button class="btn sm danger" data-do="phUnlink">Unlink</button>`,
      wa.unread ? `<p class="warn">${plural(wa.unread, 'message')} could not be read today. Send ${wa.unread === 1 ? 'it' : 'them'} again.</p>`
        : '<p>Write to yourself in WhatsApp. AGX answers in that chat only.</p>');
  } else if (wa.state === 'pairing') {
    phHead('wa', 'busy', wa.qr ? 'scan the code' : 'getting a code…', '<button class="btn sm" data-do="phCancel">Cancel</button>', `<div class="ph-link">
      ${wa.qr ? `<div class="ph-qr">${qrSvg(wa.qr)}</div>` : `<div class="ph-qr wait"><span class="xspin" aria-hidden="true"></span></div>`}
      <ol class="ph-steps">
        <li><span>On your phone open <b>WhatsApp → Settings → Linked devices</b>.</span></li>
        <li><span>Tap <b>Link a device</b> and point the camera at this code. It refreshes by itself.</span></li>
        <li><span>Wait a few seconds. The dot above turns green when it's linked.</span></li>
      </ol></div>`);
  } else if (wa.state === 'connecting') {
    phHead('wa', 'busy', 'connecting…', '', wa.note ? `<p>${esc(wa.note)}</p>` : '');
  } else {
    phHead('wa', 'warn', wa.state === 'off' ? 'not running' : 'not linked', link,
      wa.unlinked_at ? `<p class="warn">Unlinked by WhatsApp, seen ${esc(PH_WHEN(wa.unlinked_at))}. Link it again to get your messages.</p>`
        : `<p>${esc(wa.note || 'Link it to run commands, send code and ask anything from your phone.')}</p>`);
  }
  $('#phset').hidden = !wa.deps;
  $('#phcmd').setAttribute('aria-checked', String(!!wa.commands));
  $('#phalert').setAttribute('aria-checked', String(!!wa.alerts));
  const auto = $('#phauto');
  auto.classList.toggle('on', !!(wa.autorun && wa.commands));
  setHTML(auto, !wa.commands ? '<span><b>Commands are off</b><small>code you send still runs, in the sandbox</small></span>'
    : wa.autorun ? '<span><b>Runs without asking</b><small>only shut down, restart and sleep ask first</small></span><small>change: <code>/autorun off</code></small>'
      : '<span><b>Asks before each command</b><small>answer yes, always or no</small></span><small>change: <code>/autorun on</code></small>');
  alRender(PH.d.activity);
  if (!tg.token) phHead('tg', '', 'no bot yet', '', '<p>Make one with @BotFather, then run <code>agx telegram setup</code> and <code>agx telegram pair</code>.</p>');
  else phHead('tg', tg.online ? 'ok' : 'warn', (tg.online ? 'online' : 'not running') + (tg.bot ? '<span class="wide"> as </span> ' + esc(tg.bot) : ''),
    `<small>${plural(tg.paired || 0, 'chat')} paired · commands ${tg.commands ? 'on' : 'off'}</small>`, '');
}

// ====================================================================== CTF
let CTF = {job: null, runId: '', poll: null, autoTarget: '', autoRx: '', files: []};
function ctfStopPoll() { if (CTF.poll) { clearInterval(CTF.poll); CTF.poll = null; } }
const ctfGb = mb => ((mb || 0) / 1000).toFixed(1) + ' GB';
const ctfTime = s => s < 60 ? s + 's' : s < 3600 ? Math.floor(s / 60) + 'm ' + s % 60 + 's' : Math.floor(s / 3600) + 'h ' + Math.floor(s % 3600 / 60) + 'm';

// The address and flag format are read out of the pasted text; anything typed by hand is left alone.
function ctfAutoParse() {
  const note = $('#ctfnote').value, tgt = $('#ctftarget'), rx = $('#ctfflagrx');
  const url = note.match(/https?:\/\/[^\s"'<>)\]]+/i);
  const nc = note.match(/\b(?:nc|ncat|netcat)\s+(?:-\S+\s+)*([a-zA-Z0-9.-]+)\s+(\d{2,5})\b/i);
  const found = nc ? `${nc[1]}:${nc[2]}` : url ? url[0].replace(/[.,;]+$/, '') : '';
  if (!tgt.value.trim() || tgt.value === CTF.autoTarget) tgt.value = CTF.autoTarget = found;
  const m = note.match(/\b([A-Za-z][A-Za-z0-9_]{1,24})\{(?:\.{2,3}|flag|secret|xxx|\s*)\}/i);
  if (!rx.value.trim() || rx.value === CTF.autoRx) rx.value = CTF.autoRx = m ? `${m[1]}{}` : '';
}

function ctfAddFiles(list) {
  for (const f of list) if (CTF.files.length < 8 && !CTF.files.some(x => x.name === f.name)) CTF.files.push(f);
  ctfShowFiles();
}
function ctfShowFiles() {
  const el = $('#ctffilelist');
  el.hidden = !CTF.files.length;
  setHTML(el, CTF.files.map((f, i) => `<button class="btn sm" data-do="ctfDropFile" data-i="${i}" aria-label="Remove ${esc(f.name)}">${esc(f.name)}<svg class="i"><use href="#i-x"/></svg></button>`).join(''));
}
function ctfDropFile(el) { CTF.files.splice(+el.dataset.i, 1); ctfShowFiles(); }

document.addEventListener('change', e => {
  if (e.target && e.target.id === 'ctffiles') { ctfAddFiles(e.target.files || []); e.target.value = ''; }
});
document.addEventListener('input', e => { if (e.target && e.target.id === 'ctfnote') ctfAutoParse(); });
document.addEventListener('keydown', e => {
  if (e.target && e.target.id === 'ctfnote' && (e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); ctfEngineSolve(); }
});
document.addEventListener('dragover', e => { if (VIEW === 'ctf') e.preventDefault(); });
document.addEventListener('drop', e => {
  if (VIEW !== 'ctf' || !e.dataTransfer || !e.dataTransfer.files.length) return;
  e.preventDefault(); ctfAddFiles(e.dataTransfer.files);
});

async function ctfCopyFlag(el) {
  try { await navigator.clipboard.writeText(el.dataset.flag); toast('Flag copied'); }
  catch (e) { toast('Could not copy. Select it by hand.', true); }
}

async function ctfLoad() {
  const d = await post({action: 'ctf_overview'});
  if (!d || !d.ok) return;
  const ms = d.models || [];
  $('#ctfsetup').hidden = !(d.engine && d.engine.ctf_venv && !d.engine.ctf_venv.ready);
  setHTML($('#ctfmodels'), ms.length ? ms.map(m => `<div class="ctf-mrow"><span class="ctf-mname">${esc(m.name)}</span><span class="ctf-size">${ctfGb(m.size_mb)}</span></div>`).join('')
    : '<p class="hint">None yet.</p>');
  setHTML($('#ctfcat'), (d.catalog || []).filter(m => !m.installed).map(m => `<div class="ctf-crow">
    <div class="ctf-cmeta"><span class="ctf-mname">${esc(m.label || m.name)}</span><small class="hint">${esc(m.note || '')}${m.fits ? '' : ' Too big for the graphics card, so slow.'}</small></div>
    <span class="ctf-size">${ctfGb(m.size_mb)}</span><button class="btn sm" data-do="ctfPull" data-name="${esc(m.name)}">Get</button></div>`).join(''));
  const live = (d.jobs || []).find(j => !j.done);
  const rows = (d.runs || []).filter(r => !live || r.id !== live.run_id);
  $('#ctfpast').hidden = !rows.length;
  setHTML($('#ctfreports'), rows.map(r => `<div class="ctf-rep"><span class="ctf-rtarget">${esc(r.name || r.id)}</span>
    ${r.flag ? `<button class="ctf-flagpill" data-do="ctfCopyFlag" data-flag="${esc(r.flag)}" title="Copy">${esc(r.flag)}</button>` : '<span class="hint">No flag</span>'}
    <small class="hint">${esc(r.at || '')}</small>
    ${r.report_ready ? `<button class="btn sm" data-do="ctfOpenRun" data-rid="${esc(r.id)}">Open</button>` : ''}
    ${!r.flag && r.can_continue ? `<button class="btn sm" data-do="ctfContinue" data-rid="${esc(r.id)}">Keep going</button>` : ''}</div>`).join(''));
  if (live && !CTF.job) ctfStartJob(live.id, live.run_id || '');
}

function ctfStartJob(jid, runId) {
  CTF.job = jid; CTF.runId = runId || '';
  $('#ctfrun').hidden = false;
  $('#ctflog').textContent = ''; $('#ctflog').hidden = false;
  $('#ctfflag').hidden = $('#ctfmaybe').hidden = $('#ctfrep').hidden = $('#ctfcont').hidden = true;
  $('#ctfstop').hidden = !runId;
  $('#ctfstate').textContent = 'Starting'; $('#ctfmeta').textContent = '';
  $('#ctfdot').className = 'ctf-dot on';
  ctfStopPoll();
  CTF.poll = setInterval(() => ctfPoll(jid), 1200);
  ctfPoll(jid);
}

function ctfShowFlag(flag, wrongOk) {
  $('#ctfflag').hidden = !flag;
  setHTML($('#ctfflag'), flag ? `<code>${esc(flag)}</code><span><button class="btn sm primary" data-do="ctfCopyFlag" data-flag="${esc(flag)}">Copy</button>
    ${wrongOk ? `<button class="btn sm" data-do="ctfContinue" data-wrong="${esc(flag)}">Wrong flag, keep going</button>` : ''}</span>` : '');
}
function ctfShowMaybe(list) {
  $('#ctfmaybe').hidden = !list.length;
  setHTML($('#ctfmaybe'), list.length ? 'Possible, not proven: ' + list.map(f => `<button class="ctf-flagpill" data-do="ctfCopyFlag" data-flag="${esc(f)}" title="Copy">${esc(f)}</button>`).join(' ') : '');
}

async function ctfPoll(jid) {
  const j = await post({action: 'ctf_job', id: jid});
  if (jid !== CTF.job) return;
  if (!j || !j.ok) { if (j) { ctfStopPoll(); CTF.job = null; } return; }      // a dropped request is not the end of the run
  const log = $('#ctflog'), end = log.scrollTop + log.clientHeight >= log.scrollHeight - 30, st = j.state || {};
  log.textContent = (j.lines || []).join('\n');
  if (end) log.scrollTop = log.scrollHeight;
  const flag = (j.flags || [])[0] || '', pull = j.kind === 'pull';
  $('#ctfstate').textContent = pull ? (j.done ? 'Download finished' : 'Downloading') : flag ? 'Flag found' : j.done ? (j.rc === 1 ? 'Something went wrong' : 'Stopped, no flag yet')
    : st.phase === 'TRIAGE' || !st.phase ? 'Looking at the challenge' : 'Working on it';
  $('#ctfmeta').textContent = [ctfTime(j.seconds || 0), st.steps ? st.steps + (st.steps === 1 ? ' command' : ' commands') : '', st.model || ''].filter(Boolean).join(' · ');
  $('#ctfdot').className = 'ctf-dot ' + (flag ? 'ok' : j.done ? '' : 'on');
  ctfShowFlag(flag, true);
  ctfShowMaybe(flag ? [] : st.possible || []);
  if (j.done) {
    ctfStopPoll(); CTF.job = null;
    $('#ctfstop').hidden = true; $('#ctfcont').hidden = pull || !!flag;
    if (!pull) ctfReport(CTF.runId);
    if (flag) toast('Flag found');
    ctfLoad();
  }
}

async function ctfReport(rid) {
  const r = await post({action: 'ctf_report', run_id: rid});
  $('#ctfrep').hidden = !(r && r.ok);
  if (r && r.ok) $('#ctfrepbody').textContent = r.report;
}

async function ctfOpenRun(el) {
  if (CTF.job) { toast('Stop the current challenge first.', true); return; }
  const rid = el.dataset.rid, r = await post({action: 'ctf_report', run_id: rid});
  if (!r || !r.ok) { toast('That report is gone.', true); return; }
  const st = r.state || {};
  CTF.runId = rid;
  $('#ctfrun').hidden = false; $('#ctflog').hidden = true; $('#ctfstop').hidden = true;
  $('#ctfstate').textContent = st.name || rid;
  $('#ctfmeta').textContent = st.flag ? 'Flag found' : 'No flag';
  $('#ctfdot').className = 'ctf-dot ' + (st.flag ? 'ok' : '');
  ctfShowFlag(st.flag || '', r.can_continue); ctfShowMaybe(st.flag ? [] : st.possible || []);
  $('#ctfcont').hidden = !!st.flag || !r.can_continue;
  $('#ctfrep').hidden = false; $('#ctfrep').open = true; $('#ctfrepbody').textContent = r.report;
  $('#ctfrun').scrollIntoView({block: 'start'});
}

const ctfB64 = f => new Promise((res, rej) => {
  const r = new FileReader(); r.onload = () => res(String(r.result || '')); r.onerror = () => rej(r.error); r.readAsDataURL(f);
});

async function ctfEngineSolve() {
  if (CTF.job) { toast('Stop the current challenge first.', true); return; }
  const target = $('#ctftarget').value.trim(), description = $('#ctfnote').value.trim();
  if (!target && !description && !CTF.files.length) { toast('Paste the challenge, or add its files.', true); $('#ctfnote').focus(); return; }
  const btn = $('#ctfgo'); btn.disabled = true;
  try {
    const uploads = [];
    for (const f of CTF.files) uploads.push({name: f.name, data_b64: await ctfB64(f)});
    const j = await post({action: 'ctf_engine_solve', category: $('#ctfcat_sel').value, target, description,
      flag_regex: $('#ctfflagrx').value.trim(), local: $('#ctflocal').checked, uploads});
    if (!j || !j.ok) { toast((j && j.msg) || 'Could not start.', true); return; }
    ctfStartJob(j.job, j.run_id);
  } catch (e) { toast('Could not read an attached file.', true); }
  finally { btn.disabled = false; }
}

async function ctfContinue(el) {
  if (CTF.job) { toast('Stop the current challenge first.', true); return; }
  const rid = el.dataset.rid || CTF.runId;
  const j = await post({action: 'ctf_continue', run_id: rid, wrong: el.dataset.wrong || ''});
  if (!j || !j.ok) { toast((j && j.msg) || 'Could not continue.', true); return; }
  ctfStartJob(j.job, j.run_id);
  $('#ctfrun').scrollIntoView({block: 'start'});
}

async function ctfStop() {
  if (!CTF.job) return;
  const r = await post({action: 'ctf_job_ctrl', id: CTF.job, op: 'stop'});
  if (!r || !r.ok) toast((r && r.msg) || 'Could not stop it.', true); else $('#ctfstate').textContent = 'Stopping';
}

async function ctfPull(el) {
  if (CTF.job) { toast('Stop the current challenge first.', true); return; }
  const j = await post({action: 'ctf_pull', names: [el.dataset.name]});
  if (!j || !j.ok) { toast((j && j.msg) || 'Could not start the download.', true); return; }
  ctfStartJob(j.job, '');
}


const DO = {
  ctfEngineSolve, ctfStop, ctfContinue, ctfOpenRun, ctfDropFile, ctfPull, ctfCopyFlag,
  pcOp: async t => {
    const op = t.dataset.op;
    const ask = {reboot: 'Restart the computer now?', poweroff: 'Shut the computer down now?', sleep: 'Put the computer to sleep?'};
    if (ask[op] && !confirm(ask[op])) return;
    t.disabled = true;
    const j = await post({action: 'ws_computer_do', op});
    t.disabled = false;
    if (!j.ok) toast(j.msg || 'That did not work', true);
    else if (j.msg) toast(j.msg);
    pcFetch();
  },
  hudTalk: () => { go('#/'); setTimeout(() => DO.liveVoice(), 80); },
  hudBarge: async () => {
    stopSpeakAudio();
    await post({action: 'ws_voice_barge'}).catch(() => {});
    pcFetch();
  },
  spScan: () => spLoad(true),
  spClean: async t => {
    if (!confirm(`Empty ${t.dataset.label} (${t.dataset.size})? It's a cache: it fills again when needed.`)) return;
    t.disabled = true;
    const j = await post({action: 'ws_space_clean', key: t.dataset.key});
    if (!j.ok) { t.disabled = false; return toast(j.msg || 'Could not empty it', true); }
    toast(j.freed ? `Freed ${gb(j.freed)}` : 'Emptied');
    if (SP.d) { SP.d.items = SP.d.items.filter(i => i.key !== t.dataset.key); spRender(); }
    pcFetch();
  },
  phPair: async t => {
    t.disabled = true;
    const j = await post({action: 'ws_phone_do', op: 'wa_pair'});
    if (!j.ok) toast(j.msg || 'Could not start linking', true);
    if (PH.d) { PH.d.whatsapp.state = 'pairing'; PH.d.whatsapp.qr = null; phRender(); }
  },
  phCancel: async () => { await post({action: 'ws_phone_do', op: 'wa_cancel'}); },
  phUnlink: async t => {
    if (!confirm('Unlink WhatsApp from AGX? You can link it again with a new code.')) return;
    t.disabled = true;
    const j = await post({action: 'ws_phone_do', op: 'wa_unlink'});
    toast(j.ok ? 'Unlinked' : (j.msg || 'Could not unlink'), !j.ok);
  },
  phToggle: async t => {
    const on = t.getAttribute('aria-checked') !== 'true';
    t.setAttribute('aria-checked', String(on));
    const j = await post({action: 'ws_phone_do', op: t.dataset.op, on});
    if (!j.ok) { t.setAttribute('aria-checked', String(!on)); toast(j.msg || 'Could not change that', true); }
    if (await phFetch()) phRender();
  },
  wsAnswer: async t => {
    $$(`.askcard[data-aid="${t.dataset.aid}"] button`).forEach(b => { b.disabled = true; });
    const j = await post({action: 'ws_answer', aid: t.dataset.aid, answer: t.dataset.ans});
    if (!j.ok) toast(j.msg || 'That question has expired', true);
  },
  rcPick: t => { rcOpen(t.dataset.id); },
  rcAnswer: async t => {
    $$(`.askcard[data-aid="${t.dataset.aid}"] button`).forEach(b => { b.disabled = true; });
    const j = await rcPost({op: 'answer', id: RCS.cur, aid: t.dataset.aid, answer: t.dataset.ans, from: 'web'});
    if (j.error) toast(j.error === 'already answered' ? 'Already answered' : j.error, true);
  },
  rcStop: async () => { await rcPost({op: 'stop', id: RCS.cur}); toast('Asked agx to stop'); },
  rcSend: () => rcSend(),
  kPick(btn) { kPick(+btn.dataset.i); },
  kOpen,
  cmpPick() { const p = $('#cmppick'); p.hidden = !p.hidden; if (!p.hidden) renderComparePicker(); },
  cmpToggle(btn) {
    const id = btn.dataset.id, i = CMP.picks.indexOf(id);
    if (i >= 0) CMP.picks.splice(i, 1); else if (CMP.picks.length < 4) CMP.picks.push(id);
    renderComparePicker(); renderComparePicked();
  },
  cmpUnpick(btn) { CMP.picks.splice(+btn.dataset.i, 1); renderComparePicked(); renderComparePicker(); },
  cmpRun: runCompare,
  toggleSide() { setSide(!sideIsOpen()); },
  pinChat(btn) {
    const id = btn.dataset.id;
    if (PINS.has(id)) PINS.delete(id); else PINS.add(id);
    STORE.set('agx.pins', [...PINS]);
    renderSideChats();
  },
  fold(btn) {
    const sec = btn.closest('.side-sec'), open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', String(open));
    sec.classList.toggle('folded', !open);
    STORE.set('agx.fold.' + sec.dataset.sec, !open);
  },
  goAgent(btn) {
    const n = agentNow(btn.dataset.agent);
    go(n.on.length === 1 ? '#/p/' + encodeURIComponent(n.on[0].name) : '#/crew');
  },
  async wkStart() {
    const tasks = $('#wktasks').value.split('\n').map(x => x.trim()).filter(Boolean);
    if (!tasks.length) { toast('Describe at least one task.', true); $('#wktasks').focus(); return; }
    $('#wkgo').disabled = true;
    const r = await post({action: 'ws_workers_start', repo: WK.repo, tasks, agent: $('#wkagent').value, ultrawork: $('#wkultra').checked && !$('#wkagent').value});
    if (!r.ok) { toast(r.msg || 'Could not start the workers', true); wkRender(); return; }
    $('#wktasks').value = '';
    toast(tasks.length > 4 ? 'Started the first 4 tasks' : 'Workers started');
    wkLoad();
  },
  async wkAgentAdd() {
    const name = $('#wkagname').value.trim(), command = $('#wkagcmd').value.trim();
    const r = await post({action: 'ws_workers_agents', op: 'add', name, command});
    if (!r.ok) { toast(r.msg || 'Could not add it', true); return; }
    $('#wkagname').value = $('#wkagcmd').value = '';
    WK.agents = r.agents; wkAgents(); toast('Agent added');
  },
  async wkAgentRemove(t) {
    const r = await post({action: 'ws_workers_agents', op: 'remove', name: t.dataset.name});
    if (!r.ok) { toast(r.msg || 'Could not remove it', true); return; }
    WK.agents = r.agents; wkAgents();
  },
  async wkStop(t) {
    t.disabled = true;
    const r = await post({action: 'ws_workers_stop', repo: WK.repo, job: t.dataset.job});
    toast(r.msg || (r.ok ? 'Stopping' : 'Could not stop them'), !r.ok);
    wkLoad();
  },
  async wkDiff(t) {
    const name = t.dataset.name;
    if (WK.open === name) { WK.open = ''; WK.diff = null; wkRender(); return; }
    const r = await post({action: 'ws_workers_diff', repo: WK.repo, branch: name});
    if (!r.ok) { toast(r.msg || 'Could not read the changes', true); return; }
    WK.open = name; WK.diff = r; wkRender();
  },
  async wkKeep(t) {
    const name = t.dataset.name;
    if (WK.sure !== name) { WK.sure = name; wkRender(); setTimeout(() => { if (WK.sure === name) { WK.sure = ''; wkRender(); } }, 6000); return; }
    WK.sure = '';
    const r = await post({action: 'ws_workers_keep', repo: WK.repo, branch: name});
    toast(r.msg || (r.ok ? 'Merged' : 'Could not merge'), !r.ok);
    if (r.ok && WK.open === name) { WK.open = ''; WK.diff = null; }
    wkLoad();
  },
  async wkRemove(t) {
    const name = t.dataset.name;
    const r = await post({action: 'ws_workers_remove', repo: WK.repo, branch: name});
    toast(r.msg || (r.ok ? 'Removed' : 'Could not remove it'), !r.ok);
    if (WK.open === name) { WK.open = ''; WK.diff = null; }
    wkLoad();
  },
  openAdd() { openModal('m-add'); scanRepos(); },
  openModels() { openModal('m-models'); },
  closeModal,
  addManual() { const i = $('#newpath'); if (i.value.trim()) { addProject(i.value.trim()); i.value = ''; } },
  addProject(btn) { addProject(btn.dataset.path); },
  ptab(btn, p) {
    const c = PROJ.get(p);
    c.el.dataset.tab = btn.dataset.tab;
    btn.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === btn)));
  },
  pmode(btn, p) {
    const c = PROJ.get(p);
    c.mode = btn.dataset.mode;
    btn.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === btn)));
    syncPMode(c); c.q.q.focus();
  },
  pwho(btn, p) {
    const c = PROJ.get(p);
    c.agent = btn.dataset.agent;
    btn.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b === btn)));
    syncPMode(c); c.q.q.focus();
  },
  newTask(btn, p) {
    const c = PROJ.get(p);
    DO.pmode($('[data-mode="task"]', c.el), p);
    if (c.el.dataset.tab === 'work') DO.ptab($('[data-tab="thread"]', c.el), p);
  },
  pSend(btn, p) { pSend(p); },
  explain(btn, p) { converse(p, 'claude', null, {action: 'explain', project: p}); },
  editPlan(btn, p) {
    const c = PROJ.get(p);
    c.editing = !c.editing;
    c.q.editor.hidden = !c.editing;
    c.q.plan.hidden = c.editing;
    btn.textContent = c.editing ? 'Close' : 'Edit';
    btn.setAttribute('aria-expanded', String(c.editing));
    if (c.editing) c.q.plan_ta.focus();
  },
  async savePlan(btn, p) {
    const c = PROJ.get(p);
    const j = await act('save_plan', p, {text: c.q.plan_ta.value});
    if (j && j.ok) c.planDirty = false;
  },
  toggleMode() {
    const m = $(WS.mode === 'image' ? '#imgmenu' : '#modemenu'), open = m.hidden;
    if (open) closeMenu();
    if (open) {                          // open towards whichever side has room
      const r = $('.cwrap').getBoundingClientRect();
      const above = r.top - 28, below = innerHeight - r.bottom - 28, down = below > above;
      m.classList.toggle('down', down);
      m.style.maxHeight = Math.max(220, Math.min(560, down ? below : above)) + 'px';
    }
    m.hidden = !open;
    $('#cmode').setAttribute('aria-expanded', String(open));
  },
  task(btn) {
    WS.task = btn.dataset.task;
    WS.model = '';
    $('#wsmodel').value = '';
    renderTasks();
    renderWhy();
    if (btn.classList.contains('chip')) $('#wsq').focus();
  },
  tier(btn) {
    WS.tier = btn.dataset.tier;
    $$('#sizeseg button').forEach(b => b.setAttribute('aria-checked', String(b === btn)));
    renderTasks();
    renderWhy();
  },
  wsSend,
  pickImage() { $('#wsfile').click(); },
  unattach,
  newChat,
  delChat(btn) { deleteChat(btn.dataset.id); },
  toggleChatMenu() {
    const m = $('#chatmenu'), open = m.hidden;
    closeMenu();
    m.hidden = !open;
    $('#chatmore').setAttribute('aria-expanded', String(open));
    if (open) { $('.hm-item', m).focus(); }
  },
  chatRename() {
    closeMenu();
    const c = CHATS.find(x => x.id === WS.id);
    if (WS.busy) { toast('Wait for the reply first.', true); return; }
    if (!c) return;
    const b = $('#chattitle'), inp = document.createElement('input');
    inp.className = 'title-in'; inp.value = c.title; inp.maxLength = 80; inp.setAttribute('aria-label', 'Chat name');
    b.hidden = true; b.after(inp); inp.focus(); inp.select();
    let done = false;
    const end = save => {
      if (done) return;
      done = true;
      const v = inp.value.trim().replace(/\s+/g, ' ');
      inp.remove(); b.hidden = false;
      if (save && v && v !== c.title) { c.title = v; saveChat(true); }
    };
    inp.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); end(true); $('#chatmore').focus(); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(false); $('#chatmore').focus(); }
    });
    inp.addEventListener('blur', () => end(true));
  },
  chatExportMd() { closeMenu(); exportChat('md'); },
  chatExportJson() { closeMenu(); exportChat('json'); },
  chatDelete() { closeMenu(); if (WS.id) deleteChat(WS.id); },
  async copyMsg(btn) {
    const m = WS.log[+btn.dataset.i];
    try { await navigator.clipboard.writeText(m.content); toast('Copied'); }
    catch (e) { toast('Copy failed — select and copy manually', true); }
  },
  artRun(btn) {
    const art = btn.closest('.artifact'), view = $('.art-view', art);
    let code = ''; try { code = decodeURIComponent(escape(atob(art.dataset.code || ''))); } catch (e) { /* bad base64 */ }
    if (art.classList.contains('previewing')) {
      view.innerHTML = `<pre><code>${hl(code, art.dataset.hl)}</code></pre>`;
      art.classList.remove('previewing'); btn.textContent = 'Preview'; return;
    }
    const html = /<html[\s>]|<!doctype/i.test(code) ? code
      : `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><body style="margin:12px;font-family:system-ui,sans-serif">${code}`;
    const fr = document.createElement('iframe');
    fr.className = 'art-frame'; fr.title = 'Preview'; fr.setAttribute('sandbox', 'allow-scripts allow-modals');
    fr.srcdoc = html;
    view.replaceChildren(fr);
    art.classList.add('previewing'); btn.textContent = 'Code';
  },
  async artCopy(btn) {
    let code = ''; try { code = decodeURIComponent(escape(atob(btn.closest('.artifact').dataset.code || ''))); } catch (e) { /* bad base64 */ }
    try { await navigator.clipboard.writeText(code); toast('Copied'); }
    catch (e) { toast('Copy failed — select and copy manually', true); }
  },
  toggleKeys,
  keySave(btn) {
    const row = btn.closest('.prov'), input = $('input', row), key = input.value.trim();
    if (!key) { input.focus(); return; }
    wsCall(btn, {action: 'ws_key_save', provider: row.dataset.prov, key}, j => { if (j.ok) input.value = ''; });
  },
  keyTest(btn) { wsCall(btn, {action: 'ws_key_test', provider: btn.closest('.prov').dataset.prov}); },
  setMode(btn) { setMode(btn.dataset.mode); $('#wsq').focus(); },
  cyclePerm() {
    const next = PERM_ORDER[(PERM_ORDER.indexOf(WS.perm) + 1) % PERM_ORDER.length];
    setPerm(next);
    toast(PERM_META[next].tip.replace(' · Shift+Tab', ''));
    if (VIEW === 'chat') $('#wsq').focus();
  },
  async artExec(btn) {
    const art = btn.closest('.artifact'), lang = art.dataset.lang, code = decode64(art.dataset.code);
    let out = $('.art-out', art);
    if (!out) { out = document.createElement('div'); out.className = 'art-out'; art.appendChild(out); }
    out.innerHTML = '<div class="art-out-h"><span class="xspin"></span>Running in the sandbox…</div>';
    btn.disabled = true;
    let j;
    try { j = await post({action: 'run_code', language: lang, code}); } catch (e) { j = {ok: false, msg: String(e)}; }
    btn.disabled = false;
    if (!j.ok) { out.innerHTML = `<div class="art-out-h bad">${esc(j.msg || 'Could not run it')}</div>`; return; }
    const text = ((j.stdout || '') + (j.stderr ? (j.stdout ? '\n' : '') + j.stderr : '')).trimEnd();
    out.innerHTML = `<div class="art-out-h ${j.exit === 0 ? 'ok' : 'bad'}">${esc(j.stage)} · exit ${j.exit} · ${j.seconds} s · sandboxed, no network</div>
      <pre>${esc(text || '(no output)')}</pre>`;
  },
  artToggle(btn) {
    const art = btn.closest('.artifact'), on = art.classList.toggle('show-code');
    btn.textContent = on ? 'Diagram' : 'Code';
  },
  async memAdd() {
    const i = $('#memadd'), v = i.value.trim();
    if (!v) { i.focus(); return; }
    const j = await post({action: 'memory_edit', add: v});
    if (j.ok) { ASSIST = j; renderAssistant(); toast('Remembered'); }
  },
  async memForget(btn) {
    const j = await post({action: 'memory_edit', forget: +btn.dataset.k});
    if (j.ok) { ASSIST = j; renderAssistant(); }
  },
  useSkill(btn) {
    if (!$('#keyspanel').hidden) toggleKeys();
    go(WS.id ? '#/c/' + WS.id : '#/'); setMode('chat');
    const t = $('#wsq'); t.value = '/' + btn.dataset.skill + ' '; grow(t); syncSend(); t.focus();
  },
  slashPick(btn) {
    const t = $('#wsq'); t.value = '/' + btn.dataset.name + ' '; closeSlash(); grow(t); syncSend(); t.focus();
  },
  toolsToggle(btn) {
    WS.tools = !WS.tools; STORE.set('agx.tools', WS.tools);
    btn.setAttribute('aria-checked', String(WS.tools));
    toast(WS.tools ? 'Tools on: web search, memory and skills' : 'Tools off: plain chat');
  },
  toBottom() { WS.stick = true; const sc = $('#chatscroll'); sc.scrollTo({top: sc.scrollHeight, behavior: 'smooth'}); },
  retryMsg(btn) {
    const i = +btn.dataset.i, u = WS.log[i - 1];
    if (WS.busy || !u || u.role !== 'user') return;
    WS.log = WS.log.slice(0, i - 1);
    WS.rendered = WS.log.length;
    WS.files = (u.files || []).slice(); renderFiles();
    const t = $('#wsq'); t.value = u.content || '';
    if (typeof u.image === 'string' && u.image.startsWith('/media/')) attachURL(u.image, 'The picture');
    if (WS.mode === 'image') setMode('chat');
    wsSend();
  },
  planGo() {
    if (WS.busy) return;
    setPerm('auto');
    const t = $('#wsq'); t.value = 'Carry out the plan.'; wsSend();
  },
  async undoFiles(btn) {
    const i = +btn.dataset.i, m = WS.log[i], u = WS.log[i - 1];
    if (!u || !u.t) return;
    const j = await post({action: 'ws_rewind', chat: WS.id, since: u.t}).catch(() => null);
    toast(j ? j.msg[0].toUpperCase() + j.msg.slice(1) : 'Request failed', !(j && j.ok));
    if (j && j.ok) { m.changed = 0; renderWsMsg(i); }
  },
  async folderSave() {
    const slug = PJ.cur, j = await post({action: 'ws_project_save', slug, folder: $('#pjfolderin').value.trim()}).catch(() => null);
    if (!j || !j.ok) { toast((j && j.msg[0].toUpperCase() + j.msg.slice(1)) || 'Request failed', true); return; }
    $('#pjfolderrow').hidden = true; toast('AGX works in that folder now'); loadProject(slug, true);
  },
  folderEdit() {
    const r = $('#pjfolderrow'); r.hidden = !r.hidden;
    if (!r.hidden) { const t = $('#pjfolderin'); t.value = PJ.data ? PJ.data.folder.replace(/^\/home\/[^/]+/, '~') : ''; t.focus(); t.select(); }
  },
  editMsg(btn) {
    const i = +btn.dataset.i, u = WS.log[i];
    if (WS.busy || !u) return;
    WS.log = WS.log.slice(0, i);
    WS.rendered = WS.log.length;
    renderWsLog(); saveChat();
    WS.files = (u.files || []).slice(); renderFiles();
    const t = $('#wsq'); t.value = u.content || ''; grow(t); syncSend(); t.focus();
    if (typeof u.image === 'string' && u.image.startsWith('/media/')) attachURL(u.image, 'The picture');
  },
  imgEngine(btn) { IMG.engine = btn.dataset.engine; saveImg(); },
  imgAspect(btn) { IMG.aspect = btn.dataset.aspect; saveImg(); },
  imgIdea(btn) { const t = $('#wsq'); t.value = btn.textContent; grow(t); syncSend(); t.focus(); },
  newImage() { go(WS.id ? '#/c/' + WS.id : '#/'); setMode('image'); $('#wsq').focus(); },
  imgVary(btn) {
    const m = WS.log[+btn.dataset.i], meta = m.meta || {};
    imgSend(meta.prompt || m.prompt, {engine: meta.engine || IMG.engine, aspect: meta.aspect || IMG.aspect, remix: null, enhance: false});
  },
  imgRetry(btn) {
    const m = WS.log[+btn.dataset.i];
    if (m.retry) imgSend(m.retry.prompt, Object.assign({}, m.retry.o, {seed: null}));
  },
  imgRemix(btn) { const m = WS.log[+btn.dataset.i]; setMode('image'); attachURL(m.image, 'This picture'); $('#wsq').focus(); },
  imgAsk(btn) { const m = WS.log[+btn.dataset.i]; setMode('chat'); attachURL(m.image, 'This picture'); $('#wsq').focus(); },
  async imgCopy(btn) {
    const m = WS.log[+btn.dataset.i];
    try { await navigator.clipboard.writeText((m.meta && m.meta.prompt) || m.prompt || ''); toast('Prompt copied'); }
    catch (e) { toast('Copy failed', true); }
  },
  openImg(btn) {
    const m = WS.log[+btn.dataset.i];
    openLightbox(Object.assign({url: m.image, prompt: m.prompt}, m.meta || {}), 'chat');
  },
  galOpen(btn) { openLightbox(GALLERY[+btn.dataset.k], 'gallery'); },
  lbVary() {
    const m = LB.m; closeModal();
    imgSend(m.prompt, {engine: m.engine || IMG.engine, aspect: m.aspect || IMG.aspect, remix: null, enhance: false});
  },
  lbRemix() { const m = LB.m; closeModal(); go(WS.id ? '#/c/' + WS.id : '#/'); setMode('image'); attachURL(m.url, 'This picture'); $('#wsq').focus(); },
  lbAsk() { const m = LB.m; closeModal(); go(WS.id ? '#/c/' + WS.id : '#/'); setMode('chat'); attachURL(m.url, 'This picture'); $('#wsq').focus(); },
  lbPrompt() {
    const m = LB.m; closeModal(); go(WS.id ? '#/c/' + WS.id : '#/'); setMode('image');
    if (m.aspect) { IMG.aspect = m.aspect; saveImg(); }
    const t = $('#wsq'); t.value = m.prompt || ''; grow(t); syncSend(); t.focus();
  },
  async lbDelete() {
    const m = LB.m;
    if (!confirm('Delete this image for good?')) return;
    const j = await post({action: 'ws_image_delete', id: m.id});
    toast(j.ok ? 'Deleted' : (j.msg || 'Could not delete it'), !j.ok);
    closeModal();
    if (j.ok) loadGallery(true);
  },
  apiTab(btn) { API_TAB.cur = btn.dataset.tab; STORE.set('agx.apitab', API_TAB.cur); renderApi(); },
  showToken(btn) {
    const c = $('#apitok'), on = c.dataset.shown !== '1';
    c.dataset.shown = on ? '1' : '0';
    c.textContent = on ? TOKEN : hush(TOKEN);
    btn.innerHTML = ic('eye') + (on ? 'Hide' : 'Show');
  },
  async copyText(btn) {
    try { await navigator.clipboard.writeText(btn.dataset.copy || ''); toast('Copied'); }
    catch (e) { toast('Copy failed — select and copy manually', true); }
  },
  // projects
  newProject() { $('#npname').value = ''; $('#npgoal').value = ''; openModal('m-proj'); },
  async projCreate() {
    const btn = $('[data-do="projCreate"]'), name = $('#npname').value.trim();
    if (!name) { $('#npname').focus(); return; }
    btn.disabled = true;
    const j = await post({action: 'ws_project_save', name, goal: $('#npgoal').value.trim()}).catch(e => ({ok: false, msg: String(e)}));
    btn.disabled = false;
    if (!j.ok) { toast(j.msg || 'Could not create it', true); return; }
    closeModal(); loadProjects(); loadRoutines();
    go('#/project/' + encodeURIComponent(j.slug));
  },
  goalEdit() { goalEdit(true); },
  goalCancel() { goalEdit(false); },
  async goalSave() {
    const btn = $('[data-do="goalSave"]'), slug = PJ.cur;
    btn.disabled = true;
    const j = await post({action: 'ws_project_save', slug, goal: $('#pjgoalin').value.trim()}).catch(() => ({ok: false}));
    btn.disabled = false;
    if (!j.ok) { toast(j.msg || 'Could not save the goal', true); return; }
    goalEdit(false); toast('Goal saved'); loadProject(slug, true); loadProjects();
  },
  async noteAdd() {
    const i = $('#pjnote'), note = i.value.trim();
    if (!note) { i.focus(); return; }
    const j = await post({action: 'ws_project_note', slug: PJ.cur, note}).catch(() => ({ok: false}));
    if (!j.ok) { toast(j.msg || 'Could not add the note', true); return; }
    i.value = ''; loadProject(PJ.cur, true);
  },
  async projFile(btn) {
    const path = btn.dataset.path;
    const j = await post({action: 'ws_project_file', slug: PJ.cur, path}).catch(() => ({ok: false}));
    if (!j.ok) { toast(j.msg || 'Could not open it', true); return; }
    setText($('#ovt'), path);
    setHTML($('#ovc'), /\.(md|markdown)$/i.test(path) ? `<div class="wmsg filemd"><div class="body">${mdLite(j.text)}</div></div>`
      : `<pre class="filepre"><code>${esc(j.text)}</code></pre>`);
    openModal('ov');
  },
  async copyFolder() {
    try { await navigator.clipboard.writeText((PJ.data && PJ.data.folder) || ''); toast('Folder path copied'); }
    catch (e) { toast('Copy failed — select and copy manually', true); }
  },
  async projDelete() {
    const p = PJ.data && PJ.data.project;
    if (!p || !confirm(`Delete the project ${p.name}? Its goal, notes and files go for good. Its chats stay.`)) return;
    const j = await post({action: 'ws_project_delete', slug: p.slug}).catch(() => ({ok: false}));
    toast(j.ok ? 'Project deleted' : 'Could not delete it', !j.ok);
    if (j.ok) { PJ.cur = null; PJ.data = null; loadProjects(); go('#/projects'); }
  },
  projAsk() { if (PJ.cur) startProjectChat(PJ.cur, $('#pjq').value.trim()); },
  async projIndex(btn) {
    if (!PJ.cur) return;
    btn.disabled = true;
    const j = await post({action: 'ws_project_index', slug: PJ.cur, force: true}).catch(() => ({ok: false}));
    btn.disabled = false;
    toast(j.ok ? `Indexed ${j.docs || 0} docs (${j.chunks || 0} chunks)` : (j.msg || 'Indexing failed'), !j.ok);
    if (j.ok) loadProject(PJ.cur, true);
  },
  async mcpInstall(btn) {
    btn.disabled = true;
    const j = await post({action: 'ws_mcp_install', id: btn.dataset.id}).catch(() => ({ok: false}));
    btn.disabled = false;
    if (!j.ok) { toast(j.msg || 'Could not install MCP server', true); return; }
    ASSIST.mcp_catalog = j.catalog || ASSIST.mcp_catalog;
    renderAssistant();
    toast(`Connected ${btn.dataset.id}`);
  },
  async mcpRemove(btn) {
    btn.disabled = true;
    const j = await post({action: 'ws_mcp_remove', id: btn.dataset.id}).catch(() => ({ok: false}));
    btn.disabled = false;
    if (!j.ok) { toast(j.msg || 'Could not remove MCP server', true); return; }
    ASSIST.mcp_catalog = j.catalog || ASSIST.mcp_catalog;
    renderAssistant();
    toast(`Removed ${btn.dataset.id}`);
  },
  // routines
  rtNew() { rtOpen(null); },
  rtNewForProject() { rtOpen(null, {project: PJ.cur}); },
  rtIdea(btn) { rtOpen(null, rtIdeas()[+btn.dataset.k]); },
  rtEg(btn) { $('#rtwhen').value = btn.textContent; rtParse(); $('#rtwhen').focus(); },
  rtEdit(btn) { rtOpen((RT.list || []).find(r => r.slug === btn.closest('[data-slug]').dataset.slug)); },
  async rtSave() {
    const btn = $('#rtsave');
    const body = {action: 'ws_routine_save', name: $('#rtname').value.trim(), schedule: $('#rtwhen').value.trim(),
      prompt: $('#rtprompt').value.trim(), project: $('#rtproj').value, slug: RT.edit || ''};
    for (const [k, id] of [['name', '#rtname'], ['schedule', '#rtwhen'], ['prompt', '#rtprompt']]) {
      if (!body[k]) { $(id).focus(); toast(k === 'prompt' ? 'Say what it should do.' : `Give it a ${k === 'name' ? 'name' : 'schedule'}.`, true); return; }
    }
    const old = RT.edit && (RT.list || []).find(x => x.slug === RT.edit);
    if (old && !old.enabled) body.enabled = false;
    btn.disabled = true;
    const j = await post(body).catch(e => ({ok: false, msg: String(e)}));
    btn.disabled = false;
    if (!j.ok) { toast(j.msg || 'Could not save it', true); return; }
    closeModal(); toast(old ? 'Routine saved' : 'Routine added');
    loadRoutines();
    if (VIEW === 'project') loadProject(PJ.cur, true);
  },
  async rtToggle(btn) {
    const slug = btn.closest('[data-slug]').dataset.slug, on = btn.getAttribute('aria-checked') !== 'true';
    btn.setAttribute('aria-checked', String(on));
    btn.closest('.rcard').classList.toggle('off', !on);
    await post({action: 'ws_routine_toggle', slug, on}).catch(() => {});
    loadRoutines();
  },
  async rtRun(btn) {
    const slug = btn.closest('[data-slug]').dataset.slug;
    btn.disabled = true;
    const j = await post({action: 'ws_routine_run', slug}).catch(() => ({ok: false}));
    toast(j.msg || (j.ok ? 'Started' : 'Could not start it'), !j.ok);
    setTimeout(loadRoutines, 400);
  },
  rtReports(btn) { rtReports(btn.closest('[data-slug]').dataset.slug); },
  repOpen(btn) { rtReports(RT.rep, btn.dataset.rep); },
  async rtDelete(btn) {
    const r = (RT.list || []).find(x => x.slug === btn.closest('[data-slug]').dataset.slug);
    if (!r || !confirm(`Delete the routine ${r.name} and its reports?`)) return;
    const j = await post({action: 'ws_routine_delete', slug: r.slug}).catch(() => ({ok: false}));
    toast(j.ok ? 'Routine deleted' : 'Could not delete it', !j.ok);
    loadRoutines();
  },
};
document.addEventListener('click', e => {
  const t = e.target.closest('[data-act],[data-do],[data-file]');
  if (!e.target.closest('#modemenu,#imgmenu,#cmode,#chatmenu,#chatmore')) closeMenu();
  if (!t || t.disabled) return;
  const holder = t.closest('[data-p]');
  const p = holder ? holder.dataset.p : null;
  if (t.dataset.file) { openFile(t.dataset.file, t.dataset.label); return; }
  if (t.dataset.act) { runAct(t.dataset.act, p); return; }
  if (DO[t.dataset.do]) DO[t.dataset.do](t, p, e);
});
$$('.modal').forEach(m => m.addEventListener('click', e => { if (e.target === m) closeModal(); }));
document.addEventListener('keydown', e => {
  if (trapTop()) {
    if (e.key === 'Tab') { trapTab(e); return; }
    if (e.key === 'Escape') { e.preventDefault(); closeTop(); return; }
  }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && (e.key === 'k' || e.key === 'K')) {
    e.preventDefault();
    if ($('#m-k').hidden) kOpen(); else closeModal();
    return;
  }
  if (e.target.id === 'kq') {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      K.at = (K.at + (e.key === 'ArrowDown' ? 1 : -1) + K.items.length) % Math.max(1, K.items.length);
      kRender(); return;
    }
    if (e.key === 'Enter') { e.preventDefault(); kPick(K.at); return; }
  }
  if (trapTop() && e.key !== 'Enter') return;          // Enter still submits a dialog's own field
  if (e.key === 'Escape' && WS.ctrl) { e.preventDefault(); stopGen(); return; }
  const typing = e.target.closest && e.target.closest('input,textarea,select,[contenteditable]');
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && (e.key === 'z' || e.key === 'Z') && (!typing || typing.value === '') && toast._undo) {    // a field with text keeps its own undo
    e.preventDefault(); toast._undo(); return;
  }
  if (e.key === '/' && !typing && VIEW === 'chat' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); $('#wsq').focus(); return; }
  if (e.key === '?' && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); openModal('m-keys'); return; }
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === 'O' || e.key === 'o')) { e.preventDefault(); newChat(); return; }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && (e.key === 'b' || e.key === 'B')) { e.preventDefault(); setSide(!sideIsOpen()); return; }
  if (e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[0-9]$/.test(e.code)) {
    const a = $(`.rail [aria-keyshortcuts="Alt+${e.code.slice(5)}"]`);
    if (a) { e.preventDefault(); go(a.getAttribute('href')); }
    return;
  }
  if (e.key === 'Escape') {
    if (!$('#chatmenu').hidden) { closeMenu(); $('#chatmore').focus(); return; }
    if (!$('#modemenu').hidden || !$('#imgmenu').hidden) { closeMenu(); $('#cmode').focus(); return; }
    return;
  }
  if (!typing && e.key.length === 1 && e.key !== ' ' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.defaultPrevented) {
    const b = typeBox();                         // letters go into the page's box, wherever the focus was
    if (b) b.focus({preventScroll: true});
    return;
  }
  const t = e.target, holder = t.closest && t.closest('[data-p]');
  if (e.key === 'Tab' && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && VIEW === 'chat'
      && WS.mode !== 'image') {
    e.preventDefault(); DO.cyclePerm(); return;
  }
  if (t.id === 'wsq' && e.key === 'Tab' && !$('#slashmenu').hidden) {       // complete the first match
    e.preventDefault(); const b = $('#slashmenu .mm-item'); if (b) DO.slashPick(b); return;
  }
  const send = e.key === 'Enter' && !e.shiftKey && !e.isComposing;
  if (t.id === 'wsq' && send) { e.preventDefault(); wsSend(); }
  else if (t.classList.contains('chat-in') && send) { e.preventDefault(); pSend(holder.dataset.p); }
  else if (t.id === 'newpath' && e.key === 'Enter') DO.addManual();
  else if (t.id === 'pjq' && send) { e.preventDefault(); DO.projAsk(); }
  else if (t.id === 'cmpq' && send) { e.preventDefault(); runCompare(); }
  else if (t.id === 'pjnote' && e.key === 'Enter') { e.preventDefault(); DO.noteAdd(); }
  else if (t.id === 'pjfolderin' && e.key === 'Enter') { e.preventDefault(); DO.folderSave(); }
  else if (t.id === 'pjgoalin' && send) { e.preventDefault(); DO.goalSave(); }
  else if (t.id === 'npname' && e.key === 'Enter') { e.preventDefault(); DO.projCreate(); }
});
$('#rtwhen').addEventListener('input', rtParse);
$('#kq').addEventListener('input', kRender);
$('#pjq').addEventListener('input', e => grow(e.target));
document.addEventListener('change', e => {
  const s = e.target;
  if (s.matches('#models select')) act('set_model', null, {agent: s.dataset.agent, model: s.value});
});
$('#note').addEventListener('input', e => {
  const n = e.target;
  n._dirty = true;
  clearTimeout(n._t);
  n._t = setTimeout(async () => {
    try { await post({action: 'set_note', text: n.value}); SET.session_note = n.value; } catch (err) { /* retried on next edit */ }
    n._dirty = false;
  }, 900);
});
$('#wsmodel').addEventListener('change', e => {
  WS.model = e.target.value;            // an exact model overrides the task pick
  renderTasks();
  renderWhy();
});
$('#wsq').addEventListener('input', e => { grow(e.target); syncSend(); renderTok(); renderSlash(); });
$('#imenhance').addEventListener('change', e => { IMG.enhance = e.target.checked; saveImg(); });
// Stop auto-scrolling once the reader scrolls up, resume when back at the bottom.
$('#chatscroll').addEventListener('scroll', e => {
  const el = e.target;
  WS.stick = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  syncToBottom();
});
$('#wsfile').addEventListener('change', e => { addFiles(e.target.files); e.target.value = ''; });
$('#wsq').addEventListener('paste', e => {
  const f = [...((e.clipboardData || {}).files || [])].find(x => x.type.startsWith('image/'));
  if (f) { e.preventDefault(); attachFile(f); }
});
addEventListener('hashchange', route);
$('#rcq').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); rcSend(); } });
$('#rcq').addEventListener('input', e => grow(e.target));
let _resizeT = 0;
function syncViewport() {
  railInd();
  const openMenu = !$('#modemenu').hidden ? $('#modemenu') : !$('#imgmenu').hidden ? $('#imgmenu') : null;
  if (openMenu) {
    const r = $('.cwrap').getBoundingClientRect();
    const above = r.top - 28, below = innerHeight - r.bottom - 28, down = below > above;
    openMenu.classList.toggle('down', down);
    openMenu.style.maxHeight = Math.max(200, Math.min(560, down ? below : above)) + 'px';
  }
  if (VIEW === 'chat') {
    // the home has no newest message to follow: it stays at its top
    if (!WS.log.length) $('#chatscroll').scrollTop = 0;
    else if (WS.stick) stickBottom(); else syncToBottom();
  }
}
addEventListener('resize', () => { clearTimeout(_resizeT); _resizeT = setTimeout(syncViewport, 80); }, {passive: true});
WIDE.addEventListener('change', () => { document.body.classList.remove('side-open'); $('#sidescrim').hidden = true; trapOff($('#side')); syncViewport(); });
// Coming back to a tab left open or un-minimized: refresh live telemetry & models.
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  tick();
  syncViewport();
  if (VIEW === 'chat') wsRefresh();
  if (VIEW === 'computer') pcFetch();
});

// ---------------------------------------------------------------- refresh
async function tick() {
  if (TICKING) return;
  TICKING = true;
  try {
    const r = await fetch('/api');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const raw = await r.json();
    DATA = raw.projects || []; MODELS = raw.models || {}; SET = raw.settings || {}; CYCLE = raw.cycle || null;
    if (raw.who && raw.who !== WHO) { WHO = raw.who; renderChatProject(); }
    whoField(raw.name || '');
    const ch = $('#chatchrome'); if (ch) ch.hidden = !raw.ext_connected;
    LOADED = true;
    const busy = DATA.reduce((n, p) => n + working(p).length, 0);
    bootLine('crew', busy ? `${busy} working` : DATA.length ? `idle · ${plural(DATA.length, 'repo')}` : 'no repos yet', 'ok');
    renderSideAgents(); renderSideProjects(); renderBadge(); renderCrew(); renderModels();
    if (VIEW === 'proj') renderDetail();
    syncSweeps();
    tick.n = (tick.n || 0) + 1;
    if (VIEW === 'routines' || tick.n % 8 === 0) loadRoutines();
    if (VIEW === 'project' && PJ.cur && tick.n % 2 === 0) loadProject(PJ.cur, true);
    if (VIEW !== 'remote' && tick.n % 3 === 0) rcList();
    if (VIEW !== 'phone' && tick.n % 8 === 1) phFetch();      // the sidebar dot + home line, every ~30 s
    if (VIEW === 'remote' && tick.n % 2 === 0) { const had = RCS.list.length; rcList().then(l => { if (l.length !== had) rcLoad(); }); }
    if ($('#live').className === 'live off') toast('Back online.');       // said once, when the connection returns
    $('#live').className = 'live on';
    bootDone();
    setText($('#sub'), 'Live · ' + new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}));
    $('#railhud').dataset.tip = 'Live · updated ' + new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
  } catch (e) {
    if ($('#live').className === 'live on') toast('Lost the connection to AGX. Retrying…', true);     // said once, when it drops
    $('#live').className = 'live off';
    setText($('#sub'), 'Lost the dashboard. Retrying…');
    $('#railhud').dataset.tip = 'Lost the dashboard. Retrying…';
  } finally { TICKING = false; }
}
// ---------------------------------------------------------------- the look
// Glass on the desktop's wallpaper (or plain black), with a mono, wallpaper
// or custom accent. The wallpaper and its colours come from HyDE (wall.set,
// wallbash), so the page changes when the desktop does. agx.look also keeps
// the CSS variables it resolved to, so index.html paints them before app.js.
const LOOK = Object.assign({bg: 'glass', accent: 'wall', hex: '#4f8cff'}, STORE.get('agx.look', {}));
if (LOOK.v !== 3) Object.assign(LOOK, {accent: 'wall', v: 3});      // once: back to the wallpaper's own colour
const TERMV = {'--acc': '#4f8cff', '--acc-2': '#3d74e6', '--acc-3': '#8ab6ff', '--acc-ink': '#000', '--tint': '#0a1430'};   // agxui's BLUE, BLUE_LO, BLUE_HI
const WALL = {d: null};
const ACCENTS = {'#ff8fa3': 'Rose', '#ffb86c': 'Amber', '#f6e27f': 'Lemon', '#7ee0b8': 'Mint', '#7cc4ff': 'Sky', '#b4a2ff': 'Lilac'};
const MONO = {'--acc': '#f2f2f3', '--acc-2': '#6a6a74', '--acc-3': '#c4c4cc', '--acc-ink': '#000', '--tint': '#101014'};
function lumOf(hex) {
  const n = parseInt(hex.slice(1), 16), [r, g, b] = [n >> 16, n >> 8 & 255, n & 255].map(c => {
    c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const inkFor = hex => (lumOf(hex) > 0.179 ? '#000' : '#fff');          // whichever of the two stands out more on it
const toneVars = hex => ({'--acc': hex, '--acc-2': `color-mix(in oklab,${hex} 42%,#000)`,
  '--acc-3': `color-mix(in oklab,${hex} 55%,#fff)`, '--acc-ink': inkFor(hex), '--tint': `color-mix(in oklab,${hex} 34%,#05060a)`});
function hsl(hex) {
  const n = parseInt(hex.slice(1), 16), [r, g, b] = [n >> 16, n >> 8 & 255, n & 255].map(c => c / 255), M = Math.max(r, g, b), m = Math.min(r, g, b), l = (M + m) / 2, d = M - m;
  return [d ? (M === r ? (g - b) / d + 6 : M === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60 % 360 : 0, d ? d / (1 - Math.abs(2 * l - 1)) : 0, l];
}
function unhsl(h, s, l) {
  const f = n => { const k = (n + h / 30) % 12; return Math.round(255 * (l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1)))).toString(16).padStart(2, '0'); };
  return '#' + f(0) + f(8) + f(4);
}
// The colour as the page can use it: small text is written in it, so a dark one is lifted until it reads on the glass (4.5:1).
function lit(hex) {
  const [h, s, l] = hsl(hex);
  let up = l, out = hex;
  while (lumOf(out) < 0.2 && up < 0.95) out = unhsl(h, s, up += 0.02);
  return out;
}
// HyDE's own accent is a pastel. Here it keeps the hue and gets the picture's strength back; a grey picture stays grey.
function vivid(hex) { const [h, s, l] = hsl(hex); return s < 0.12 ? hex : lit(unhsl(h, Math.max(s, 0.92), Math.min(0.72, Math.max(0.64, l)))); }
function applyLook() {
  const d = document.documentElement, w = WALL.d;
  if (w) Object.assign(LOOK, {wallV: w.has ? w.v : null, wallAcc: w.palette && w.palette.accent, wallTint: w.palette && w.palette.tint, wallGlow: w.glow || null});
  const hasWall = LOOK.wallV != null;
  const bg = LOOK.bg === 'glass' && (hasWall || !w) ? 'glass' : 'black';
  const accent = LOOK.accent === 'wall' && !LOOK.wallAcc ? 'mono' : LOOK.accent;
  const vars = Object.assign({}, accent === 'mono' ? MONO : accent === 'term' ? TERMV : toneVars(accent === 'wall' ? vivid('#' + LOOK.wallAcc) : lit(LOOK.hex)));
  const glow = accent === 'wall' && LOOK.wallGlow;          // the light on the edges: the wallpaper's own two colours, left and right
  Object.assign(vars, glow ? {'--hot': '#' + glow[0], '--cool': '#' + glow[1]} : {'--hot': vars['--acc'], '--cool': vars['--acc-3']});
  if (hasWall) vars['--wallimg'] = `url("/wall.jpg?v=${LOOK.wallV}")`;
  if (hasWall) wallTone(`/wall.jpg?v=${LOOK.wallV}`); else delete d.dataset.wall;
  if (accent === 'wall' && LOOK.wallTint) vars['--tint'] = '#' + LOOK.wallTint;      // the glass takes the colour too: the picture's own shade, or the accent's
  ['--wallimg', ...Object.keys(MONO)].forEach(k => { if (!(k in vars)) d.style.removeProperty(k); });
  Object.entries(vars).forEach(([k, v]) => d.style.setProperty(k, v));
  d.dataset.look = bg;
  d.dataset.accent = accent;
  STORE.set('agx.look', Object.assign({}, LOOK, {vars}));
  if (FX.on && FX.ctx) fxTint();                             // the opening is running: its lights change with the look
  renderLook();
  wallPlay();
}
// A wallpaper that moves on the desktop moves here too, behind the home's clear glass. It holds its frame while the glass
// is frosted (a chat, another page), while the page is hidden, and stays a still with reduced motion.
const WALLV = {key: '', url: ''};
function wallPlay() {
  const v = $('#wallv'), w = WALL.d;
  if (!v) return;
  const key = !STILL && LOOK.move !== false && w && w.live && document.documentElement.dataset.look === 'glass' ? String(w.v) : '';
  if (key !== WALLV.key) {
    WALLV.key = key;
    v.classList.remove('on'); v.pause(); v.removeAttribute('src');
    if (WALLV.url) URL.revokeObjectURL(WALLV.url);
    WALLV.url = '';
    if (key) fetch('/wall.webm?v=' + key).then(r => (r.ok ? r.blob() : Promise.reject(r.status))).then(b => {
      if (WALLV.key !== key) return;
      WALLV.url = URL.createObjectURL(b);
      v.src = WALLV.url;
      wallPlay();
    }).catch(() => { /* the still picture stays */ });
    return;
  }
  const run = key && WALLV.url && BOOT.done && !document.hidden && VIEW === 'chat' && $('#view-chat').classList.contains('home');
  if (run && v.paused) v.play().then(() => v.classList.add('on')).catch(() => { /* the browser said no: the still stays */ });
  else if (!run && !v.paused) v.pause();
}
document.addEventListener('visibilitychange', wallPlay);
document.addEventListener('change', e => { if (e.target.id === 'wallmove') { LOOK.move = e.target.checked; applyLook(); } });
function renderLook() {
  const w = WALL.d, hasWall = LOOK.wallV != null;
  $$('.look-card').forEach(b => {
    const on = b.dataset.bg === LOOK.bg;
    b.setAttribute('aria-checked', String(on));
    if (b.dataset.bg === 'glass') b.disabled = !!w && !hasWall;
  });
  $('#lookmove').hidden = !(w && w.live);
  $('#wallmove').checked = LOOK.move !== false;
  setText($('#lookwall'), w && !w.has ? 'no wallpaper found (HyDE, awww or swww)' : w && w.name ? `now: ${w.name}` : 'your desktop\'s wallpaper');
  const sw = (key, color, label) => {
    const on = LOOK.accent === key && (key !== 'hex' || LOOK.hex.toLowerCase() === color.toLowerCase());
    return `<button class="sw${on ? ' on' : ''}" role="radio" aria-checked="${on}" data-do="setAccent" data-acc="${key}"
      data-hex="${esc(color)}" style="--c:${esc(color)}" aria-label="${esc(label)}" data-tip="${esc(label)}"><i></i></button>`;
  };
  const custom = LOOK.accent === 'hex' && !(LOOK.hex.toLowerCase() in ACCENTS);
  setHTML($('#swatches'), sw('term', '#4f8cff', 'Terminal blue, as agx draws it') + sw('mono', '#f2f2f3', 'Mono, like the desktop bar')
    + (LOOK.wallAcc ? sw('wall', vivid('#' + LOOK.wallAcc), 'From the wallpaper') : '')
    + Object.entries(ACCENTS).map(([c, name]) => sw('hex', c, name)).join('')
    + `<label class="sw pick${custom ? ' on' : ''}" style="--c:${esc(LOOK.hex)}" data-tip="Your own colour">
        <input type="color" id="acccustom" value="${esc(LOOK.hex)}" aria-label="Your own accent colour"><i>${ic('plus')}</i></label>`);
}
// A bright wallpaper shows through the glass enough to make grey text unreadable, so the panels get a
// darker scrim for it (and only for it). Judged on a tiny copy: the 80th percentile of the pixels' brightness.
// What the picture asks of the glass. --veil: how much the frost covers; more where the picture's brightest parts would take
// the dimmest grey under 4.5:1. --shade: the same for the words that stand on the bare picture at home, measured where they stand.
const TONE = {px: null, iw: 0, ih: 0, W: 96, H: 54};
const LIN = Float32Array.from({length: 256}, (_, i) => { const v = i / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
function toneAt(cells, a, ink) {                        // the luminance of the brightest 2% of these cells under a cover of ink
  const lum = cells.map(i => { const c = k => LIN[Math.round(TONE.px[i + k] * (1 - a) + ink * a)]; return 0.2126 * c(0) + 0.7152 * c(1) + 0.0722 * c(2); });
  return lum.sort((x, y) => x - y)[Math.floor(lum.length * 0.98)] || 0;
}
function wallTone(src) {
  const img = new Image();
  img.onload = () => {
    const c = document.createElement('canvas'), d = document.documentElement; c.width = TONE.W; c.height = TONE.H;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0, TONE.W, TONE.H);
    Object.assign(TONE, {px: g.getImageData(0, 0, TONE.W, TONE.H).data, iw: img.naturalWidth, ih: img.naturalHeight});
    const all = Array.from({length: TONE.W * TONE.H}, (_, i) => i * 4);
    let veil = 0.81;                                       // never thinner than this: a panel is a panel, not a window
    while (veil < 0.9 && toneAt(all, veil, 10) > 0.035) veil += 0.01;
    d.style.setProperty('--veil', Math.round(veil * 100) + '%');
    const lum = all.map(i => 0.2126 * LIN[TONE.px[i]] + 0.7152 * LIN[TONE.px[i + 1]] + 0.0722 * LIN[TONE.px[i + 2]]).sort((x, y) => x - y);
    if (lum[Math.floor(lum.length * 0.8)] > 0.35) d.dataset.wall = 'bright';
    else delete d.dataset.wall;
    homeShade();
  };
  img.src = src;
}
function homeShade() {
  const view = $('#view-chat'), deck = $('.greet.deck');
  if (!TONE.px || !deck || !view.classList.contains('home') || !deck.offsetParent) return;
  const v = view.getBoundingClientRect(), w = $('#wall').getBoundingClientRect(), k = Math.max(w.width / TONE.iw, w.height / TONE.ih) || 1;
  const gx = x => Math.min(TONE.W - 1, Math.max(0, Math.floor(((x - w.left - w.width / 2) / k / TONE.iw + 0.5) * TONE.W)));
  const gy = y => Math.min(TONE.H - 1, Math.max(0, Math.floor(((y - w.top - w.height / 2) / k / TONE.ih + 0.5) * TONE.H)));
  let shade = 0.72;                                                     // and never lighter than this behind the words
  for (const b of [...$$('.deck-top > *'), ...$$('#gauges .st'), $('#hsong')].filter(e => e.offsetParent).map(e => e.getBoundingClientRect())) {      // each line on its own: one white spot under the date is enough
    const cells = [];
    for (let y = gy(b.top); y <= gy(b.bottom); y++) for (let x = gx(b.left); x <= gx(b.right); x++) cells.push((y * TONE.W + x) * 4);
    while (shade < 0.95 && toneAt(cells, 1 - 0.5 * (1 - shade * 0.7), 6) > 0.07) shade += 0.02;
  }
  const top = $('.deck-top').getBoundingClientRect();
  view.style.setProperty('--shade', shade.toFixed(2));
  view.style.setProperty('--mid', Math.round(top.top + top.height / 2 - v.top) + 'px');
}
if (window.ResizeObserver) { const o = new ResizeObserver(homeShade); o.observe($('.greet.deck')); o.observe($('#view-chat')); }
async function loadWall(j) {
  j = j || await post({action: 'ws_wall'}).catch(() => null);
  if (!j || !j.ok) return;
  const changed = !WALL.d || WALL.d.k !== j.k;
  if (changed && WALL.d && j.has) {                          // the new picture is ready before the old one goes: no black in between
    const im = new Image();
    im.src = '/wall.jpg?v=' + j.v;
    await im.decode().catch(() => { /* shown as it is */ });
  }
  WALL.d = j;
  if (changed) applyLook(); else { renderLook(); wallPlay(); }
  if (j.making && !loadWall.t) loadWall.t = setTimeout(() => { loadWall.t = 0; loadWall(); }, 4000);      // its video is on the way
}
// AGX was updated while this page was open: load the new page by itself, in the same chat, at a moment when that takes nothing
// away: no reply coming, nothing half-typed or attached, no dialog open, no voice, and hands off for a few seconds.
const BUILD = {now: ($('meta[name="agx-build"]') || {}).content || '', touched: 0, t: 0};
for (const ev of ['keydown', 'pointerdown', 'input']) addEventListener(ev, () => { BUILD.touched = Date.now(); }, {capture: true, passive: true});
function canRenew() {
  if (WS.busy || VOICE.live || (WS.files || []).length || Date.now() - BUILD.touched < 3000 || $('.modal:not([hidden]),[role="dialog"]:not([hidden])')) return false;
  return !$$('textarea,input:not([type]),input[type="text"],input[type="password"],input[type="url"]').some(e => e.offsetParent && e.value.trim() && e.value !== e.defaultValue);
}
function newBuild(b) {
  if (!b || b === BUILD.now || !/^[0-9a-f]+$/.test(BUILD.now)) return;
  BUILD.now = b;
  try { if (sessionStorage.getItem('agx.build') === b) return; } catch (e) { return; }      // loaded for it once already
  clearInterval(BUILD.t);
  BUILD.t = setInterval(() => {
    if (!canRenew()) return;
    clearInterval(BUILD.t);
    try { sessionStorage.setItem('agx.build', b); } catch (e) { return; }
    location.reload();
  }, 1000);
}
// The page changes together with the desktop: the server answers this the moment there is another wallpaper. Only while
// somebody looks; coming back to the page asks at once.
async function followWall() {
  if (followWall.on || document.hidden) return;
  followWall.on = true;
  for (let bad = 0; !document.hidden;) {
    const j = await fetch('/api/wall?k=' + ((WALL.d && WALL.d.k) || '') + '&b=' + BUILD.now).then(r => (r.ok ? r.json() : null)).catch(() => null);
    if (j && j.ok) {
      bad = 0;
      newBuild(j.build);
      if (!WALL.d || j.k !== WALL.d.k) await loadWall(j);
    } else await new Promise(r => setTimeout(r, Math.min(30, 2 ** bad++) * 1000));
  }
  followWall.on = false;
}
document.addEventListener('visibilitychange', followWall);
document.addEventListener('input', e => {
  if (e.target.id !== 'acccustom') return;
  LOOK.accent = 'hex'; LOOK.hex = e.target.value;
  applyLook();
});
Object.assign(DO, {
  setLook(b) { if (!b.disabled) { LOOK.bg = b.dataset.bg; applyLook(); } },
  setAccent(b) { LOOK.accent = b.dataset.acc; if (b.dataset.acc === 'hex') LOOK.hex = b.dataset.hex; applyLook(); },
  openLook() {
    if ($('#keyspanel').hidden) toggleKeys();
    $('#keyspanel').scrollTop = 0;
  },
  openKeys() {                            // straight to the first provider that wants a key
    if ($('#keyspanel').hidden) toggleKeys();
    const want = (WS.state ? WS.state.providers : []).find(p => p.signup && !p.local && !p.cli && !p.anon && !p.has_key);
    const row = want && WS.rows.get(want.id);
    if (row && row.el.tagName === 'DETAILS') row.el.open = true;
    $('#h-provs').scrollIntoView({block: 'start'});
    if (row) { const box = row.el.querySelector('input'); if (box) box.focus({preventScroll: true}); }
  },
});

// ---------------------------------------------------------------- home: the live deck
// The empty chat: a big clock and the greeting, one line about this machine,
// the last chats, then the chat box. Everything else is one click away (the
// rail, Ctrl+K). It polls only while you're looking at it (the light reading,
// about 0.1 s on the server).
const HUD = {d: null, busy: false, cpu: []};
const deckOn = () => VIEW === 'chat' && !WS.log.length && !document.hidden;
async function hudFetch() {
  if (HUD.busy) return;
  HUD.busy = true;
  try {
    const j = await post({action: 'ws_computer', lite: true});
    if (j && j.ok) { HUD.d = j; HUD.cpu = [...HUD.cpu, j.cpu || 0].slice(-7); hudRender(); }
    wxFetch();
  } catch (e) { /* the live dot says so */ } finally { HUD.busy = false; }
}
function powerLine(b) {
  if (!b) return ['on mains power', 'ok'];
  const t = b.status === 'Charging' ? `charging${b.minutes ? ' · full in ' + dur(b.minutes * 60) : ''}`
    : b.status === 'Discharging' ? (b.minutes ? dur(b.minutes * 60) + ' left' : 'on battery')
    : b.status === 'Full' || b.status === 'Not charging' ? 'plugged in' : (b.status || '').toLowerCase();
  return [`${b.pct}% · ${t}`, b.status === 'Discharging' && b.pct <= 15 ? 'bad' : b.status === 'Discharging' && b.pct <= 30 ? 'warn' : 'ok'];
}
function powerShort(b) {                       // for the opening, where a reading has room for a few words
  if (!b) return 'mains';
  const m = b.minutes, left = !m ? '' : m < 90 ? `${m} min left` : `${Math.round(m / 60)} h left`;
  const t = b.status === 'Charging' ? 'charging' : b.status === 'Discharging' ? left : b.status === 'Full' ? 'full' : 'plugged in';
  return `${b.pct}%${t ? ' · ' + t : ''}`;
}
// One quiet line about this computer under the greeting: a reading is tinted only when it needs you,
// and the whole line opens the Computer page, which has the detail (and the sound and screen controls).
function statList(d) {
  const b = d.battery, mem = d.mem || {}, disk = d.disk || {}, pct = (u, t) => t ? Math.round(100 * u / t) : 0, t = d.temp;
  const mp = pct(mem.used, mem.total), dp = pct(disk.used, disk.total);
  return [
    b ? {k: 'bat', l: 'Battery', v: `${b.pct}%`, p: b.pct, st: powerLine(b)[1], tip: powerLine(b)[0]}
      : {k: 'bat', l: 'Power', v: 'mains', p: 100, st: 'ok'},
    {k: 'cpu', l: 'CPU', v: d.cpu == null ? '–' : `${d.cpu}%`, p: d.cpu, st: d.cpu > 90 ? 'warn' : 'ok', tip: `load ${(d.load || [])[0] || '–'}`},
    {k: 'mem', l: 'Memory', v: `${mp}%`, p: mp, st: mp > 90 ? 'warn' : 'ok', tip: `${gb(mem.used || 0)} of ${gb(mem.total || 0)} in use`},
    {k: 'disk', l: 'Disk', v: `${gb(disk.free || 0)} free`, p: dp, st: disk.free < 20e9 ? 'bad' : dp >= 95 ? 'warn' : 'ok'},
    {k: 'wifi', l: 'Wi-Fi', v: d.wifi ? `${d.wifi.signal}%` : 'off', p: d.wifi && d.wifi.signal, st: d.wifi ? (d.wifi.signal < 35 ? 'warn' : 'ok') : 'warn',
      tip: d.wifi ? d.wifi.ssid : 'not connected'},
    ...(t == null ? [] : [{k: 'temp', l: 'Heat', v: `${t}°`, p: t, st: t >= 90 ? 'bad' : t >= 80 ? 'warn' : 'ok'}]),
  ];
}
// Each reading has a small drawing of itself that shows the value: battery cells, the last processor loads, memory cells,
// a disk's ring, the bars of the signal, a thermometer. All 18 px high.
const ST_ART = {
  bat: `<svg width="38" height="18" viewBox="0 0 38 18"><rect class="line" x="1" y="2.5" width="32" height="13" rx="3.2"/><path class="nub" d="M35.6 7v4"/>${
    [0, 1, 2, 3, 4, 5, 6, 7].map(i => `<rect class="c" style="--i:${i}" x="${3.6 + i * 3.45}" y="5" width="2.45" height="8" rx=".7"/>`).join('')}<path class="bolt" d="M18.9 .8l-6 9.3h4.1l-1.5 7.1 6.3-9.6h-4.2z"/></svg>`,
  cpu: `<svg width="26" height="18" viewBox="0 0 26 18">${[0, 1, 2, 3, 4, 5, 6].map(i => `<rect class="c on v" x="${1 + i * 3.6}" y="2" width="2.3" height="14" rx=".6"/>`).join('')}</svg>`,
  mem: `<svg width="25" height="18" viewBox="0 0 25 18">${[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map(i => `<rect class="c" x="${1 + (i >> 1) * 4.8}" y="${i % 2 ? 3 : 9.8}" width="3.6" height="5.2" rx=".9"/>`).join('')}</svg>`,
  disk: '<svg width="18" height="18" viewBox="0 0 18 18"><circle class="back" cx="9" cy="9" r="6.6"/><circle class="ring" cx="9" cy="9" r="6.6" pathLength="100" transform="rotate(-90 9 9)"/><circle class="hub" cx="9" cy="9" r="1.7"/></svg>',
  wifi: `<svg width="21" height="18" viewBox="0 0 21 18">${[0, 1, 2, 3].map(i => `<rect class="c" x="${1 + i * 5}" y="${11.5 - i * 3.1}" width="3.4" height="${4.5 + i * 3.1}" rx=".9"/>`).join('')}</svg>`,
  temp: '<svg width="13" height="18" viewBox="0 0 13 18"><path class="line" d="M8.7 10V3.7a2.2 2.2 0 10-4.4 0V10a4 4 0 104.4 0z"/><path class="mercury" d="M6.5 13.2V3.6" pathLength="100"/><circle class="hub" cx="6.5" cy="13.2" r="2"/></svg>',
};
function statArt(el, g) {
  const p = Math.min(100, Math.max(0, g.p || 0)), cells = $$('.c:not(.v)', el), n = g.k === 'wifi' ? (p ? Math.max(1, Math.ceil(p / 25)) : 0) : Math.ceil(p / 100 * cells.length);
  cells.forEach((c, i) => { if (c.classList.contains('on') !== i < n) c.classList.toggle('on', i < n); });
  $$('.c.v', el).forEach((c, i, all) => {
    const v = Math.max(15, HUD.cpu[HUD.cpu.length - all.length + i] || 0) / 100, s = `scaleY(${v.toFixed(2)})`;
    if (c.dataset.s !== s) { c.dataset.s = s; c.style.transform = s; }
  });
}
// The song that is on: bars that move while it plays, and its name. A click pauses it or lets it go on; a new song comes in with a glitch.
function songRender(m) {
  const box = $('#hsong'), on = !!(m && m.title && m.status !== 'Stopped') && !WS.project, id = on ? m.title + '|' + m.artist : '';
  if (box.hidden === on) box.hidden = !on;
  if (!on) { box.dataset.id = ''; return; }
  const plays = String(m.status === 'Playing');
  if (box.dataset.id !== id) {
    if (box.dataset.id && !STILL) replay(box, 'zap');
    box.dataset.id = id;
    setHTML($('#hsongt'), `<b>${esc(m.title)}</b>${m.artist ? ` ${esc(m.artist)}` : ''}`);
  }
  if (box.dataset.plays !== plays) {
    box.dataset.plays = plays;
  }
  const say = `${plays === 'true' ? 'Pause' : 'Play'} ${m.title}${m.artist ? ' · ' + m.artist : ''}`;
  if (box.title !== say) { box.title = say; box.setAttribute('aria-label', say); }
}
function hudRender() {
  const d = HUD.d;
  if (!d) return;
  bootLine('power', powerShort(d.battery), powerLine(d.battery)[1]);
  const box = $('#gauges'), list = statList(d), off = !!WS.project;
  if (box.hidden !== off) box.hidden = off;
  list.forEach(g => {                                  // a refresh that changes nothing writes nothing
    let el = $(`.st[data-k="${g.k}"]`, box);
    if (!el) {
      el = document.createElement('span');
      el.className = 'st'; el.dataset.k = g.k; el.innerHTML = `<i class="art" aria-hidden="true">${ST_ART[g.k] || ''}</i><span></span> <b></b>`;
      box.appendChild(el);
    }
    setText($('span', el), g.l);
    statArt(el, g);
    setText($('b', el), g.v);
    if (el.dataset.st !== g.st) el.dataset.st = g.st;
    const plug = g.k === 'bat' && d.battery ? String(d.battery.status === 'Charging') : '';
    if (plug && el.dataset.on !== plug) { if (el.dataset.on && !STILL) replay(el, 'zap'); el.dataset.on = plug; }      // plugged in or pulled out
    const p = String(Math.min(100, Math.max(0, Math.round(g.p || 0))));
    if (el.dataset.p !== p) { el.dataset.p = p; el.style.setProperty('--n', p); }
    if (el.title !== (g.tip || '')) { el.title = g.tip || ''; if (g.k === 'bat') el.setAttribute('aria-label', `${g.l} ${g.tip || g.v}`); }
  });
  [...box.children].forEach(el => { if (!list.some(g => g.k === el.dataset.k)) el.remove(); });
  songRender(d.media);
  if (!WS.project && WS.mode !== 'image') setText($('#greetp'), '');
}
// The weather under the greeting: the server asks wttr.in at most every 20
// minutes; this asks the server every 10 while the deck is up.
const WX = {d: null, at: 0};
const WX_SNOW = [179, 182, 185, 227, 230, 281, 284, 311, 314, 317, 320, 323, 326, 329, 332, 335, 338, 350, 362, 365, 368, 371, 374, 377];
function wxIcon(code, night) {
  if (code === 113) return night ? 'moon' : 'sun';
  if (code === 116) return night ? 'cloud' : 'cloudsun';
  if (code === 119 || code === 122) return 'cloud';
  if ([143, 248, 260].includes(code)) return 'fog';
  if ([200, 386, 389, 392, 395].includes(code)) return 'storm';
  return WX_SNOW.includes(code) ? 'snow' : 'rain';
}
function wxNight(d) {
  const mins = t => { const m = /(\d+):(\d+)\s*([AP]M)/i.exec(t || ''); return m ? (+m[1] % 12 + (m[3].toUpperCase() === 'PM' ? 12 : 0)) * 60 + +m[2] : null; };
  const now = new Date(), n = now.getHours() * 60 + now.getMinutes(), up = mins(d.sunrise), down = mins(d.sunset);
  return up == null || down == null ? now.getHours() < 6 || now.getHours() >= 19 : n < up || n >= down;
}
async function wxFetch() {
  if (Date.now() - WX.at < 10 * 60e3) return wxRender();
  WX.at = Date.now();
  const j = await post({action: 'ws_weather'}).catch(() => null);
  if (j && j.ok) WX.d = j;
  wxRender();
}
function wxRender() {
  const el = $('#hwx'), d = WX.d;
  if (!el) return;
  el.hidden = !!WS.project || WS.mode === 'image';
  if (!d) return;
  setHTML(el, `${ic(wxIcon(d.code, wxNight(d)))}<b>${d.temp}°</b><span>${esc((d.desc || '').toLowerCase())}</span><span>${esc(d.place)}</span>`);
  el.title = `${d.low}° to ${d.high}° today · feels ${d.feels}° · humidity ${d.humidity}% · wind ${d.wind} km/h${d.stale ? ' · last known' : ''}`;
}
// A block of code or output that scrolls must be reachable from the keyboard, or its far end cannot be read
// without a mouse. Checked a moment after the page changes, only for blocks that really overflow.
const FOCUSABLE = 'a[href],button,input,select,textarea,summary,[tabindex]:not([tabindex="-1"])';
function fixScrollers() {
  $$('pre, code, .vscroll, .mdtable').forEach(p => {
    if (p.hasAttribute('tabindex') || !p.clientWidth) return;
    if ([...p.querySelectorAll(FOCUSABLE)].some(e => !e.disabled && e.offsetParent !== null)) return;   // something inside already takes the keyboard in
    if (p.scrollWidth > p.clientWidth + 1 || p.scrollHeight > p.clientHeight + 1) p.tabIndex = 0;
  });
}
fixScrollers.later = () => { clearTimeout(fixScrollers.t); fixScrollers.t = setTimeout(fixScrollers, 300); };
new MutationObserver(fixScrollers.later).observe(document.body, {childList: true, subtree: true});
addEventListener('resize', fixScrollers.later);
addEventListener('hashchange', fixScrollers.later);
function replay(el, cls) { if (el) { el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); } }       // a one-off animation, from its start
// 24-hour time that reads 00:05 just after midnight in every locale (hour12:false can give 24:05).
const HM = {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'};
function deckClock() {
  const now = new Date();
  const hm = now.toLocaleTimeString([], HM), clock = $('#hclock');
  if (clock.dataset.t && clock.dataset.t !== hm && !STILL && !document.hidden && !$('#boot')) glitchTime(clock, hm);
  else rollText(clock, hm);
  rollText($('#hsec'), String(now.getSeconds()).padStart(2, '0'));
  clock.parentNode.style.setProperty('--s', now.getSeconds());
  setText($('#hdate'), now.toLocaleDateString([], {weekday: 'long', day: 'numeric', month: 'long'}));
}
// The minute turns with a glitch: the time splits into red and blue slices while the digits that change run through
// code, then it stands still again. A new hour takes a little longer.
const GLITCH = '0123456789#%&$<>/=+';
function glitchTime(el, hm) {
  const old = el.dataset.t, p = el.parentNode, hour = hm.slice(0, 2) !== old.slice(0, 2), ms = hour ? 1500 : 950;
  el.dataset.t = hm;
  p.style.setProperty('--gl', ms + 'ms');
  replay(p, 'glitch');
  clearTimeout(el._g); el._g = setTimeout(() => p.classList.remove('glitch'), ms + 60);
  [...hm].forEach((c, i) => {
    const s = el.children[i];
    if (!s || (c === old[i] && !hour) || c === ':') return;
    s.innerHTML = `<i class="keep">${esc(c)}</i><i class="scram" aria-hidden="true"></i>`;      // the new digit keeps the place
    const code = s.lastChild, t0 = performance.now(), stop = ms * (.42 + .09 * i);
    clearInterval(s._g); clearTimeout(s._t);
    s._g = setInterval(() => {
      if (performance.now() - t0 >= stop || !code.isConnected) { clearInterval(s._g); if (code.isConnected) s.innerHTML = `<i>${esc(c)}</i>`; return; }
      code.textContent = GLITCH[Math.floor(Math.random() * GLITCH.length)];
    }, 48);
  });
}
// Tick on the second, not every 1000 ms from whenever the page loaded: an interval runs up to
// a second behind the system clock (the bar's clock flips first) and drifts when the page is busy.
function msToNext(unit) { return unit - Date.now() % unit + 8; }
(function deckTick() {
  if (deckOn()) deckClock();
  clearTimeout(deckTick.t); deckTick.t = setTimeout(deckTick, msToNext(1000));
})();
setInterval(() => { if (deckOn()) hudFetch(); }, 5000);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  clockTick();                                 // timers in a hidden tab are throttled: catch up at once
  if (deckOn()) { deckClock(); hudFetch(); }
});

async function hudDo(body, done) {
  const j = await post(Object.assign({action: 'ws_computer_do'}, body)).catch(e => ({ok: false, msg: String(e)}));
  if (!j.ok) toast(j.msg || 'That did not work', true);
  else if (done || j.msg) toast(done || j.msg);
  hudFetch();
  return j;
}
Object.assign(DO, {
  hudOp(b) { hudDo({op: b.dataset.op}); },
  async songOp() { await hudDo({op: 'play'}); setTimeout(hudFetch, 450); },          // the player needs a moment to say what it does now
  hudVol(b) { hudDo({op: b.dataset.op || 'volume', step: +b.dataset.step}); },
  qaLock() { hudDo({op: 'lock'}); },
  async qaShot(b) {               // a picture of the desktop, attached so you can ask about it
    b.disabled = true;
    const j = await post({action: 'ws_computer_do', op: 'shot'}).catch(e => ({ok: false, msg: String(e)}));
    b.disabled = false;
    if (!j.ok) return toast(j.msg || 'No screenshot', true);
    try {
      const r = await fetch('/shot.png?t=' + Date.now());
      await attachFile(new File([await r.blob()], 'Screenshot.png', {type: 'image/png'}));
      toast('Screenshot attached. Ask about it, or remove it.');
      $('#wsq').focus();
    } catch (e) { toast('Took it, but could not attach it: ' + e, true); }
  },
  async qaCrew() {
    if (!confirm('Run a crew cycle now? Where work has run out the agents hold a meeting, then Claude and agy both work. It uses their quota.')) return;
    const j = await post({action: 'cycle'}).catch(e => ({ok: false, msg: String(e)}));
    toast(j.msg || (j.ok ? 'Crew cycle started' : 'Could not start it'), !j.ok);
  },
  qaSpace() {
    go('#/computer');
    setTimeout(() => { const h = $('#h-pcspace'); if (h) h.scrollIntoView({behavior: 'smooth', block: 'start'}); }, 250);
  },
});

// ---------------------------------------------------------------- files in the chat
// Drop files anywhere (or pick them with +). Pictures attach as the image;
// text, code and PDFs are read and go to the model with your message, and
// show as chips on it. A PDF's text is pulled out on the server (pdftotext).
const FILE_CHARS = 18000;          // a file and the question together must fit one message (LIM.msg)
const TEXT_EXT = /\.(txt|md|markdown|rst|py|ipynb|java|kt|kts|scala|c|h|cc|cpp|hpp|cs|go|rs|rb|php|pl|lua|swift|dart|r|m|js|mjs|cjs|ts|tsx|jsx|vue|svelte|json|jsonl|ya?ml|toml|ini|cfg|conf|env|properties|sh|bash|zsh|fish|ps1|bat|sql|html?|css|scss|less|xml|svg|csv|tsv|log|diff|patch|tex|gradle|dockerfile|makefile|cmake|srt|vtt)$/i;
const fsize = n => n >= 1e6 ? (n / 1e6).toFixed(1) + ' MB' : n >= 1e3 ? Math.round(n / 1e3) + ' KB' : n + ' B';
WS.files = [];
async function pdfText(f) {
  const data = await new Promise((ok, no) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(',')[1] || '');
    r.onerror = () => no(r.error);
    r.readAsDataURL(f);
  });
  const j = await post({action: 'ws_pdf_text', data});
  if (!j.ok) throw new Error(j.msg || 'no text');
  return j.text;
}
async function addFiles(list) {
  for (const f of [...(list || [])]) {
    if (/^image\/(png|jpeg|webp|gif)$/.test(f.type)) { await attachFile(f); continue; }
    if (f.size > 8e6) { toast(`${f.name} is ${fsize(f.size)}. Files up to 8 MB.`, true); continue; }
    let text;
    try {
      if (f.type === 'application/pdf' || /\.pdf$/i.test(f.name)) text = await pdfText(f);
      else {
        const buf = new Uint8Array(await f.arrayBuffer());
        if (!TEXT_EXT.test(f.name) && !/^text\//.test(f.type) && buf.subarray(0, 8192).includes(0)) {
          let bin = '';
          for (let i = 0; i < buf.length; i++) bin += String.fromCharCode(buf[i]);
          const r = await post({action: 'ws_file_analyze', name: f.name, data: btoa(bin)});
          if (!r || !r.ok) throw new Error((r && r.msg) || 'could not analyze file');
          text = r.text;
        } else {
          text = new TextDecoder().decode(buf);
        }
      }
    } catch (e) { toast(`Could not read ${f.name}: ${e.message || e}`, true); continue; }
    const cut = text.length > FILE_CHARS;
    WS.files = WS.files.filter(x => x.name !== f.name).concat({name: f.name, size: f.size, text: cut ? text.slice(0, FILE_CHARS) : text, cut});
  }
  renderFiles();
  syncSend();
}
function renderFiles() {
  const el = $('#files');
  el.hidden = !WS.files.length;
  setHTML(el, WS.files.map((f, i) => `<span class="fchip">${ic('doc')}<b>${esc(f.name)}</b><small>${esc(fsize(f.size))}${f.cut ? ' · first part' : ''}</small>
    <button class="ibtn xs" data-do="unfile" data-i="${i}" aria-label="Remove ${esc(f.name)}">${ic('x')}</button></span>`).join(''));
}
// What the model reads: the message, then each file in a tagged block.
const withFiles = (text, files) => (files || []).length
  ? (text || `Have a look at ${files.map(f => f.name).join(', ')}.`) + files.map(f =>
    `\n\n<file name="${f.name}"${f.cut ? ' note="first part only"' : ''}>\n${f.text}\n</file>`).join('')
  : text;
DO.unfile = b => { WS.files.splice(+b.dataset.i, 1); renderFiles(); syncSend(); };
let DRAG = 0;
const hasFiles = e => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes('Files');
addEventListener('dragenter', e => { if (!hasFiles(e)) return; e.preventDefault(); if (++DRAG === 1) $('#dropzone').hidden = false; });
addEventListener('dragover', e => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
addEventListener('dragleave', e => { if (hasFiles(e) && --DRAG <= 0) { DRAG = 0; $('#dropzone').hidden = true; } });
addEventListener('drop', e => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  DRAG = 0; $('#dropzone').hidden = true;
  if (VIEW !== 'chat') go(WS.id ? '#/c/' + WS.id : '#/');
  addFiles(e.dataTransfer.files);
});

// ---------------------------------------------------------------- voice (AGX)
// Browser AudioContext 16kHz mono WAV + adaptive RMS VAD + live partial STT ->
// /api/voice/stream (Faster-Whisper CUDA + AGX supervisor/agent + ordered Kokoro/Edge TTS)
// with synced captions, echo-guarded active barge-in, device selection & session recovery.
const SPEECH = window.SpeechRecognition || window.webkitSpeechRecognition;
const AC = window.AudioContext || window.webkitAudioContext;
const CAN_REC = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && (AC || window.MediaRecorder));
const VOICE = {
  rec: null, mediaRec: null, chunks: [], stream: null, actx: null, proc: null, gain: null,
  captureStop: null, commitEarly: null, live: false, speak: false, audio: null,
  muted: false, paused: false, state: 'IDLE', sessionId: '', activeRunId: '',
  micDeviceId: STORE.get('agx.voice.mic', ''), voiceName: STORE.get('agx.voice.voice', ''),
  speed: Number(STORE.get('agx.voice.rate', 1.0)) || 1.0, noiseFloor: 0.004,
  ttsEpoch: 0, turnEpoch: 0, turnAbort: null,
  ttsBuf: '', ttsQueue: [], ttsPumping: false, ttsInCode: false, streamOpen: false,
  chunkQueue: [], chunkPlaying: false, bargeStop: null, micPeak: 0,
};

function _lvPersistFlag(on, sid) {
  try {
    sessionStorage.setItem('agx.voice.live', on ? '1' : '0');
    if (sid) sessionStorage.setItem('agx.voice.sid', sid);
    else if (!on) sessionStorage.removeItem('agx.voice.sid');
  } catch {}
}

// ---------------------------------------------------------------- the voice sphere
// A globe of fine grains in the theme's colour, lit like a real ball: bright where the light falls and along the rim, faint at
// the back. Its surface swells in smooth waves with the voice. While AGX thinks, the globe twists and a band of light wanders over it.
// `level` is real: the microphone's loudness while listening, the spoken reply's output (a Web Audio analyser) while
// speaking. When the output cannot be tapped (the browser's own speech) it shows a steady pulse instead of a level.
const VSPHERE = (() => {
  const LIVE = {listening: 1, speech_detected: 1, transcribing: 1, thinking: 1, speaking: 1, error: 1};      // any other state rests, dimmer
  const reduced = matchMedia('(prefers-reduced-motion: reduce)'), SHADES = 12, LIGHT = [-.52, -.6, .61];
  const S = {cv: null, cx: null, n: 0, at: new Float32Array(0), dust: [], tone: null, want: null, ramp: [], rampOf: '', mode: 'idle', bands: new Float32Array(18),
             heard: null, lvl: 0, raw: 0, awake: 0, think: 0, spin: 0, t: 0, last: 0, raf: 0, size: 0, pulse: false, acc: 0};
  const probe = document.createElement('canvas').getContext('2d', {willReadFrequently: true}), known = new Map();
  function themeColour(name) {                      // any CSS colour as [r, g, b]
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#9fb4d8';
    if (!known.has(v)) { probe.fillStyle = '#9fb4d8'; probe.fillStyle = v; probe.fillRect(0, 0, 1, 1); known.set(v, [...probe.getImageData(0, 0, 1, 1).data].slice(0, 3)); }
    return known.get(v);
  }
  function shade() {                                // SHADES soft dots, from the colour in shadow to nearly white
    const c = S.tone.map(Math.round), key = c.join();
    if (key === S.rampOf) return;
    S.rampOf = key;
    S.ramp = Array.from({length: SHADES}, (_, i) => {
      const f = i / (SHADES - 1), to = f < .55 ? c.map(v => v * (.42 + .58 * f / .55)) : c.map(v => v + (255 - v) * (f - .55) / .45 * .82), rgb = to.map(Math.round).join();
      const dot = document.createElement('canvas'); dot.width = dot.height = 32;
      const x = dot.getContext('2d'), g = x.createRadialGradient(16, 16, 0, 16, 16, 16);
      g.addColorStop(0, `rgba(${rgb},1)`); g.addColorStop(.26, `rgba(${rgb},.62)`); g.addColorStop(1, `rgba(${rgb},0)`);
      x.fillStyle = g; x.fillRect(0, 0, 32, 32);
      return dot;
    });
  }
  function build(n) {
    S.n = n; S.at = new Float32Array(n * 4);
    const g = Math.PI * (3 - Math.sqrt(5)), j = 3.4 / Math.sqrt(n);
    for (let i = 0; i < n; i++) {                   // evenly spread, then each a little out of line: grains, not a grid
      let y = 1 - 2 * (i + .5) / n, r = Math.sqrt(1 - y * y), x = Math.cos(i * g) * r + (Math.random() - .5) * j, z = Math.sin(i * g) * r + (Math.random() - .5) * j;
      y += (Math.random() - .5) * j;
      const m = Math.hypot(x, y, z);
      S.at.set([x / m, y / m, z / m, Math.random() < .9 ? .42 + Math.random() * .4 : .85 + Math.random() * .6], i * 4);
    }
  }
  function size() {
    if (!S.cv) return;
    const w = S.cv.getBoundingClientRect().width, px = Math.max(40, Math.round(w * Math.min(devicePixelRatio || 1, 2)));
    if (S.cv.width !== px) S.cv.width = S.cv.height = px;
    S.size = px;
    const n = w < 100 ? 520 : w < 200 ? 1200 : innerWidth < 700 ? 2000 : 3400;
    if (S.n !== n) build(n);
  }
  function spawn(L) {
    if (S.dust.length > 120) return;
    const a = Math.random() * 6.283, b = Math.acos(2 * Math.random() - 1), x = Math.sin(b) * Math.cos(a), y = Math.cos(b), z = Math.sin(b) * Math.sin(a), out = .16 + L * .6;
    S.dust.push({x: x * 1.04, y: y * 1.04, z: z * 1.04, vx: x * out, vy: y * out, vz: z * out, life: 0, max: 1.4 + Math.random() * 1.4, s: .4 + Math.random() * .4});
  }
  function frame(now) {
    S.raf = 0;
    if (!S.cv || !S.cv.isConnected || document.hidden || S.cv.closest('[hidden]')) return;
    if (S.last && now - S.last < 6.5) { S.raf = requestAnimationFrame(frame); return; }      // 120 a second is plenty, on any screen
    const dt = Math.min(.05, (now - (S.last || now)) / 1000); S.last = now; S.t += dt;
    const ease = (v, to, k) => v + (to - v) * Math.min(1, dt * k);
    for (let i = 0; i < 3; i++) S.tone[i] = Math.abs(S.want[i] - S.tone[i]) < 1.5 ? S.want[i] : ease(S.tone[i], S.want[i], 5);
    const target = S.pulse ? .2 + .12 * Math.sin(S.t * 5) : S.raw;
    S.lvl += (target - S.lvl) * (target > S.lvl ? .4 : .08);
    S.awake = ease(S.awake, LIVE[S.mode] ? 1 : 0, 3); S.think = ease(S.think, S.mode === 'thinking' ? 1 : 0, 2.6);
    for (let i = 0; i < S.bands.length; i++) {
      const to = S.heard ? S.heard[Math.min(S.heard.length - 1, Math.floor(i * S.heard.length / S.bands.length))] : 0;
      S.bands[i] += (to - S.bands[i]) * (to > S.bands[i] ? .35 : Math.min(1, dt * 6));
    }
    draw(dt);
    if (!reduced.matches) S.raf = requestAnimationFrame(frame);
  }
  function draw(dt) {
    shade();
    const c = S.cx, W = S.size, mid = W / 2, R = W * .29, L = S.lvl, t = S.t, th = S.think, [r, g, b] = S.tone.map(Math.round);
    const base = 2 + W / 170, lit = .58 + .42 * S.awake, sin = Math.sin, last = S.bands.length - 1;
    c.globalCompositeOperation = 'source-over'; c.globalAlpha = 1; c.clearRect(0, 0, W, W);
    const halo = c.createRadialGradient(mid, mid, 0, mid, mid, mid), at = R / mid;      // the light it throws on what is around it, strongest at its edge
    halo.addColorStop(0, `rgba(${r},${g},${b},${(.045 + L * .1) * lit})`); halo.addColorStop(at * .8, `rgba(${r},${g},${b},${(.06 + L * .12) * lit})`);
    for (let k = 0; k <= 10; k++) { const f = k / 10; halo.addColorStop(at * 1.02 + (1 - at * 1.02) * f, `rgba(${r},${g},${b},${((.15 + L * .22) * Math.exp(-3.4 * f) * (1 - f) * lit).toFixed(4)})`); }      // and thinning out like air
    c.fillStyle = halo; c.fillRect(0, 0, W, W);
    S.spin += dt * (.16 + L * .35 + th * .5);
    const tilt = .36 + .06 * sin(t * .3), cy = Math.cos(S.spin), sy = sin(S.spin), cx = Math.cos(tilt), sx = sin(tilt);
    const amp = .03 + L * .16 + th * .035, twist = th * sin(t * 1.1) * 1.15, sweep = sin(t * 1.7) * 1.15, breathe = 1 + .012 * sin(t * 1.2);
    c.globalCompositeOperation = 'lighter';
    const put = (x, y, z, s, bright) => {
      const k = 3.4 / (3.4 - z), d = s * (.62 + .5 * (z + 1)) * base;
      c.globalAlpha = Math.min(1, bright * 1.2);
      c.drawImage(S.ramp[Math.min(SHADES - 1, Math.max(0, Math.floor(bright * SHADES)))], mid + x * R * k - d / 2, mid + y * R * k - d / 2, d, d);
    };
    for (let i = 0, p = S.at; i < p.length; i += 4) {
      let x = p[i], z = p[i + 2]; const y = p[i + 1];
      if (th > .01) { const a = twist * y, ca = Math.cos(a), sa = sin(a), x0 = x; x = x0 * ca - z * sa; z = x0 * sa + z * ca; }
      const lat = Math.abs(y) * last, lo = Math.floor(lat), sound = S.bands[lo] + (S.bands[Math.min(last, lo + 1)] - S.bands[lo]) * (lat - lo);      // low notes at the waist, high ones at the poles
      const wave = sin(x * 2.1 + t * 1.4) * sin(y * 1.8 - t) * sin(z * 2.3 + t * .8) * 1.15 + .3 * sin(x * 3.6 - y * 1.5 + z * 1.2 + t * 2);
      const far = breathe * (1 + amp * wave + sound * .13);
      const X = x * cy + z * sy, z1 = -x * sy + z * cy, Y = y * cx - z1 * sx, Z = y * sx + z1 * cx;      // turned towards us
      const front = .5 + .5 * Z, rim = 1 - Math.abs(Z), lamp = Math.max(0, X * LIGHT[0] + Y * LIGHT[1] + Z * LIGHT[2]);
      let bright = .05 + .1 * front + .74 * lamp * lamp * front + .56 * rim * rim * rim * (.3 + .7 * front) + .26 * (L + sound) * front + .1 * wave * front;
      if (th > .01) { const w = Y - sweep; bright += th * .5 * Math.exp(-w * w * 11) * (.3 + .7 * front); }
      put(X * far, Y * far, Z * far, p[i + 3], bright * lit);
    }
    if (!reduced.matches) {
      S.acc += dt * 22 * (S.awake < .5 ? 0 : S.mode === 'thinking' ? .2 : L * 4 + (S.pulse ? .8 : 0));
      while (S.acc >= 1) { S.acc--; spawn(L); }
    }
    for (let i = S.dust.length - 1; i >= 0; i--) {  // a few grains drift off with the voice and fade
      const q = S.dust[i]; q.life += dt;
      const far = Math.hypot(q.x += q.vx * dt, q.y += q.vy * dt, q.z += q.vz * dt), a = Math.sin(Math.PI * Math.min(1, q.life / q.max)) * Math.max(0, Math.min(1, (1.66 - far) / .4));
      if (q.life > q.max || far > 1.66) { S.dust.splice(i, 1); continue; }
      put(q.x, q.y, q.z, q.s, a * .62);
    }
    c.globalAlpha = 1; c.globalCompositeOperation = 'source-over';
  }
  function kick() { if (!S.raf && S.cv) { S.last = 0; S.raf = requestAnimationFrame(frame); } }
  function settle() { S.tone = S.want.slice(); S.awake = LIVE[S.mode] ? 1 : 0; S.think = S.mode === 'thinking' ? 1 : 0; draw(0); }      // motion reduced: one still picture per state
  function look() { S.want = themeColour(S.mode === 'error' ? '--bad' : '--acc'); if (!S.tone) S.tone = S.want.slice(); }
  reduced.addEventListener && reduced.addEventListener('change', kick);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) kick(); });
  addEventListener('resize', () => { if (S.cv) { size(); kick(); if (reduced.matches) draw(0); } });
  return {
    mount(host) {                                   // put the canvas in `host` (once) and start drawing
      if (!host) return;
      if (!S.cv || S.cv.parentNode !== host) {
        S.cv = document.createElement('canvas'); S.cv.className = 'lv-sphere'; S.cv.setAttribute('aria-hidden', 'true');
        host.prepend(S.cv); S.cx = S.cv.getContext('2d');
      }
      look(); size(); kick();
    },
    state(name) {
      S.mode = name === 'speech_detected' ? 'listening' : name === 'transcribing' ? 'thinking' : LIVE[name] ? name : 'idle';
      look();
      if (S.mode !== 'speaking') S.pulse = false;
      if (S.mode !== 'listening' && S.mode !== 'speaking') { S.raw = 0; S.heard = null; }
      if (reduced.matches && S.cv) { size(); settle(); } else kick();
    },
    level(v) { S.raw = Math.max(0, Math.min(1, v)); if (!v) S.heard = null; },
    bands(v) { S.heard = v; },
    pulse(on) { S.pulse = !!on; if (on) S.raw = 0; },
    refit() { if (S.cv) { size(); kick(); if (reduced.matches) draw(0); } },
    read: () => ({mode: S.mode, level: S.lvl, dust: S.dust.length, points: S.n, pulse: S.pulse, running: !!S.raf, tone: S.want, settled: !!S.tone && S.tone.every((v, i) => v === S.want[i])}),
  };
})();

// The sound's spectrum as LV_BANDS numbers from 0 to 1, low notes first (90 Hz to 7 kHz, spaced the way ears hear).
const LV_BANDS = 36;
function _lvBands(an) {
  const hz = an.context.sampleRate / an.fftSize, d = an._bins || (an._bins = new Uint8Array(an.frequencyBinCount)), out = an._out || (an._out = new Float32Array(LV_BANDS));
  an.getByteFrequencyData(d);
  for (let i = 0; i < LV_BANDS; i++) {
    const a = Math.floor(90 * Math.pow(78, i / LV_BANDS) / hz), b = Math.max(a + 1, Math.floor(90 * Math.pow(78, (i + 1) / LV_BANDS) / hz));
    let m = 0;
    for (let k = a; k < b && k < d.length; k++) if (d[k] > m) m = d[k];
    out[i] = Math.max(0, m / 255 - .3) / .7;
  }
  return out;
}
// Output loudness of the spoken reply, from a Web Audio analyser on the audio element. Null when it cannot be tapped.
function _tapSpeech(a) {
  try {
    const ctx = VOICE.outCtx || (VOICE.outCtx = new AC());
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    const src = ctx.createMediaElementSource(a), an = ctx.createAnalyser();
    an.fftSize = 1024; an.smoothingTimeConstant = .6; src.connect(an); an.connect(ctx.destination);
    const buf = new Uint8Array(an.fftSize);
    return () => { an.getByteTimeDomainData(buf); let m = 0; for (const v of buf) m += (v - 128) * (v - 128); VSPHERE.bands(_lvBands(an)); return Math.min(1, Math.sqrt(m / buf.length) / 128 * 5); };
  } catch { return null; }
}
// Two soft notes when the call opens (up) and closes (down).
function _lvChime(up) {
  try {
    const ctx = VOICE.outCtx || (VOICE.outCtx = new AC()), t = ctx.currentTime + .02;
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    (up ? [523.25, 783.99] : [659.25, 440]).forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain(), at = t + i * .09;
      o.type = 'sine'; o.frequency.value = f;
      g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(.05, at + .015); g.gain.exponentialRampToValueAtTime(.0001, at + .32);
      o.connect(g); g.connect(ctx.destination); o.start(at); o.stop(at + .34);
    });
  } catch { /* no sound: nothing lost */ }
}

const LV_WORDS = {IDLE: 'Ready', CONNECTING: 'Connecting', LISTENING: 'Listening', SPEECH_DETECTED: 'Hearing you', TRANSCRIBING: 'Catching that',
  THINKING: 'Thinking', SPEAKING: 'Speaking', INTERRUPTED: 'Stopped', RECOVERING: 'Reconnecting', ERROR: 'Voice stopped'};
function _lvUI(mode, titleTxt, captionTxt, userTxt, metaTxt) {
  const stUpper = String(mode || VOICE.state || 'IDLE').toUpperCase();
  VOICE.state = stUpper;
  const cls = stUpper.toLowerCase();
  const bar = $('#livevoice'), orb = $('#lv-orb'), st = $('#lv-state'), cap = $('#lv-caption');
  const badge = $('#lv-badge'), uel = $('#lv-user'), mel = $('#lv-meta'), lb = $('#clive');
  const mBtn = $('#lv-mute'), pBtn = $('#lv-pause');
  if (bar) { bar.hidden = !VOICE.live; if (!VOICE.live && bar.classList.contains('stage')) DO.liveStage(); }
  if (lb) { lb.setAttribute('aria-pressed', String(VOICE.live)); $('#composer').toggleAttribute('data-voice', VOICE.live); }
  if (orb) {
    orb.className = 'lv-orb' + (cls ? ' ' + cls : '');
    if (VOICE.live) { VSPHERE.mount(orb); VSPHERE.state(VOICE.paused || VOICE.muted ? 'idle' : cls); }
  }
  if (bar) bar.dataset.state = VOICE.paused ? 'paused' : VOICE.muted ? 'muted' : cls;
  if (badge) badge.textContent = VOICE.paused ? 'Paused' : VOICE.muted ? 'Microphone off' : (LV_WORDS[stUpper] || 'Ready');
  if (st && titleTxt != null) st.textContent = titleTxt;
  if (cap && captionTxt != null) {
    cap.textContent = captionTxt;
    const norm = x => String(x || '').toLowerCase().replace(/[^a-z]/g, '');
    cap.toggleAttribute('data-same', norm(captionTxt) === norm(badge && badge.textContent) || norm(captionTxt) === norm(LV_WORDS[stUpper]));
  }
  if (uel && userTxt !== undefined) {
    uel.innerHTML = userTxt ? `<b>You: </b>${esc(userTxt)}` : '';
    uel.hidden = !userTxt;
  }
  if (mel && metaTxt !== undefined) mel.textContent = metaTxt || '';
  if (mBtn) {
    const lbl = VOICE.muted ? 'Turn the microphone on' : 'Mute the microphone';
    mBtn.setAttribute('aria-pressed', String(VOICE.muted)); mBtn.setAttribute('aria-label', lbl); mBtn.title = lbl;
    mBtn.querySelector('use').setAttribute('href', VOICE.muted ? '#i-micoff' : '#i-mic');
  }
  if (pBtn) { pBtn.textContent = VOICE.paused ? 'Resume' : 'Pause'; pBtn.setAttribute('aria-pressed', String(VOICE.paused)); }
}

// The sentence being spoken, word by word: each lights up when its turn comes. The engines give no timings, so a word's share
// of the time is its length, and a comma or a full stop counts as the little rest it is.
function _lvSay(text) {
  const cap = $('#lv-caption');
  VOICE.said = null;
  if (!cap || !text) return;
  const words = text.trim().split(/\s+/), at = [];
  let sum = 0;
  for (const w of words) { at.push(sum); sum += w.replace(/\W/g, '').length + 1.6 + (/[.?!]["')]?$/.test(w) ? 5 : /[,;:\u2014\u2013]$/.test(w) ? 3 : 0); }
  cap.innerHTML = words.map(w => `<span>${esc(w)}</span>`).join(' ');
  VOICE.said = {els: [...cap.children], at: at.map(x => x / sum), n: 0};
}
function _lvSaid(done) {                        // done: 0 to 1, how much of the sentence has been spoken
  const s = VOICE.said;
  if (!s) return;
  while (s.n < s.els.length && s.at[s.n] <= done) s.els[s.n++].classList.add('on');
}

const VOICE_NAMES = {af_heart: 'Heart', af_bella: 'Bella', af_nicole: 'Nicole', af_sarah: 'Sarah', af_sky: 'Sky', am_adam: 'Adam', am_michael: 'Michael',
  bf_emma: 'Emma, British', bf_isabella: 'Isabella, British', bm_george: 'George, British', bm_lewis: 'Lewis, British',
  'en-US-AriaNeural': 'Aria', 'en-US-GuyNeural': 'Guy', 'en-GB-SoniaNeural': 'Sonia, British', 'en-IN-NeerjaNeural': 'Neerja, Indian'};
async function _lvPopulateControls() {
  const st = await post({action: 'ws_voice_status'}).catch(() => null);
  const vsel = $('#lv-voice'), rsel = $('#lv-rate'), msel = $('#lv-mic');
  if (st && st.ok && vsel) {
    const cfg = st.voice_config || {};
    if (!VOICE.voiceName && cfg.voice) VOICE.voiceName = cfg.voice;
    if (cfg.speech_rate) VOICE.speed = Number(cfg.speech_rate) || 1.0;
    const has = st.voices || {}, near = st.kokoro_ready === false ? [] : (has.kokoro || Object.keys(VOICE_NAMES).filter(v => v[2] === '_')), web = st.offline ? [] : (has['edge-tts'] || ['en-US-AriaNeural', 'en-US-GuyNeural']);
    const opt = v => `<option value="${esc(v)}" ${VOICE.voiceName === v ? 'selected' : ''}>${esc(VOICE_NAMES[v] || v)}</option>`;
    vsel.innerHTML = (VOICE.voiceName ? '' : '<option value="" selected>Default voice</option>')
      + (near.length ? `<optgroup label="On this computer">${near.map(opt).join('')}</optgroup>` : '') + (web.length ? `<optgroup label="Online">${web.map(opt).join('')}</optgroup>` : '');
  }
  if (rsel) rsel.value = String(VOICE.speed || 1.0);
  if (msel && navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
    try {
      const devs = await navigator.mediaDevices.enumerateDevices();
      const mics = devs.filter(d => d.kind === 'audioinput');
      msel.innerHTML = `<option value="">System default</option>` +
        mics.map((d, i) => `<option value="${esc(d.deviceId)}" ${VOICE.micDeviceId === d.deviceId ? 'selected' : ''}>${esc(d.label || ('Microphone ' + (i + 1)))}</option>`).join('');
    } catch {}
  }
}

(function _lvBindControls() {
  const micSel = $('#lv-mic'), vSel = $('#lv-voice'), rSel = $('#lv-rate');
  if (micSel) micSel.addEventListener('change', async () => {
    VOICE.micDeviceId = micSel.value;
    STORE.set('agx.voice.mic', VOICE.micDeviceId);
    post({action: 'ws_voice_config_set', mic_device_id: VOICE.micDeviceId}).catch(() => {});
    if (VOICE.live) {
      if (VOICE.captureStop) VOICE.captureStop(true);
      if (VOICE.stream) { VOICE.stream.getTracks().forEach(t => t.stop()); VOICE.stream = null; }
      if (!VOICE.paused && !VOICE.muted) liveListenStart();
    }
  });
  if (vSel) vSel.addEventListener('change', () => {
    VOICE.voiceName = vSel.value;
    STORE.set('agx.voice.voice', VOICE.voiceName);
    post({action: 'ws_voice_config_set', voice: VOICE.voiceName}).catch(() => {});
    if (VOICE.live && !WS.busy && !VOICE.paused) {                    // hear it straight away; listening goes on by itself after it
      if (VOICE.captureStop) VOICE.captureStop(true);
      stopSpeakAudio();
      _voiceEnqueueSentence(`Hi, I'm ${(VOICE_NAMES[VOICE.voiceName] || 'AGX').split(',')[0]}. This is how I sound.`);
    }
  });
  if (rSel) rSel.addEventListener('change', () => {
    VOICE.speed = Number(rSel.value) || 1.0;
    STORE.set('agx.voice.rate', VOICE.speed);
    post({action: 'ws_voice_config_set', speech_rate: VOICE.speed}).catch(() => {});
  });
})();

function setMic(on) {
  const b = $('#cmic');
  if (!b) return;
  b.classList.toggle('on', on);
  b.setAttribute('aria-pressed', String(on));
  b.dataset.tip = on ? 'Listening · click to stop' : 'Talk (dictate)';
}
function _cleanSpoken(s) {
  let out = '';
  for (let i = 0; i < s.length;) {
    if (s.slice(i, i + 3) === '```') { VOICE.ttsInCode = !VOICE.ttsInCode; i += 3; continue; }
    if (!VOICE.ttsInCode) out += s[i];
    i++;
  }
  return out
    .replace(/【[^】]*】/g, '')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/\\[()[\]]/g, '')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/\s+[-•]\s+/g, ', ')
    .replace(/[*#_~|>]+/g, ' ')
    .replace(/\s+/g, ' ');
}
function _voiceStreamReset() {
  VOICE.ttsEpoch++;
  VOICE.ttsBuf = '';
  VOICE.ttsInCode = false;
  VOICE.ttsQueue = [];
  VOICE.chunkQueue = [];
  VOICE.ttsPumping = false;
  VOICE.chunkPlaying = false;
  VOICE.streamOpen = (VOICE.live || VOICE.speak);
  if (VOICE.bargeStop) { VOICE.bargeStop(); VOICE.bargeStop = null; }
  if (VOICE.audio) { try { VOICE.audio.pause(); VOICE.audio.removeAttribute('src'); } catch {} VOICE.audio = null; }
  if (VOICE.audioDone) { const d = VOICE.audioDone; VOICE.audioDone = null; try { d(); } catch {} }
  if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch {} }
}
function _voiceEnqueueSentence(rawText) {
  const spoken = rawText.replace(/\s+/g, ' ').trim();
  if (!spoken || !/[A-Za-z0-9]/.test(spoken)) return;
  const ep = VOICE.ttsEpoch;
  const prom = post({action: 'ws_voice_tts', text: spoken, voice: VOICE.voiceName || undefined, speed: VOICE.speed}).catch(() => null);
  VOICE.ttsQueue.push({ep, text: spoken, prom});
  if (!VOICE.ttsPumping) _voicePump(ep);
}
function _voiceFeedDelta(delta) {
  if (!(VOICE.live || VOICE.speak) || !delta) return;
  VOICE.ttsBuf += _cleanSpoken(delta);
  let cut;
  for (;;) {
    const m = VOICE.ttsBuf.match(/([.!?]\s+|\n)/);
    if (m && m.index >= 10) {
      cut = m.index + m[0].length;
    } else if (VOICE.ttsBuf.length >= 160) {
      const sp = VOICE.ttsBuf.lastIndexOf(' ', 140);
      cut = sp > 30 ? sp + 1 : 140;
    } else break;
    const piece = VOICE.ttsBuf.slice(0, cut);
    VOICE.ttsBuf = VOICE.ttsBuf.slice(cut);
    _voiceEnqueueSentence(piece);
  }
}
function _voiceFlushRemainder(fullText) {
  VOICE.streamOpen = false;
  if (!(VOICE.live || VOICE.speak)) return;
  const rem = VOICE.ttsBuf.trim();
  VOICE.ttsBuf = '';
  if (rem) _voiceEnqueueSentence(rem);
  else if (!VOICE.ttsQueue.length && !VOICE.ttsPumping) _voiceOnQueueDone();
}
function _voiceOnQueueDone() {
  if (VOICE.streamOpen || VOICE.ttsQueue.length || VOICE.ttsPumping || VOICE.chunkQueue.length || VOICE.chunkPlaying) return;
  if (VOICE.bargeStop) { VOICE.bargeStop(); VOICE.bargeStop = null; }
  const b = $('#cspeak'); if (b) b.classList.remove('speaking');
  if (VOICE.live && VOICE.endAfter) { DO.liveVoice(); return; }       // "goodbye" has been answered
  if (VOICE.live && !WS.busy && !VOICE.paused && !VOICE.muted) {
    _lvListening();
    setTimeout(() => { if (VOICE.live && !WS.busy && !VOICE.captureStop && !VOICE.paused && !VOICE.muted) liveListenStart(); }, 60);
  }
}
function _lvListening() {                       // an error stays readable for a few seconds; listening goes on meanwhile
  _lvUI('LISTENING', 'AGX Voice', Date.now() - (VOICE.errAt || 0) < 6000 ? null : 'Listening…');
}
async function _voicePump(ep) {
  if (VOICE.ttsPumping) return;
  VOICE.ttsPumping = true;
  const b = $('#cspeak');
  if (b) b.classList.add('speaking');
  if (VOICE.live) _lvUI('SPEAKING', 'AGX Voice', 'Speaking…');
  while (VOICE.ttsQueue.length && ep === VOICE.ttsEpoch && (VOICE.live || VOICE.speak)) {
    const item = VOICE.ttsQueue.shift();
    if (item.ep !== VOICE.ttsEpoch) break;
    if (VOICE.live) _lvUI('SPEAKING', 'AGX Voice', item.text);
    const r = await item.prom;
    if (ep !== VOICE.ttsEpoch || !(VOICE.live || VOICE.speak)) break;
    if (r && r.ok && r.audio_b64) {
      await _playB64Audio(r.audio_b64, r.mime || 'audio/wav', ep, item.text);
    } else if (window.speechSynthesis && item.text) {
      await _playBrowserSpeech(item.text, ep);
    }
  }
  VOICE.ttsPumping = false;
  if (ep === VOICE.ttsEpoch) _voiceOnQueueDone();
}
async function _voicePlayChunkPump(ep) {
  if (VOICE.chunkPlaying) return;
  VOICE.chunkPlaying = true;
  const b = $('#cspeak');
  if (b) b.classList.add('speaking');
  while (VOICE.chunkQueue.length && ep === VOICE.ttsEpoch && VOICE.live) {
    VOICE.chunkQueue.sort((x, y) => x.seq - y.seq);
    const item = VOICE.chunkQueue.shift();
    if (!item || ep !== VOICE.ttsEpoch) break;
    _lvUI('SPEAKING', 'AGX Voice', item.text || 'Speaking…');
    if (item.audio_b64) {
      await _playB64Audio(item.audio_b64, item.mime || 'audio/wav', ep, item.text, item.el);
    } else if (window.speechSynthesis && item.text) {
      await _playBrowserSpeech(item.text, ep);
    }
  }
  VOICE.chunkPlaying = false;
  if (ep === VOICE.ttsEpoch) _voiceOnQueueDone();
}
function _playB64Audio(b64, mime, ep, text, ready) {
  return new Promise(resolve => {
    if (ep !== VOICE.ttsEpoch) { resolve(); return; }
    const a = ready || new Audio('data:' + mime + ';base64,' + b64);
    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      if (VOICE.audio === a) VOICE.audio = null;
      if (VOICE.audioDone === done) VOICE.audioDone = null;
      resolve();
    };
    VOICE.audio = a;
    VOICE.audioDone = done;
    if (VOICE.live) _lvSay(text);
    const loud = _tapSpeech(a);
    if (!loud) VSPHERE.pulse(true);
    const tick = () => {
      if (VOICE.audio !== a) { if (loud) VSPHERE.level(0); _lvSaid(1); return; }
      if (loud) VSPHERE.level(loud());
      if (a.duration) _lvSaid((a.currentTime - .04) / Math.max(.2, a.duration - .25));
      requestAnimationFrame(tick);
    };
    a.addEventListener('playing', () => {
      if (loud) VSPHERE.pulse(false);
      if (VOICE.turn) VOICE.turn.spoke = true;
      if (VOICE.saidEnd && VOICE.live) { _lvUI(null, null, null, undefined, `answered in ${((performance.now() - VOICE.saidEnd) / 1000).toFixed(1)} s`); VOICE.saidEnd = 0; }
      tick();
    }, {once: true});
    VOICE.saying = ((VOICE.saying || '') + ' ' + (text || '')).slice(-600);
    if (VOICE.live && !VOICE.bargeStop && !VOICE.muted && !VOICE.paused) _bargeStart(ep);
    a.onended = done;
    a.onerror = done;
    a.play().catch(done);
  });
}
function _playBrowserSpeech(text, ep) {
  return new Promise(resolve => {
    if (ep !== VOICE.ttsEpoch || !window.speechSynthesis) { resolve(); return; }
    const u = new SpeechSynthesisUtterance(text.slice(0, 600));
    u.rate = VOICE.speed || 1.0;
    VSPHERE.pulse(true);                           // the browser's own voice cannot be measured
    u.onend = () => { VSPHERE.pulse(false); resolve(); };
    u.onerror = () => { VSPHERE.pulse(false); resolve(); };
    window.speechSynthesis.speak(u);
  });
}
function stopSpeakAudio() {
  VOICE.ttsEpoch++;
  VOICE.ttsBuf = '';
  VOICE.ttsQueue = [];
  VOICE.chunkQueue = [];
  VOICE.ttsPumping = false;
  VOICE.chunkPlaying = false;
  VOICE.streamOpen = false;
  if (VOICE.bargeStop) { VOICE.bargeStop(); VOICE.bargeStop = null; }
  if (VOICE.audio) { try { VOICE.audio.pause(); VOICE.audio.removeAttribute('src'); } catch {} VOICE.audio = null; }
  if (VOICE.audioDone) { const d = VOICE.audioDone; VOICE.audioDone = null; try { d(); } catch {} }
  if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch {} }
  const b = $('#cspeak'); if (b) b.classList.remove('speaking');
}
DO.speak = () => {
  VOICE.speak = !VOICE.speak;
  $('#cspeak').hidden = !VOICE.speak;
  $('#speaksw').setAttribute('aria-checked', String(VOICE.speak));
  if (!VOICE.speak && !VOICE.live) stopSpeakAudio();
};

function _blobToB64(blob) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => {
      const res = String(fr.result || '');
      const i = res.indexOf(',');
      resolve(i >= 0 ? res.slice(i + 1) : '');
    };
    fr.onerror = () => reject(fr.error || new Error('read failed'));
    fr.readAsDataURL(blob);
  });
}
function _encodeWav16k(chunks, srcRate) {
  let total = 0;
  for (const c of chunks) total += c.length;
  const mono = new Float32Array(total);
  let off = 0, sum = 0;
  for (const c of chunks) {
    mono.set(c, off);
    for (let i = 0; i < c.length; i++) sum += c[i];
    off += c.length;
  }
  const mean = total ? (sum / total) : 0;
  let peak = 0;
  for (let i = 0; i < total; i++) {
    const s = mono[i] - mean;
    mono[i] = s;
    const a = Math.abs(s);
    if (a > peak) peak = a;
  }
  const gain = peak > 0.005 ? Math.min(18.0, 0.65 / peak) : 1.0;
  const ratio = Math.max(1.0, (srcRate || 48000) / 16000);
  const outLen = Math.max(1, Math.floor(total / ratio));
  const buf = new ArrayBuffer(44 + outLen * 2);
  const dv = new DataView(buf);
  const wStr = (p, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(p + i, s.charCodeAt(i)); };
  wStr(0, 'RIFF'); dv.setUint32(4, 36 + outLen * 2, true); wStr(8, 'WAVEfmt ');
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
  dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
  wStr(36, 'data'); dv.setUint32(40, outLen * 2, true);
  for (let o = 0; o < outLen; o++) {
    const from = Math.floor(o * ratio), to = Math.min(total, Math.max(from + 1, Math.floor((o + 1) * ratio)));
    let sum = 0;
    for (let i = from; i < to; i++) sum += mono[i];
    const sample = sum / Math.max(1, to - from) * gain;
    const v = Math.max(-1, Math.min(1, sample));
    dv.setInt16(44 + o * 2, v < 0 ? v * 0x8000 : v * 0x7FFF, true);
  }
  return new Blob([buf], {type: 'audio/wav'});
}
async function _ensureMicStream() {
  if (VOICE.stream && VOICE.stream.getTracks().some(t => t.readyState === 'live')) return VOICE.stream;
  const audioCfg = {echoCancellation: true, noiseSuppression: true, autoGainControl: true};
  if (VOICE.micDeviceId) audioCfg.deviceId = {exact: VOICE.micDeviceId};
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: audioCfg});
  } catch (err) {
    if (VOICE.micDeviceId) {
      VOICE.micDeviceId = '';
      stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
    } else {
      throw err;
    }
  }
  stream.getTracks().forEach(t => {
    t.onended = () => {
      if (VOICE.live) _voiceRecover('Microphone disconnected');
    };
  });
  VOICE.stream = stream;
  _lvPopulateControls();
  return stream;
}
function _releaseMicStream() {
  if (VOICE.bargeStop) { VOICE.bargeStop(); VOICE.bargeStop = null; }
  if (VOICE.captureStop) { VOICE.captureStop(true); VOICE.captureStop = null; }
  if (VOICE.proc) { try { VOICE.proc.disconnect(); } catch {} VOICE.proc = null; }
  if (VOICE.gain) { try { VOICE.gain.disconnect(); } catch {} VOICE.gain = null; }
  if (VOICE.actx) { try { VOICE.actx.close(); } catch {} VOICE.actx = null; }
  if (VOICE.stream) { VOICE.stream.getTracks().forEach(t => t.stop()); VOICE.stream = null; }
}
function _voiceAbortTurn(reason) {
  VOICE.turnEpoch++;
  if (VOICE.turnAbort) { try { VOICE.turnAbort.abort(); } catch {} VOICE.turnAbort = null; }
  stopSpeakAudio();
  if (WS.busy) {
    WS.stopped = true;
    WS.busy = false;
    if (WS.ctrl) { try { WS.ctrl.abort(); } catch {} WS.ctrl = null; }
    syncSend();
  }
  post({action: 'ws_voice_barge', session_id: VOICE.sessionId, run_id: VOICE.activeRunId}).catch(() => {});
  VOICE.activeRunId = '';
  if (VOICE.live) {
    _lvUI('INTERRUPTED', 'Interrupted', reason || 'Listening…');
  }
}
async function _voiceRecover(reason) {
  if (!VOICE.live) return;
  _lvUI('RECOVERING', 'Reconnecting', reason || 'Recovering voice session…');
  const r = await post({action: 'ws_voice_session', op: 'recover', session_id: VOICE.sessionId, detail: reason || 'reconnect'}).catch(() => null);
  if (r && r.ok && r.session) VOICE.sessionId = r.session.session_id || VOICE.sessionId;
  _releaseMicStream();
  setTimeout(() => {
    if (VOICE.live && !VOICE.paused && !VOICE.muted && !WS.busy) liveListenStart();
  }, 450);
}
// While AGX thinks or speaks the microphone stays open. Talk over an answer and it stops; add to a question before the answer has
// begun and the two are taken together. What was said while that was being noticed is kept, so no first word is lost. How loud is
// "talking" follows the echo of AGX's own voice in this room; its voice drops as soon as something is heard, which tells a person
// (still there) from the echo (gone).
function _bargeStart(ep) {
  if (!VOICE.stream || !AC || VOICE.muted || VOICE.paused) return;
  let stopped = false, hot = 0, echo = 0;
  const keep = [], tStart = Date.now();
  const duck = on => { if (VOICE.audio) VOICE.audio.volume = on ? .18 : 1; };
  try {
    const ctx = VOICE.actx && VOICE.actx.state !== 'closed' ? VOICE.actx : new AC();
    if (!VOICE.actx || VOICE.actx.state === 'closed') VOICE.actx = ctx;
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    const src = ctx.createMediaStreamSource(VOICE.stream);
    const proc = ctx.createScriptProcessor(2048, 1, 1);
    const gain = ctx.createGain(); gain.gain.value = 0;
    src.connect(proc); proc.connect(gain); gain.connect(ctx.destination);
    const cleanup = () => {
      if (stopped) return; stopped = true;
      try { src.disconnect(); proc.disconnect(); gain.disconnect(); } catch {}
    };
    proc.onaudioprocess = ev => {
      if (stopped || ep !== VOICE.ttsEpoch || !VOICE.live || VOICE.muted || VOICE.paused) { cleanup(); return; }
      const inp = ev.inputBuffer.getChannelData(0);
      let ss = 0;
      for (let i = 0; i < inp.length; i++) ss += inp[i] * inp[i];
      const rms = Math.sqrt(ss / inp.length);
      keep.push(new Float32Array(inp)); if (keep.length > 15) keep.shift();
      if (Date.now() - tStart < 280) { if (VOICE.audio) echo = Math.max(echo, rms); return; }     // the click of playback starting
      if (rms >= Math.min(.14, Math.max(.022, (VOICE.noiseFloor || .004) * 4, echo * 2.4))) {
        if (++hot === 2) duck(true);
        if (hot >= 6) {
          cleanup(); VOICE.bargeStop = null;
          const t = VOICE.turn, more = t && !t.spoke && t.text ? t.text : '';
          _voiceAbortTurn(more ? 'Go on…' : 'Stopped. Listening…');
          if (more && WS.log[t.at] === t.msg) { WS.log.splice(t.at, 2); renderWsLog(); }
          liveListenStart({frames: keep, more});
        }
      } else {
        if (hot && !--hot) duck(false);
        if (VOICE.audio) echo = Math.max(rms, echo * .985);
      }
    };
    VOICE.bargeStop = cleanup;
  } catch {}
}

async function _voiceLiveTurn(opts) {
  if (!VOICE.live) return;
  const myEp = ++VOICE.turnEpoch;
  if (VOICE.turnAbort) { try { VOICE.turnAbort.abort(); } catch {} }
  VOICE.turnAbort = new AbortController();
  const sig = VOICE.turnAbort.signal;

  const history = WS.log.filter(m => !m.err && !m.pending && m.kind === 'text' && (m.content || m.files))
    .slice(-14).map(m => ({role: m.role, content: withFiles(m.content, m.files)}));
  const userMsg = {role: 'user', content: opts.text || 'Voice input…', kind: 'text'};
  const pending = {role: 'assistant', content: '', kind: 'text', streaming: true, t0: Date.now()};
  WS.log.push(userMsg, pending);
  const userAt = WS.log.length - 2;
  VOICE.turn = {msg: userMsg, at: userAt, text: opts.text || '', spoke: false};
  VOICE.saying = '';
  const at = WS.log.length - 1;
  WS.stick = true;
  renderWsLog();

  WS.busy = true; WS.stopped = false; WS.ctrl = VOICE.turnAbort;
  syncSend();
  _voiceStreamReset();
  const ttsEp = VOICE.ttsEpoch;
  _lvUI('THINKING', 'AGX Voice', '', opts.text || undefined, '');
  _bargeStart(ttsEp);

  try {
    const body = {
      session_id: VOICE.sessionId,
      text: opts.text || undefined,
      audio_b64: opts.audio_b64 || undefined,
      mime: opts.mime || 'audio/wav',
      history,
      project: WS.project || undefined,
      tools: WS.tools,
      sites: WS.sites,
      mode: WS.perm,
      continuous: opts.continuous !== false,
      speak: true,
      speed: VOICE.speed,
      voice: VOICE.voiceName || undefined,
    };
    const r = await fetch('/api/voice/stream', {method: 'POST', headers: HDR, body: JSON.stringify(body), signal: sig});
    if (!r.ok || !r.body) throw new Error('Voice HTTP ' + r.status);
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = '', gotReply = false, gotChunk = false;

    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      if (myEp !== VOICE.turnEpoch || !VOICE.live) break;
      buf += dec.decode(value, {stream: true});
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl).trim(); buf = buf.slice(nl + 1);
        if (!line) continue;
        let j; try { j = JSON.parse(line); } catch { continue; }
        if (j.session && j.session.session_id) {
          VOICE.sessionId = j.session.session_id;
          _lvPersistFlag(VOICE.live, VOICE.sessionId);
        }
        if (j.run_id) VOICE.activeRunId = j.run_id;
        if (j.state && !/^(LISTENING|IDLE|SPEAKING)$/.test(j.state)) _lvUI(j.state, 'AGX Voice', null);      // those three follow the sound itself
        if (j.transcript !== undefined) {
          userMsg.content = j.transcript || '(no speech heard)';
          VOICE.turn.text = j.transcript || '';
          renderWsMsg(userAt);
          if (j.transcript) _lvUI(null, null, null, j.transcript);
        }
        if (j.empty || j.wake_missed) {
          WS.log.splice(userAt, 2);
          renderWsLog();
          VOICE.saidEnd = 0;
        }
        if (j.end_voice) VOICE.endAfter = true;
        if (j.model) { pending.model = j.model; renderWsMsg(at); }
        else if (j.delta) {
          pending.content += j.delta; gotReply = true; paint(at);
        } else if (j.tool) {
          (pending.tools = pending.tools || []).push({name: j.tool.name, label: toolLabel(j.tool), running: true});
          renderWsMsg(at);
          if (!VOICE.audio) _lvUI('THINKING', 'AGX Voice', toolLabel(j.tool));
        } else if (j.tool_done) {
          const t = (pending.tools || []).find(x => x.running && x.name === j.tool_done.name);
          if (t) Object.assign(t, {running: false, label: j.tool_done.summary, err: !!j.tool_done.error, sources: j.tool_done.sources, media: j.tool_done.media});
          renderWsMsg(at);
        } else if (j.ask) {
          (pending.asks = pending.asks || []).push(Object.assign({}, j.ask));
          renderWsMsg(at);
          if ($('#livevoice').classList.contains('stage')) DO.liveStage();          // the question to answer is in the chat behind it
        } else if (j.asked) {
          const a = (pending.asks || []).find(x => x.aid === j.asked.aid);
          if (a) a.answer = j.asked.answer || 'none';
          if (j.asked.answer === 'a' && j.asked.site && !WS.sites.includes(j.asked.site)) WS.sites.push(j.asked.site);
          renderWsMsg(at);
        } else if (j.tts_chunk && myEp === VOICE.turnEpoch) {
          gotChunk = true;
          const c = j.tts_chunk;
          if (c.audio_b64) { c.el = new Audio('data:' + (c.mime || 'audio/wav') + ';base64,' + c.audio_b64); c.el.preload = 'auto'; }     // ready before its turn
          VOICE.chunkQueue.push(c);
          _voicePlayChunkPump(ttsEp);
        } else if (j.tts_warn && !gotChunk && pending.content) {
          _voiceFeedDelta(pending.content);
        } else if (j.metrics) {
          pending.voice = j.metrics;
        } else if (j.error && myEp === VOICE.turnEpoch) {
          pending.content = pending.content || j.error;
          pending.err = true;
          VOICE.errAt = Date.now();
          _lvUI('ERROR', 'Voice Error', j.error);
        }
      }
    }
    if (!gotChunk && gotReply && !WS.stopped && myEp === VOICE.turnEpoch && VOICE.live) {
      _voiceFlushRemainder(pending.content);
    }
  } catch (e) {
    if (myEp === VOICE.turnEpoch && e && e.name !== 'AbortError') {
      pending.err = true;
      pending.content = pending.content || ('Voice connection failed: ' + (e.message || e));
      _voiceRecover(e.message || 'stream error');
    } else if (WS.stopped) {
      pending.stopped = true;
    }
  } finally {
    VOICE.streamOpen = false;
    pending.streaming = false;
    pending.secs = ((Date.now() - pending.t0) / 1000).toFixed(1);
    if (paint.q) { cancelAnimationFrame(paint.q); paint.q = 0; }
    if (myEp === VOICE.turnEpoch) {
      WS.busy = false; WS.ctrl = null; VOICE.turnAbort = null; VOICE.activeRunId = '';
      syncSend();
      renderWsLog();
      saveChat();
      _voiceOnQueueDone();
    }
  }
}

// How long a silence ends the turn, from what was said so far: a finished sentence needs little, "and…" or "the…" asks for patience.
function _turnWait(text) {
  const t = String(text || '').trim(), bare = t.replace(/[.…,;:\s]+$/, '');
  if (!t) return 900;
  if (/(\.\.\.|…|[,;:-])$/.test(t) || /\b(and|or|but|because|so|then|which|that|if|when|the|a|an|to|of|for|with|in|on|at|from|by|my|your|is|are|was|um|uh|like|about)$/i.test(bare)) return 1400;
  return /[.?!]$/.test(t) ? 520 : 800;
}
// One thing said. Hands-free (liveMode) it listens for as long as it takes, writes the words out in the first quarter second of a
// pause, and sends them once the pause is long enough for what was said. `seed` is speech caught while interrupting: {frames, more}.
async function _captureSpeechTurn(liveMode, seed) {
  if (liveMode && (VOICE.paused || VOICE.muted || !VOICE.live)) return;
  const stream = await _ensureMicStream();
  if (!AC) return _captureFallbackRecorder(stream, liveMode);
  const ctx = (VOICE.actx && VOICE.actx.state !== 'closed') ? VOICE.actx : new AC();
  VOICE.actx = ctx;
  if (ctx.state === 'suspended') await ctx.resume();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(2048, 1, 1);
  const gain = ctx.createGain(); gain.gain.value = 0;
  const an = liveMode ? ctx.createAnalyser() : null;
  if (an) { an.fftSize = 1024; an.smoothingTimeConstant = .6; src.connect(an); }
  src.connect(proc); proc.connect(gain); gain.connect(ctx.destination);
  VOICE.proc = proc; VOICE.gain = gain;

  const capId = ++VOICE.turnEpoch;
  const srcRate = ctx.sampleRate || 48000;
  const frameMs = (2048 / srcRate) * 1000;
  const more = (seed && seed.more) || '';
  let captured = seed && seed.frames ? seed.frames.slice() : [], preRoll = [];
  let heardSpeech = captured.length > 0, speechFrames = 0, voicedMs = heardSpeech ? 300 : 0, peak = heardSpeech ? .05 : 0;
  let silentMs = 0, flatMs = 0, totalMs = 0, talkMs = 0, lastPartialMs = 0, partialBusy = false, done = false;
  let early = null;                                 // the words so far, written out during a pause
  const quiet = [];                                 // the last two seconds' loudness: its lowest point is the room's own noise

  const relisten = ms => setTimeout(() => { if (VOICE.live && !WS.busy && !VOICE.captureStop && !VOICE.paused && !VOICE.muted) liveListenStart(); }, ms);
  const toB64 = frames => _blobToB64(_encodeWav16k(frames, srcRate)).catch(() => '');
  const writeOut = () => {
    const e = early = {ok: false, text: ''};
    e.prom = toB64(captured.slice()).then(b64 => b64 ? post({action: 'ws_voice_stt', audio_b64: b64, mime: 'audio/wav', session_id: VOICE.sessionId}) : null).then(r => {
      e.ok = !!(r && r.ok); e.text = e.ok ? String(r.text || '').trim() : '';
      if (early === e && !done && e.text) _lvUI('SPEECH_DETECTED', 'AGX Voice', 'Hearing you', (more + ' ' + e.text).trim());
    }).catch(() => {});
  };
  const finish = async (cancelled, forceSubmit) => {
    if (done) return;
    done = true;
    VOICE.captureStop = null;
    VOICE.commitEarly = null;
    setMic(false);
    try { src.disconnect(); proc.disconnect(); gain.disconnect(); if (an) an.disconnect(); } catch {}
    if (!liveMode) _releaseMicStream();
    const frames = captured.length ? captured : preRoll;
    if (cancelled || (!heardSpeech && !forceSubmit) || !frames.length || (peak < 0.007 && !forceSubmit)) {
      if (liveMode && !cancelled) { _lvListening(); relisten(100); }
      return;
    }
    if (liveMode) {
      VOICE.saidEnd = performance.now() - silentMs;
      _lvUI('TRANSCRIBING', 'AGX Voice', '');
      if (!early) writeOut();
      const e = early;
      await e.prom;
      if (!VOICE.live || VOICE.paused || VOICE.muted || WS.busy || capId !== VOICE.turnEpoch) return;
      const plain = x => String(x || '').toLowerCase().replace(/[^a-z0-9 ]/g, '').replace(/\s+/g, ' ').trim();
      const echoed = seed && !more && plain(e.text) && plain(VOICE.saying).includes(plain(e.text));       // AGX heard itself
      const text = echoed ? '' : (more + ' ' + e.text).trim();
      if (text) { await _voiceLiveTurn({text, continuous: true}); return; }
      if (!e.ok) {                                  // the quick way failed: let the server have the sound itself
        const b64 = await toB64(frames);
        if (b64 && VOICE.live && capId === VOICE.turnEpoch) { await _voiceLiveTurn({audio_b64: b64, mime: 'audio/wav', continuous: true}); return; }
      }
      _lvListening(); relisten(40);                 // a door, a cough: nothing was said
      return;
    }
    const b64 = await toB64(frames);
    if (!b64) return;
    const r = await post({action: 'ws_voice_stt', audio_b64: b64, mime: 'audio/wav'}).catch(() => null);
    const text = (r && r.ok && r.text) ? r.text.trim() : '';
    if (!text) {
      if (r && r.msg) toast(r.msg, true);
      else toast('Did not catch any speech.', false);
      return;
    }
    const ta = $('#wsq');
    if (ta) {
      const wasEmpty = !ta.value.trim();
      const base = ta.value && !/\s$/.test(ta.value) ? ta.value + ' ' : ta.value;
      ta.value = base + text;
      grow(ta); syncSend();
      if (VOICE.speak && wasEmpty && !WS.busy) await wsSend();
      else ta.focus();
    }
  };

  VOICE.captureStop = cancel => finish(!!cancel, !cancel && heardSpeech);
  VOICE.commitEarly = () => finish(false, true);
  setMic(true);
  if (liveMode) { if (heardSpeech) _lvUI('SPEECH_DETECTED', 'AGX Voice', 'Hearing you', more, ''); else _lvListening(); }

  proc.onaudioprocess = ev => {
    if (done) return;
    if (liveMode && (VOICE.paused || VOICE.muted || !VOICE.live)) { finish(true, false); return; }
    const copy = new Float32Array(ev.inputBuffer.getChannelData(0));
    let ss = 0;
    for (let i = 0; i < copy.length; i++) ss += copy[i] * copy[i];
    const rms = Math.sqrt(ss / copy.length);
    if (rms > peak) peak = rms;
    totalMs += frameMs;
    if (liveMode) { VSPHERE.level(Math.min(1, rms * 14)); if (an) VSPHERE.bands(_lvBands(an)); }

    quiet.push(rms); if (quiet.length > 47) quiet.shift();
    if (quiet.length > 8) VOICE.noiseFloor = Math.min(.05, Math.max(.0005, Math.min(...quiet)));
    const start = Math.max(.012, VOICE.noiseFloor * 2.4), hold = start * .75;
    if (rms > .002) VOICE.micHeard = true;
    if (liveMode && !VOICE.micHeard && rms < .0002) {                   // a quiet room is not a dead microphone: only when nothing ever came
      flatMs += frameMs;
      if (flatMs > 6000 && flatMs - frameMs <= 6000) _lvUI('LISTENING', 'Mic quiet', 'No sound from the microphone yet. Is it on in the system settings?');
    }

    if (rms >= (heardSpeech ? hold : start)) {
      speechFrames++;
      silentMs = 0; early = null;                   // more words: what was written out is no longer all of it
      if (heardSpeech) { captured.push(copy); voicedMs += frameMs; }
      else {
        preRoll.push(copy);
        if (speechFrames >= (liveMode ? 3 : 2)) {
          heardSpeech = true; voicedMs = speechFrames * frameMs; talkMs = 0;
          lastPartialMs = totalMs;
          captured = preRoll; preRoll = [];
          if (liveMode) _lvUI('SPEECH_DETECTED', 'AGX Voice', 'Hearing you', '', '');
        }
      }
    } else if (heardSpeech) {
      captured.push(copy);
      silentMs += frameMs;
      if (liveMode && voicedMs < 170 && silentMs > 400) {               // a knock, not a word: carry on listening
        heardSpeech = false; speechFrames = 0; preRoll = captured.slice(-9); captured = []; _lvListening();
        return;
      }
      if (liveMode && silentMs >= 240 && !early) writeOut();
      if (silentMs >= (liveMode ? _turnWait(early && early.ok ? early.text : '') : 1250)) { finish(false, false); return; }
    } else {
      speechFrames = 0;
      preRoll.push(copy);
      if (preRoll.length > 9) preRoll.shift();
      if (!liveMode && totalMs > 12000) { toast('No speech detected.', false); finish(true, false); }
      return;
    }
    if (heardSpeech) { talkMs += frameMs; if (talkMs > 60000) { finish(false, true); return; } }

    if (liveMode && heardSpeech && !silentMs && !partialBusy && (totalMs - lastPartialMs >= 850) && captured.length >= 6) {
      lastPartialMs = totalMs;
      partialBusy = true;
      toB64(captured.slice()).then(b64 => {
        if (!b64 || done || capId !== VOICE.turnEpoch) return null;
        return post({action: 'ws_voice_stt', audio_b64: b64, mime: 'audio/wav', partial: true, session_id: VOICE.sessionId}).catch(() => null);
      }).then(res => {
        if (!done && !early && capId === VOICE.turnEpoch && res && res.ok && res.text) _lvUI('SPEECH_DETECTED', 'AGX Voice', 'Hearing you', (more + ' ' + res.text).trim() + ' …');
      }).finally(() => { partialBusy = false; });
    }
  };
}

async function _captureFallbackRecorder(stream, liveMode) {
  try {
    const mr = new MediaRecorder(stream);
    VOICE.mediaRec = mr; VOICE.chunks = [];
    mr.ondataavailable = e => { if (e.data && e.data.size) VOICE.chunks.push(e.data); };
    mr.onstop = async () => {
      setMic(false); VOICE.mediaRec = null;
      if (!liveMode) _releaseMicStream();
      const blob = new Blob(VOICE.chunks, {type: mr.mimeType || 'audio/webm'});
      VOICE.chunks = [];
      if (!blob.size) return;
      const b64 = await _blobToB64(blob).catch(() => '');
      if (!b64) return;
      if (liveMode && VOICE.live) {
        await _voiceLiveTurn({audio_b64: b64, mime: blob.type || 'audio/webm', continuous: true});
        return;
      }
      const r = await post({action: 'ws_voice_stt', audio_b64: b64, mime: blob.type || 'audio/webm'}).catch(() => null);
      const text = (r && r.ok && r.text) ? r.text.trim() : '';
      if (text) { const ta = $('#wsq'); ta.value = (ta.value ? ta.value + ' ' : '') + text; grow(ta); syncSend(); ta.focus(); }
      else if (r && r.msg) toast(r.msg, true);
    };
    VOICE.captureStop = () => { if (VOICE.mediaRec && VOICE.mediaRec.state !== 'inactive') VOICE.mediaRec.stop(); };
    mr.start(); setMic(true);
  } catch (e) {
    toast('Could not start the mic: ' + (e.message || e), true);
  }
}

function micStop() {
  if (VOICE.captureStop) VOICE.captureStop(true);
  if (VOICE.rec) { try { VOICE.rec.stop(); } catch {} VOICE.rec = null; }
  if (VOICE.mediaRec && VOICE.mediaRec.state !== 'inactive') VOICE.mediaRec.stop();
  setMic(false);
}
async function micStart() {
  if (!CAN_REC) {
    toast('Microphone requires Chrome/Firefox on http://127.0.0.1 or HTTPS.', true);
    return;
  }
  try {
    await _captureSpeechTurn(false);
  } catch (e) {
    setMic(false);
    toast('Could not start the mic: ' + (e.message || e), true);
  }
}
async function liveListenStart(seed) {
  if (!VOICE.live || WS.busy || VOICE.captureStop || VOICE.paused || VOICE.muted) return;
  try {
    await _captureSpeechTurn(true, seed);
  } catch (e) {
    VOICE.live = false;
    _lvPersistFlag(false, '');
    _lvUI('ERROR', 'Mic error', e.message || String(e));
    toast('Live Voice mic failed: ' + (e.message || e), true);
    _releaseMicStream();
    if (VOICE.sessionId) {
      const sid = VOICE.sessionId;
      VOICE.sessionId = '';
      post({action: 'ws_voice_session', op: 'close', session_id: sid, detail: 'mic error'}).catch(() => {});
    }
  }
}
async function _lvRestoreSession() {
  try {
    if (sessionStorage.getItem('agx.voice.live') !== '1') return;
    const sid = sessionStorage.getItem('agx.voice.sid') || '';
    const r = await post({action: 'ws_voice_session', op: 'recover', session_id: sid, detail: 'browser reload'}).catch(() => null);
    if (r && r.ok && r.session && r.session.state !== 'CLOSED') {
      VOICE.sessionId = r.session.session_id || sid;
      VOICE.live = true;
      VOICE.paused = true;
      _lvPopulateControls();
      _lvUI('RECOVERING', 'Session Restored', 'Tap the sphere to turn the microphone back on.');
    } else {
      _lvPersistFlag(false, '');
    }
  } catch {}
}

if (CAN_REC || SPEECH) {
  $('#cmic').hidden = false;
  const lv = $('#clive'); if (lv) lv.hidden = false;
}
DO.mic = () => {
  if (VOICE.captureStop || VOICE.rec || (VOICE.mediaRec && VOICE.mediaRec.state === 'recording')) {
    if (VOICE.commitEarly) VOICE.commitEarly();
    else micStop();
    return;
  }
  if (VOICE.audio || (window.speechSynthesis && window.speechSynthesis.speaking)) {
    stopSpeakAudio();
    post({action: 'ws_voice_barge', session_id: VOICE.sessionId}).catch(() => {});
  }
  micStart();
};
DO.liveVoice = async () => {
  if (!CAN_REC) { toast('Live Voice requires microphone access.', true); return; }
  VOICE.live = !VOICE.live;
  VOICE.endAfter = false; VOICE.micHeard = false; VOICE.errAt = 0; VOICE.saidEnd = 0; VOICE.turn = null;
  _lvChime(VOICE.live);
  if (!VOICE.live) {
    VOICE.paused = false;
    VOICE.muted = false;
    _lvPersistFlag(false, '');
    _voiceAbortTurn('Ended');
    _releaseMicStream();
    if (VOICE.sessionId) {
      post({action: 'ws_voice_session', op: 'close', session_id: VOICE.sessionId}).catch(() => {});
      VOICE.sessionId = '';
    }
    _lvUI('IDLE', 'AGX Voice', '');
    return;
  }
  if (VIEW !== 'chat') go(WS.id ? '#/c/' + WS.id : '#/');
  VOICE.paused = false;
  VOICE.muted = false;
  _lvUI('CONNECTING', 'AGX Voice', 'Starting session…', '');
  if (STORE.get('agx.voice.stage', true) && !$('#livevoice').classList.contains('stage')) DO.liveStage();
  const [sRes] = await Promise.all([post({action: 'ws_voice_session', op: 'start', mode: 'continuous', warmup: true}).catch(() => null), _ensureMicStream().catch(() => {})]);
  if (!VOICE.live) return;                          // ended before it had begun
  if (sRes && sRes.ok && sRes.session) VOICE.sessionId = sRes.session.session_id || '';
  _lvPersistFlag(true, VOICE.sessionId);
  _lvPopulateControls();
  liveListenStart();
};
DO.liveMute = async () => {
  if (!VOICE.live) return;
  VOICE.muted = !VOICE.muted;
  if (VOICE.muted && VOICE.captureStop) VOICE.captureStop(true);
  if (VOICE.muted) _lvUI('IDLE', 'Muted', 'Your microphone is off. Tap the mic to turn it on.');
  else _lvListening();
  await post({action: 'ws_voice_session', op: 'mute', session_id: VOICE.sessionId, muted: VOICE.muted}).catch(() => {});
  if (!VOICE.muted && !WS.busy && !VOICE.paused) liveListenStart();
};
DO.livePause = async () => {
  if (!VOICE.live) return;
  VOICE.paused = !VOICE.paused;
  if (VOICE.paused) {
    if (VOICE.captureStop) VOICE.captureStop(true);
    _voiceAbortTurn('Paused');
    _lvUI('IDLE', 'Paused', 'Paused. Tap the sphere to carry on.');
    await post({action: 'ws_voice_session', op: 'pause', session_id: VOICE.sessionId}).catch(() => {});
  } else {
    _lvUI('LISTENING', 'AGX Voice', 'Listening…');
    await post({action: 'ws_voice_session', op: 'resume', session_id: VOICE.sessionId}).catch(() => {});
    if (!VOICE.muted && !WS.busy) liveListenStart();
  }
};
DO.liveInterrupt = () => {
  if (!VOICE.live) return;
  _voiceAbortTurn('Stopped. Listening…');
  if (!VOICE.paused && !VOICE.muted) liveListenStart();
};
DO.liveStage = byHand => {                    // the same panel, filling the screen: the sphere large and centred
  const bar = $('#livevoice'), on = !bar.classList.contains('stage');
  if (on) { bar._home = {parent: bar.parentNode, next: bar.nextSibling}; document.body.appendChild(bar); }   // out from under any
  else if (bar._home) { bar._home.parent.insertBefore(bar, bar._home.next); bar._home = null; }              // ancestor that clips fixed boxes
  bar.classList.toggle('stage', on);
  if (byHand) STORE.set('agx.voice.stage', on);   // collapsed once, it stays collapsed next time
  document.body.classList.toggle('lv-staged', on);
  const b = $('#lv-stage'), lbl = on ? 'Shrink to the chat' : 'Fill the screen';
  b.setAttribute('aria-pressed', String(on)); b.setAttribute('aria-label', lbl); b.title = lbl;
  b.querySelector('use').setAttribute('href', on ? '#i-collapse' : '#i-expand');
  VSPHERE.refit();
  if (on && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const box = $('#composer').getBoundingClientRect(), o = $('#lv-orb'), r = o.getBoundingClientRect();
    if (box.width && r.width) o.animate([{transform: `translate(${box.right - 31 - r.x - r.width / 2}px,${box.bottom - 31 - r.y - r.height / 2}px) scale(${38 / r.width})`, opacity: .4}, {transform: 'none', opacity: 1}],
      {duration: 720, easing: 'cubic-bezier(.2,.85,.2,1)'});
  }
  if (on) (VOICE.live ? $('#lv-mute') : b).focus({preventScroll: true, focusVisible: false});
};
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || !$('#livevoice')) return;
  const pop = $('#lv-pop');
  if (pop && !pop.hidden) { e.preventDefault(); pop.hidden = true; $('#lv-setbtn').setAttribute('aria-expanded', 'false'); $('#lv-setbtn').focus(); return; }
  if ($('#livevoice').classList.contains('stage')) { e.preventDefault(); DO.liveStage(true); }
});
DO.liveSettings = btn => {
  const pop = $('#lv-pop'), open = pop.hidden;
  pop.hidden = !open; btn.setAttribute('aria-expanded', String(open));
  if (open) { _lvPopulateControls(); const f = pop.querySelector('select'); if (f) f.focus(); }
};
document.addEventListener('click', e => {                 // a click outside the settings closes them
  const pop = $('#lv-pop');
  if (pop && !pop.hidden && !e.target.closest('.lv-set')) { pop.hidden = true; $('#lv-setbtn').setAttribute('aria-expanded', 'false'); }
});
DO.liveOrb = () => {
  if (!VOICE.live) { DO.liveVoice(); return; }
  if (VOICE.paused) { DO.livePause(); return; }
  if (VOICE.audio || VOICE.ttsPumping || VOICE.chunkPlaying || WS.busy) {
    _voiceAbortTurn('Stopped. Listening…');
    liveListenStart();
    return;
  }
  if (VOICE.commitEarly) { VOICE.commitEarly(); return; }
  liveListenStart();
};


// ---------------------------------------------------------------- the opening
// Plays once per browser session in full (about 2.5 s), as a short cut on a
// reload, and only fades with reduced motion. Its readout is a real check: each
// line fills in as that piece of data arrives. A click or a key skips it.
const BOOT = {t0: Date.now(), min: 2500, quick: false, done: false};
const STILL = matchMedia('(prefers-reduced-motion: reduce)').matches;
const FX = {on: false, dust: [], bits: [], wires: [], field: [], lit: {}};      // the opening's particles (fxStart, below)
(function bootStart() {
  const b = $('#boot');
  if (!b) return;
  let seen = false;
  try { seen = sessionStorage.getItem('agx.opened') === '1'; sessionStorage.setItem('agx.opened', '1'); } catch (e) { /* private window */ }
  if (/[?&]intro\b/.test(location.search)) seen = false;          // ?intro plays it in full again
  if (seen) { BOOT.quick = true; BOOT.min = 650; b.classList.add('quick'); }
  else {
    const h = new Date().getHours();
    const hi = (h < 5 ? 'up late' : h < 12 ? 'good morning' : h < 17 ? 'good afternoon' : 'good evening') + (WHO ? ', ' + WHO : '');
    BOOT.hi = hi;
  }
  if (STILL) BOOT.min = 300;
  const ver = $('#bootver').dataset.v;
  BOOT.ver = /^\d/.test(ver) ? ver : '';                          // an older AGX leaves the placeholder: say nothing then
  if (STILL) $('#bootver').textContent = BOOT.ver;
  // the ring: 60 ticks, a longer one every five, like a dial; a quarter each
  // for the four checks, clockwise from twelve
  $('#bootticks').innerHTML = Array.from({length: 60}, (_, i) =>
    `<line${i % 5 ? '' : ' class="mj"'} data-q="${i / 15 | 0}" x1="0" y1="${i % 5 ? -88 : -84}" x2="0" y2="-96" transform="rotate(${i * 6})" style="--i:${i};--j:${i % 15}"/>`).join('');
  b.addEventListener('click', bootLeave);
  document.addEventListener('keydown', bootLeave, {once: true});
  // Start on the first frame that is really on screen (the second animation frame), so a slow first
  // paint can't eat the opening: its CSS (held by .boot:not(.go)) and its canvases share one clock.
  requestAnimationFrame(() => requestAnimationFrame(() => bootGo(b, seen)));
})();
function bootGo(b, seen) {
  if (BOOT.done || BOOT.go) return;
  BOOT.go = true;
  BOOT.t0 = Date.now();
  b.classList.add('go');                     // also switches off the CSS 7 s fail-safe (for when app.js never runs)
  fxStart(!seen);
  if (!BOOT.fx && BOOT.hi) setTimeout(() => { decode($('#boothi'), BOOT.hi); if (!STILL) decode($('#bootver'), BOOT.ver); }, 950);
  setTimeout(bootLeave, 4800);               // never hold the page hostage (counted from the first frame)
}
const GLYPHS = '▚▞▘▝▖▗▙▟01';
function decode(el, text) {
  clearInterval(el._t);
  let step = 0;
  el._t = setInterval(() => {
    const k = Math.floor(++step / 2);
    el.textContent = text.slice(0, k) + Array.from({length: Math.min(6, Math.max(0, text.length - k))},
      () => GLYPHS[Math.random() * GLYPHS.length | 0]).join('');
    if (k >= text.length) { clearInterval(el._t); el.textContent = text; }
  }, 22);
}
function bootLine(k, text, state) {
  const li = BOOT.done ? null : $(`.boot-log li[data-k="${k}"]`);
  if (!li || li.dataset.v === text) return;
  li.dataset.v = text;
  li.dataset.state = state || 'ok';
  decode($('b', li), text);
  bootQuarter(li, state || 'ok');
}
// A check's answer lights its quarter of the ring, in its colour, once the ring's first sweep has
// passed (1.3 s from the first frame), so the ring fills in order as the answers come in.
function bootQuarter(li, state) {
  const q = $$('.boot-log li').indexOf(li);
  if (q < 0) return;
  const wait = BOOT.go ? Math.max(0, 1300 - (Date.now() - BOOT.t0)) : 1300;
  setTimeout(() => {
    if (BOOT.done) return;
    $$(`#bootticks line[data-q="${q}"]`).forEach(l => { l.dataset.s = state; });
    FX.lit[q] = {at: performance.now(), state};               // and sends a pulse down that quarter's wires
  }, wait);
}
function bootDone() {                        // the first data is in: leave once the opening has played
  if (BOOT.waiting || BOOT.done) return;      // and its readout is complete (3.8 s at the most)
  BOOT.waiting = true;
  (function wait() {
    const t = Date.now() - BOOT.t0, full = $$('.boot-log li').every(li => li.dataset.v);
    if (BOOT.go && t >= BOOT.min && (full || BOOT.quick || t >= 3800)) bootLeave(); else setTimeout(wait, 120);
  })();
}
function bootLeave() {
  const b = $('#boot');
  if (BOOT.done || !b) return;
  BOOT.done = true;
  const ms = BOOT.quick ? 560 : 950;
  if (!STILL && bootPixels(b, ms)) {
    const digits = VIEW === 'chat' && $('#view-chat').classList.contains('home') && clockSeen() ? $$('#hclock .roll') : [], land = ms + (BOOT.quick ? 60 : 180);
    let gone = ms + 40;
    if (digits.length) {                       // the word's pixels fly to the clock and become the time
      document.body.classList.add('regroup');
      bootAim(digits);
      fxRegroup(digits, (land - 140) / 1000);
      setTimeout(() => document.body.classList.replace('regroup', 'regrouped'), land - 120);
      gone = land + 400;                       // the pixels stay until the digits under them are solid (.45 s from land - 120)
      setTimeout(() => { document.body.classList.remove('regrouped'); wallPlay(); }, land + 700);
    } else fxShatter();
    b.classList.add('leave');
    setTimeout(() => { document.body.classList.add('arrive'); }, 60);
    setTimeout(() => { FX.on = false; b.remove(); }, gone);
    setTimeout(() => document.body.classList.remove('arrive'), ms + 1700);
    return;
  }
  b.classList.add('out');
  document.body.classList.add('arrive');
  setTimeout(() => { FX.on = false; b.remove(); document.body.classList.remove('arrive'); }, 900);
}
function clockSeen() {                       // a very small window may have no room for the time
  const c = $('#hclock').getBoundingClientRect(), d = $('#view-chat .dock').getBoundingClientRect();
  return c.width > 0 && c.top >= 0 && c.bottom <= d.top + 2;
}
// The ring opens over the clock, not over the middle of the screen (the side panel puts the two apart).
function bootAim(digits) {
  const core = $('.boot-core'), c = core.getBoundingClientRect(), a = digits[0].getBoundingClientRect(), z = digits[digits.length - 1].getBoundingClientRect();
  core.style.setProperty('--bx', Math.round((a.left + z.right) / 2 - (c.left + c.right) / 2) + 'px');
  core.style.setProperty('--by', Math.round((a.top + a.bottom) / 2 - (c.top + c.bottom) / 2) + 'px');
}
// The opening's full-screen canvases: sharp, but never more than ~2.1 megapixels each. At 2560x1440
// and 240 Hz the full device resolution costs the GPU far more than the particles need.
function fxDpr(W, H) { return Math.max(1, Math.min(devicePixelRatio || 1, 2, Math.sqrt(2.1e6 / (W * H)))); }
// On screens faster than ~180 Hz (gaming laptops run 240) the canvases draw every other frame, 120 a second: their
// motion is timed, not counted in frames, so nothing slows. 60-165 Hz screens draw every frame.
const FX_MS = 5.5;
// The way out: the black (with the wallpaper's tint in the middle, as the CSS paints it) becomes
// blocks on a canvas, the same blocks as the dot lattice. The ring opens like an iris: the blocks
// inside it go first, then the edge travels outwards, each block flashing the accent and
// shrinking as it goes.
function bootPixels(b, ms) {
  const cv = $('#bootpx'), ctx = cv && cv.getContext && cv.getContext('2d');
  const core = $('.boot-core');
  if (!ctx || !core) return false;
  const W = innerWidth, H = innerHeight, B = W <= 700 ? 18 : 26, dpr = fxDpr(W, H);
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  ctx.scale(dpr, dpr);
  const color = (k, d) => {               // the canvas turns any CSS colour into #rrggbb
    ctx.fillStyle = d;
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(k).trim() || d;
    return /^#[0-9a-f]{6}$/i.test(ctx.fillStyle) ? ctx.fillStyle : d;
  };
  const acc = color('--acc', '#f2f2f3'), n = parseInt(color('--tint', '#101014').slice(1), 16);
  const LV = 16, shade = Array.from({length: LV}, (_, i) => {
    const f = 0.7 * (1 - i / (LV - 1));
    return `rgb(${(n >> 16) * f | 0},${(n >> 8 & 255) * f | 0},${(n & 255) * f | 0})`;
  });
  const r = core.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2, ring = r.width * 0.48;
  const far = Math.hypot(Math.max(cx, W - cx), Math.max(cy, H - cy)) - ring;
  const cells = [], byShade = shade.map(() => []);
  for (let y = 0; y < H; y += B) for (let x = 0; x < W; x += B) {
    const mx = x + B / 2, my = y + B / 2;
    const e = Math.hypot((mx - W / 2) / (0.6 * W), (my - H / 2) / (0.55 * H)) / 0.75;
    const c = {x, y, d: Math.max(0, Math.hypot(mx - cx, my - cy) - ring) / far * 0.8 + Math.random() * 0.2,
      a: 0.35 + Math.random() * 0.65};
    cells.push(c);
    byShade[Math.min(LV - 1, e * (LV - 1) | 0)].push(c);
  }
  const EDGE = 0.14, t0 = performance.now();
  (function frame(now) {
    const p = Math.min(1, Math.max(0, (now - t0) / ms)), th = (1 - (1 - p) ** 1.8) * (1 + EDGE);   // keeps pace with the ring
    ctx.clearRect(0, 0, W, H);
    byShade.forEach((list, i) => {
      ctx.beginPath();
      for (const c of list) if (c.d >= th) ctx.rect(c.x, c.y, B, B);
      ctx.fillStyle = shade[i];
      ctx.fill();
    });
    ctx.fillStyle = acc;
    for (const c of cells) {
      const k = (th - c.d) / EDGE;
      if (k <= 0 || k >= 1) continue;
      const z = B * (1 - k * 0.75), o = (B - z) / 2;
      ctx.globalAlpha = (1 - k) * c.a * 0.4;
      ctx.fillRect(c.x + o + 1, c.y + o + 1, z - 2, z - 2);
    }
    ctx.globalAlpha = 1;
    if (p < 1) requestAnimationFrame(frame);
  })(t0);
  b.classList.add('px');                      // the canvas has the black now
  return true;
}
// The opening's particles, on #bootfx above everything. A few motes glow and fade on the
// points of the dot lattice behind (the same grid the black breaks into on the way out). AGX is
// built from pixels that gather from that lattice: the real glyphs are drawn once on a hidden
// canvas and every filled cell of a grid becomes a pixel's landing spot, so they land exactly
// where the crisp letters then lock in (.lock). On the way out the word breaks back into those
// pixels, which drift out from the middle and fade.
function fxStart(assemble) {
  const b = $('#boot'), cv = $('#bootfx'), ctx = cv && cv.getContext && cv.getContext('2d');
  if (!ctx || STILL || !b) return;
  Object.assign(FX, {on: true, ctx, t0: performance.now(), last: 0, leave: 0, tones: fxTones(ctx)});
  const r = fxFit(cv);
  FX.dust = Array.from({length: FX.W < 700 ? 36 : 72}, () => fxMote(Math.random() * 1.2));
  if (assemble) { fxWires(r); fxField(r); }
  addEventListener('resize', fxResize);
  requestAnimationFrame(fxFrame);
  if (!assemble) return;
  BOOT.fx = true;
  b.classList.add('fx');
  const font = fxFont();
  Promise.race([document.fonts && font ? document.fonts.load(font).catch(() => null) : null,
    new Promise(res => setTimeout(res, 650))]).then(() => {
    if (BOOT.done) return;
    const at = Math.max(0, (performance.now() - FX.t0) / 1000), g = fxSample();
    if (g) fxBits(g, Math.max(at, 0.1));
    const lock = g ? Math.max(at, 0.1) * 1000 + 850 - (performance.now() - FX.t0) : 0;
    setTimeout(() => {
      if (BOOT.done) return;
      b.classList.add('lock');
      FX.lockAt = performance.now();
      setTimeout(() => { decode($('#bootver'), BOOT.ver); decode($('#boothi'), BOOT.hi || ''); }, 260);
    }, Math.max(0, lock));
  });
}
// Everything is measured against the window as it is now: its canvas, the ring's middle, the lattice.
function fxFit(cv) {
  const W = innerWidth, H = innerHeight, dpr = fxDpr(W, H), core = $('.boot-core'), S = core.offsetWidth;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  FX.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  Object.assign(FX, {W, H, cx: core.offsetLeft + S / 2, cy: core.offsetTop + S / 2, hole: S * 0.55, far: Math.hypot(W, H) / 2,
    B: parseFloat(getComputedStyle($('#boot')).getPropertyValue('--px')) || 26});
  return {width: S};
}
// A tiling desktop gives a new window its place while the opening already plays. Drawn to the first size, it was stretched:
// the word's pixels went to the top left corner and built the time there.
function fxResize() {
  const cv = $('#bootfx');
  if (!FX.on || !cv) { removeEventListener('resize', fxResize); return; }
  const x = FX.cx, y = FX.cy, core = fxFit(cv), t = (performance.now() - FX.t0) / 1000;
  if (BOOT.done) {                            // on its way out: the rest moves along, and the time is where it is now
    const to = FX.to && fxSampleText(FX.to), dx = FX.cx - x, dy = FX.cy - y;
    if (FX.to) bootAim(FX.to);
    FX.bits.forEach((p, i) => {
      for (const k of ['x0', 'mx', 'tx']) p[k] += dx;
      for (const k of ['y0', 'my', 'ty']) p[k] += dy;
      if (to) { [p.ex, p.ey] = to.pts[i * 7919 % to.pts.length]; p.z1 = to.g; }
    });
    FX.wires = []; FX.field = []; FX.dust = [];
    return;
  }
  FX.dust = FX.dust.map(() => fxMote(t + Math.random() * 0.8));
  if (FX.wires.length) {
    const at = FX.wires.map(w => w.t);
    fxWires(core); fxField(core);
    FX.wires.forEach((w, i) => { w.t = at[i] ?? t; });
  }
  const g = FX.bits.length && fxSample();
  if (g) fxBits(g, FX.bitsAt);
}
// The wiring: traces that leave the ring along the lattice, like tracks on a circuit board, a quarter of them for each
// check. They grow out dim; when that check's real answer lands, a pulse runs down them in its colour and they stay lit.
function fxTint() {
  const v = k => fxHex(FX.ctx, `var(${k})`, '#ffffff');
  FX.tint = {ok: v('--acc'), warn: v('--warn'), bad: v('--bad'), hot: v('--hot'), cool: v('--cool')};
}
function fxWires(core) {
  const ring = core.width * 0.505, B = FX.B, small = FX.W < 700, n = small ? 3 : 6;
  fxTint();
  FX.wires = [];
  for (let q = 0; q < 4; q++) {
    const sx = q < 2 ? 1 : -1, sy = q === 0 || q === 3 ? -1 : 1;           // clockwise from twelve, as the ticks are
    for (let i = 0; i < n; i++) {
      const a = (sy < 0 ? 14 : 8) + i * (sy < 0 ? 62 : 40) / Math.max(1, n - 1), rad = a * Math.PI / 180;
      const x0 = FX.cx + sx * Math.cos(rad) * ring, y0 = FX.cy + sy * Math.sin(rad) * ring;
      const lead = B * (0.5 + (n - i) * 0.55), drop = B * (sy < 0 ? 0.4 + i * 0.75 : 0.2 + i * 0.12) * (i % 2 ? 1 : 0.6);
      const x1 = x0 + sx * lead, x2 = x1 + sx * drop, y2 = y0 + sy * drop;
      const room = (sx > 0 ? FX.W - x2 : x2) - B, x3 = x2 + sx * Math.max(B, room * (0.35 + Math.random() * 0.6));
      const pts = [[x0, y0], [x1, y0], [x2, y2], [x3, y2]], at = [0];
      for (let k = 1; k < 4; k++) at.push(at[k - 1] + Math.hypot(pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]));
      FX.wires.push({q, pts, at, len: at[3], t: 0.75 + i * 0.05 + Math.random() * 0.15});
    }
  }
}
function fxAlong(ctx, w, from, to) {          // the piece of a wire between two distances from the ring
  if (to <= from) return;
  const p = d => {
    let k = 1;
    while (k < 3 && w.at[k] < d) k++;
    const f = (d - w.at[k - 1]) / Math.max(1, w.at[k] - w.at[k - 1]), a = w.pts[k - 1], b = w.pts[k];
    return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
  };
  ctx.moveTo(...p(from));
  for (let k = 1; k < 3; k++) if (w.at[k] > from && w.at[k] < to) ctx.lineTo(...w.pts[k]);
  ctx.lineTo(...p(to));
}
function fxDrawWires(ctx, now, t, fade) {
  const out = k => 1 - (1 - Math.min(1, Math.max(0, k))) ** 3;
  ctx.lineWidth = 1;
  for (const w of FX.wires) {
    const grown = out((t - w.t) / 0.8) * w.len;
    if (grown <= 1) continue;
    const lit = FX.lit[w.q], c = lit ? (lit.state === 'ok' ? FX.tint[w.q < 2 ? 'cool' : 'hot'] : FX.tint[lit.state]) || FX.tint.ok : FX.tones[1], age = lit ? (now - lit.at) / 1000 : 0;
    const reach = lit ? out(age / 0.7) * grown : 0;
    ctx.strokeStyle = FX.tones[1]; ctx.globalAlpha = 0.13 * fade;
    ctx.beginPath(); fxAlong(ctx, w, reach, grown); ctx.stroke();
    if (lit) {
      ctx.strokeStyle = ctx.fillStyle = c; ctx.globalAlpha = 0.42 * fade;
      ctx.beginPath(); fxAlong(ctx, w, 0, reach); ctx.stroke();
      const k = age / 0.7;
      if (k < 1.25) {                         // the pulse: a short bright run at the front, thinning as it arrives
        ctx.globalAlpha = Math.max(0, 1 - k / 1.25) * fade; ctx.lineWidth = 2;
        ctx.beginPath(); fxAlong(ctx, w, Math.max(0, reach - 46), reach); ctx.stroke(); ctx.lineWidth = 1;
      }
    } else ctx.fillStyle = FX.tones[1];
    const end = w.pts[3], there = grown >= w.len - 1;                       // its pad
    if (there) { const z = lit && reach >= w.len - 2 ? 5 : 3; ctx.globalAlpha = (lit ? 0.8 : 0.3) * fade; ctx.fillRect(end[0] - z / 2, end[1] - z / 2, z, z); }
  }
}
// The field: characters on the lattice that a sweep from the ring lights as it turns, each fading until it comes round again.
const FIELD = '0123456789ABCDEF<>/{}[]#$+=*';
function fxField(core) {
  const B = FX.B, z = Math.round(B * 0.5), d = Math.min(2, devicePixelRatio || 1), cv = document.createElement('canvas');
  cv.width = Math.ceil(B * FIELD.length * d); cv.height = Math.ceil(B * 2 * d);
  const x = cv.getContext('2d');
  x.scale(d, d); x.textAlign = 'center'; x.textBaseline = 'middle';
  x.font = `500 ${z}px ${getComputedStyle($('.boot-log')).fontFamily}`;
  [FX.tones[0], FX.tones[1]].forEach((c, row) => { x.fillStyle = c; [...FIELD].forEach((ch, i) => x.fillText(ch, i * B + B / 2, row * B + B / 2)); });
  const info = $('.boot-info').getBoundingClientRect(), log = $('.boot-log').getBoundingClientRect(), ring = core.width * 0.58, cells = [];
  for (let gy = B / 2; gy < FX.H; gy += B) for (let gx = B / 2; gx < FX.W; gx += B) {
    const dx = gx - FX.cx, dy = gy - FX.cy, r = Math.hypot(dx, dy);
    if (r < ring || Math.random() > 0.42) continue;
    if (gx > log.left - B && gx < log.right + B && gy > info.top - B && gy < info.bottom + B) continue;      // not behind the readout
    if ((gy < B * 2.4 || gy > FX.H - B * 2.4) && (gx < 220 || gx > FX.W - 220)) continue;                    // nor the corners
    cells.push({x: gx, y: gy, a: (Math.atan2(dy, dx) / (Math.PI * 2) + 1.25) % 1, f: Math.max(0, 1 - r / (FX.far * 1.02)) ** 0.8,
      i: Math.random() * FIELD.length | 0, row: Math.random() < 0.75 ? 0 : 1, turn: -1});
  }
  FX.field = cells; FX.atlas = cv; FX.ad = d;
}
function fxDrawField(ctx, t, fade) {
  const turn = (t - 0.35) / 1.7;               // one turn every 1.7 s, from twelve o'clock
  if (turn <= 0 || !FX.atlas) return;
  const B = FX.B, A = B * FX.ad;
  for (const c of FX.field) {
    const k = turn - c.a;                      // how long ago, in turns, the sweep was here
    if (k <= 0) continue;
    const round = Math.floor(k), ago = k - round;
    if (round !== c.turn) { c.turn = round; c.i = Math.random() * FIELD.length | 0; }
    const o = Math.exp(-ago * 5.2) * c.f * 0.62 * fade;
    if (o < 0.02) continue;
    ctx.globalAlpha = o;
    ctx.drawImage(FX.atlas, c.i * A, (ago < 0.025 ? 1 : c.row) * A, A, A, c.x - B / 2, c.y - B / 2, B, B);
  }
  const a = (turn % 1) * Math.PI * 2 - Math.PI / 2, r0 = FX.hole * 0.93, r1 = FX.far * 0.9;      // the hand itself, faint
  const g = ctx.createLinearGradient(FX.cx + Math.cos(a) * r0, FX.cy + Math.sin(a) * r0, FX.cx + Math.cos(a) * r1, FX.cy + Math.sin(a) * r1);
  g.addColorStop(0, FX.tones[1]); g.addColorStop(1, 'transparent');
  ctx.strokeStyle = g; ctx.globalAlpha = 0.22 * fade * Math.min(1, turn * 4);
  ctx.beginPath(); ctx.moveTo(FX.cx + Math.cos(a) * r0, FX.cy + Math.sin(a) * r0); ctx.lineTo(FX.cx + Math.cos(a) * r1, FX.cy + Math.sin(a) * r1); ctx.stroke();
}
function fxHex(ctx, css, d) {                  // a CSS variable as the canvas wants it
  const k = (css.match(/--[\w-]+/) || [''])[0];
  ctx.fillStyle = d;
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(k).trim() || d;
  return ctx.fillStyle;
}
function fxTones(ctx) {                       // the accent, its light tone and white, as the canvas wants them
  const v = k => { ctx.fillStyle = '#ffffff'; ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(k).trim() || '#fff'; return ctx.fillStyle; };
  return [v('--acc'), v('--acc-3'), '#ffffff'];
}
function fxFont() {
  const sp = $('.boot-mark span');
  if (!sp) return '';
  const cs = getComputedStyle(sp);
  return `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
}
function fxSnap(v) { return Math.floor(v / FX.B) * FX.B + FX.B / 2; }   // the middle of a lattice cell
function fxMote(at) {                         // a lattice point that glows and fades, more of them near the ring
  const a = Math.random() * Math.PI * 2, d = FX.hole + Math.random() ** 1.7 * FX.far * 0.85;
  return {x: fxSnap(FX.cx + Math.cos(a) * d), y: fxSnap(FX.cy + Math.sin(a) * d * 0.8), t: at, dur: 1.4 + Math.random() * 1.6,
    s: Math.random() < 0.8 ? 2 : 3, o: 0.18 + Math.random() * 0.4, c: Math.random() < 0.75 ? 1 : 2};
}
function fxSample() {                         // the landing spots: one per filled grid cell of the real glyphs
  const mark = $('.boot-mark'), spans = $$('.boot-mark span');
  if (!mark || !spans.length) return null;
  const font = fxFont(), fs = parseFloat(getComputedStyle(spans[0]).fontSize), g = Math.max(2, Math.round(fs / 19)), pad = 10;
  const mr = mark.getBoundingClientRect(), c = document.createElement('canvas');
  c.width = Math.ceil(mark.offsetWidth) + pad * 2; c.height = Math.ceil(mark.offsetHeight) + pad * 2;
  const x = c.getContext('2d', {willReadFrequently: true});
  x.font = font;
  x.fillStyle = '#fff';
  const m = x.measureText('AGX'), asc = m.fontBoundingBoxAscent || fs * 0.8, desc = m.fontBoundingBoxDescent || fs * 0.2;
  spans.forEach(sp => x.fillText(sp.textContent, pad + sp.offsetLeft, pad + sp.offsetTop + (sp.offsetHeight - asc - desc) / 2 + asc));
  const px = x.getImageData(0, 0, c.width, c.height).data, pts = [];
  for (let y = 0; y < c.height; y += g) for (let xx = 0; xx < c.width; xx += g)
    if (px[(y * c.width + xx) * 4 + 3] > 140) pts.push([mr.left - pad + xx + g / 2, mr.top - pad + y + g / 2]);
  return pts.length ? {pts, g} : null;
}
function fxBits({pts, g}, at) {               // pixels that fly in from everywhere, left to right
  const xs = pts.map(p => p[0]), x0 = Math.min(...xs), span = Math.max(1, Math.max(...xs) - x0);
  FX.g = g; FX.bitsAt = at;
  FX.bits = pts.map(([tx, ty]) => {
    const a = Math.random() * Math.PI * 2, d = FX.hole * 0.9 + Math.random() ** 0.8 * FX.far * 0.75;
    return {tx, ty, sx: fxSnap(FX.cx + Math.cos(a) * d), sy: fxSnap(FX.cy + Math.sin(a) * d * 0.75),
      t: at + (tx - x0) / span * 0.25 + Math.random() * 0.15, dur: 0.55 + Math.random() * 0.2,
      c: Math.random() < 0.6 ? 2 : Math.random() < 0.75 ? 1 : 0, o: 0.6 + Math.random() * 0.4};
  });
}
// The same for any text on the page: where its glyphs' cells are on the screen now.
function fxSampleText(els) {
  const pts = [], fs = els.length ? parseFloat(getComputedStyle(els[0]).fontSize) : 0, g = Math.max(2, Math.round(fs / 19));
  const c = document.createElement('canvas'), x = c.getContext('2d', {willReadFrequently: true});
  els.forEach(el => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el), pad = 6;
    if (!r.width) return;
    c.width = Math.ceil(r.width) + pad * 2; c.height = Math.ceil(Math.max(r.height, fs)) + pad * 2;
    x.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`; x.fillStyle = '#fff'; x.textAlign = 'center';
    const m = x.measureText('0'), up = m.actualBoundingBoxAscent;
    x.fillText(($('.keep', el) || el).textContent, c.width / 2, (c.height + up) / 2);      // the digit, not the code a glitch runs over it
    const px = x.getImageData(0, 0, c.width, c.height).data, oy = r.top + r.height / 2 - c.height / 2;
    for (let yy = 0; yy < c.height; yy += g) for (let xx = 0; xx < c.width; xx += g)
      if (px[(yy * c.width + xx) * 4 + 3] > 140) pts.push([r.left - pad + xx + g / 2, oy + yy + g / 2]);
  });
  return pts.length ? {pts, g} : null;
}
function fxRegroup(digits, secs) {            // every pixel of the word finds a place in the time
  if (!FX.on) return;
  if (!FX.bits.length) { const g = fxSample(); if (g) fxBits(g, -9); }
  const to = fxSampleText(digits);
  if (!FX.bits.length || !to) return fxShatter();
  const now = (performance.now() - FX.t0) / 1000, n = Math.max(FX.bits.length, to.pts.length), src = FX.bits;
  const order = to.pts.map((p, i) => i).sort(() => Math.random() - 0.5);
  const mid = k => to.pts.reduce((s, p) => s + p[k], 0) / to.pts.length, dx = mid(0) - FX.cx, dy = mid(1) - FX.cy;      // the ring glides over to the time: they go with it
  FX.bits = Array.from({length: n}, (_, i) => {
    const p = src[i % src.length], [ex, ey] = to.pts[order[i % order.length]], x = p.x == null ? p.tx : p.x, y = p.y == null ? p.ty : p.y;
    const a = Math.atan2(y - FX.cy, x - FX.cx) + (Math.random() - 0.5) * 1.6, d = 60 + Math.random() * 190;
    return {fly: true, x0: x, y0: y, mx: x + dx + Math.cos(a) * d, my: y + dy + Math.sin(a) * d * 0.8, ex, ey, t: now + Math.random() * 0.12,
      dur: secs - 0.12 - Math.random() * 0.1, end: now + secs, c: p.c, o: Math.max(0.75, p.o), z0: FX.g || 3, z1: to.g};
  });
  FX.lockAt = null; FX.hold = secs + 0.5; FX.to = digits;
  $('#boot').classList.add('shatter');
}
function fxShatter() {                        // the word breaks back into its pixels, which drift out and fade
  if (!FX.on) return;
  if (!FX.bits.length) { const g = fxSample(); if (g) fxBits(g, 0); }
  if (!FX.bits.length) return;
  const now = (performance.now() - FX.t0) / 1000;
  FX.bits.forEach(p => {
    const dx = p.tx - FX.cx, dy = p.ty - FX.cy, a = Math.atan2(dy, dx) + (Math.random() - 0.5) * 0.6;
    const v = 260 + Math.random() * 760;
    Object.assign(p, {vx: Math.cos(a) * v, vy: Math.sin(a) * v, x: p.tx, y: p.ty, bt: now});
  });
  FX.lockAt = null;
  $('#boot').classList.add('shatter');
}
function fxFrame(now) {
  if (!FX.on) return;
  if (FX.last && now - FX.last < FX_MS) { requestAnimationFrame(fxFrame); return; }
  const ctx = FX.ctx, dt = FX.last ? Math.min(0.05, (now - FX.last) / 1000) : 0, t = (now - FX.t0) / 1000;
  FX.last = now;
  if (BOOT.done) FX.leave += dt;
  const fade = BOOT.done ? Math.max(0, 1 - FX.leave / 0.45) : Math.min(1, t / 0.6);
  ctx.clearRect(0, 0, FX.W, FX.H);
  ctx.globalCompositeOperation = 'lighter';
  if (FX.field.length && fade > 0) fxDrawField(ctx, t, fade);
  if (FX.wires.length && fade > 0) fxDrawWires(ctx, now, t, fade);
  for (const m of FX.dust) {                  // the motes: each glows up and fades on its lattice point
    const k = (t - m.t) / m.dur;
    if (k >= 1) { if (!BOOT.done) Object.assign(m, fxMote(t + Math.random() * 0.8)); continue; }
    if (k <= 0) continue;
    const o = Math.sin(Math.PI * k) * m.o * fade;
    if (o < 0.01) continue;
    ctx.globalAlpha = o;
    ctx.fillStyle = FX.tones[m.c];
    ctx.fillRect(m.x - m.s / 2, m.y - m.s / 2, m.s, m.s);
  }
  const g = FX.g || 3, settle = FX.lockAt ? Math.max(0, 1 - (now - FX.lockAt) / 320) : 1;
  const ease = k => 1 - (1 - k) ** 3, cl = k => Math.min(1, Math.max(0, k));
  for (const p of FX.bits) {
    let x, y, o = p.o, z = g - 0.6;
    if (p.fly) {                              // on its way from the word to the time, by a curve out from the middle
      const k = cl((t - p.t) / p.dur), e = k * k * (3 - 2 * k), q = 1 - e;
      x = q * q * p.x0 + 2 * q * e * p.mx + e * e * p.ex; y = q * q * p.y0 + 2 * q * e * p.my + e * e * p.ey;
      z = p.z0 + (p.z1 - p.z0) * e - 0.6;
      o *= 1 - cl((t - p.end - 0.12) / 0.26);     // the digits come up under the pixels before those fade
    } else if (p.vx != null) {                       // released: out from the middle, slowing as it goes, fading
      const k = t - p.bt, d = (1 - Math.exp(-k * 3.4)) / 3.4;
      x = p.tx + p.vx * d; y = p.ty + p.vy * d;
      o *= Math.max(0, 1 - k / 0.6);
      z *= 1 + k * 0.8;
    } else {                                  // gathering: out of nothing at a lattice point, into its cell
      const k = cl((t - p.t) / p.dur);
      if (k <= 0) continue;
      const e = ease(k);
      p.x = x = p.sx + (p.tx - p.sx) * e; p.y = y = p.sy + (p.ty - p.sy) * e;
      o *= Math.min(1, k * 4) * settle;
      z *= 0.55 + 0.45 * e;
      if (k < 1 && o > 0.02) {                // two fainter copies behind it: motion without lines
        ctx.fillStyle = FX.tones[p.c];
        for (const [lag, f] of [[0.07, 0.32], [0.14, 0.14]]) {
          const e2 = ease(cl(k - lag)), x2 = p.sx + (p.tx - p.sx) * e2, y2 = p.sy + (p.ty - p.sy) * e2;
          ctx.globalAlpha = o * f;
          ctx.fillRect(x2 - z / 2, y2 - z / 2, z, z);
        }
      }
    }
    if (o <= 0.01) continue;
    ctx.globalAlpha = o;
    ctx.fillStyle = FX.tones[p.c];
    ctx.fillRect(x - z / 2, y - z / 2, z, z);
  }
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  if (BOOT.done && FX.leave > (FX.hold || 0.75)) { FX.on = false; return; }   // all faded: stop drawing
  requestAnimationFrame(fxFrame);
}
setTimeout(bootLeave, 9000);               // backstop if no frame ever comes (bootGo sets the real 4.8 s limit)
function clockTick() {
  setText($('#clock'), new Date().toLocaleTimeString([], HM));
}
(function clockLoop() {                      // flip with the minute, not up to 10 s after it
  clockTick();
  setTimeout(clockLoop, msToNext(60000));
})();
$('#chatq').addEventListener('input', chatSearch);
$('#chatq').addEventListener('keydown', e => {
  if (e.key === 'Enter') { const a = $('#sidepins a, #sidechats a'); if (a) { e.preventDefault(); go(a.getAttribute('href')); } }
  if (e.key === 'Escape' && e.target.value) { e.preventDefault(); e.stopPropagation(); e.target.value = ''; chatSearch(); }
});
$$('.side-sec[data-sec]').forEach(sec => {
  if (!STORE.get('agx.fold.' + sec.dataset.sec, false)) return;
  sec.classList.add('folded');
  $('.fold', sec).setAttribute('aria-expanded', 'false');
});
// ---------------------------------------------------------------- light and motion
// The pointer is a soft light on the glass: each tile near it lights up on the
// edge and face closest to it (--gx/--gy where the light is in its own box,
// --go how near), and the main tile catches a wide faint glow (--mx/--my).
// The wallpaper leans a few pixels away from the pointer, easing there. All
// of it is one frame of work per pointer move and nothing while it is still.
const GLOW = '.acard,.stats,.card,.pcard,.api-card,.pjcard,.rcard,.ph-card,.rt-idea,.look-card,.cmp-ask';
const LIGHT = {xy: null, lit: new Set(), wall: [0, 0], aim: [0, 0], t: 0};
document.addEventListener('pointermove', e => {
  if (e.pointerType !== 'mouse' || STILL) return;
  if (!LIGHT.xy) requestAnimationFrame(lightPaint);
  LIGHT.xy = [e.clientX, e.clientY];
}, {passive: true});
document.documentElement.addEventListener('pointerleave', () => {
  LIGHT.lit.forEach(el => el.style.setProperty('--go', 0));
  LIGHT.lit.clear();
});
function lightPaint() {
  const [x, y] = LIGHT.xy, near = new Set();
  LIGHT.xy = null;
  for (const el of document.querySelectorAll(GLOW)) {
    const r = el.getBoundingClientRect();
    if (!r.width) continue;
    const go = 1 - Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom)) / 180;
    if (go <= 0) continue;
    el.style.setProperty('--gx', Math.round(x - r.left) + 'px');
    el.style.setProperty('--gy', Math.round(y - r.top) + 'px');
    el.style.setProperty('--go', go.toFixed(2));
    near.add(el);
  }
  LIGHT.lit.forEach(el => { if (!near.has(el)) el.style.setProperty('--go', 0); });
  LIGHT.lit = near;
  const m = $('.main'), mr = m.getBoundingClientRect();
  m.style.setProperty('--mx', Math.round(x - mr.left) + 'px');
  m.style.setProperty('--my', Math.round(y - mr.top) + 'px');
  if (document.documentElement.dataset.look !== 'glass') return;
  LIGHT.aim = [(0.5 - x / innerWidth) * 16, (0.5 - y / innerHeight) * 10];
  if (!LIGHT.t) { LIGHT.t = performance.now(); requestAnimationFrame(wallLean); }
}
function wallLean(now) {
  const w = LIGHT.wall, a = LIGHT.aim, k = 1 - Math.exp(-(now - LIGHT.t) / 320);
  LIGHT.t = now;
  w[0] += (a[0] - w[0]) * k; w[1] += (a[1] - w[1]) * k;
  $('#wall').style.translate = `${w[0].toFixed(2)}px ${w[1].toFixed(2)}px`;
  if (Math.abs(a[0] - w[0]) + Math.abs(a[1] - w[1]) > 0.04) requestAnimationFrame(wallLean); else LIGHT.t = 0;
}

// The rail's selection is one pill that slides to the page you pick.
function railInd() {
  const ind = $('#railind'), a = $('.rail-line .nav.on');
  if (!ind) return;
  ind.classList.toggle('on', !!(a && a.offsetParent));
  if (!a || !a.offsetParent) return;
  if (!ind.dataset.y) { ind.style.transition = 'none'; requestAnimationFrame(() => requestAnimationFrame(() => { ind.style.transition = ''; })); }
  ind.dataset.y = a.offsetTop;
  ind.style.transform = `translateY(${a.offsetTop}px)`;
}
if (window.ResizeObserver) new ResizeObserver(railInd).observe($('.rail'));

// A page arrives out of a soft focus when you move to it.
let VIEW_WAS = null;
function viewIn() {
  const v = $('#view-' + VIEW);
  if (VIEW_WAS && VIEW_WAS !== VIEW && v && !STILL) {
    v.classList.remove('vin');
    void v.offsetWidth;
    v.classList.add('vin');
  }
  VIEW_WAS = VIEW;
  wallPlay();
}
$$('.view').forEach(v => v.addEventListener('animationend', e => { if (e.target === v) v.classList.remove('vin'); }));

// Digits that roll: each one that changes rises out as the new one comes up.
function rollText(el, text) {
  if (!el || el.dataset.t === text) return;
  const old = el.dataset.t;
  el.dataset.t = text;
  if (!old || old.length !== text.length || STILL || document.hidden) {
    el.innerHTML = [...text].map(c => `<span class="roll"><i>${esc(c)}</i></span>`).join('');
    return;
  }
  [...text].forEach((c, i) => {
    const s = el.children[i];
    if (c === old[i] || !s) return;
    s.innerHTML = `<i class="out">${esc(old[i])}</i><i class="in">${esc(c)}</i>`;
    clearTimeout(s._t);
    s._t = setTimeout(() => { s.innerHTML = `<i>${esc(c)}</i>`; }, 600);
  });
}

// ---------------------------------------------------------------- AGX Command Center (#/os)
const OS = {d: null, tab: 'sup', ws: 'dev', plan: null, supRes: null, nlWf: null, inspectRun: null, events: [], sse: null, sseErrs: 0, cyberOut: '', devOut: '', resOut: '', memScope: ''};

function osCloseStream() {
  if (OS.sse) {
    try { OS.sse.close(); } catch {}
    OS.sse = null;
  }
  OS.sseErrs = 0;
  const b = $('#oslive'); if (b) b.hidden = true;
}

function osConnectStream() {
  if (OS.sse && OS.sse.readyState !== 2) return;
  osCloseStream();
  try {
    const es = new EventSource('/api/os/stream');
    OS.sse = es;
    es.onopen = () => {
      OS.sseErrs = 0;
      const b = $('#oslive');
      if (b) { b.hidden = false; b.textContent = 'Live'; b.dataset.state = 'live'; b.title = 'Events arrive as they happen'; }
    };
    es.addEventListener('snapshot', e => {
      try {
        const p = JSON.parse(e.data || '{}');
        if (Array.isArray(p.events)) { OS.events = p.events.slice(-60); if (VIEW === 'os' && OS.tab === 'sup') osRender(); }
      } catch {}
    });
    es.addEventListener('os', e => {
      try {
        const ev = JSON.parse(e.data || '{}');
        OS.events.push(ev);
        if (OS.events.length > 80) OS.events = OS.events.slice(-80);
        if (VIEW === 'os' && ['supervisor.tracked', 'supervisor.finish', 'supervisor.step_done', 'supervisor.awaiting_approval', 'supervisor.step_failed', 'supervisor.replan', 'workflow.approved', 'voice.session_error'].includes(ev.kind)) {
          osLoad(true);
        } else if (VIEW === 'os' && OS.tab === 'sup') {
          const el = $('#os-stream-box');
          if (el) {
            el.insertAdjacentHTML('beforeend', _evRowHtml(ev));
            el.scrollTop = el.scrollHeight;
          }
        }
      } catch {}
    });
    es.onerror = () => {
      OS.sseErrs = (OS.sseErrs || 0) + 1;
      const b = $('#oslive');
      if (b) { b.hidden = false; b.textContent = OS.sseErrs > 4 ? 'Not connected' : 'Reconnecting…'; b.dataset.state = 'trouble'; b.title = 'Live events stopped; Refresh still works'; }
      if (VIEW !== 'os') osCloseStream();
    };
  } catch {}
}

function _evRowHtml(ev) {
  const cls = ev.level === 'error' ? 'error' : (ev.level === 'warn' ? 'warn' : '');
  const info = ev.data ? JSON.stringify(ev.data).slice(0, 140) : '';
  return `<div class="os-ev ${cls}"><time>${esc(ev.time || '')}</time><b>${esc(ev.kind || '')}</b><span>${esc(ev.agent ? `[${ev.agent}] ` : '')}${esc(ev.run_id ? `(${ev.run_id}) ` : '')}${esc(info)}</span></div>`;
}

DO.osTab = btn => {
  OS.tab = btn.dataset.tab || 'sup';
  $$('#ostabs .os-tab').forEach(b => {
    const on = b.dataset.tab === OS.tab;
    b.classList.toggle('on', on);
    b.setAttribute('aria-selected', String(on));
  });
  osRender();
};
DO.osRefresh = () => osLoad(true);

async function osLoad(force) {
  const j = await post({action: 'ws_os_overview'}).catch(() => null);
  if (j && j.ok) {
    OS.d = j;
    if (Array.isArray(j.events) && (!OS.events.length || force)) OS.events = j.events.slice(-60);
    osRender();
  }
  else if (!OS.d) {                          // say why, and offer the way out, instead of a dead end
    const why = (j && (j.msg || j.error)) || 'the dashboard did not answer';
    $('#osbody').removeAttribute('aria-busy');
    setHTML($('#osbody'), `<section class="os-card"><h3>Command Center could not load</h3>
      <p class="os-empty">${esc(why)}. Your agents and runs are not affected.</p>
      <div class="os-row"><button class="btn sm" data-do="osRefresh">Try again</button></div></section>`);
  }
}

function _dagHtml(dag) {
  const nodes = (dag && dag.nodes) || [];
  if (!nodes.length) return '';
  return `<div class="os-dag">${nodes.map(n =>
    `<div class="os-node ${esc(n.status || 'pending')}"><b>${esc(n.title || n.id)}</b><small>agent: ${esc(n.agent)} · ${esc(n.status || ('layer ' + ((n.col || 0) + 1)))}</small>${(n.depends_on && n.depends_on.length) ? `<small>after: ${esc(n.depends_on.join(', '))}</small>` : '<small>root / parallel</small>'}${n.requires_approval ? '<small class="os-pill warn">approval gate</small>' : ''}${n.condition ? `<small>if: ${esc(n.condition)}</small>` : ''}</div>`
  ).join('')}</div>`;
}

function _inspectRunHtml(r) {
  if (!r) return '';
  const tl = r.timeline || [];
  const gaps = r.gaps || [];
  const adap = r.adaptations || [];
  const conf = r.conflicts || [];
  const msgs = r.messages || [];
  const sm = r.summary_meta || {};
  return `<div class="os-card" style="margin-top:8px">
    <h3>Run details <small class="os-path">${esc(r.run_id || '')}</small>
      <div class="os-row">
        <span class="os-pill ${r.status === 'completed' ? 'ok' : (r.status === 'failed' ? 'bad' : 'warn')}">${esc(r.status || '')}</span>
        ${r.status === 'awaiting_approval' ? `<button class="btn primary sm" data-os="supApprove" data-id="${esc(r.run_id)}" data-step="${esc(r.pending_approval || '')}">Approve and resume</button>` : ''}
        ${r.status === 'running' || r.status === 'paused' || r.status === 'awaiting_approval' ? `<button class="btn sm" data-os="supCancel" data-id="${esc(r.run_id)}">Cancel</button>` : ''}
      </div>
    </h3>
    <div class="os-pills">
      ${sm.duration_ms ? `<span class="os-pill">Took ${secs(sm.duration_ms)}</span>` : ''}
      ${(sm.models_used || []).length ? `<span class="os-pill">Models: ${esc(sm.models_used.join(', '))}</span>` : ''}
      ${(sm.tools_used || []).length ? `<span class="os-pill">Tools: ${esc(sm.tools_used.join(', '))}</span>` : ''}
      ${gaps.length ? `<span class="os-pill warn">${plural(gaps.length, 'gap')} found</span>` : ''}
      ${adap.length ? `<span class="os-pill ok">Replanned ${adap.length === 1 ? 'once' : adap.length + ' times'}</span>` : ''}
      ${conf.length ? `<span class="os-pill bad">${plural(conf.length, 'conflict')}</span>` : ''}
    </div>
    ${_dagHtml({nodes: (r.steps || []).map((s, i) => ({...s, col: i}))})}
    ${tl.length ? `<b>Timeline</b><div class="os-stream">${tl.map(t => `<div class="os-ev ${t.ok ? '' : 'error'}"><b>${esc(t.step_id)} (${esc(t.agent)})</b><span>${secs(t.duration_ms)} · ${esc(t.model || 'no model')}${(t.tools && t.tools.length) ? ` · tools:[${esc(t.tools.join(','))}]` : ''}${t.error ? ' · failed: ' + esc(t.error) : ''}</span></div>`).join('')}</div>` : ''}
    ${msgs.length ? `<b>Messages between agents (${msgs.length})</b><div class="os-stream">${msgs.slice(-15).map(m => `<div class="os-ev"><b>${esc(m.from)} → ${esc(m.to)}</b><span>[${esc(m.kind || 'msg')}] ${esc(m.subject)}</span></div>`).join('')}</div>` : ''}
    ${r.answer || r.error ? `<pre class="os-pre">${esc(r.answer || r.error)}</pre>` : ''}
  </div>`;
}

// Plain words for an agent's state, and a duration a person reads at a glance.
const OS_STATE = {idle: 'Idle', running: 'Working', retrying: 'Trying again', error: 'Last run failed', paused: 'Paused', waiting: 'Waiting'};
function secs(ms) { ms = Number(ms) || 0; return ms < 1000 ? ms + ' ms' : ms < 60000 ? (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + ' s' : Math.round(ms / 60000) + ' min'; }
function osRender() {
  const d = OS.d;
  const body = $('#osbody');
  if (!body || !d) return;
  body.removeAttribute('aria-busy');
  const gpu = (d.providers && d.providers.gpu) || (d.workspaces && d.workspaces.system && d.workspaces.system.gpu);
  const vramEl = $('#osvram');
  if (vramEl) {
    vramEl.hidden = false;
    const gb = mb => (mb / 1024).toFixed(mb < 10240 ? 1 : 0);
    vramEl.textContent = (d.providers && d.providers.offline_mode ? 'Local only · ' : '')
      + (gpu ? `GPU ${gb(gpu.vram_used_mb)} of ${gb(gpu.vram_total_mb)} GB · ${gpu.temp_c}°C` : 'No GPU');
    vramEl.title = vramEl.textContent;           // the chip shortens on narrow screens
  }

  if (OS.tab === 'sup') {
    const ags = d.agents || [];
    const runs = d.runs || [];
    const evs = OS.events || [];
    const ahist = d.agent_history || [];
    const planHtml = OS.plan ? `<div class="os-pills"><span class="os-pill ok">${esc((OS.plan.analysis || {}).complexity || 'plan')}</span>${((OS.plan.analysis || {}).workspaces || []).map(w => `<span class="os-pill">${esc(w)}</span>`).join('')}${(OS.plan.gaps || []).map(g => `<span class="os-pill warn" title="${esc(g.message)}">gap: ${esc(g.kind)}</span>`).join('')}</div>${_dagHtml({nodes: (OS.plan.steps || []).map((s, i) => ({...s, col: i}))})}` : '';
    const activeInspect = OS.inspectRun || OS.supRes;
    setHTML(body, `
      <section class="os-card">
        <h3>Supervisor <button class="btn sm" data-os="supRecover" title="Pick up runs that stopped when AGX did">Resume stopped runs</button></h3>
        <div class="os-row">
          <input class="os-in" id="os-sup-goal" aria-label="Goal for the supervisor" placeholder="Describe a goal: it is planned as steps, run across agents and checked">
          <button class="btn sm" data-os="supPlan" title="Show the plan without running it">Plan only</button>
          <button class="btn primary sm" data-os="supRun">Run</button>
        </div>
        ${planHtml}${_inspectRunHtml(activeInspect)}
      </section>
      <section class="os-card">
        <h3>What is happening <small class="os-count">${evs.length}</small></h3>
        <div class="os-stream" id="os-stream-box">${evs.map(_evRowHtml).join('') || '<p class="os-empty">Nothing yet. Plans, steps, approvals and results show up here as they happen.</p>'}</div>
      </section>
      <section class="os-card">
        <h3>Specialist agents <small class="os-count">${ags.length}</small></h3>
        <div class="os-row os-form">
          <input class="os-in" id="os-ag-id" aria-label="New agent id" placeholder="New agent id, e.g. rust_sec">
          <label class="os-lbl">based on <select class="os-sel" id="os-ag-base">${ags.filter(a => !a.custom).map(a => `<option value="${esc(a.id)}">${esc(a.title)}</option>`).join('')}</select></label>
          <button class="btn sm" data-os="agCreate">Create agent</button>
        </div>
        <div class="os-grid">${ags.map(a => `
          <div class="os-ag" data-state="${esc(a.state || 'idle')}">
            <div class="os-ag-top"><span>${esc(a.title)}</span><span class="os-dot ${esc(a.state || 'idle')}" title="${esc(OS_STATE[a.state] || a.state || 'Idle')}"></span></div>
            <small class="os-ag-d">${esc(a.description)}</small>
            <p class="os-ag-m"><span>${a.allow_write ? 'Edits files' : 'Reads only'}</span>${a.allow_exec ? '<span class="warn">Runs commands</span>' : ''}<span>${a.state && a.state !== 'idle' ? esc(OS_STATE[a.state] || a.state) + (a.active_tasks ? ` · ${a.active_tasks}` : '') : a.runs ? `${a.runs} run${a.runs === 1 ? '' : 's'}${a.avg_ms ? ` · ${secs(a.avg_ms)} avg` : ''}` : 'Not run yet'}</span></p>
            ${a.last_error ? `<small class="os-ag-err">${esc(a.last_error.slice(0, 80))}</small>` : ''}
          </div>`).join('')}
        </div>
      </section>
      ${runs.length ? `<section class="os-card"><h3>Runs <small class="os-count">${runs.length}</small></h3>${runs.map(r => `<div class="os-item"><div class="os-item-main"><b>${esc(r.goal || r.run_id)}</b><small>${esc(r.status)} · ${r.completed_steps}/${r.total_steps} steps${r.pending_approval ? ` · awaiting: ${esc(r.pending_approval)}` : ''}</small></div><div class="os-row"><button class="btn sm" data-os="supInspect" data-id="${esc(r.run_id)}">Inspect</button>${r.status === 'awaiting_approval' ? `<button class="btn primary sm" data-os="supApprove" data-id="${esc(r.run_id)}" data-step="${esc(r.pending_approval || '')}">Approve</button>` : ''}${['paused', 'interrupted', 'failed'].includes(r.status) ? `<button class="btn sm" data-os="supResume" data-id="${esc(r.run_id)}" title="${r.status === 'failed' ? 'Run the steps that failed again; finished steps are kept' : 'Carry on from the last saved step'}">${r.status === 'failed' ? 'Retry' : 'Resume'}</button>` : ''}${r.status === 'running' ? `<button class="btn sm" data-os="supPause" data-id="${esc(r.run_id)}" ${r.pause_requested ? 'disabled' : ''} title="Stops before the next step; the step running now finishes">${r.pause_requested ? 'Pausing…' : 'Pause'}</button>` : ''}${['running', 'paused', 'awaiting_approval'].includes(r.status) ? `<button class="btn sm" data-os="supCancel" data-id="${esc(r.run_id)}">Cancel</button>` : ''}</div></div>`).join('')}</section>` : ''}
      ${ahist.length ? `<section class="os-card"><h3>Recent agent runs <small class="os-count">${ahist.length}</small></h3><div class="os-stream">${ahist.slice(0, 20).map(h => `<div class="os-ev ${h.ok ? '' : 'error'}"><b>${esc(h.agent)}</b><span>${esc(h.task || h.run_id)} · ${secs(h.duration_ms)} · ${esc(h.model || 'local model')}${h.error ? ' · ' + esc(h.error) : ''}</span></div>`).join('')}</div></section>` : ''}`);
    return;
  }

  if (OS.tab === 'ws') {
    const dev = (d.workspaces && d.workspaces.dev) || {};
    const resNotes = ((d.workspaces && d.workspaces.research) || {}).notes || [];
    const chals = ((d.workspaces && d.workspaces.cyber) || {}).challenges || [];
    const pers = (d.workspaces && d.workspaces.personal) || {};
    const subTabs = [['dev', 'Development'], ['research', 'Research'], ['cyber', 'Cyber & Forensics'], ['personal', 'Personal']].map(
      ([k, lbl]) => `<button class="btn sm ${OS.ws === k ? 'primary' : ''}" data-os="wsSub" data-ws="${k}">${lbl}</button>`
    ).join('');
    let inner = '';
    if (OS.ws === 'dev') {
      const g = dev.git || {};
      inner = `<section class="os-card">
        <h3>Development <small class="os-path" title="${esc(dev.root || '')}">${esc(dev.root || '')}</small></h3>
        <div class="os-pills">
          ${g.is_git ? `<span class="os-pill ok">branch: ${esc(g.branch || 'detached')}</span>` : '<span class="os-pill">not a git repository</span>'}
          ${g.is_git ? `<span class="os-pill${(g.dirty_files || []).length ? ' warn' : ''}">${(g.dirty_files || []).length} changed</span>` : ''}
          <span class="os-pill">${dev.files_count || 0} mapped files</span>
        </div>
        <div class="os-row">
          <button class="btn sm" data-os="devTests">Run tests in the sandbox</button>
          <a class="btn sm" href="#/computer">Open the system HUD</a>
        </div>
        <pre class="os-pre">${esc(OS.devOut || (g.recent_commits || []).join('\n') + '\n\n' + (dev.repo_map_preview || ''))}</pre>
      </section>`;
    } else if (OS.ws === 'research') {
      inner = `<section class="os-card">
        <h3>Research <small class="os-count">${plural(resNotes.length, 'note')}</small></h3>
        <div class="os-row">
          <input class="os-in" id="os-res-url" placeholder="https://github.com/... or https://arxiv.org/... or topic title">
          <button class="btn sm" data-os="resFetch">Read the link</button>
          <button class="btn sm" data-os="resAdd">Save note</button>
          <button class="btn sm" data-os="resReport">Write a report</button>
        </div>
        ${OS.resOut ? `<pre class="os-pre">${esc(OS.resOut)}</pre>` : ''}
        ${resNotes.slice(0, 12).map(n => `<div class="os-item"><div class="os-item-main"><b>${esc(n.title)}</b><small>${esc(n.url || n.summary)}</small></div><button class="btn sm" data-os="resDel" data-id="${esc(n.id)}">Delete</button></div>`).join('') || '<p class="hint">No research notes yet.</p>'}
      </section>`;
    } else if (OS.ws === 'cyber') {
      inner = `<section class="os-card">
        <h3>Cyber &amp; forensics <small class="os-count">authorised scope only</small></h3>
        <div class="os-row">
          <input class="os-in" id="os-cy-val" placeholder="Paste string, hash, base64, hex, JWT, or local artifact path">
          <select class="os-sel" id="os-cy-op"><option value="b64d">Base64 decode</option><option value="b64e">Base64 encode</option><option value="hexd">Hex decode</option><option value="hexe">Hex encode</option><option value="urld">URL decode</option><option value="rot13">ROT13</option><option value="jwt">JWT decode</option></select>
          <button class="btn sm" data-os="cyHash">Identify hash</button>
          <button class="btn sm" data-os="cyEncode">Convert</button>
          <button class="btn sm" data-os="cyInspect">Inspect file</button>
          <button class="btn sm" data-os="cyLogs">Read logs</button>
        </div>
        ${OS.cyberOut ? `<pre class="os-pre">${esc(OS.cyberOut)}</pre>` : ''}
        <div class="os-row">
          <input class="os-in" id="os-ctf-name" placeholder="Add CTF challenge / case name">
          <select class="os-sel" id="os-ctf-cat"><option>web</option><option>pwn</option><option>rev</option><option>crypto</option><option>forensics</option><option>osint</option><option>misc</option></select>
          <button class="btn sm" data-os="ctfAdd">Add case</button>
        </div>
        ${chals.map(c => `<div class="os-item"><div class="os-item-main"><b>[${esc(c.category)}] ${esc(c.name)}</b><small>${esc(c.status)}${c.notes ? ' · ' + esc(c.notes) : ''}</small></div><button class="btn sm" data-os="ctfSolve" data-id="${esc(c.id)}" data-st="${c.status === 'solved' ? 'open' : 'solved'}">${c.status === 'solved' ? 'Reopen' : 'Mark solved'}</button></div>`).join('') || '<p class="hint">No CTF or forensics cases yet.</p>'}
      </section>`;
    } else {
      const tasks = pers.tasks || [];
      inner = `<section class="os-card">
        <h3>Personal <small class="os-count">${tasks.length} tasks</small></h3>
        <div class="os-row">
          <input class="os-in" id="os-per-task" placeholder="Add a personal task or reminder…">
          <button class="btn primary sm" data-os="perAdd">Add task</button>
        </div>
        ${tasks.map(t => `<div class="os-item"><div class="os-item-main"><b>${t.status === 'done' ? '✓ ' : ''}${esc(t.title)}</b><small>${esc(t.status)}</small></div><div class="os-row"><button class="btn sm" data-os="perToggle" data-id="${esc(t.id)}">${t.status === 'done' ? 'Undo' : 'Done'}</button><button class="btn sm" data-os="perDel" data-id="${esc(t.id)}">Delete</button></div></div>`).join('') || '<p class="hint">No personal tasks yet.</p>'}
      </section>`;
    }
    setHTML(body, `<div class="os-row">${subTabs}</div>${inner}`);
    return;
  }

  if (OS.tab === 'wf') {
    const tpls = d.templates || [];
    const saved = d.workflows || [];
    const whist = d.workflow_history || [];
    const nl = OS.nlWf;
    const insp = nl && nl.inspection;
    setHTML(body, `
      <section class="os-card">
        <h3>Describe a workflow</h3>
        <div class="os-row">
          <input class="os-in" id="os-wf-in" placeholder="e.g. Map codebase and run tests then write release notes">
          <button class="btn sm" data-os="wfPlan">Draft it</button>
          ${nl ? '<button class="btn sm" data-os="wfSave">Save as template</button><button class="btn sm" data-os="wfApproveNl">Approve</button><button class="btn primary sm" data-os="wfRunNl">Run it</button>' : ''}
        </div>
        ${nl ? `<p class="hint">${esc(nl.description || '')}</p>
          ${insp ? `<div class="os-pills"><span class="os-pill">v${insp.version || 1}</span><span class="os-pill ${insp.approved ? 'ok' : 'warn'}">${insp.approved ? 'approved' : 'unapproved'}</span><span class="os-pill">${insp.layers} layers</span>${(insp.write_nodes || []).length ? `<span class="os-pill warn">writes: ${esc(insp.write_nodes.join(','))}</span>` : ''}${(insp.exec_nodes || []).length ? `<span class="os-pill warn">exec: ${esc(insp.exec_nodes.join(','))}</span>` : ''}</div>` : ''}
          ${_dagHtml(nl.dag)}` : ''}
      </section>
      <section class="os-card">
        <h3>Templates and saved workflows</h3>
        ${tpls.map(t => `<div class="os-item"><div class="os-item-main"><b>${esc(t.name)}</b><small>${esc(t.description)} · trigger: ${esc(t.trigger)}</small></div><button class="btn sm" data-os="wfRunId" data-id="${esc(t.id)}">Run</button></div>`).join('')}
        ${saved.map(w => `<div class="os-item"><div class="os-item-main"><b>${esc(w.name)} (v${w.version || 1})</b><small>${(w.nodes || []).length} nodes · ${w.approved ? 'approved' : 'unapproved'}${w.schedule ? ` · ${esc(w.schedule)}` : ''}</small></div><div class="os-row">${!w.approved ? `<button class="btn sm" data-os="wfApprove" data-id="${esc(w.id)}">Approve</button>` : ''}<button class="btn sm" data-os="wfRunId" data-id="${esc(w.id)}">Run</button><button class="btn sm" data-os="wfDel" data-id="${esc(w.id)}">Delete</button></div></div>`).join('')}
      </section>
      ${whist.length ? `<section class="os-card"><h3>Past workflow runs <small class="os-count">${whist.length}</small></h3><div class="os-stream">${whist.map(h => `<div class="os-ev ${h.ok ? '' : 'error'}"><b>${esc(h.workflow_name || h.workflow_id || '')} v${h.version || 1}</b><span>${esc(h.status || '')} · ${secs(h.duration_ms || 0)}${(h.skipped_nodes && h.skipped_nodes.length) ? ` · skipped: ${esc(h.skipped_nodes.join(','))}` : ''}</span></div>`).join('')}</div></section>` : ''}`);
    return;
  }

  if (OS.tab === 'mem') {
    const mems = d.memories || [];
    const pro = d.proactive || {};
    const pcfg = d.proactive_config || {};
    const ctxs = d.task_contexts || [];
    setHTML(body, `
      <section class="os-card">
        <h3>Proactive suggestions <button class="btn sm" data-os="proToggle" data-on="${pcfg.enabled === false ? '1' : '0'}">${pcfg.enabled === false ? 'Turn on' : 'Pause'}</button></h3>
        ${(pro.suggestions || []).map(s => `<div class="os-item"><div class="os-item-main"><b><span class="os-pill ${esc(s.severity)}">${esc(s.kind)}</span> ${esc(s.title)}</b><small>${esc(s.detail)}${s.suggested_action ? ' · ' + esc(s.suggested_action) : ''}</small></div><button class="btn sm" data-os="proDismiss" data-id="${esc(s.id)}">Dismiss</button></div>`).join('') || '<p class="hint">No proactive alerts right now.</p>'}
      </section>
      <section class="os-card">
        <h3>Memory <small class="os-count" title="Secrets are scrubbed before anything is stored">${mems.length} active</small> <button class="btn sm" data-os="memSync" title="Read the project's notes and files into memory again">Sync project</button></h3>
        <div class="os-row">
          <input class="os-in" id="os-mem-q" placeholder="Search or add memory…">
          <select class="os-sel" id="os-mem-sc"><option value="note">note</option><option value="preference">preference</option><option value="project">project</option><option value="agent">agent</option><option value="task">task</option></select>
          <button class="btn sm" data-os="memSearch">Search</button>
          <button class="btn primary sm" data-os="memAdd">Save</button>
        </div>
        <div class="os-row">
          <input class="os-in" id="os-mem-file" placeholder="Import a notes file or chat log (.md, .txt, .jsonl) from your home folder" aria-label="File to import">
          <button class="btn sm" data-os="memImport">Import</button>
        </div>
        ${mems.map(m => OS.memEdit === m.id
          ? `<div class="os-item"><div class="os-item-main"><textarea class="os-in" id="os-mem-edit" rows="3" aria-label="Edit memory">${esc(m.content)}</textarea></div><div class="os-row"><button class="btn primary sm" data-os="memSave" data-id="${m.id}">Save</button><button class="btn sm" data-os="memCancel">Cancel</button></div></div>`
          : `<div class="os-item"><div class="os-item-main"><b><span class="os-pill">${esc(m.scope)}${m.subject ? ':' + esc(m.subject) : ''}</span> ${esc(m.content)}</b><small>${m.pinned ? 'pinned · ' : ''}${m.updated_at ? 'saved ' + new Date(m.updated_at * 1000).toLocaleDateString([], {month: 'short', day: 'numeric', year: 'numeric'}) + ' · ' : ''}used ${m.access_count || 0}×</small></div><div class="os-row"><button class="btn sm" data-os="memEdit" data-id="${m.id}">Edit</button><button class="btn sm" data-os="memDel" data-id="${m.id}">Delete</button></div></div>`).join('') || '<p class="hint">No memories match.</p>'}
      </section>
      ${ctxs.length ? `<section class="os-card"><h3>Unfinished tasks <small class="os-count">${ctxs.length}</small></h3>${ctxs.map(c => `<div class="os-item"><div class="os-item-main"><b>${esc(c.goal || c.session_id)}</b><small>${esc(c.project || 'agx')} · ${(c.next_steps || []).length ? 'next: ' + esc(c.next_steps.join('; ')) : esc((c.summary || '').slice(0, 90))}</small></div></div>`).join('')}</section>` : ''}`);
    return;
  }

  const provs = d.providers || {};
  const phealth = Object.values(d.provider_health || {});
  const usage = (d.usage && d.usage.totals) || {};
  const mcpRows = (d.mcp && d.mcp.servers) || [];
  const byModel = Object.entries((d.usage && d.usage.by_model) || {}).sort((a, b) => (b[1].last_at || 0) - (a[1].last_at || 0));
  const kTok = n => n >= 10000 ? Math.round(n / 1000) + 'k' : n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n || 0);
  const counted = byModel.reduce((n, [, m]) => n + (m.counted_tokens || 0), 0);
  const allTok = byModel.reduce((n, [, m]) => n + (m.prompt_tokens || 0) + (m.completion_tokens || 0), 0);
  const usageRows = byModel.length ? `<div class="os-stream" aria-label="Usage by model">${byModel.map(([k, m]) => `<div class="os-ev ${m.errors && m.errors === m.requests ? 'error' : ''}"><b>${esc(k)}</b><span>${m.requests} call${m.requests === 1 ? '' : 's'}${m.errors ? ` (${m.errors} failed)` : ''} · ${kTok(m.prompt_tokens)} in / ${kTok(m.completion_tokens)} out${m.last_latency_s != null ? ` · last ${m.last_latency_s}s` : ''}${m.last_at ? ` · ${new Date(m.last_at * 1000).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'})}` : ''}</span></div>`).join('')}<p class="hint">${counted >= allTok && allTok ? 'Token counts come from the providers.' : counted ? `The providers counted ${kTok(counted)} of ${kTok(allTok)} tokens; the rest are estimates (4 characters a token).` : 'Token counts are estimates (4 characters a token); no provider reported its own.'} Cost is shown only where it is known: local models are free, the others are not priced here.</p></div>` : '<p class="hint">No model calls recorded yet.</p>';
  const vc = d.voice || {};
  const vlists = d.voices || {};
  const vopts = [].concat(vlists.kokoro || [], vlists['edge-tts'] || [], vlists.groq || []);
  const auditRows = d.audit || [];
  setHTML(body, `
    <section class="os-card">
      <h3>Providers and hardware
        <button class="btn sm ${provs.offline_mode ? 'primary' : ''}" data-os="toggleOffline">${provs.offline_mode ? 'Offline: on' : 'Offline: off'}</button>
      </h3>
      <div class="os-pills">
        <span class="os-pill">${plural(usage.requests || 0, 'call')}</span>
        <span class="os-pill">${kTok(usage.prompt_tokens)} tokens in · ${kTok(usage.completion_tokens)} out</span>
        <span class="os-pill${usage.errors ? ' warn' : ''}">${usage.errors ? plural(usage.errors, 'failed call') : 'No failures'}</span>
        <span class="os-pill">Known cost $${Number(usage.cost_usd || 0).toFixed(2)}</span>
      </div>
      ${usageRows}
      <div class="os-stream">${phealth.filter(h => h.ready || h.requests > 0 || h.circuit !== 'closed').map(h => `<div class="os-ev ${h.circuit === 'open' ? 'error' : ''}"><b>${esc(h.label || h.provider)}</b><span>${h.circuit === 'open' ? `resting after errors${h.cooling_s ? `, back in ${h.cooling_s}s` : ''}` : h.circuit === 'half_open' || h.circuit === 'half-open' ? 'trying again' : h.ready ? 'ready' : 'not set up'} · ${plural(h.requests || 0, 'call')}${h.errors ? ` · ${h.errors} failed` : ''}${h.avg_last_latency_s != null ? ` · answers in ${h.avg_last_latency_s}s` : ''}</span></div>`).join('') || '<p class="hint">No ready providers recorded.</p>'}</div>
      <div class="os-row">
        <select class="os-sel" id="os-cp-preset" aria-label="Provider preset">${(d.provider_presets || []).filter(p => !p.added).map(p => `<option value="${esc(p.id)}" data-local="${p.local ? 1 : 0}">${esc(p.label)}</option>`).join('') || '<option value="">All presets added</option>'}</select>
        <input class="os-in" id="os-cp-key" type="password" autocomplete="off" placeholder="API key (not needed for this computer)" aria-label="API key for the preset">
        <button class="btn sm" data-os="cpPreset">Add preset</button>
      </div>
      <div class="os-row">
        <input class="os-in" id="os-cp-id" placeholder="id (e.g. vllm)" style="max-width:130px">
        <input class="os-in" id="os-cp-url" placeholder="http://127.0.0.1:8000/v1">
        <input class="os-in" id="os-cp-mod" placeholder="model id">
        <button class="btn sm" data-os="cpAdd">Add endpoint</button>
      </div>
    </section>
    <section class="os-card" id="os-bundle">
      <h3>Move your skills and tool servers
        <div class="os-row"><button class="btn sm" data-os="bundleExport">Export file</button>
          <label class="btn sm" for="os-bundle-file">Import file…</label><input type="file" id="os-bundle-file" accept=".json,application/json" hidden></div>
      </h3>
      <p class="hint">Export writes your own skills and tool-server setup to one file. Secret values are left out, so set them again on the other computer. An import shows what it would do first and changes nothing until you press Apply.</p>
      ${OS.bundle ? `<div class="os-stream" aria-label="What the import would do">${OS.bundle.items.map(i => `<div class="os-ev ${i.action === 'skip' ? 'warn' : ''}"><b>${esc(i.action)} ${esc(i.kind === 'mcp' ? 'tool server' : 'skill')} ${esc(i.name)}</b><span>${esc(i.detail || i.why || '')}${i.env && i.env.length ? ' · needs ' + esc(i.env.join(', ')) : ''}</span></div>`).join('') || '<p class="hint">The file has nothing in it.</p>'}</div>
        <p class="hint">${OS.bundle.items.some(i => i.kind === 'mcp') ? 'A tool server is a program that will run on this computer. Read the commands above before you apply; none of them is marked trusted. ' : ''}</p>
        <div class="os-row">${OS.bundle.items.some(i => i.action === 'replace') ? '<label><input type="checkbox" id="os-bundle-replace"> Replace the ones that already exist</label>' : ''}
          <button class="btn primary sm" data-os="bundleApply"${OS.bundle.items.some(i => i.action !== 'skip') ? '' : ' disabled'}>Apply</button>
          <button class="btn sm" data-os="bundleCancel">Cancel</button></div>` : ''}
    </section>
    <section class="os-card">
      <h3>Voice
        <div class="os-row">
          <button class="btn sm" data-os="vcWarmup">Warm up</button>
          <button class="btn sm" data-os="vcUnload">Unload</button>
        </div>
      </h3>
      <div class="os-pills">
        <span class="os-pill">Hears with ${esc(vc.stt_provider || 'auto')} (${esc(vc.local_stt_model || 'small.en')})</span>
        <span class="os-pill">Speaks with ${esc(vc.tts_provider || 'auto')} (${esc(vc.tts_model || 'kokoro-v1.0.int8')})</span>
        <span class="os-pill">Keeps ${vc.gpu_reserve_mb || 768} MB of GPU free</span>
        <span class="os-pill ${vc.offline_mode ? 'warn' : 'ok'}">${vc.offline_mode ? 'This computer only' : 'Local first, cloud if needed'}</span>
      </div>
      <div class="os-row">
        <select class="os-sel" id="os-vc-mode">
          ${['push_to_talk', 'wake_word', 'continuous', 'text_fallback'].map(m => `<option value="${m}" ${vc.activation_mode === m ? 'selected' : ''}>${({push_to_talk: 'Push to talk', wake_word: 'Wake word', continuous: 'Always listening', text_fallback: 'Typing only'})[m]}</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-stt-prov">
          ${['auto', 'faster-whisper', 'groq', 'localai', 'wyoming'].map(p => `<option value="${p}" ${(vc.stt_provider || 'auto') === p ? 'selected' : ''}>Hearing: ${p}</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-lstt">
          ${['small.en', 'medium.en', 'large-v3', 'tiny.en'].map(m => `<option value="${m}" ${(vc.local_stt_model || 'small.en') === m ? 'selected' : ''}>Local model: ${m}</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-tts-prov">
          ${['auto', 'kokoro', 'edge-tts', 'groq', 'espeak'].map(p => `<option value="${p}" ${(vc.tts_provider || 'auto') === p ? 'selected' : ''}>Speaking: ${p}</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-voice">${vopts.map(v => `<option value="${esc(v)}" ${vc.voice === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>
        <select class="os-sel" id="os-vc-rate">
          ${[0.85, 1.0, 1.15, 1.3].map(r => `<option value="${r}" ${Number(vc.speech_rate || 1.0) === r ? 'selected' : ''}>Rate: ${r}x</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-verb">
          ${['concise', 'balanced', 'detailed'].map(v => `<option value="${v}" ${(vc.verbosity || 'concise') === v ? 'selected' : ''}>Depth: ${v}</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-stt">
          ${['whisper-large-v3', 'whisper-large-v3-turbo'].map(m => `<option value="${esc(m)}" ${(vc.stt_model || 'whisper-large-v3') === m ? 'selected' : ''}>Cloud STT: ${esc(m)}</option>`).join('')}
        </select>
        <select class="os-sel" id="os-vc-lang">
          ${((vlists.languages) || ['en', 'auto']).map(l => `<option value="${esc(l)}" ${(vc.stt_language || 'en') === l ? 'selected' : ''}>Lang: ${esc(l)}</option>`).join('')}
        </select>
        <button class="btn primary sm" data-os="vcSave">Save</button>
      </div>
    </section>
    <section class="os-card">
      <h3>MCP servers <small class="os-count">${mcpRows.length}</small></h3>
      ${mcpRows.map(s => `<div class="os-item"><div class="os-item-main"><b>${esc(s.name)} (${s.enabled ? 'enabled' : 'disabled'})</b><small>${esc(s.command)} ${(s.args || []).join(' ')}</small></div><button class="btn sm" data-os="mcpToggle" data-id="${esc(s.name)}" data-on="${s.enabled ? '0' : '1'}">${s.enabled ? 'Disable' : 'Enable'}</button></div>`).join('') || '<p class="hint">No custom MCP servers configured in ~/.agx/mcp.json yet.</p>'}
    </section>
    <section class="os-card">
      <h3>Security audit log <small class="os-count">latest ${auditRows.length}</small></h3>
      <pre class="os-pre">${esc(auditRows.map(e => `${e.time} [${e.risk}] ${e.actor}:${e.event} ok=${e.ok} ${JSON.stringify(e.detail)}`).join('\n') || 'No audit events yet.')}</pre>
    </section>`);
}

$('#osbody').addEventListener('click', async e => {
  const b = e.target.closest('[data-os]');
  if (!b) return;
  const act = b.dataset.os;
  if (act === 'wsSub') { OS.ws = b.dataset.ws || 'dev'; osRender(); return; }
  if (act === 'supPlan' || act === 'supRun') {
    const goal = ($('#os-sup-goal') && $('#os-sup-goal').value.trim()) || '';
    if (!goal) return toast('Enter a goal first', true);
    b.disabled = true;
    const j = await post({action: 'ws_os_supervisor', op: act === 'supPlan' ? 'plan' : 'run', goal, auto: act === 'supRun'}).catch(() => null);
    b.disabled = false;
    if (act === 'supPlan' && j && j.plan) OS.plan = j.plan;
    else if (j) { OS.supRes = j; OS.inspectRun = j; if (j.plan) OS.plan = j.plan; osLoad(true); }
    osRender(); return;
  }
  if (act === 'supInspect') {
    const j = await post({action: 'ws_os_supervisor', op: 'inspect', run_id: b.dataset.id}).catch(() => null);
    if (j && j.run) { OS.inspectRun = j.run; osRender(); } return;
  }
  if (act === 'supApprove') {
    const j = await post({action: 'ws_os_supervisor', op: 'approve', run_id: b.dataset.id, step_id: b.dataset.step || undefined, resume: true, auto: true});
    OS.supRes = j; OS.inspectRun = j; osLoad(true); return;
  }
  if (act === 'supPause') {
    b.disabled = true;
    const j = await post({action: 'ws_os_supervisor', op: 'pause', run_id: b.dataset.id}).catch(() => null);
    toast(j && j.ok ? 'Pausing after the current step' : `Could not pause: ${(j && (j.error || j.msg)) || 'AGX did not answer'}`, !(j && j.ok));
    b.disabled = false; osLoad(true); return;
  }
  if (act === 'supCancel') {
    const j = await post({action: 'ws_os_supervisor', op: 'cancel', run_id: b.dataset.id}).catch(() => null);
    toast(j && j.ok !== false ? 'Cancel requested' : 'Could not cancel: AGX did not answer', !(j && j.ok !== false)); osLoad(true); return;
  }
  if (act === 'supRecover') {
    const j = await post({action: 'ws_os_supervisor', op: 'recover'});
    toast(`Recovered ${(j.recovered || []).length} interrupted run(s)`); osLoad(true); return;
  }
  if (act === 'supResume') {
    b.disabled = true;
    const soon = setTimeout(() => osLoad(true), 900);             // the request lasts as long as the run does
    const j = await post({action: 'ws_os_supervisor', op: 'resume', run_id: b.dataset.id, auto: true}).catch(() => null);
    clearTimeout(soon);
    if (!j || (j.ok === false && !j.steps)) toast(`Could not resume: ${(j && (j.error || j.msg)) || 'AGX did not answer'}`, true);
    else { OS.supRes = j; OS.inspectRun = j; }
    b.disabled = false; osLoad(true); return;
  }
  if (act === 'agCreate') {
    const id = $('#os-ag-id').value.trim(), base = $('#os-ag-base').value;
    if (!id) return toast('Enter an agent id', true);
    const j = await post({action: 'ws_os_agents', op: 'create', id, base});
    toast(j.ok ? 'Agent created' : (j.error || 'Failed'), !j.ok); osLoad(); return;
  }
  if (act === 'devTests') {
    if (!confirm('Run detected repository test suite cleanly inside bwrap sandbox?')) return;
    b.disabled = true;
    const j = await post({action: 'ws_os_workspace', workspace: 'dev', op: 'tests', approved: true});
    b.disabled = false;
    OS.devOut = (j.command ? `$ ${j.command} (exit ${j.exit})\n\n` : '') + (j.stdout || j.error || '');
    osRender(); return;
  }
  if (act === 'resFetch' || act === 'resAdd' || act === 'resReport' || act === 'resDel') {
    const u = ($('#os-res-url') && $('#os-res-url').value.trim()) || '';
    if (act === 'resFetch') {
      const j = await post({action: 'ws_os_workspace', workspace: 'research', op: 'fetch', url: u});
      OS.resOut = j.ok ? `${j.title}\n\n${j.excerpt}` : (j.error || 'Failed');
      osRender(); return;
    }
    if (act === 'resReport') {
      const notes = ((OS.d.workspaces && OS.d.workspaces.research) || {}).notes || [];
      const j = await post({action: 'ws_os_workspace', workspace: 'research', op: 'report', title: u || 'AGX Research Digest', items: notes});
      OS.resOut = j.markdown || j.error || ''; osRender(); return;
    }
    if (act === 'resAdd') {
      await post({action: 'ws_os_workspace', workspace: 'research', op: 'add', title: u, url: /^https?:/.test(u) ? u : '', summary: OS.resOut.slice(0, 600)});
      osLoad(); return;
    }
    if (act === 'resDel') { await post({action: 'ws_os_workspace', workspace: 'research', op: 'delete', id: b.dataset.id}); osLoad(); return; }
  }
  if (['cyHash', 'cyEncode', 'cyInspect', 'cyLogs'].includes(act)) {
    const val = ($('#os-cy-val') && $('#os-cy-val').value) || '';
    const op = act === 'cyHash' ? 'hash' : act === 'cyEncode' ? 'encode' : act === 'cyInspect' ? 'inspect' : 'logs';
    const j = await post({action: 'ws_os_workspace', workspace: 'cyber', op, value: val, text: val, path: val, cipher: $('#os-cy-op').value});
    OS.cyberOut = JSON.stringify(j, null, 2); osRender(); return;
  }
  if (act === 'ctfAdd') {
    const name = $('#os-ctf-name').value.trim(); if (!name) return;
    await post({action: 'ws_os_workspace', workspace: 'cyber', op: 'add', name, category: $('#os-ctf-cat').value});
    osLoad(); return;
  }
  if (act === 'ctfSolve') { await post({action: 'ws_os_workspace', workspace: 'cyber', op: 'update', id: b.dataset.id, status: b.dataset.st}); osLoad(); return; }
  if (act === 'perAdd') {
    const title = $('#os-per-task').value.trim(); if (!title) return;
    await post({action: 'ws_os_workspace', workspace: 'personal', op: 'add_task', title}); osLoad(); return;
  }
  if (act === 'perToggle' || act === 'perDel') {
    await post({action: 'ws_os_workspace', workspace: 'personal', op: act === 'perToggle' ? 'toggle_task' : 'delete_task', id: b.dataset.id}); osLoad(); return;
  }
  if (act === 'wfPlan') {
    const description = $('#os-wf-in').value.trim(); if (!description) return;
    const j = await post({action: 'ws_os_workflows', op: 'nl', description});
    if (j && j.workflow) OS.nlWf = j.workflow; osRender(); return;
  }
  if (act === 'wfSave' && OS.nlWf) { await post({action: 'ws_os_workflows', op: 'save', workflow: OS.nlWf}); toast('Workflow saved'); osLoad(); return; }
  if (act === 'wfApproveNl' && OS.nlWf) { OS.nlWf.approved = true; if (OS.nlWf.inspection) OS.nlWf.inspection.approved = true; toast('Generated workflow approved'); osRender(); return; }
  if (act === 'wfApprove') { await post({action: 'ws_os_workflows', op: 'approve', id: b.dataset.id}); toast('Workflow approved'); osLoad(true); return; }
  if (act === 'wfRunNl' && OS.nlWf) {
    const j = await post({action: 'ws_os_workflows', op: 'run', workflow: OS.nlWf, auto: true});
    toast(j.ok ? 'Workflow completed' : 'Workflow finished with errors', !j.ok); osLoad(true); return;
  }
  if (act === 'wfRunId') {
    const j = await post({action: 'ws_os_workflows', op: 'run', id: b.dataset.id, auto: true});
    toast(j.ok ? 'Workflow completed' : (j.error || 'Workflow failed'), !j.ok); osLoad(true); return;
  }
  if (act === 'wfDel') { await post({action: 'ws_os_workflows', op: 'delete', id: b.dataset.id}); osLoad(); return; }
  if (act === 'proToggle') { await post({action: 'ws_os_proactive', op: 'config', enabled: b.dataset.on === '1'}); osLoad(); return; }
  if (act === 'proDismiss') { await post({action: 'ws_os_proactive', op: 'dismiss', id: b.dataset.id}); osLoad(); return; }
  if (act === 'memSync') {
    const j = await post({action: 'ws_os_memory', op: 'sync_project'});
    toast(j.ok ? `Indexed ${j.files_indexed || 0} files` : (j.error || 'Sync failed'), !j.ok); osLoad(true); return;
  }
  if (act === 'memSearch') {
    const j = await post({action: 'ws_os_memory', op: 'search', query: $('#os-mem-q').value.trim()});
    if (j && j.items && OS.d) { OS.d.memories = j.items; osRender(); } return;
  }
  if (act === 'memAdd') {
    const content = $('#os-mem-q').value.trim(); if (!content) return;
    await post({action: 'ws_os_memory', op: 'add', content, scope: $('#os-mem-sc').value}); osLoad(); return;
  }
  if (act === 'memDel') {
    if (b.dataset.sure !== '1') {                              // a second press confirms
      b.dataset.sure = '1'; b.textContent = 'Sure?';
      setTimeout(() => { if (b.isConnected) { b.dataset.sure = ''; b.textContent = 'Delete'; } }, 4000); return;
    }
    await post({action: 'ws_os_memory', op: 'delete', id: Number(b.dataset.id)}); osLoad(); return;
  }
  if (act === 'memEdit') { OS.memEdit = Number(b.dataset.id); osRender(); const t = $('#os-mem-edit'); if (t) t.focus(); return; }
  if (act === 'memCancel') { OS.memEdit = null; osRender(); return; }
  if (act === 'memSave') {
    const content = $('#os-mem-edit').value.trim(); if (!content) { toast('A memory cannot be empty', true); return; }
    const j = await post({action: 'ws_os_memory', op: 'edit', id: Number(b.dataset.id), content});
    if (!j.ok) { toast(j.error || 'Could not save', true); return; }
    OS.memEdit = null; osLoad(true); return;
  }
  if (act === 'memImport') {
    const path = $('#os-mem-file').value.trim(); if (!path) { toast('Type the path of a file to import', true); return; }
    const j = await post({action: 'ws_os_memory', op: 'import', path});
    toast(j.ok ? `Added ${j.added} memor${j.added === 1 ? 'y' : 'ies'}${j.capped ? ' (stopped at the limit of 50)' : ''}` : (j.error || 'Import failed'), !j.ok);
    if (j.ok) osLoad(true); return;
  }
  if (act === 'toggleOffline') {
    const on = !(OS.d && OS.d.providers && OS.d.providers.offline_mode);
    await post({action: 'ws_os_providers', op: 'offline', on}); osLoad(); return;
  }
  if (act === 'bundleExport') {
    const j = await post({action: 'ws_os_bundle', op: 'export'});
    if (!j.ok) { toast(j.error || 'Could not export', true); return; }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(j.bundle, null, 2)], {type: 'application/json'}));
    a.download = 'agx-bundle.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    toast(`Exported ${j.bundle.skills.length} skills and ${Object.keys(j.bundle.mcp_servers).length} tool servers`); return;
  }
  if (act === 'bundleCancel') { OS.bundle = OS.bundleData = null; osRender(); return; }
  if (act === 'bundleApply') {
    const j = await post({action: 'ws_os_bundle', op: 'apply', bundle: OS.bundleData, replace: !!($('#os-bundle-replace') || {}).checked});
    OS.bundle = OS.bundleData = null;
    toast(j.ok ? `Applied ${j.applied.length}${j.left.length ? `, left ${j.left.length} that already exist or are not valid` : ''}` : (j.error || 'Could not apply'), !j.ok);
    osLoad(true); return;
  }
  if (act === 'cpPreset') {
    const id = $('#os-cp-preset').value; if (!id) return;
    const j = await post({action: 'ws_os_providers', op: 'add_preset', id, api_key: $('#os-cp-key').value.trim()});
    toast(j.ok ? 'Endpoint added' : (j.error || 'Failed'), !j.ok); osLoad(true); return;
  }
  if (act === 'cpAdd') {
    const id = $('#os-cp-id').value.trim(), url = $('#os-cp-url').value.trim(), mod = $('#os-cp-mod').value.trim();
    const j = await post({action: 'ws_os_providers', op: 'add_custom', id, url, models: mod ? [mod] : [], local: url.includes('127.0.0.1') || url.includes('localhost')});
    toast(j.ok ? 'Custom endpoint registered' : (j.error || 'Failed'), !j.ok); osLoad(); return;
  }
  if (act === 'vcSave') {
    await post({
      action: 'ws_os_voice', op: 'set',
      activation_mode: $('#os-vc-mode').value,
      stt_provider: $('#os-vc-stt-prov') ? $('#os-vc-stt-prov').value : 'auto',
      local_stt_model: $('#os-vc-lstt') ? $('#os-vc-lstt').value : 'small.en',
      tts_provider: $('#os-vc-tts-prov') ? $('#os-vc-tts-prov').value : 'auto',
      voice: $('#os-vc-voice').value,
      speech_rate: $('#os-vc-rate') ? Number($('#os-vc-rate').value) : 1.0,
      verbosity: $('#os-vc-verb') ? $('#os-vc-verb').value : 'concise',
      stt_model: $('#os-vc-stt').value,
      stt_language: $('#os-vc-lang').value,
    });
    toast('Voice config saved'); osLoad(true); return;
  }
  if (act === 'vcWarmup') {
    b.disabled = true;
    const j = await post({action: 'ws_voice_warmup'}).catch(() => null);
    b.disabled = false;
    toast(j && j.ok ? `Models warmed (${(j.stt && j.stt.device) || 'ok'})` : 'Warmup failed', !(j && j.ok));
    osLoad(true); return;
  }
  if (act === 'vcUnload') {
    await post({action: 'ws_voice_unload'}).catch(() => null);
    toast('Voice models unloaded'); osLoad(true); return;
  }
  if (act === 'mcpToggle') {
    await post({action: 'ws_os_mcp', op: 'toggle', name: b.dataset.id, enabled: b.dataset.on === '1'}); osLoad(); return;
  }
});

addEventListener('beforeunload', () => {
  osCloseStream();
  _releaseMicStream();
});

(function start() {
  renderChatProject();
  if (STORE.get('agx.sideClosed', false)) {
    if (WIDE.matches) setSide(false);          // through setSide, so the fold button's label matches
    else document.body.classList.add('side-closed');
  }
  if (location.hash === '#/workspace') history.replaceState(null, '', '#/');   // the old Workspace address
  renderSideChats();
  renderLook();
  loadWall().then(followWall);
  hudFetch();
  setMode(WS.mode);
  setPerm(WS.perm);
  route();
  tick();
  loadChats();
  loadAssistant();
  loadProjects();
  loadRoutines();
  $('#toolsw').setAttribute('aria-checked', String(WS.tools));
  if (typeof _lvRestoreSession === 'function') _lvRestoreSession();
  setInterval(tick, 4000);
})();



document.addEventListener('change', async e => {            // a bundle file chosen on the Command Center
  if (!e.target || e.target.id !== 'os-bundle-file' || !e.target.files[0]) return;
  const f = e.target.files[0];
  if (f.size > 2_000_000) { toast('That file is too large to be a bundle', true); return; }
  let data;
  try { data = JSON.parse(await f.text()); } catch { toast('That file is not valid JSON', true); return; }
  const j = await post({action: 'ws_os_bundle', op: 'preview', bundle: data});
  if (!j.ok) { toast(j.error || 'Not a bundle', true); return; }
  OS.bundle = j; OS.bundleData = data; osRender();
});
