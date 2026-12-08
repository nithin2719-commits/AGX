// AGX Browser Control — Manifest V3 service worker
// Polls AGX dashboard (/ext/next) and drives the user's active Chrome tab with
// visual cursor + numbered [ref] badges + safety checks + minimize/maximize sync.

let connected = false;
let timer = null;
let pollBusy = false;
let pollStartedAt = 0;
let waitAbort = null;
let kickPending = false;
const sessionTabs = new Set();
const winStates = new Map();

function withTimeout(promise, ms, fallback = null) {
  return Promise.race([
    Promise.resolve(promise),
    new Promise(resolve => setTimeout(() => resolve(fallback), ms)),
  ]);
}

async function getCfg() {
  const d = await chrome.storage.local.get(['url', 'token', 'enabled', 'autoMode']);
  return {
    url: (d.url || 'http://127.0.0.1:8765').replace(/\/+$/, ''),
    token: (d.token || '').trim(),
    enabled: d.enabled !== false,
    autoMode: d.autoMode !== false,
  };
}

async function loadSessionTabs() {
  try {
    if (!chrome.storage || !chrome.storage.session) return;
    const d = await chrome.storage.session.get(['agxSessionTabs']);
    for (const id of d.agxSessionTabs || []) sessionTabs.add(id);
  } catch {}
}

async function saveSessionTabs() {
  try {
    if (!chrome.storage || !chrome.storage.session) return;
    await chrome.storage.session.set({agxSessionTabs: [...sessionTabs]});
  } catch {}
}

function updateBadge(ok, cfg) {
  try {
    if (!chrome.action || !chrome.action.setBadgeText) return;
    if (!cfg || !cfg.enabled) {
      chrome.action.setBadgeText({text: ''}).catch(() => {});
      return;
    }
    if (!ok) {
      chrome.action.setBadgeText({text: '...'}).catch(() => {});
      chrome.action.setBadgeBackgroundColor({color: '#475569'}).catch(() => {});
      return;
    }
    chrome.action.setBadgeText({text: cfg.autoMode ? 'AUTO' : 'ON'}).catch(() => {});
    chrome.action.setBadgeBackgroundColor({color: cfg.autoMode ? '#2563eb' : '#0284c7'}).catch(() => {});
  } catch {}
}

function recordWinState(w) {
  if (w && w.id != null && w.state && w.state !== 'minimized') {
    winStates.set(w.id, w.state);
  }
}

async function activeTab() {
  const pickTab = w => (w && w.tabs && (w.tabs.find(t => t.active) || w.tabs[0])) || null;
  try {
    const wins = await chrome.windows.getAll({populate: true, windowTypes: ['normal']});
    for (const w of wins) recordWinState(w);
    const focused = wins.find(w => w.focused && w.state !== 'minimized');
    if (focused && pickTab(focused)) return pickTab(focused);
    const last = await chrome.windows.getLastFocused({populate: true, windowTypes: ['normal']}).catch(() => null);
    if (last && last.state !== 'minimized' && pickTab(last)) {
      recordWinState(last);
      return pickTab(last);
    }
    const visSession = wins.find(w => w.state !== 'minimized' && (w.tabs || []).some(t => t.active && sessionTabs.has(t.id)));
    if (visSession && pickTab(visSession)) return pickTab(visSession);
    const anyVis = wins.find(w => w.state !== 'minimized' && pickTab(w));
    if (anyVis) return pickTab(anyVis);
    const minSession = wins.find(w => (w.tabs || []).some(t => t.active && sessionTabs.has(t.id)));
    if (minSession && pickTab(minSession)) return pickTab(minSession);
    if (last && pickTab(last)) return pickTab(last);
    const anyWin = wins.find(w => pickTab(w));
    if (anyWin) return pickTab(anyWin);
  } catch {}
  const tabs = await chrome.tabs.query({active: true, lastFocusedWindow: true}).catch(() => []);
  if (tabs && tabs.length) return tabs[0];
  const all = await chrome.tabs.query({}).catch(() => []);
  return all[all.length - 1] || null;
}

async function ensureWindowVisible(tab, opts = {}) {
  if (!tab || tab.windowId == null) return tab;
  const focus = opts.focus !== false;
  const restoreMinimized = opts.restoreMinimized !== false;
  const w = await chrome.windows.get(tab.windowId).catch(() => null);
  let settled = false;
  if (w) {
    if (w.state !== 'minimized') recordWinState(w);
    if (w.state === 'minimized' && restoreMinimized) {
      const targetState = winStates.get(w.id) || 'normal';
      await chrome.windows.update(w.id, {state: targetState, focused: focus}).catch(() => {});
      settled = true;
    } else if (focus && !w.focused) {
      await chrome.windows.update(w.id, {focused: true}).catch(() => {});
      await new Promise(r => setTimeout(r, 60));
    }
  }
  if (!tab.active) {
    await chrome.tabs.update(tab.id, {active: true}).catch(() => {});
    settled = true;
  }
  if (settled) {
    lastPos.delete(tab.id);
    await new Promise(r => setTimeout(r, 220));
  }
  return (await chrome.tabs.get(tab.id).catch(() => tab)) || tab;
}

