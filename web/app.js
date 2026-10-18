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
  stopped: 'Stopped', error: 'Error', waiting: 'Waiting for the project'};
const WIDE = matchMedia('(min-width: 961px)');

let DATA = [], MODELS = {}, SET = {}, BUSY = false, TICKING = false, LOADED = false;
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
  return `${Math.round(m / 1440)} d ago`;
}

async function post(body) {
  const r = await fetch('/action', {method: 'POST', headers: HDR, body: JSON.stringify(body)});
  if (r.status === 401 || r.status === 403) {
    const j = await r.json().catch(() => ({}));
    return {ok: false, msg: j.msg || 'Not signed in. Reload the page.'};
  }
  return r.json();
}
function toast(m, bad) {
  const t = $('#toast');
  t.textContent = m; t.className = bad ? 'err' : ''; t.style.display = 'block';
  clearTimeout(toast._t); toast._t = setTimeout(() => { t.style.display = 'none'; }, 6500);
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
// #/projects · #/project/<slug> · #/routines · #/compare · #/remote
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
  else if (raw === '/remote') VIEW = 'remote';
  else if (raw === '/crew') VIEW = 'crew';
  else if (raw === '/images') VIEW = 'images';
  else if (raw === '/api') VIEW = 'api';
  else {
    VIEW = 'chat';
    if (raw.startsWith('/c/')) openChat(decodeURIComponent(raw.slice(3)));
  }
  ['chat', 'images', 'crew', 'api', 'proj', 'projects', 'project', 'routines', 'compare', 'remote'].forEach(v => { $('#view-' + v).hidden = v !== VIEW; });
  const nav = VIEW === 'project' ? 'projects' : VIEW;
  $$('.nav').forEach(a => a.classList.toggle('on', a.dataset.nav === nav));
  closeMenu(); closeModal();
  if (!WIDE.matches) setSide(false);
  if (VIEW === 'chat') { wsRefresh(); if (WIDE.matches) $('#wsq').focus({preventScroll: true}); }
  if (VIEW === 'images') loadGallery(true);
  if (VIEW === 'api') { renderApi(); wsRefresh(); }
  if (VIEW === 'projects') { renderProjects(); loadProjects(); }
  if (VIEW === 'routines') { renderRoutines(); loadRoutines(); }
  if (VIEW === 'remote') rcLoad();
  if (VIEW === 'compare') { wsRefresh(); renderComparePicked(); if (WIDE.matches) $('#cmpq').focus({preventScroll: true}); }
  if (LOADED) { renderSideProjects(); if (VIEW === 'proj') renderDetail(); }
  renderSideChats();
}
function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }

// The sidebar folds away on a wide screen and slides over on a narrow one.
function setSide(open) {
  if (WIDE.matches) {
    document.body.classList.toggle('side-closed', !open);
    STORE.set('agx.sideClosed', !open);
  } else {
    document.body.classList.toggle('side-open', open);
    $('#sidescrim').hidden = !open;
  }
}
function sideIsOpen() {
  return WIDE.matches ? !document.body.classList.contains('side-closed') : document.body.classList.contains('side-open');
}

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
function renderSideAgents() {
  setHTML($('#sideagents'), AGENTS.map(a => {
    const n = agentNow(a), on = n.on.length > 0;
    return `<button class="srow agent${on ? ' working' : ''}" data-do="goAgent" data-agent="${a}"
        aria-label="${NAME[a]}: ${esc(n.line)}">${av(a, on)}
      <span class="st"><b>${NAME[a]}</b><small>${esc(n.line)}</small></span></button>`;
  }).join(''));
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
function renderCrew() {
  if (!DATA.length) {
    setHTML($('#now'), 'No repos yet');
    setHTML($('#nowsub'), 'Press <b>Add repo</b>, or run <code>bash ~/agent-team/add-project.sh /path/to/repo</code>.');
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
  setHTML($('#crewagents'), AGENTS.map(a => {
    const n = agentNow(a), on = n.on.length > 0, s = n.last && n.last.s;
    const bad = s && (s.state === 'error' || s.state === 'nocommit');
    const pill = on ? ['ok', 'Working'] : bad ? ['bad', STATE[s.state]] : ['', s ? (STATE[s.state] || s.state) : 'Never run'];
    const task = on ? n.on.map(p => `${p.name}: ${p.agents[a].task || 'working'}`).join(' · ')
      : s ? (s.task || '—') : 'Has not run yet.';
    return `<div class="acard${on ? ' on' : ''}">
      <div class="acard-h">${av(a, on)}<b class="t-${a}">${NAME[a]}</b><span class="pill ${pill[0]}">${esc(pill[1])}</span></div>
      <p class="acard-task">${esc(task)}</p>
      <p class="acard-meta">${esc(modelName(a))}${n.last ? ` · last in ${esc(n.last.p)} ${esc(ago(n.last.s.updated))}` : ''}</p></div>`;
  }).join(''));
  const sum = f => DATA.reduce((n, p) => n + (f(p) || 0), 0);
  const fail = sum(p => (p.work || {}).failed);
  const tiles = [[DATA.length, DATA.length === 1 ? 'repo' : 'repos'], [sum(p => (p.work || {}).total), 'commits'],
    [sum(p => p.tasks.done), 'tasks done'], [sum(p => p.tasks.todo), 'waiting'],
    [sum(p => (p.graph || {}).facts), 'graph facts'], [fail, 'no-commit runs', fail ? 'bad' : '']];
  setHTML($('#stats'), tiles.map(([n, l, c]) => `<div class="stat ${c || ''}"><b>${n}</b><span>${l}</span></div>`).join(''));
  renderQueue(); renderFeed();
}
// All waiting / in-progress tasks, across projects.
function renderQueue() {
  const rows = [];
  DATA.forEach(p => (p.all_tasks || []).forEach(t => {
    if (t.state === ' ' || t.state === '~') rows.push({p: p.name, text: t.text, doing: t.state === '~'});
  }));
  rows.sort((a, b) => b.doing - a.doing);
  setHTML($('#tasklist'), rows.length ? rows.slice(0, 40).map(r => `<a class="qrow${r.doing ? ' doing' : ''}"
      href="#/p/${encodeURIComponent(r.p)}"><span class="sdot"></span><span class="qt">${esc(r.text)}</span>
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
      <div class="ft">${esc(r.t)}</div></div></div>`).join('')
    : '<p class="lempty">Nothing has happened yet.</p>');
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
    return `<li class="${cls}"><span class="m" aria-hidden="true"></span><span><span class="sr">${what}</span>${esc(x.text)}</span></li>`;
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
function openModal(id) {
  closeModal();
  const m = $('#' + id);
  m.hidden = false;
  const f = $('input,select,textarea', m) || $('.ibtn', m);
  if (f) f.focus();
}
function closeModal() { $$('.modal').forEach(m => { m.hidden = true; }); }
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
  setHTML(box, `<p class="hint">On Auto the assistant can search the web (${esc(ASSIST.search || 'Wikipedia')}), read pages,
      remember things and load skills. Code blocks get <b>Run</b>, sandboxed with no network.
      ${ASSIST.sandbox ? '' : '<span class="is-warn">Install bubblewrap to run code.</span>'}</p>
    <h4 class="as-h">Memory</h4>
    ${(ASSIST.memory || []).length ? `<ol class="mem">${ASSIST.memory.map((m, k) => `<li><span>${esc(m)}</span>
      <button class="ibtn xs" data-do="memForget" data-k="${k + 1}" aria-label="Forget this">${ic('x')}</button></li>`).join('')}</ol>`
      : '<p class="hint">Nothing yet. Tell the assistant "remember that…" or add a line here.</p>'}
    <div class="row"><input type="text" id="memadd" placeholder="I prefer Python and use Arch with kitty"><button data-do="memAdd">Remember</button></div>
    <h4 class="as-h">Skills <small>type / in the chat</small></h4>
    <div class="skills">${(ASSIST.skills || []).map(k => `<button class="skill" data-do="useSkill" data-skill="${esc(k.name)}">
      <b>/${esc(k.name)}</b><span>${esc(k.description)}</span></button>`).join('')}</div>`);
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
// "nvidia/nvidia/nemotron-…" reads badly; show the model, then where it runs.
const via = (prov, model) => `${model} via ${prov}`;
const viaRef = ref => { const i = (ref || '').indexOf('/'); return i < 0 ? ref : via(ref.slice(0, i), ref.slice(i + 1)); };

async function wsRefresh() {
  try {
    const j = await post({action: 'ws_state'});
    if (!j.ok) { toast(j.msg || 'The models did not load.', true); return; }
    WS.state = j;
    renderWsState();
  } catch (e) { toast('Models: ' + e, true); }
}
function renderWsState() {
  const s = WS.state;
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
  let mode = 'Auto', pill = 'Auto';
  if (WS.mode === 'image') {
    const e = engineById(IMG.engine);
    pill = `${e ? e.label : 'Auto'} · ${ASPECT_NAME[IMG.aspect] || IMG.aspect}`;
    setText($('#chatmode'), 'Image · ' + (e ? `${e.label}, ${e.note}` : 'best free engine, falls back on its own'));
    setText($('#cmodel'), pill);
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
      ? `Auto picks the best free model for the size. <b>${esc(WS.tier[0].toUpperCase() + WS.tier.slice(1))}</b> (${TIER_NOTE[WS.tier]}) is <b>${esc(via(v.provider, v.model))}</b> now.`
      : 'Nothing can answer at this size. Add a key or start Ollama.');
    mode = v.provider ? via(v.provider, v.model) : 'nothing free';
    pill = 'Auto · ' + WS.tier[0].toUpperCase() + WS.tier.slice(1);
  }
  setText($('#chatmode'), mode);
  setText($('#cmodel'), pill);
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
  row.q.pill.className = 'pill ' + pill[0];
  setText(row.q.pill, pill[1]);
  let html = '';
  if (t) {
    html = `<div>${t.ok ? 'Tested' : 'Failed'} ${esc(t.at || '')}: ${esc(t.msg)}</div>`;
    if (t.tiers && Object.keys(t.tiers).length) {
      html += '<div class="tt">' + ['small', 'big', 'vision'].map(x => `${x}: ${esc(t.tiers[x] || 'none')}`).join(', ') + '</div>';
    }
  }
  row.q.res.className = 'tres' + (t && !t.ok ? ' bad' : '');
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
// Chat or Image: what the composer makes.
function setMode(mode) {
  WS.mode = mode === 'image' ? 'image' : 'chat';
  STORE.set('agx.mode', WS.mode);
  $$('#cmodeseg button').forEach(b => b.setAttribute('aria-checked', String(b.dataset.mode === WS.mode)));
  const img = WS.mode === 'image';
  $('#composer').classList.toggle('imgmode', img);
  $('#cmode').setAttribute('aria-controls', img ? 'imgmenu' : 'modemenu');
  $('#cattach').dataset.tip = img ? 'Remix a picture' : 'Attach an image';
  renderChatProject();               // the placeholder and greeting, for this mode and project
  setText($('#dockhint'), img ? 'Enter draws · pick the engine and shape from the menu'
    : 'Enter sends · Shift+Enter for a new line · /img draws · Esc stops');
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
      out += `<div class="artifact" data-code="${b64}" data-run="${runnable ? 1 : 0}" data-lang="${esc(exec || lang)}">
        <div class="art-bar"><span class="art-lang">${esc(label)}</span>
          ${runnable && b64 ? '<button class="art-btn" data-do="artRun">Preview</button>' : ''}
          ${exec && b64 ? `<button class="art-btn run" data-do="artExec" title="Run in the sandbox: no network, 20 s">${ic('play')}Run</button>` : ''}
          ${lang === 'mermaid' ? '<button class="art-btn" data-do="artToggle">Code</button>' : ''}
          <button class="art-btn" data-do="artCopy">${ic('copy')}Copy</button></div>
        <div class="art-view"><pre><code>${esc(code)}</code></pre></div></div>`;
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
    ${by}${pic}${enh}${acts}</div></div>`;
}
// The line a reply shows before its first word: a morphing X, a verb with a
// light running through it, the model once known, and the seconds so far.
function thinkHTML(m) {
  return `<div class="think"><span class="xspin" aria-hidden="true"></span><span class="shim" data-verb>${esc(VERB[0])}…</span>
    <small>${m.model ? esc(viaRef(m.model)) + ' · ' : ''}<span data-t0="${m.t0 || Date.now()}">0</span>s · Esc to stop</small></div>`;
}
const TOOL_ICON = {web_search: 'search', read_url: 'ext', browser: 'globe', remember: 'ai', use_skill: 'file', run_code: 'play'};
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
  if (t.name === 'remember') return 'Remembering…';
  if (t.name === 'use_skill') return `Loading the ${a.name || ''} skill…`;
  return t.name + '…';
}
function toolsHTML(m) {
  const tools = m.tools || [], srcs = [], seen = new Set();
  tools.forEach(t => (t.sources || []).forEach(x => { if (x.url && !seen.has(x.url)) { seen.add(x.url); srcs.push(x); } }));
  const host = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u; } };
  const shots = tools.filter(t => t.media);
  return `<div class="tools">${tools.map(t => `<span class="tchip${t.running ? ' run' : ''}${t.err ? ' bad' : ''}">
      ${ic(TOOL_ICON[t.name] || 'ai')}<span>${esc(t.label)}</span></span>`).join('')}</div>`
    + (shots.length ? `<div class="tshots">${shots.slice(-4).map(t => `<a href="${esc(t.media)}" target="_blank" rel="noopener"
      title="${esc(t.label)}"><img src="${esc(t.media)}" alt="${esc(t.label)}" loading="lazy"></a>`).join('')}</div>` : '')
    + (srcs.length && !m.streaming ? `<div class="srcs"><span>Sources</span>${srcs.slice(0, 6).map(x =>
      `<a href="${esc(x.url)}" target="_blank" rel="noopener" title="${esc(x.title)}">${esc(host(x.url))}</a>`).join('')}</div>` : '');
}
// A browser step waiting for the user: Yes / Always (this site, this chat) / No.
const ANSWERED = {y: 'Allowed', a: 'Allowed on this site for this chat', n: 'Not allowed', none: 'No answer'};
function asksHTML(m) {
  return (m.asks || []).map(a => `<div class="askcard${a.answer ? ' done' : ''}" data-aid="${esc(a.aid)}">
    <div class="ask-q">${ic('globe')}<span>${esc(a.question)}</span></div>
    ${a.said ? `<div class="ask-said">“${esc(a.said)}”${a.submit ? ' ⏎' : ''}</div>` : ''}
    ${a.answer ? `<div class="ask-ans ${a.answer === 'n' || a.answer === 'none' ? 'no' : 'yes'}">${ic(a.answer === 'n' || a.answer === 'none' ? 'x' : 'check')}${esc(ANSWERED[a.answer] || a.answer)}</div>`
      : `<div class="ask-row"><button class="btn sm primary" data-do="wsAnswer" data-aid="${esc(a.aid)}" data-ans="y">${ic('check')}Yes</button>
      <button class="btn sm" data-do="wsAnswer" data-aid="${esc(a.aid)}" data-ans="a">${a.label ? 'Always for ' + esc(a.label) : 'Always on ' + esc(a.site || 'this site')}</button>
      <button class="btn sm ghost" data-do="wsAnswer" data-aid="${esc(a.aid)}" data-ans="n">${ic('x')}No</button></div>`}
  </div>`).join('');
}
const lastOf = role => { for (let k = WS.log.length - 1; k >= 0; k--) if (WS.log[k].role === role) return k; return -1; };
function msgHTML(m, i) {
  if (m.role === 'assistant' && m.kind === 'gen') return genHTML(m, i);
  if (m.role === 'user') {
    const edit = m.kind === 'text' && i === lastOf('user') && !WS.busy
      ? `<div class="wacts you-acts"><button data-do="editMsg" data-i="${i}">${ic('pen')}Edit</button></div>` : '';
    return `${edit ? '<div class="youwrap">' : ''}<div class="wmsg you${m.kind === 'gen' ? ' gen' : ''}" data-i="${i}">${m.kind === 'gen' ? `<span class="ytag">${ic(m.image ? 'wand' : 'image')}${m.image ? 'Remix' : 'Image'}</span>` : m.skill ? `<span class="ytag">${ic('file')}${esc(m.skill)} skill</span>` : ''}${m.content ? `<div class="body">${esc(m.content)}</div>` : ''}
      ${m.image ? `<img src="${esc(m.image)}" alt="Attached image">` : m.imgGone ? '<p class="note">An image was attached (not kept in history).</p>' : ''}</div>${edit ? edit + '</div>' : ''}`;
  }
  const ext = m.image ? (m.image.match(/^data:image\/(\w+)/) || [, 'png'])[1].replace('jpeg', 'jpg') : '';
  const body = m.streaming && !m.content ? thinkHTML(m)
    : m.err ? esc(m.content) : m.content ? mdLite(m.content) + (m.streaming ? '<span class="caret"></span>' : '') : '';
  const last = i === lastOf('assistant');
  const meta = [m.model ? esc(viaRef(m.model)) : '', m.tier ? esc(m.tier) : '', m.secs ? m.secs + ' s' : ''].filter(Boolean).join(' · ');
  return `<div class="wmsg ai${m.err ? ' err' : ''}" data-i="${i}"><span class="av agx${m.streaming ? ' busy' : ''}" aria-hidden="true">${ic('ai')}</span><div>
    <div class="by">${m.err ? 'Error' : 'AGX'}${meta && !(m.streaming && !m.content) ? `<small>${meta}</small>` : ''}</div>
    ${m.tools && m.tools.length ? toolsHTML(m) : ''}${m.asks && m.asks.length ? asksHTML(m) : ''}
    ${body ? `<div class="body${m.streaming && !m.content ? ' thinking' : ''}">${body}</div>` : ''}
    ${m.stopped ? '<p class="note">Stopped.</p>' : ''}
    ${m.image ? `<img src="${esc(m.image)}" alt="Made image">` : m.imgGone ? '<p class="note">The image was not kept in history.</p>' : ''}
    ${!m.streaming && !m.pending ? `<div class="wacts">
      ${m.content && !m.err ? `<button data-do="copyMsg" data-i="${i}">${ic('copy')}Copy</button>` : ''}
      ${last && !WS.busy ? `<button data-do="retryMsg" data-i="${i}">${ic('cycle')}Retry</button>` : ''}
      ${m.kind === 'gen' && m.image ? `<a class="btn art-btn" href="${esc(m.image)}" download="agx-image.${ext}">Save image</a>` : ''}</div>` : ''}
  </div></div>`;
}
function renderWsLog() {
  const el = $('#wslog'), seen = WS.rendered || 0;
  $('#chat').classList.toggle('is-empty', WS.log.length === 0);
  el.innerHTML = WS.log.map(msgHTML).join('');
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
function syncToBottom() {
  const s = $('#chatscroll'), far = s.scrollHeight - s.scrollTop - s.clientHeight > 160;
  $('#tobottom').hidden = !(far && WS.log.length);
}
// A rough token estimate (~4 chars/token) of what the next send would carry.
function renderTok() {
  const chars = WS.log.filter(m => m.content && !m.err).slice(-15)
    .reduce((n, m) => n + m.content.length, 0) + $('#wsq').value.length;
  setText($('#tokline'), chars ? `~${Math.ceil(chars / 4)} tokens` : '');
}
// Chats are saved on the AGX machine (state/chats), shared with the agx
// terminal client; this browser keeps a copy for speed.
let CHATS_LOADED = false;
async function loadChats() {
  try {
    const j = await post({action: 'chat_list'});
    if (!j.ok) return;
    const server = j.chats || [], ids = new Set(server.map(c => c.id));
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
function saveChat() {
  const kept = u => typeof u === 'string' && u.startsWith('/media/');
  const log = WS.log.filter(m => !m.streaming && !m.pending).map(m => ({role: m.role, content: m.content, model: m.model,
    tier: m.tier, kind: m.kind, err: m.err, prompt: m.prompt, aspect: m.aspect, meta: m.meta, skill: m.skill,
    tools: m.tools && m.tools.map(t => ({name: t.name, label: t.label, err: t.err, sources: t.sources})),
    image: kept(m.image) ? m.image : undefined, imgGone: !!((m.image && !kept(m.image)) || m.imgGone)}));
  if (!log.length) return;
  if (!WS.id) {
    WS.id = Date.now().toString(36);
    if (VIEW === 'chat') history.replaceState(null, '', '#/c/' + WS.id);
  }
  let c = CHATS.find(x => x.id === WS.id);
  if (!c) {
    const first = log.find(m => m.role === 'user');
    c = {id: WS.id, title: short((first && first.content) || 'Image chat', 60)};
    CHATS.unshift(c);
  }
  c.log = log; c.at = Date.now();
  if (WS.project) c.project = WS.project;
  CHATS.sort((a, b) => b.at - a.at);
  STORE.set('agx.chats', CHATS.slice(0, 40));
  post({action: 'chat_save', chat: {id: c.id, title: c.title, at: c.at, log, source: c.source || 'web',
    project: c.project || undefined}}).catch(() => {});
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
  WS.id = id;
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
function renderSideChats() {
  let group = '';
  setHTML($('#sidechats'), CHATS.length ? CHATS.slice(0, 30).map(c => {
    const g = dayLabel(c.at || Date.now()), head = g !== group ? `<p class="side-day">${g}</p>` : '';
    group = g;
    return head + `<div class="chatrow">
      <a class="srow${VIEW === 'chat' && WS.id === c.id ? ' on' : ''}" href="#/c/${encodeURIComponent(c.id)}" title="${esc(c.title)}">
        ${c.project ? `<span class="chat-ic" title="In ${esc(projName(c.project))}">${ic('folder')}</span>` : c.source === 'cli' ? `<span class="chat-ic" title="From the terminal">${ic('term')}</span>` : c.source === 'telegram' ? `<span class="chat-ic" title="From Telegram">${ic('send')}</span>` : (c.log || []).some(m => m.kind === 'gen') ? `<span class="chat-ic">${ic('image')}</span>` : ''}<span class="nm">${esc(c.title)}</span></a>
      <button class="ibtn x" data-do="delChat" data-id="${esc(c.id)}" aria-label="Delete chat ${esc(c.title)}">${ic('x')}</button></div>`;
  }).join('') : '<p class="side-empty">Your chats show up here.</p>');
}
function newChat() {
  if (WS.busy) { toast('Wait for the reply first.', true); return; }
  WS.log = []; WS.id = null; WS.rendered = 0; WS.project = null; WS.sites = [];
  renderWsLog(); renderChatProject();
  go('#/');
  $('#wsq').focus();
}
// A new chat inside a project, optionally sending its first question.
function startProjectChat(slug, text) {
  if (WS.busy) { toast('Wait for the reply first.', true); return; }
  WS.log = []; WS.id = null; WS.rendered = 0; WS.project = slug;
  renderWsLog(); renderChatProject(); setMode('chat');
  go('#/');
  const t = $('#wsq');
  if (text) { t.value = text; grow(t); syncSend(); $('#pjq').value = ''; grow($('#pjq')); wsSend(); } else t.focus();
}
function stopGen() {
  if (WS.ctrl) { WS.ctrl.abort(); WS.stopped = true; }
}
async function wsSend() {
  if (WS.busy && WS.ctrl) { stopGen(); return; }
  if (WS.busy) { toast('Wait for the reply first.', true); return; }
  const ta = $('#wsq'), text = ta.value.trim(), image = WS.image && WS.image.url;
  if (!text && !image) { ta.focus(); return; }
  const cmd = text.match(/^\/(img|image|imagine|draw)\b\s*([\s\S]*)$/i);
  if (WS.mode === 'image' || cmd) { imgSend(cmd ? cmd[2].trim() : text); return; }
  let ask = text, skill = '';
  const sm = text.match(/^\/([\w-]+)\s+([\s\S]+)$/);
  if (sm && (ASSIST.skills || []).some(x => x.name === sm[1])) { skill = sm[1]; ask = sm[2].trim(); }
  closeMenu(); closeSlash();
  const history = WS.log.filter(m => !m.err && !m.pending && m.kind === 'text' && m.content)
    .slice(-14).map(m => ({role: m.role, content: m.content}));
  const pending = {role: 'assistant', content: '', kind: 'text', streaming: true, t0: Date.now()};
  WS.log.push({role: 'user', content: ask, image, kind: 'text', skill: skill || undefined}, pending);
  const at = WS.log.length - 1;
  ta.value = '';
  grow(ta);
  unattach();
  WS.stick = true;
  renderWsLog();
  WS.busy = true; WS.stopped = false;
  WS.ctrl = new AbortController();
  syncSend();
  const msgs = history.concat([{role: 'user', content: ask}]);
  // Stream one attempt; return true if any text arrived. A model that answers
  // nothing or a dropped connection is not a dead end — we fall back to Auto.
  const once = async body => {
    pending.content = ''; pending.model = null; pending.err = false;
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
          if (j.model) { pending.model = j.model; renderWsMsg(at); }
          else if (j.delta) { pending.content += j.delta; got = true; paint(at); }
          else if (j.tool) {
            (pending.tools = pending.tools || []).push({name: j.tool.name, label: toolLabel(j.tool), running: true});
            renderWsMsg(at);
          } else if (j.tool_done) {
            const t = (pending.tools || []).find(x => x.running && x.name === j.tool_done.name);
            if (t) Object.assign(t, {running: false, label: j.tool_done.summary, err: !!j.tool_done.error,
              sources: j.tool_done.sources, media: j.tool_done.media});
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
    } catch (e) { /* network drop — handled by the retry below */ }
    return got;
  };
  const project = WS.project || undefined;
  let got = await once({tier: WS.tier, task: WS.task, model: WS.model, image, messages: msgs, skill, tools: WS.tools, project,
    sites: WS.sites});
  if (!got && !WS.stopped) {             // empty, errored or dropped: retry once on Auto
    renderWsMsg(at);
    got = await once({tier: image ? 'vision' : 'big', task: '', model: '', image, messages: msgs, project});
  }
  if (WS.stopped) {
    pending.stopped = true;
    if (!got) pending.content = '';
  } else if (!got) {
    pending.content = 'No model could answer just now. Give it another go, or switch models under Models & keys.';
    pending.err = true;
  }
  pending.streaming = false;
  pending.secs = ((Date.now() - pending.t0) / 1000).toFixed(1);
  if (paint.q) { cancelAnimationFrame(paint.q); paint.q = 0; }   // a late repaint would undo the final one
  WS.busy = false; WS.ctrl = null;
  syncSend();
  renderWsLog();
  saveChat();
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
      <p>Switch the composer to Image, or run <code>agx img "a lighthouse at dawn"</code> in a terminal.</p>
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
  const tok = TOKEN, masked = tok.slice(0, 4) + '•'.repeat(18) + tok.slice(-4);
  const hdr = '-H "Authorization: Bearer $(cat ~/agent-team/state/token)"';
  const ex = {
    curl: ['bash', `# chat, streamed, best free model with fallback
curl ${base}/chat/completions ${hdr} \\
  -H "Content-Type: application/json" \\
  -d '{"model":"agx/auto","stream":true,"messages":[{"role":"user","content":"Explain DNS in 3 lines"}]}'

# an image, saved and returned as a link
curl ${base}/images/generations ${hdr} \\
  -H "Content-Type: application/json" \\
  -d '{"prompt":"a red fox in snow, golden hour","aspect":"16:9","response_format":"url"}'`],
    python: ['python', `from openai import OpenAI   # pip install openai

agx = OpenAI(base_url="${base}",
             api_key=open("/home/nithin/agent-team/state/token").read().strip())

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
        "apiKey": "{file:~/agent-team/state/token}"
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
      falling back when one is busy. Images and vision work through the same key.</p></div>
    <section class="api-card conn">
      <div class="kvrow"><span>Base URL</span><code id="apibase">${esc(base)}</code>
        <button class="art-btn" data-do="copyText" data-copy="${esc(base)}">${ic('copy')}Copy</button></div>
      <div class="kvrow"><span>API key</span><code id="apitok" data-shown="0">${esc(masked)}</code>
        <button class="art-btn" data-do="showToken">${ic('eye')}Show</button>
        <button class="art-btn" data-do="copyText" data-copy="${esc(tok)}">${ic('copy')}Copy</button></div>
      <p class="hint">The same token the dashboard uses (<code>~/agent-team/state/token</code>). Anyone with it can use your
        models and keys, so keep it private. Remote use goes over your tailnet (<code>bash tailnet.sh on</code>).</p>
    </section>
    <section class="api-card">
      <div class="seg tabs" role="tablist">${tabs.map(([k, l]) => `<button role="tab" aria-selected="${API_TAB.cur === k}" aria-checked="${API_TAB.cur === k}" data-do="apiTab" data-tab="${k}">${l}</button>`).join('')}</div>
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
  const b = $('#composer .c-send'), stop = !!(WS.busy && WS.ctrl);
  b.disabled = !stop && (WS.busy || !($('#wsq').value.trim() || WS.image));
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
  const open = $$('#modemenu,#imgmenu').filter(m => !m.hidden);
  if (!open.length) return;
  open.forEach(m => { m.hidden = true; });
  $('#cmode').setAttribute('aria-expanded', 'false');
}
function toggleKeys() {
  const open = $('#keyspanel').hidden;
  $('#keyspanel').hidden = !open;
  $('#keysscrim').hidden = !open;
  closeMenu();
  if (open) { wsRefresh(); loadAssistant(); }
}
function grow(t) { if (!t || t.tagName !== 'TEXTAREA') return; t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; }

// ---------------------------------------------------------------- times
// Epoch seconds (routines) or milliseconds (projects) -> "in 3 h" / "5 min ago".
const asMs = t => (t < 1e12 ? t * 1000 : t);
function rel(t) {
  if (!t) return '';
  const d = asMs(t) - Date.now(), m = Math.round(Math.abs(d) / 60000);
  if (m < 1) return d > 0 ? 'in a moment' : 'just now';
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
  setHTML($('#pjfiles'), d.files.length ? `<ul class="flist">${d.files.map(f => `<li><button class="lrow" data-do="projFile" data-path="${esc(f.path)}">
      <span class="lr-ic">${ic('file')}</span><span class="lr-main"><b>${esc(f.path)}</b></span><small class="lr-at">${kb(f.size)}</small></button></li>`).join('')}</ul>`
    : '<p class="empty">No files yet. The assistant writes here when you ask it to in the terminal.</p>');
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
  setText($('#greeth'), p ? projName(p) : h < 5 ? 'Up late' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening');
  if (WS.mode === 'image') {
    $('#wsq').placeholder = WS.image ? 'What should change in this picture?' : 'Describe an image…';
    setText($('#greetp'), 'Describe a picture and AGX draws it with the best free engine. Attach one to remix it.');
    return;
  }
  $('#wsq').placeholder = p ? `Ask inside ${projName(p)}…` : 'Message AGX…';
  setText($('#greetp'), !p ? 'Your own free models, picked for the job. Choose what you\'re working on below.'
    : info && info.goal ? info.goal : 'Ask anything. AGX reads this project\'s goal, notes and files, and keeps notes as it goes.');
}

// ---------------------------------------------------------------- routines
const RT = {list: null, projects: [], edit: null, rep: null};
async function loadRoutines() {
  const j = await post({action: 'ws_routines'}).catch(() => null);
  if (!j || !j.ok) return;
  RT.list = j.routines; RT.projects = j.projects;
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
    ? `${on.length} on${list.length - on.length ? ` · ${list.length - on.length} paused` : ''} · ${plural(runs, 'run')} so far · they start while the dashboard service is running, and once on start-up for a run that was missed.`
    : 'A routine is a prompt and a schedule in plain words: every day at 8am, weekdays at 9:30, every 2 hours. Same as agx routine add in the terminal.');
  if (!list.length) {
    setHTML($('#rtlist'), `<div class="rt-empty">
      <p>Try one of these:</p>
      <div class="rt-ideas">${RT_IDEAS.map((x, k) => `<button class="rt-idea" data-do="rtIdea" data-k="${k}">
        <b>${esc(x.name)}</b><small>${esc(x.when)}</small><span>${esc(x.prompt)}</span></button>`).join('')}</div></div>`);
    return;
  }
  setHTML($('#rtlist'), list.map(r => `<article class="rcard${r.enabled ? '' : ' off'}${r.running ? ' running' : ''}" data-slug="${esc(r.slug)}">
      <button class="switch" role="switch" aria-checked="${r.enabled}" data-do="rtToggle" aria-label="${r.enabled ? 'Pause' : 'Turn on'} ${esc(r.name)}"><i></i></button>
      <div class="rc-main">
        <div class="rc-top"><h3>${esc(r.name)}</h3>
          <span class="rc-when">${ic('clock')}${esc(r.schedule)}</span>
          ${r.project ? `<a class="projtag" href="#/project/${encodeURIComponent(r.project)}">${ic('folder')}${esc(projName(r.project))}</a>` : ''}</div>
        <p class="rc-prompt">${esc(r.prompt)}</p>
        <p class="rc-meta">
          ${r.running ? '<span class="pill ok">Running now</span>'
            : due(r) ? '<span title="It starts within a minute while the dashboard service runs">Due now</span>'
            : r.enabled && r.next_run ? `<span>Next <b>${esc(stamp(r.next_run))}</b> · ${esc(rel(r.next_run))}</span>`
            : r.manual ? '<span>Runs when you press Run now</span>' : '<span>Paused</span>'}
          ${r.last_run ? `<span class="sep">Last ${rtPill(r.last_status)} ${esc(rel(r.last_run))}</span>` : '<span class="sep">Not run yet</span>'}
          ${r.runs ? `<span class="sep">${plural(r.runs, 'run')}</span>` : ''}</p>
      </div>
      <div class="rc-acts">
        <button class="btn sm" data-do="rtRun" ${r.running ? 'disabled' : ''}>${r.running ? '<span class="xspin"></span>Running' : ic('play') + 'Run now'}</button>
        <button class="btn sm" data-do="rtReports" ${r.runs ? '' : 'disabled'}>${ic('doc')}Reports</button>
        <button class="ibtn" data-do="rtEdit" aria-label="Edit ${esc(r.name)}" data-tip="Edit">${ic('pen')}</button>
        <button class="ibtn" data-do="rtDelete" aria-label="Delete ${esc(r.name)}" data-tip="Delete">${ic('trash')}</button>
      </div></article>`).join(''));
}
const RT_IDEAS = [
  {name: 'Morning brief', when: 'every day at 8am', prompt: 'Search the news for what happened overnight in AI and tech. Summarise the five biggest stories with links.'},
  {name: 'Paper watch', when: 'weekdays at 9:30', prompt: 'Find new arXiv papers on a topic I care about from the last day and summarise the three best, with links.'},
  {name: 'Weekend plan', when: 'every friday at 18:00', prompt: 'Check the weather for my city this weekend and suggest a plan for Saturday and Sunday.'},
];
const RT_EG = ['every day at 8am', 'weekdays at 9:30', 'every monday at 18:00', 'every 2 hours', 'manual'];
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
    const j = await post({action: 'ws_routine_parse', schedule: v}).catch(() => null);
    if (!j || $('#rtwhen').value.trim() !== v) return;
    out.className = 'rt-when ' + (j.ok ? 'ok' : 'bad');
    setHTML(out, j.ok ? `${ic('check')}<span><b>${esc(j.schedule)}</b>${j.next_run ? ` · first run ${esc(stamp(j.next_run))}` : ' · only when you press Run now'}</span>`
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
function kItems() {
  const out = [
    {k: 'New chat', sub: 'start fresh', icon: 'pen', go: () => newChat()},
    {k: 'Chat', sub: 'page', icon: 'chat', hash: '#/'},
    {k: 'Projects', sub: 'page', icon: 'folder', hash: '#/projects'},
    {k: 'Routines', sub: 'page', icon: 'repeat', hash: '#/routines'},
    {k: 'Images', sub: 'page', icon: 'image', hash: '#/images'},
    {k: 'Crew', sub: 'page', icon: 'pulse', hash: '#/crew'},
    {k: 'API & terminal', sub: 'page', icon: 'code', hash: '#/api'},
    {k: 'New project', sub: 'action', icon: 'plus', go: () => DO.newProject()},
    {k: 'New routine', sub: 'action', icon: 'plus', go: () => { go('#/routines'); rtOpen(null); }},
    {k: 'Models & keys', sub: 'panel', icon: 'key', go: () => toggleKeys()},
  ];
  (PJ.list || []).forEach(p => out.push({k: p.name, sub: 'project', icon: 'folder', hash: '#/project/' + encodeURIComponent(p.slug)}));
  (RT.list || []).forEach(r => out.push({k: r.name, sub: 'routine · ' + r.schedule, icon: 'repeat', hash: '#/routines'}));
  DATA.forEach(p => out.push({k: p.name, sub: 'crew repo', icon: 'branch', hash: '#/p/' + encodeURIComponent(p.name)}));
  CHATS.slice(0, 60).forEach(c => out.push({k: c.title || 'Untitled chat', sub: 'chat' + (c.project ? ' · ' + projName(c.project) : ''),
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
  K.items = all.slice(0, 40).map(x => x[0]);
  K.at = Math.min(K.at, Math.max(0, K.items.length - 1));
  if (q !== K.q) { K.at = 0; K.q = q; }
  setHTML($('#klist'), K.items.length ? K.items.map((x, i) => `<button class="k-item${i === K.at ? ' on' : ''}" role="option"
      aria-selected="${i === K.at}" data-do="kPick" data-i="${i}">${ic(x.icon)}<b>${esc(x.k)}</b><small>${esc(x.sub)}</small></button>`).join('')
    : '<p class="k-none">Nothing matches.</p>');
  const on = $('#klist .k-item.on'); if (on) on.scrollIntoView({block: 'nearest'});
}
function kPick(i) {
  const x = K.items[i];
  if (!x) return;
  closeModal();
  if (x.hash) go(x.hash); else x.go();
}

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
        : c.text ? mdLite(c.text) + (c.done ? '' : '<span class="caret"></span>') : '<span class="dots"><i></i><i></i><i></i></span>'}</div>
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
      <p>In <code>agx</code>, type <code>/rc</code> (or start it with <code>agx rc</code>). Then follow it here or in
      Telegram: you see each step, answer its questions with a tap, and send it your next message.</p>
      <p class="note">On your phone, open this page over your tailnet (<code>tailnet.sh link</code>), or pair the Telegram bot.</p></div>`;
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

const DO = {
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
  goAgent(btn) {
    const n = agentNow(btn.dataset.agent);
    go(n.on.length === 1 ? '#/p/' + encodeURIComponent(n.on[0].name) : '#/crew');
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
  delChat(btn) {
    const id = btn.dataset.id;
    post({action: 'chat_delete', id}).catch(() => {});
    CHATS = CHATS.filter(c => c.id !== id);
    STORE.set('agx.chats', CHATS);
    if (WS.id === id) newChat(); else renderSideChats();
  },
  async copyMsg(btn) {
    const m = WS.log[+btn.dataset.i];
    try { await navigator.clipboard.writeText(m.content); toast('Copied'); }
    catch (e) { toast('Copy failed — select and copy manually', true); }
  },
  artRun(btn) {
    const art = btn.closest('.artifact'), view = $('.art-view', art);
    let code = ''; try { code = decodeURIComponent(escape(atob(art.dataset.code || ''))); } catch (e) { /* bad base64 */ }
    if (art.classList.contains('previewing')) {
      view.innerHTML = `<pre><code>${esc(code)}</code></pre>`;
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
    const t = $('#wsq'); t.value = u.content || '';
    if (typeof u.image === 'string' && u.image.startsWith('/media/')) attachURL(u.image, 'The picture');
    if (WS.mode === 'image') setMode('chat');
    wsSend();
  },
  editMsg(btn) {
    const i = +btn.dataset.i, u = WS.log[i];
    if (WS.busy || !u) return;
    WS.log = WS.log.slice(0, i);
    WS.rendered = WS.log.length;
    renderWsLog(); saveChat();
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
    c.textContent = on ? TOKEN : TOKEN.slice(0, 4) + '•'.repeat(18) + TOKEN.slice(-4);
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
  // routines
  rtNew() { rtOpen(null); },
  rtNewForProject() { rtOpen(null, {project: PJ.cur}); },
  rtIdea(btn) { rtOpen(null, RT_IDEAS[+btn.dataset.k]); },
  rtEg(btn) { $('#rtwhen').value = btn.textContent; rtParse(); $('#rtwhen').focus(); },
  rtEdit(btn) { rtOpen((RT.list || []).find(r => r.slug === btn.closest('[data-slug]').dataset.slug)); },
  async rtSave() {
    const btn = $('#rtsave');
    const body = {action: 'ws_routine_save', name: $('#rtname').value.trim(), schedule: $('#rtwhen').value.trim(),
      prompt: $('#rtprompt').value.trim(), project: $('#rtproj').value};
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
  if (!e.target.closest('#modemenu,#imgmenu,#cmode')) closeMenu();
  if (!t || t.disabled) return;
  const holder = t.closest('[data-p]');
  const p = holder ? holder.dataset.p : null;
  if (t.dataset.file) { openFile(t.dataset.file, t.dataset.label); return; }
  if (t.dataset.act) { runAct(t.dataset.act, p); return; }
  if (DO[t.dataset.do]) DO[t.dataset.do](t, p, e);
});
$$('.modal').forEach(m => m.addEventListener('click', e => { if (e.target === m) closeModal(); }));
document.addEventListener('keydown', e => {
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
  if (e.key === 'Escape' && WS.ctrl) { e.preventDefault(); stopGen(); return; }
  const typing = e.target.closest && e.target.closest('input,textarea,select,[contenteditable]');
  if (e.key === '/' && !typing && VIEW === 'chat' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); $('#wsq').focus(); return; }
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === 'O' || e.key === 'o')) { e.preventDefault(); newChat(); return; }
  if (e.key === 'Escape') {
    if (!$('#modemenu').hidden || !$('#imgmenu').hidden) { closeMenu(); $('#cmode').focus(); return; }
    if ($$('.modal').some(m => !m.hidden)) { closeModal(); return; }
    if (!$('#keyspanel').hidden) { toggleKeys(); return; }
    if (!WIDE.matches && sideIsOpen()) setSide(false);
    return;
  }
  const t = e.target, holder = t.closest && t.closest('[data-p]');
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
$('#wsfile').addEventListener('change', e => { attachFile(e.target.files[0]); e.target.value = ''; });
$('#wsq').addEventListener('paste', e => {
  const f = [...((e.clipboardData || {}).files || [])].find(x => x.type.startsWith('image/'));
  if (f) { e.preventDefault(); attachFile(f); }
});
addEventListener('hashchange', route);
$('#rcq').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); rcSend(); } });
$('#rcq').addEventListener('input', e => grow(e.target));
WIDE.addEventListener('change', () => { document.body.classList.remove('side-open'); $('#sidescrim').hidden = true; });
// Coming back to a tab left open for a while: the models may have changed.
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && VIEW === 'chat') wsRefresh();
});

// ---------------------------------------------------------------- refresh
async function tick() {
  if (TICKING) return;
  TICKING = true;
  try {
    const r = await fetch('/api');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const raw = await r.json();
    DATA = raw.projects || []; MODELS = raw.models || {}; SET = raw.settings || {};
    LOADED = true;
    renderSideAgents(); renderSideProjects(); renderBadge(); renderCrew(); renderModels();
    if (VIEW === 'proj') renderDetail();
    tick.n = (tick.n || 0) + 1;
    if (VIEW === 'routines' || tick.n % 8 === 0) loadRoutines();
    if (VIEW === 'project' && PJ.cur && tick.n % 2 === 0) loadProject(PJ.cur, true);
    if (VIEW !== 'remote' && tick.n % 3 === 0) rcList();
    if (VIEW === 'remote' && tick.n % 2 === 0) { const had = RCS.list.length; rcList().then(l => { if (l.length !== had) rcLoad(); }); }
    $('#live').className = 'live on';
    bootDone();
    setText($('#sub'), 'Live · ' + new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}));
  } catch (e) {
    $('#live').className = 'live off';
    setText($('#sub'), 'Lost the dashboard. Retrying…');
  } finally { TICKING = false; }
}
const BOOT_T0 = Date.now();
function bootDone() {
  const b = $('#boot');
  if (!b || b.classList.contains('out')) return;
  setTimeout(() => { b.classList.add('out'); setTimeout(() => b.remove(), 600); },
    Math.max(0, 1100 - (Date.now() - BOOT_T0)));
}
setTimeout(bootDone, 4500);               // never hold the page hostage
(function start() {
  renderChatProject();
  if (STORE.get('agx.sideClosed', false)) document.body.classList.add('side-closed');
  if (location.hash === '#/workspace') history.replaceState(null, '', '#/');   // the old Workspace address
  renderSideChats();
  setMode(WS.mode);
  route();
  tick();
  loadChats();
  loadAssistant();
  loadProjects();
  loadRoutines();
  $('#toolsw').setAttribute('aria-checked', String(WS.tools));
  setInterval(tick, 4000);
})();