function injectBarInPage(autoMode) {
  if (!document.documentElement) return;
  let bar = document.getElementById('__agx_session_bar');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = '__agx_session_bar';
    document.documentElement.appendChild(bar);
  }
  bar.style.cssText = 'position:fixed;top:0;left:0;right:0;width:100vw;height:3px;pointer-events:none;z-index:2147483647;'
    + 'background:linear-gradient(90deg,#38bdf8,#2563eb,#38bdf8);box-shadow:0 0 12px rgba(56,189,248,.9);';
  let pill = bar.querySelector('span');
  if (!pill) {
    pill = document.createElement('span');
    bar.appendChild(pill);
  }
  pill.textContent = autoMode ? 'AGX · AUTO' : 'AGX';
  pill.style.cssText = 'position:fixed;top:3px;right:12px;font:600 10px/1.3 system-ui,sans-serif;'
    + 'padding:1px 7px;border-bottom-left-radius:6px;border-bottom-right-radius:6px;'
    + 'background:#2563eb;color:#fff;box-shadow:0 2px 6px rgba(37,99,235,.45);letter-spacing:.04em;';
  if (!window.__agxResizeHook) {
    window.__agxResizeHook = true;
    const clearStale = () => {
      const stale = document.getElementById('__agx_badges');
      if (stale) stale.remove();
      const b = document.getElementById('__agx_session_bar');
      if (b) b.style.width = '100vw';
    };
    window.addEventListener('resize', clearStale, {passive: true});
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) clearStale();
    }, {passive: true});
  }
}

function clearBarInPage() {
  const b = document.getElementById('__agx_badges');
  if (b) b.remove();
  const s = document.getElementById('__agx_session_bar');
  if (s) s.remove();
}

async function pageSnapshot(maxN, autoMode = true) {
  await new Promise(res => {
    let settled = false;
    const fin = () => { if (!settled) { settled = true; res(); } };
    setTimeout(fin, 45);
    if (!document.hidden) requestAnimationFrame(() => requestAnimationFrame(fin));
    else fin();
  });
  const oldB = document.getElementById('__agx_badges');
  if (oldB) oldB.remove();
  const oldBar = document.getElementById('__agx_session_bar');
  if (oldBar) oldBar.remove();
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=radio],'
    + '[role=tab],[role=menuitem],[role=option],[role=switch],[role=combobox],[role=textbox],[role=searchbox],'
    + '[contenteditable=""],[contenteditable=true],[onclick],[tabindex]:not([tabindex="-1"])';
  document.querySelectorAll('[data-agx]').forEach(e => e.removeAttribute('data-agx'));
  const vh = innerHeight, out = [], seen = new Set();
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const label = el => {
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    const tag = el.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return el.placeholder || el.title || el.name || '';
    if (tag === 'SELECT') return el.title || el.name || '';
    return el.innerText || el.value || el.title || '';
  };
  const kind = el => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase();
    if (t === 'a') return 'link';
    if (t === 'input') {
      const ty = (el.type || 'text').toLowerCase();
      if (['checkbox', 'radio'].includes(ty)) return ty;
      if (['submit', 'button', 'reset', 'image'].includes(ty)) return 'button';
      return ty === 'text' ? 'textbox' : ty;
    }
    if (t === 'textarea' || el.isContentEditable) return 'textbox';
    return t === 'select' ? 'select' : (t === 'button' ? 'button' : 'clickable');
  };
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= maxN * 3) break;
    if (el.closest('#__agx_session_bar,#__agx_badges,#__agx_cursor')) continue;
    if (seen.has(el) || el.closest('[aria-hidden=true]') || (el.disabled && el.tagName !== 'A')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || +st.opacity === 0) continue;
    seen.add(el);
    const k = kind(el), name = clean(label(el)).slice(0, 90);
    if (!name && k === 'clickable') continue;
    const cx = r.left + Math.min(r.width / 2, 20), cy = r.top + r.height / 2;
    let seenNow = false;
    if (cy >= 0 && cy < vh && cx >= 0 && cx < innerWidth) {
      const hit = document.elementFromPoint(cx, cy);
      seenNow = !!hit && (hit === el || el.contains(hit) || hit.contains(el));
    }
    const item = {k, name, el, n: out.length, rect: r,
      dist: seenNow ? 0 : r.bottom < 0 ? -r.bottom + 1 : r.top > vh ? r.top - vh + 1 : vh * 0.5};
    if (k === 'link') { const h = el.getAttribute('href') || ''; item.href = h.startsWith('javascript') ? '' : h.slice(0, 80); }
    if (['checkbox', 'radio', 'switch'].includes(k)) item.on = !!(el.checked ?? (el.getAttribute('aria-checked') === 'true'));
    if (k === 'select' && el.options) {
      item.value = clean(el.options[el.selectedIndex]?.text || '').slice(0, 40);
      item.options = [...el.options].slice(0, 12).map(o => clean(o.text).slice(0, 30));
    }
    if (['textbox', 'search', 'email', 'url', 'tel', 'number', 'password', 'date', 'combobox', 'searchbox'].includes(k)) {
      const v = el.isContentEditable ? el.innerText : el.value;
      item.value = clean(v).slice(0, 40);
      item.input = true;
      if (el.type === 'password') item.password = true;
    }
    out.push(item);
  }
  const keep = new Set([...out].sort((a, b) => a.dist - b.dist || a.n - b.n).slice(0, maxN));
  const list = out.filter(i => keep.has(i));
  list.forEach((i, n) => i.el.setAttribute('data-agx', String(n + 1)));
  const tidy = t => (t || '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  const main = document.querySelector('main, [role=main], article');
  const mainText = main ? tidy(main.innerText) : '';
  const text = mainText.length > 400 ? mainText : tidy(document.body ? document.body.innerText : '');
  if (document.documentElement) {
    let bar = document.getElementById('__agx_session_bar');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = '__agx_session_bar';
      document.documentElement.appendChild(bar);
    }
    bar.style.cssText = 'position:fixed;top:0;left:0;right:0;width:100vw;height:3px;pointer-events:none;z-index:2147483647;'
      + 'background:linear-gradient(90deg,#38bdf8,#2563eb,#38bdf8);box-shadow:0 0 12px rgba(56,189,248,.9);';
    let pill = bar.querySelector('span');
    if (!pill) { pill = document.createElement('span'); bar.appendChild(pill); }
    pill.textContent = autoMode ? 'AGX · AUTO' : 'AGX';
    pill.style.cssText = 'position:fixed;top:3px;right:12px;font:600 10px/1.3 system-ui,sans-serif;'
      + 'padding:1px 7px;border-bottom-left-radius:6px;border-bottom-right-radius:6px;'
      + 'background:#2563eb;color:#fff;box-shadow:0 2px 6px rgba(37,99,235,.45);letter-spacing:.04em;';
    if (!window.__agxResizeHook) {
      window.__agxResizeHook = true;
      window.addEventListener('resize', () => {
        const stale = document.getElementById('__agx_badges');
        if (stale) stale.remove();
      }, {passive: true});
    }

    const box = document.createElement('div');
    box.id = '__agx_badges';
    box.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483645;';
    list.forEach((i, n) => {
      if (i.dist > 0) return;
      const b = document.createElement('span');
      b.textContent = String(n + 1);
      b.style.cssText = 'position:fixed;font:600 10px/1 monospace;padding:1px 4px;border-radius:3px;'
        + 'background:#0284c7;color:#fff;box-shadow:0 1px 2px rgba(0,0,0,.45);'
        + 'left:' + Math.max(0, Math.round(i.rect.left)) + 'px;top:' + Math.max(0, Math.round(i.rect.top - 12)) + 'px;';
      box.appendChild(b);
    });
    document.documentElement.appendChild(box);
  }
  return {
    url: location.href, title: document.title,
    scrollY: Math.round(scrollY), height: Math.round(document.documentElement.scrollHeight), vh,
    elements: list.map((i, n) => ({
      ref: n + 1, k: i.k, name: i.name, href: i.href, on: i.on, value: i.value,
      options: i.options, input: i.input, password: i.password, off: i.dist > 0,
    })),
    text: text.slice(0, 3500),
  };
}

function pageAct(cmd) {
  const showCursor = (x, y, doClick) => {
    let c = document.getElementById('__agx_cursor');
    if (!c) {
      c = document.createElement('div');
      c.id = '__agx_cursor';
      c.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;width:22px;height:22px;'
        + 'margin:-3px 0 0 -3px;transition:left 180ms cubic-bezier(.22,1,.36,1),top 180ms cubic-bezier(.22,1,.36,1);';
      c.innerHTML = '<svg width="22" height="22" viewBox="0 0 24 24">'
        + '<path d="M4 2l14 10-6.2 1.4L15 20l-2.6 1.2-3.2-6.6L4 18z" fill="#38bdf8" stroke="#0f172a" stroke-width="1.6"/></svg>';
      document.documentElement.appendChild(c);
    }
    c.style.left = x + 'px'; c.style.top = y + 'px';
    if (doClick) {
      const r = document.createElement('div');
      r.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;width:28px;height:28px;'
        + 'border-radius:50%;border:2px solid #38bdf8;left:' + (x - 14) + 'px;top:' + (y - 14) + 'px;'
        + 'transform:scale(.4);opacity:1;transition:transform 320ms ease-out,opacity 320ms ease-out;';
      document.documentElement.appendChild(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.6)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 360);
    }
  };

  const screenPt = (cx, cy) => ({
    screenX: Math.round((window.screenX || 0) + ((window.outerWidth - window.innerWidth) / 2) + cx),
    screenY: Math.round((window.screenY || 0) + (window.outerHeight - window.innerHeight) + cy),
  });

  const act = cmd.action;
  if (act === 'scroll') {
    const d = cmd.direction || 'down', amt = cmd.amount || Math.round(innerHeight * 0.75);
    if (d === 'top') scrollTo(0, 0);
    else if (d === 'bottom') scrollTo(0, document.documentElement.scrollHeight);
    else scrollBy(0, d === 'up' ? -amt : amt);
    return {ok: true, note: 'scrolled ' + d};
  }
  if (act === 'click' || act === 'hover') {
    let el = cmd.ref ? document.querySelector(`[data-agx="${cmd.ref}"]`) : null;
    let cx = cmd.x, cy = cmd.y;
    if (el) {
      el.scrollIntoView({block: 'center', inline: 'center'});
      const r = el.getBoundingClientRect();
      cx = r.left + r.width / 2; cy = r.top + r.height / 2;
    } else if (cx != null && cy != null) {
      el = document.elementFromPoint(cx, cy);
    }
    if (cx == null || cy == null) return {error: 'element not found'};
    showCursor(cx, cy, act === 'click');
    if (el) {
      for (const evName of (act === 'click' ? ['mouseover', 'mousemove', 'mousedown', 'mouseup'] : ['mouseover', 'mousemove'])) {
        el.dispatchEvent(new MouseEvent(evName, {bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window}));
      }
      if (act === 'click') { el.focus && el.focus(); el.click(); }
    }
    return {ok: true, ...screenPt(cx, cy), note: (act === 'click' ? 'clicked ' : 'hovered ') + (cmd.ref ? '[' + cmd.ref + ']' : `(${cx},${cy})`)};
  }
  if (act === 'type') {
    const el = cmd.ref ? document.querySelector(`[data-agx="${cmd.ref}"]`) : document.activeElement;
    if (!el) return {error: 'element not found'};
    if ((el.type || '').toLowerCase() === 'password') {
      return {error: 'AGX does not type passwords: sign in yourself in Chrome.'};
    }
    el.scrollIntoView({block: 'center'});
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    showCursor(cx, cy, true);
    el.focus();
    const val = cmd.text || '';
    if (el.isContentEditable) {
      el.innerText = val;
      el.dispatchEvent(new InputEvent('input', {bubbles: true, data: val, inputType: 'insertText'}));
    } else {
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const desc = Object.getOwnPropertyDescriptor(proto, 'value');
      if (desc && desc.set) desc.set.call(el, val);
      else el.value = val;
      el.dispatchEvent(new InputEvent('input', {bubbles: true, data: val, inputType: 'insertText'}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
    }
    if (cmd.submit) {
      const form = el.closest('form');
      if (form && form.requestSubmit) form.requestSubmit();
      else el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', bubbles: true}));
    }
    return {ok: true, ...screenPt(cx, cy), note: 'typed into [' + (cmd.ref || 'active') + ']'};
  }
  if (act === 'select' || act === 'check') {
    const el = cmd.ref ? document.querySelector(`[data-agx="${cmd.ref}"]`) : null;
    if (!el) return {error: 'element not found'};
    el.scrollIntoView({block: 'center'});
    const r = el.getBoundingClientRect();
    showCursor(r.left + r.width / 2, r.top + r.height / 2, true);
    if (act === 'select') {
      if (el.tagName !== 'SELECT') return {error: 'element is not a <select>'};
      const want = String(cmd.option || cmd.text || '').toLowerCase();
      const opt = [...el.options].find(o => o.text.trim().toLowerCase() === want || o.value.toLowerCase() === want);
      if (!opt) return {error: 'option not found: ' + (cmd.option || cmd.text)};
      el.value = opt.value;
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
      return {ok: true, note: 'selected ' + opt.text};
    }
    const want = cmd.on !== false;
    if (el.type === 'checkbox' || el.type === 'radio') {
      if (!!el.checked !== want) el.click();
    } else {
      el.click();
    }
    return {ok: true, note: (want ? 'checked' : 'unchecked') + ' [' + cmd.ref + ']'};
  }
  return {error: 'unsupported in-page action: ' + act};
}

const attachedTabs = new Set();
chrome.debugger.onDetach.addListener(src => { if (src && src.tabId) attachedTabs.delete(src.tabId); });

async function ensureDebugger(tabId) {
  if (attachedTabs.has(tabId)) return false;
  try {
    await chrome.debugger.attach({tabId}, '1.3');
    attachedTabs.add(tabId);
    await new Promise(r => setTimeout(r, 120));
    return true;
  } catch (e) {
    if (/already attached/i.test(String(e))) {
      try {
        await chrome.debugger.sendCommand({tabId}, 'Page.enable');
        attachedTabs.add(tabId);
        return false;
      } catch {}
    }
    throw e;
  }
}

async function cdpMouse(tabId, type, x, y, extra = {}) {
  await chrome.debugger.sendCommand({tabId}, 'Input.dispatchMouseEvent', {type, x, y, ...extra});
}

const lastPos = new Map();

async function cdpGlide(tabId, tx, ty) {
  await ensureDebugger(tabId);
  const prev = lastPos.get(tabId) || {x: Math.max(20, tx - 140), y: Math.max(20, ty - 90)};
  const ax = prev.x, ay = prev.y;
  const dx = tx - ax, dy = ty - ay, len = Math.max(Math.hypot(dx, dy), 1);
  const px = -dy / len, py = dx / len;
  const side = dx >= 0 ? -1 : 1, defl = Math.min(len * 0.14, 90) * side;
  const c1x = ax + dx * 0.3 + px * defl * 0.75, c1y = ay + dy * 0.3 + py * defl * 0.75;
  const c2x = tx - dx * 0.25 + px * defl * 0.75, c2y = ty - dy * 0.25 + py * defl * 0.75;
  const steps = Math.min(18, Math.max(6, Math.round(len / 45)));
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    const u = 1 - (1 - t) * (1 - t) * (1 - t);
    const v = 1 - u;
    const x = Math.round(v*v*v*ax + 3*v*v*u*c1x + 3*v*u*u*c2x + u*u*u*tx);
    const y = Math.round(v*v*v*ay + 3*v*v*u*c1y + 3*v*u*u*c2y + u*u*u*ty);
    await cdpMouse(tabId, 'mouseMoved', x, y);
    await new Promise(r => setTimeout(r, 12));
  }
  lastPos.set(tabId, {x: tx, y: ty});
}

async function cdpClick(tabId, x, y) {
  await cdpGlide(tabId, x, y);
  await cdpMouse(tabId, 'mousePressed', x, y, {button: 'left', clickCount: 1});
  await new Promise(r => setTimeout(r, 35));
  await cdpMouse(tabId, 'mouseReleased', x, y, {button: 'left', clickCount: 1});
}

async function cdpHover(tabId, x, y) {
  await cdpGlide(tabId, x, y);
}

async function cdpType(tabId, x, y, text, submit) {
  await cdpClick(tabId, x, y);
  await new Promise(r => setTimeout(r, 80));
  if (text) {
    await chrome.debugger.sendCommand({tabId}, 'Input.insertText', {text});
  }
  if (submit) {
    await chrome.debugger.sendCommand({tabId}, 'Input.dispatchKeyEvent', {
      type: 'rawKeyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13,
    });
    await chrome.debugger.sendCommand({tabId}, 'Input.dispatchKeyEvent', {
      type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13,
    });
  }
}

async function pageLocate(cmd) {
  const showCursor = (x, y, doClick) => {
    let c = document.getElementById('__agx_cursor');
    if (!c) {
      c = document.createElement('div');
      c.id = '__agx_cursor';
      c.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;width:22px;height:22px;'
        + 'margin:-3px 0 0 -3px;transition:left 180ms cubic-bezier(.22,1,.36,1),top 180ms cubic-bezier(.22,1,.36,1);';
      c.innerHTML = '<svg width="22" height="22" viewBox="0 0 24 24">'
        + '<path d="M4 2l14 10-6.2 1.4L15 20l-2.6 1.2-3.2-6.6L4 18z" fill="#38bdf8" stroke="#0f172a" stroke-width="1.6"/></svg>';
      document.documentElement.appendChild(c);
    }
    c.style.left = x + 'px'; c.style.top = y + 'px';
    if (doClick) {
      const r = document.createElement('div');
      r.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;width:28px;height:28px;'
        + 'border-radius:50%;border:2px solid #38bdf8;left:' + (x - 14) + 'px;top:' + (y - 14) + 'px;'
        + 'transform:scale(.4);opacity:1;transition:transform 320ms ease-out,opacity 320ms ease-out;';
      document.documentElement.appendChild(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.6)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 360);
    }
  };
  let el = cmd.ref ? document.querySelector(`[data-agx="${cmd.ref}"]`) : null;
  let cx = cmd.x, cy = cmd.y;
  if (el) {
    if (cmd.action === 'type' && (el.type || '').toLowerCase() === 'password') {
      return {error: 'AGX does not type passwords: sign in yourself in Chrome.'};
    }
    el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
    await new Promise(res => {
      let settled = false;
      const fin = () => { if (!settled) { settled = true; res(); } };
      setTimeout(fin, 45);
      if (!document.hidden) requestAnimationFrame(() => requestAnimationFrame(fin));
      else fin();
    });
    const rects = el.getClientRects ? el.getClientRects() : null;
    const r = (rects && rects.length && rects[0].width > 1 && rects[0].height > 1)
      ? rects[0] : el.getBoundingClientRect();
    cx = Math.round(r.left + r.width / 2);
    cy = Math.round(r.top + r.height / 2);
  }
  if (cx == null || cy == null) return {error: 'element not found'};
  showCursor(cx, cy, cmd.action !== 'hover');
  return {
    cx, cy,
    screenX: Math.round((window.screenX || 0) + ((window.outerWidth - window.innerWidth) / 2) + cx),
    screenY: Math.round((window.screenY || 0) + (window.outerHeight - window.innerHeight) + cy),
  };
}

const KEY_CODES = {Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, Space: 32,
                   ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Home: 36, End: 35};

async function cdpPress(tabId, key) {
  await ensureDebugger(tabId);
  const k = key || 'Enter';
  const code = KEY_CODES[k] || (k.length === 1 ? k.toUpperCase().charCodeAt(0) : 0);
  await chrome.debugger.sendCommand({tabId}, 'Input.dispatchKeyEvent', {
    type: 'rawKeyDown', key: k, code: k, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code,
  });
  await chrome.debugger.sendCommand({tabId}, 'Input.dispatchKeyEvent', {
    type: 'keyUp', key: k, code: k, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code,
  });
}

async function waitForTab(tabId, maxMs = 8000) {
  const end = Date.now() + maxMs;
  while (Date.now() < end) {
    try {
      const t = await chrome.tabs.get(tabId);
      if (t && t.status === 'complete') return t;
    } catch { break; }
    await new Promise(r => setTimeout(r, 150));
  }
  return await chrome.tabs.get(tabId).catch(() => null);
}

function fmtElement(e) {
  let s = `[${e.ref}] ${e.k}`;
  if (e.name) s += ` "${e.name}"`;
  if (e.href && e.k === 'link') s += ` -> ${e.href}`;
  if (e.on != null) s += e.on ? ' (on)' : ' (off)';
  if (e.k === 'select') {
    s += ` = ${e.value || '-'}`;
    if (e.options && e.options.length) s += ` [${e.options.join(' | ')}]`;
  } else if (e.input) {
    s += e.password ? ' (password)' : (e.value ? ` = "${e.value}"` : ' (empty)');
  }
  if (e.off) s += ' ·';
  return s;
}

const isInternalUrl = u => /^(chrome|chrome-extension|devtools|about|edge):/i.test(u || '');
const windowGroups = new Map();

async function ensureTabGroup(tab, cfg) {
  if (!tab || tab.id == null || !chrome.tabs.group || !chrome.tabGroups) return;
  try {
    const winId = tab.windowId;
    let gid = windowGroups.get(winId);
    if (gid != null) {
      const g = await chrome.tabGroups.get(gid).catch(() => null);
      if (!g || g.windowId !== winId) gid = null;
    }
    if (gid == null) {
      const existing = await chrome.tabGroups.query({windowId: winId}).catch(() => []);
      const match = existing.find(g => (g.title || '').startsWith('AGX'));
      if (match) gid = match.id;
    }
    const none = chrome.tabGroups.TAB_GROUP_ID_NONE ?? -1;
    if (gid == null) {
      if (tab.groupId != null && tab.groupId !== none) {
        const cur = await chrome.tabGroups.get(tab.groupId).catch(() => null);
        if (cur && !(cur.title || '').startsWith('AGX')) return;
      }
      gid = await chrome.tabs.group({tabIds: [tab.id]});
    } else if (tab.groupId !== gid) {
      await chrome.tabs.group({groupId: gid, tabIds: [tab.id]});
    }
    windowGroups.set(winId, gid);
    await chrome.tabGroups.update(gid, {
      title: 'AGX',
      color: 'blue',
      collapsed: false,
    }).catch(() => {});
  } catch {}
}

async function markSessionTab(tab, cfg) {
  if (tab && tab.id != null) {
    sessionTabs.add(tab.id);
    await saveSessionTabs();
    if (!isInternalUrl(tab.url)) await ensureTabGroup(tab, cfg);
  }
}

async function syncSessionBar(tabId, clearBadgesFirst = false) {
  if (!sessionTabs.has(tabId)) return;
  const cfg = await getCfg();
  if (!cfg.enabled || !connected) return;
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  if (!tab || isInternalUrl(tab.url)) return;
  await ensureTabGroup(tab, cfg);
  const w = await chrome.windows.get(tab.windowId).catch(() => null);
  if (w && w.state === 'minimized') return;
  if (clearBadgesFirst) {
    await chrome.scripting.executeScript({
      target: {tabId},
      func: () => { const b = document.getElementById('__agx_badges'); if (b) b.remove(); },
    }).catch(() => {});
  }
  await chrome.scripting.executeScript({
    target: {tabId},
    func: injectBarInPage,
    args: [!!cfg.autoMode],
  }).catch(() => {});
}

async function clearAllSessionBars() {
  const tids = [...sessionTabs];
  for (const tid of tids) {
    await chrome.scripting.executeScript({target: {tabId: tid}, func: clearBarInPage}).catch(() => {});
  }
  if (tids.length && chrome.tabs.ungroup) {
    await chrome.tabs.ungroup(tids).catch(() => {});
  }
  windowGroups.clear();
  sessionTabs.clear();
  await saveSessionTabs();
}

async function runCmd(cmd, cfg) {
  const act = cmd.action;
  let tab = await activeTab();
  if (act === 'show' && tab) {
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
  } else if (act === 'open') {
    const u = cmd.url || 'about:blank';
    if (cmd.new_tab || !tab) {
      const createOpts = {url: u};
      if (tab && tab.windowId != null) createOpts.windowId = tab.windowId;
      tab = await chrome.tabs.create(createOpts);
    } else {
      await chrome.tabs.update(tab.id, {url: u});
    }
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    await new Promise(r => setTimeout(r, 250));
    tab = (await waitForTab(tab.id)) || tab;
  } else if (act === 'back' && tab) {
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    await chrome.tabs.goBack(tab.id);
    await new Promise(r => setTimeout(r, 200));
    tab = (await waitForTab(tab.id)) || tab;
  } else if (act === 'forward' && tab) {
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    await chrome.tabs.goForward(tab.id);
    await new Promise(r => setTimeout(r, 200));
    tab = (await waitForTab(tab.id)) || tab;
  } else if (act === 'reload' && tab) {
    tab = await ensureWindowVisible(tab, {focus: false, restoreMinimized: true});
    await chrome.tabs.reload(tab.id);
    await new Promise(r => setTimeout(r, 200));
    tab = (await waitForTab(tab.id)) || tab;
  } else if (act === 'tabs') {
    let all = await chrome.tabs.query({windowType: 'normal'}).catch(() => []);
    if (!all || !all.length) all = await chrome.tabs.query({});
    return {tabs: all.map((t, i) => ({tab: i + 1, title: t.title, url: t.url, active: t.active}))};
  } else if (act === 'tab') {
    let all = await chrome.tabs.query({windowType: 'normal'}).catch(() => []);
    if (!all || !all.length) all = await chrome.tabs.query({});
    const target = all[(cmd.tab || 1) - 1];
    if (!target) return {error: 'no such tab'};
    await chrome.tabs.update(target.id, {active: true});
    tab = await ensureWindowVisible(target, {focus: true, restoreMinimized: true});
  } else if (act === 'close_tab' && tab) {
    const oldId = tab.id;
    sessionTabs.delete(oldId);
    attachedTabs.delete(oldId);
    lastPos.delete(oldId);
    await saveSessionTabs();
    await chrome.tabs.remove(oldId);
    tab = await activeTab();
  } else if (act === 'press' && tab) {
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    await cdpPress(tab.id, cmd.key || cmd.text || 'Enter');
    await new Promise(r => setTimeout(r, 300));
    tab = (await waitForTab(tab.id, 4000)) || tab;
  } else if (act === 'wait') {
    const ms = Math.min(Math.max((cmd.seconds || 2) * 1000, 200), 15000);
    await new Promise(r => setTimeout(r, ms));
  } else if (act === 'screenshot' && tab) {
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    await markSessionTab(tab, cfg);
    await syncSessionBar(tab.id, false);
    const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, {format: 'png'});
    return {image_data_url: dataUrl, url: tab.url, title: tab.title, via: 'chrome-extension'};
  }
  let extra = {};
  if (['click', 'hover', 'type'].includes(act) && tab) {
    if (isInternalUrl(tab.url)) return {error: 'cannot automate browser internal page: ' + tab.url};
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    await markSessionTab(tab, cfg);
    try { await ensureDebugger(tab.id); } catch {}
    const locRes = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: pageLocate, args: [cmd]});
    const loc = locRes && locRes[0] && locRes[0].result;
    if (loc && loc.error) return loc;
    if (loc && loc.cx != null && loc.cy != null) {
      extra = {screenX: loc.screenX, screenY: loc.screenY};
      try {
        if (act === 'click') await cdpClick(tab.id, loc.cx, loc.cy);
        else if (act === 'hover') await cdpHover(tab.id, loc.cx, loc.cy);
        else if (act === 'type') await cdpType(tab.id, loc.cx, loc.cy, cmd.text || '', !!cmd.submit);
      } catch (dbgErr) {
        extra.fallback = String(dbgErr);
        const res = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: pageAct, args: [cmd]});
        const r0 = res && res[0] && res[0].result;
        if (r0 && r0.error) return r0;
      }
      await new Promise(r => setTimeout(r, 500));
      if (act === 'click' || (act === 'type' && cmd.submit)) {
        tab = (await waitForTab(tab.id, 6000)) || tab;
      }
    }
  } else if (['scroll', 'select', 'check'].includes(act) && tab) {
    if (isInternalUrl(tab.url)) return {error: 'cannot automate browser internal page: ' + tab.url};
    tab = await ensureWindowVisible(tab, {focus: true, restoreMinimized: true});
    const res = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: pageAct, args: [cmd]});
    const r0 = res && res[0] && res[0].result;
    if (r0 && r0.error) return r0;
    await new Promise(r => setTimeout(r, 350));
  } else if (['read', 'find'].includes(act) && tab) {
    tab = await ensureWindowVisible(tab, {focus: false, restoreMinimized: true});
  }
  if (!tab) return {error: 'no active tab'};
  await markSessionTab(tab, cfg);
  if (isInternalUrl(tab.url)) {
    return {
      url: tab.url,
      title: tab.title,
      scroll: '0 of 0 px',
      elements: '(browser internal page — open a website with open)',
      text: '',
      via: 'chrome-extension',
      ...extra,
    };
  }
  const snapRes = await withTimeout(chrome.scripting.executeScript({
    target: {tabId: tab.id},
    func: pageSnapshot,
    args: [120, !!(cfg && cfg.autoMode)],
  }), 6000, []);
  const s = (snapRes && snapRes[0] && snapRes[0].result) || {};
  if (act === 'find') {
    const q = (cmd.text || '').toLowerCase();
    const lines = (s.text || '').split('\n').filter(l => l.toLowerCase().includes(q));
    return {url: s.url || tab.url, matches: lines.slice(0, 20), via: 'chrome-extension'};
  }
  return {
    url: s.url || tab.url,
    title: s.title || tab.title,
    scroll: `${s.scrollY || 0} of ${Math.max((s.height || 0) - (s.vh || 0), 0)} px`,
    elements: (s.elements || []).map(fmtElement).join('\n') || '(none)',
    refs_meta: (s.elements || []).map(e => ({ref: e.ref, k: e.k, name: e.name})),
    text: s.text || '',
    via: 'chrome-extension',
    ...extra,
  };
}

async function tryAutoToken(url) {
  try {
    const r = await fetch(url + '/ext/token', {credentials: 'include'});
    if (!r.ok) return '';
    const j = await r.json();
    if (j && j.ok && j.token) {
      await chrome.storage.local.set({token: j.token});
      return j.token;
    }
  } catch {}
  return '';
}

function kick(force = false) {
  if (pollBusy) {
    if (Date.now() - pollStartedAt > 25000) {
      pollBusy = false;
      if (waitAbort) {
        try { waitAbort.abort(); } catch {}
        waitAbort = null;
      }
      clearTimeout(timer);
      poll();
      return;
    }
    if (force) {
      kickPending = true;
      if (waitAbort) {
        try { waitAbort.abort(); } catch {}
      }
    }
    return;
  }
  clearTimeout(timer);
  poll();
}

async function poll() {
  if (pollBusy) return;
  pollBusy = true;
  pollStartedAt = Date.now();
  clearTimeout(timer);
  let nextDelay = 300;
  try {
    const cfg = await getCfg();
    if (!cfg.enabled) {
      connected = false;
      updateBadge(false, cfg);
      nextDelay = 2000;
      return;
    }
    if (!cfg.token) {
      cfg.token = await tryAutoToken(cfg.url);
      if (!cfg.token) {
        connected = false;
        updateBadge(false, cfg);
        nextDelay = 2000;
        return;
      }
    }
    const ctrl = new AbortController();
    waitAbort = ctrl;
    const to = setTimeout(() => ctrl.abort(), 20000);
    let r;
    try {
      r = await fetch(cfg.url + '/ext/next?wait=15', {
        headers: {'X-AGX-Token': cfg.token},
        signal: ctrl.signal,
      });
    } finally {
      clearTimeout(to);
      if (waitAbort === ctrl) waitAbort = null;
    }
    if (!r.ok) {
      connected = false;
      updateBadge(false, cfg);
      nextDelay = 2000;
      return;
    }
    connected = true;
    updateBadge(true, cfg);
    const cmd = await r.json();
    if (cmd && cmd.id) {
      let out;
      try {
        out = await withTimeout(runCmd(cmd, cfg), 18000, {error: 'Chrome extension command timed out'});
      } catch (e) {
        out = {error: String(e)};
      }
      await fetch(cfg.url + '/ext/result', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-AGX-Token': cfg.token},
        body: JSON.stringify({id: cmd.id, result: out}),
      }).catch(() => {});
      nextDelay = 40;
      return;
    }
    nextDelay = 60;
  } catch (e) {
    if (!e || e.name !== 'AbortError') {
      connected = false;
      updateBadge(false, await getCfg().catch(() => null));
      nextDelay = 1200;
    } else {
      nextDelay = 20;
    }
  } finally {
    pollBusy = false;
    pollStartedAt = 0;
    if (kickPending) {
      kickPending = false;
      timer = setTimeout(poll, 10);
    } else {
      timer = setTimeout(poll, nextDelay);
    }
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === 'agx_status') {
    (async () => {
      const cfg = await getCfg();
      const tab = await activeTab();
      const w = tab && tab.windowId != null ? await chrome.windows.get(tab.windowId).catch(() => null) : null;
      sendResponse({
        connected,
        autoMode: cfg.autoMode,
        tab: tab ? {title: tab.title, url: tab.url} : null,
        windowState: w ? w.state : '',
      });
    })();
    return true;
  }
  if (msg && msg.type === 'agx_kick') {
    kick(true);
    sendResponse({ok: true});
    return true;
  }
  if (msg && msg.type === 'agx_clear_session') {
    clearAllSessionBars().then(() => sendResponse({ok: true}));
    return true;
  }
  return false;
});

try {
  chrome.windows.onFocusChanged.addListener(async winId => {
    if (winId && winId > 0) {
      const w = await chrome.windows.get(winId, {populate: true}).catch(() => null);
      if (w) {
        recordWinState(w);
        const t = (w.tabs || []).find(x => x.active);
        if (t && sessionTabs.has(t.id)) syncSessionBar(t.id, true);
      }
    }
    kick();
  });
  if (chrome.windows.onBoundsChanged) {
    chrome.windows.onBoundsChanged.addListener(async w => {
      recordWinState(w);
      lastPos.clear();
      if (w && w.id != null && w.state !== 'minimized') {
        const tabs = await chrome.tabs.query({windowId: w.id, active: true}).catch(() => []);
        if (tabs[0] && sessionTabs.has(tabs[0].id)) syncSessionBar(tabs[0].id, true);
      }
      kick();
    });
  }
  chrome.tabs.onActivated.addListener(info => {
    if (info && info.tabId != null && sessionTabs.has(info.tabId)) syncSessionBar(info.tabId, false);
    kick();
  });
  chrome.tabs.onUpdated.addListener((tabId, info) => {
    if (info && info.status === 'complete' && sessionTabs.has(tabId)) syncSessionBar(tabId, true);
    if (info && info.status === 'complete') kick();
  });
  chrome.tabs.onRemoved.addListener(tabId => {
    sessionTabs.delete(tabId);
    attachedTabs.delete(tabId);
    lastPos.delete(tabId);
    saveSessionTabs();
  });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'local') {
      if (changes.enabled && changes.enabled.newValue === false) clearAllSessionBars();
      kick(true);
    }
  });
} catch {}

try {
  chrome.alarms.create('agx_keepalive', {periodInMinutes: 0.5});
  chrome.alarms.onAlarm.addListener(a => { if (a && a.name === 'agx_keepalive') kick(); });
} catch {}

loadSessionTabs().then(() => poll());
