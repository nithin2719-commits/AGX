// AGX Browser Control — Manifest V3 service worker
// Asks AGX on this computer what to do (/ext/next) and does it in one tab of its own, in the blue "AGX" group: the user can go
// on using Chrome meanwhile. Pressing Cancel in Chrome's "is debugging this browser" bar stops it.

let connected = false;
let timer = null;
let pollBusy = false;
let pollStartedAt = 0;
let waitAbort = null;
let kickPending = false;
let build;                                                // AGX says which version of this folder it has: a new one loads itself

function withTimeout(promise, ms, fallback = null) {
  return Promise.race([
    Promise.resolve(promise),
    new Promise(resolve => setTimeout(() => resolve(fallback), ms)),
  ]);
}

async function getCfg() {
  const d = await chrome.storage.local.get(['url', 'token', 'enabled']);
  return {
    url: (d.url || 'http://127.0.0.1:8765').replace(/\/+$/, ''),
    token: (d.token || '').trim(),
    enabled: d.enabled !== false,
  };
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
    chrome.action.setBadgeText({text: 'ON'}).catch(() => {});
    chrome.action.setBadgeBackgroundColor({color: '#2563eb'}).catch(() => {});
  } catch {}
}

function installAgxVisuals(_auto, label = '', busy = false) {
  if (!document.documentElement) return null;
  const host = document.head || document.documentElement;
  if (!document.getElementById('__agx_style')) {
    const st = document.createElement('style');
    st.id = '__agx_style';
    st.textContent = `
      @keyframes __agx_shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
      @keyframes __agx_pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.4;transform:scale(.75)}}
      @keyframes __agx_ripple{0%{transform:translate(-50%,-50%) scale(.3);opacity:.95}100%{transform:translate(-50%,-50%) scale(2.15);opacity:0}}
    `;
    host.appendChild(st);
  }

  const clear = () => {
    for (const id of ['__agx_badges', '__agx_session_bar', '__agx_cursor', '__agx_target_ring']) {
      const el = document.getElementById(id);
      if (el) el.remove();
    }
    delete window.__agxCursorPt;
  };

  const setBar = (auto = true, txt = '', working = false) => {
    let bar = document.getElementById('__agx_session_bar');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = '__agx_session_bar';
      document.documentElement.appendChild(bar);
    }
    bar.style.cssText = 'position:fixed;top:0;left:0;right:0;width:100vw;height:3px;pointer-events:none;z-index:2147483647;'
      + (working
        ? 'background:linear-gradient(90deg,#0284c7,#38bdf8,#93c5fd,#38bdf8,#0284c7);background-size:200% 100%;animation:__agx_shimmer 1.1s linear infinite;box-shadow:0 0 14px rgba(56,189,248,.95),0 1px 8px rgba(37,99,235,.65);'
        : 'background:linear-gradient(90deg,#2563eb,#38bdf8,#2563eb);box-shadow:0 0 10px rgba(56,189,248,.8);');

    let pill = document.getElementById('__agx_pill');
    if (!pill) {
      pill = document.createElement('span');
      pill.id = '__agx_pill';
      bar.appendChild(pill);
    }
    pill.style.cssText = 'position:fixed;top:3px;right:12px;display:inline-flex;align-items:center;gap:6px;'
      + 'font:600 10.5px/1.3 system-ui,sans-serif;padding:3px 10px 4px;border-bottom-left-radius:8px;border-bottom-right-radius:8px;'
      + 'background:rgba(7,12,24,.9);backdrop-filter:blur(8px);color:#e0f2fe;border:1px solid rgba(56,189,248,.52);border-top:0;'
      + 'box-shadow:0 6px 16px rgba(2,6,23,.55),0 0 12px rgba(37,99,235,.35);letter-spacing:.03em;white-space:nowrap;';

    let dot = pill.querySelector('i');
    let msg = pill.querySelector('b');
    if (!dot) {
      dot = document.createElement('i');
      msg = document.createElement('b');
      msg.style.cssText = 'font-weight:600;';
      pill.appendChild(dot);
      pill.appendChild(msg);
    }
    dot.style.cssText = 'display:inline-block;width:6px;height:6px;border-radius:50%;'
      + (working
        ? 'background:#38bdf8;box-shadow:0 0 8px #38bdf8;animation:__agx_pulse 0.85s ease-in-out infinite;'
        : 'background:#60a5fa;box-shadow:0 0 6px rgba(96,165,250,.7);');
    msg.textContent = 'AGX · ' + (txt || 'working in this tab');
  };

  const moveCursor = (x, y, opts = {}) => {
    if (x == null || y == null || !document.documentElement) return;
    const prev = window.__agxCursorPt || {x: Math.round(innerWidth * 0.5), y: Math.round(innerHeight * 0.34)};
    let c = document.getElementById('__agx_cursor');
    if (!c) {
      c = document.createElement('div');
      c.id = '__agx_cursor';
      c.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24" style="display:block;filter:drop-shadow(0 2px 6px rgba(37,99,235,.75))">'
        + '<path d="M3.5 2.5L19 12.2l-6.6 1.6 3.5 6.8-2.6 1.3-3.5-6.8-4.8 4.4z" fill="#38bdf8" stroke="#070b12" stroke-width="1.8" stroke-linejoin="round"/>'
        + '<path d="M5.4 5.2l9.2 6-4.2 1.1" fill="none" stroke="#e0f2fe" stroke-width="1" opacity=".7"/></svg>'
        + '<span id="__agx_cursor_tag" style="position:absolute;left:18px;top:17px;padding:2px 8px;border-radius:999px;'
        + 'background:rgba(7,12,24,.92);border:1px solid rgba(56,189,248,.6);color:#bae6fd;'
        + 'font:600 10px/1.2 system-ui,sans-serif;white-space:nowrap;box-shadow:0 4px 12px rgba(2,6,23,.65);letter-spacing:.02em;"></span>';
      document.documentElement.appendChild(c);
    }
    const tag = c.querySelector('#__agx_cursor_tag');
    if (tag) {
      const lbl = (opts.label || (opts.click ? 'Click' : 'Move')).slice(0, 26);
      tag.textContent = 'AGX · ' + lbl;
    }
    if (window.__agxCursorFade) clearTimeout(window.__agxCursorFade);
    c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;will-change:transform,opacity;'
      + `opacity:1;transform:translate3d(${Math.round(prev.x)}px,${Math.round(prev.y)}px,0);`
      + 'transition:transform 230ms cubic-bezier(.22,1,.36,1),opacity 320ms ease;';
    c.getBoundingClientRect();
    const go = () => {
      c.style.transform = `translate3d(${Math.round(x)}px,${Math.round(y)}px,0)`;
      window.__agxCursorPt = {x, y};
    };
    if (!document.hidden) requestAnimationFrame(go);
    else setTimeout(go, 12);

    if (opts.rect && opts.rect.width > 1 && opts.rect.height > 1) {
      let box = document.getElementById('__agx_target_ring');
      if (!box) {
        box = document.createElement('div');
        box.id = '__agx_target_ring';
        document.documentElement.appendChild(box);
      }
      const r = opts.rect;
      box.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483646;border-radius:8px;'
        + 'border:2px solid rgba(56,189,248,.92);background:rgba(56,189,248,.09);'
        + 'box-shadow:0 0 0 3px rgba(56,189,248,.16),0 0 18px rgba(56,189,248,.45);opacity:1;transition:opacity 280ms ease;'
        + `left:${Math.round(r.left - 3)}px;top:${Math.round(r.top - 3)}px;`
        + `width:${Math.round(r.width + 6)}px;height:${Math.round(r.height + 6)}px;`;
      if (window.__agxRingFade) clearTimeout(window.__agxRingFade);
      window.__agxRingFade = setTimeout(() => {
        const cur = document.getElementById('__agx_target_ring');
        if (cur) cur.style.opacity = '0';
      }, 950);
    }

    if (opts.click) {
      [0, 90].forEach((delay, idx) => {
        setTimeout(() => {
          const w = document.createElement('div');
          w.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;border-radius:50%;'
            + `width:28px;height:28px;left:${Math.round(x)}px;top:${Math.round(y)}px;`
            + `border:${idx === 0 ? '2px solid #38bdf8' : '1.5px solid #93c5fd'};`
            + 'animation:__agx_ripple 420ms cubic-bezier(.16,1,.3,1) forwards;';
          document.documentElement.appendChild(w);
          setTimeout(() => w.remove(), 460);
        }, delay);
      });
    }

    window.__agxCursorFade = setTimeout(() => {
      const cur = document.getElementById('__agx_cursor');
      if (cur) cur.style.opacity = '0.28';
    }, 3400);
  };

  window.__agxUI = {setBar, moveCursor, clear};
  setBar(true, label, busy);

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
  return true;
}

function clearBarInPage() {
  if (window.__agxUI && typeof window.__agxUI.clear === 'function') {
    window.__agxUI.clear();
    return;
  }
  for (const id of ['__agx_badges', '__agx_session_bar', '__agx_cursor', '__agx_target_ring']) {
    const el = document.getElementById(id);
    if (el) el.remove();
  }
}

// ---- in the page ----------------------------------------------------------------------------------
// Everything that can be used gets a number, and keeps it for as long as the page lives: a number the model read three
// steps ago still means the same button. Numbers are never given twice in a tab.
function pageSnapshot(o) {
  const old = document.getElementById('__agx_badges');
  if (old) old.remove();
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=radio],'
    + '[role=tab],[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=option],[role=switch],[role=combobox],'
    + '[role=textbox],[role=searchbox],[role=treeitem],[contenteditable=""],[contenteditable=true],[onclick],[tabindex]:not([tabindex="-1"])';
  const R = window.__agxRefs || (window.__agxRefs = {of: new WeakMap(), el: new Map(), next: 1});
  R.next = Math.max(R.next, o.start || 1);
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const tidy = t => (t || '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  const label = el => {
    const root = el.getRootNode();
    const by = el.getAttribute('aria-labelledby');
    if (by && root.getElementById) { const t = by.split(/\s+/).map(i => root.getElementById(i)).filter(Boolean).map(e => e.innerText).join(' '); if (clean(t)) return t; }
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    if (el.id && root.querySelector) { const l = root.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l && clean(l.innerText)) return l.innerText; }
    const wrap = el.closest('label'); if (wrap && clean(wrap.innerText) && el.tagName !== 'BUTTON') return wrap.innerText;
    const tag = el.tagName;
    if (tag === 'INPUT' && ['submit', 'button', 'reset'].includes(el.type)) return el.value || el.title || el.type;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return el.placeholder || el.title || el.name || '';
    if (tag === 'SELECT') return el.title || el.name || '';
    if (el.isContentEditable) return el.getAttribute('data-placeholder') || el.title || '';
    const t = el.innerText || el.value || el.title || '';
    if (clean(t)) return t;
    const img = el.querySelector('img[alt],svg title'); return img ? (img.alt || img.textContent) : (el.getAttribute('data-tooltip') || '');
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
    return t === 'select' ? 'select' : (t === 'button' || t === 'summary' ? 'button' : 'clickable');
  };
  const all = [];
  (function walk(root) {                                  // web components keep their buttons in shadow roots
    for (const el of root.querySelectorAll('*')) {
      if (el.matches(sel)) all.push(el);
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  })(document);
  let active = document.activeElement;
  while (active && active.shadowRoot && active.shadowRoot.activeElement) active = active.shadowRoot.activeElement;
  const vh = innerHeight, out = [], seen = new Set();
  for (const el of all) {
    if (out.length >= 3000) break;
    if (el.closest('#__agx_session_bar,#__agx_badges,#__agx_cursor,#__agx_target_ring')) continue;
    if (seen.has(el) || el.closest('[aria-hidden=true]') || (el.disabled && el.tagName !== 'A')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || +st.opacity === 0) continue;
    const k = kind(el);
    if (k === 'clickable') { let p = el.parentElement, inside = false; while (p) { if (seen.has(p) && p.tagName !== 'FORM') { inside = true; break; } p = p.parentElement; } if (inside) continue; }
    const name = clean(label(el)).slice(0, 90);
    if (!name && k === 'clickable') continue;
    seen.add(el);
    const cx = r.left + Math.min(r.width / 2, 20), cy = r.top + r.height / 2;
    let now = false;
    if (cy >= 0 && cy < vh && cx >= 0 && cx < innerWidth) {
      const hit = el.getRootNode().elementFromPoint(cx, cy);
      now = !!hit && (hit === el || el.contains(hit) || hit.contains(el));
    }
    const box = el.closest('[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true],[role=listbox],[role=menu]');
    const item = {k, name, el, n: out.length, rect: r, front: !!box,
      dist: now ? 0 : r.bottom < 0 ? -r.bottom + 1 : r.top > vh ? r.top - vh + 1 : vh * 0.5};
    if (k === 'link') { const h = el.getAttribute('href') || ''; item.href = h.startsWith('javascript') ? '' : h.slice(0, 80); }
    if (['checkbox', 'radio', 'switch'].includes(k)) item.on = !!(el.checked ?? (el.getAttribute('aria-checked') === 'true'));
    if (k === 'select' && el.options) {
      item.value = clean(el.options[el.selectedIndex]?.text || '').slice(0, 40);
      item.options = [...el.options].slice(0, 12).map(x => clean(x.text).slice(0, 30));
    }
    if (['textbox', 'search', 'email', 'url', 'tel', 'number', 'password', 'date', 'combobox', 'searchbox'].includes(k)) {
      item.input = true;
      if (el.type === 'password') item.password = true;
      else item.value = clean(el.isContentEditable ? el.innerText : el.value).slice(0, 60);
      if (el === active) item.here = true;
    }
    out.push(item);
  }
  // What a person looks at comes first: an open dialog or menu, then what is on the screen, then the rest.
  const rank = i => (i.dist === 0 ? (i.front || i.here ? 0 : 1) : 2);
  const keep = new Set([...out].sort((a, b) => rank(a) - rank(b) || a.dist - b.dist || a.n - b.n).slice(0, o.max));
  const list = out.filter(i => keep.has(i)).sort((a, b) => (rank(a) ? 1 : 0) - (rank(b) ? 1 : 0) || a.n - b.n);
  for (const i of list) {
    let n = R.of.get(i.el);
    if (!n) { n = R.next++; R.of.set(i.el, n); }
    R.el.set(n, new WeakRef(i.el));
    i.ref = o.base + n;
  }
  const words = el => tidy(el ? el.innerText : '');
  const main = words(document.querySelector('main,[role=main],article'));
  const whole = words(document.body);
  const front = [...document.querySelectorAll('[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true],[role=alert],[aria-live=assertive]')]
    .filter(e => e.offsetWidth > 1).map(words).filter(Boolean).join('\n').slice(0, 1500);
  if (window.__agxUI) window.__agxUI.setBar(o.auto, '', false);
  if (o.badges && document.documentElement) {
    const box = document.createElement('div');
    box.id = '__agx_badges';
    box.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483645;';
    for (const i of list) {
      if (i.dist > 0) continue;
      const b = document.createElement('span');
      b.textContent = String(i.ref);
      b.style.cssText = 'position:fixed;font:600 10px/1 monospace;padding:1px 4px;border-radius:3px;'
        + 'background:#0284c7;color:#fff;box-shadow:0 1px 3px rgba(0,0,0,.5);'
        + 'left:' + Math.max(0, Math.round(i.rect.left)) + 'px;top:' + Math.max(0, Math.round(i.rect.top - 12)) + 'px;';
      box.appendChild(b);
    }
    document.documentElement.appendChild(box);
  }
  return {
    url: location.href, title: document.title, next: R.next, more: out.length - list.length,
    scrollY: Math.round(scrollY), height: Math.round(document.documentElement.scrollHeight), vh,
    elements: list.map(i => ({ref: i.ref, k: i.k, name: i.name, href: i.href, on: i.on, value: i.value, options: i.options,
      input: i.input, password: i.password, here: i.here, off: i.dist > 0})),
    front, text: (main.length > 400 ? main : whole).slice(0, 200000), whole: whole.slice(0, 400000),
  };
}

function pageProbe() {
  return {w: innerWidth, h: innerHeight, url: location.href,
          n: document.querySelectorAll('a[href],button,input,textarea,select,[contenteditable],[role=button]').length};
}

function pageQuiet() {                                    // resolves once the page has stopped changing for 300 ms, at most 2.5 s
  return new Promise(done => {
    let t = 0, cap = 0;
    const mo = new MutationObserver(ms => {
      if (ms.every(m => (m.target.id || '').startsWith('__agx'))) return;
      clearTimeout(t); t = setTimeout(end, 300);
    });
    const end = () => { mo.disconnect(); clearTimeout(t); clearTimeout(cap); done(true); };
    mo.observe(document, {subtree: true, childList: true, characterData: true});
    t = setTimeout(end, 300); cap = setTimeout(end, 2500);
  });
}

// One step inside the page. o.do: at (where is it), press (click without the mouse), focus, typed (read it back), enter,
// select, check, scroll, word (what is at a point).
function pageDo(o) {
  const R = window.__agxRefs;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const gone = {error: `there is no element [${o.ref}] on the page any more: use the numbers in the newest list`};
  let el = null;
  if (o.n) {
    el = R && R.el.get(o.n) ? R.el.get(o.n).deref() : null;
    if (!el || !el.isConnected) return gone;
  }
  const editable = e => !!e && (e.isContentEditable || e.tagName === 'TEXTAREA' || (e.tagName === 'INPUT'
    && !['checkbox', 'radio', 'submit', 'button', 'reset', 'image', 'file', 'range', 'color', 'hidden'].includes(e.type)));
  const secret = e => e && ((e.type || '').toLowerCase() === 'password' || /\b(cc-|one-time-code|(current|new)-password)/.test(e.autocomplete || ''));
  const activeEl = () => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; };
  const NO_SECRET = {error: 'AGX does not type passwords, card numbers or one-time codes: the user does that themselves in Chrome.'};
  const value = e => (e.isContentEditable ? e.innerText : e.value) || '';
  if (o.do === 'word') {
    const e = document.elementFromPoint(o.x, o.y);
    const b = e && (e.closest('a,button,input,select,textarea,[role],[onclick]') || e);
    return {word: b ? clean(b.getAttribute('aria-label') || b.innerText || b.value || b.title).slice(0, 90) : ''};
  }
  if (o.do === 'at') {
    if (o.typing && secret(el)) return NO_SECRET;
    let x = o.x, y = o.y, rect = null, covered = '';
    if (el) {
      el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
      const rs = el.getClientRects(), r = rs.length && rs[0].width > 1 && rs[0].height > 1 ? rs[0] : el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return {error: `[${o.ref}] cannot be used right now: it is hidden or inside a closed menu`};
      rect = {left: r.left, top: r.top, width: r.width, height: r.height};
      x = r.left + r.width / 2; y = r.top + r.height / 2;
      const hit = el.getRootNode().elementFromPoint(x, y);
      if (hit && hit !== el && !el.contains(hit) && !hit.contains(el) && !(hit.closest('label') && hit.closest('label').contains(el))) {
        covered = clean(hit.innerText || hit.getAttribute('aria-label') || hit.tagName.toLowerCase()).slice(0, 60);
      }
    }
    if (x == null || y == null) return {error: 'say which element by its number'};
    if (o.show && window.__agxUI) window.__agxUI.moveCursor(x, y, {click: !o.hover, label: o.typing ? 'Type' : o.hover ? 'Hover' : 'Click', rect});
    let ox = 0, oy = 0, w = window, reach = true;
    try {
      while (w !== w.top) {
        const fe = w.frameElement, fr = fe.getBoundingClientRect();
        ox += fr.left + fe.clientLeft; oy += fr.top + fe.clientTop; w = w.parent;
      }
    } catch { reach = false; }                            // a frame of another site: its place on the page is not known here
    return {x: Math.round(x + ox), y: Math.round(y + oy), reach, covered};
  }
  if (o.do === 'press') {
    if (!el) return {error: 'element not found'};
    const r = el.getBoundingClientRect(), at = {bubbles: true, cancelable: true, composed: true, view: window, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2};
    for (const [T, n] of [[PointerEvent, 'pointerdown'], [MouseEvent, 'mousedown'], [PointerEvent, 'pointerup'], [MouseEvent, 'mouseup']]) el.dispatchEvent(new T(n, at));
    if (el.focus) el.focus();
    el.click();
    return {ok: true};
  }
  if (o.do === 'focus') {
    let t = editable(el) ? el : null;
    if (!t && el) t = [...el.querySelectorAll('input,textarea,[contenteditable=""],[contenteditable=true]')].find(editable) || null;
    if (!t && editable(activeEl())) t = activeEl();       // a click on "To" opened the real box
    if (!t) return {error: `[${o.ref}] is not something to type into; pick a text box from the list`};
    if (secret(t)) return NO_SECRET;
    t.focus();
    if (t.isContentEditable) { const s = getSelection(), r = document.createRange(); r.selectNodeContents(t); s.removeAllRanges(); s.addRange(r); }
    else { try { t.select(); } catch {} }
    window.__agxBox = new WeakRef(t);
    return {ok: true};
  }
  if (o.do === 'typed') {
    const t = window.__agxBox && window.__agxBox.deref();
    if (!t || !t.isConnected) return {value: '', left: true};
    const want = clean(o.text), has = () => clean(value(t)).includes(want.slice(0, 200)) && (want || !clean(value(t)));
    if (!has() || o.force) {
      t.focus();
      if (t.isContentEditable) { const s = getSelection(), r = document.createRange(); r.selectNodeContents(t); s.removeAllRanges(); s.addRange(r); }
      else { try { t.select(); } catch {} }
      if (!document.execCommand(o.text ? 'insertText' : 'delete', false, o.text) || !has()) {
        if (!t.isContentEditable) {
          const p = t.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          Object.getOwnPropertyDescriptor(p, 'value').set.call(t, o.text);
        } else if (!has()) t.innerText = o.text;
        t.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, data: o.text, inputType: 'insertText'}));
        t.dispatchEvent(new Event('change', {bubbles: true}));
      }
    }
    return {value: clean(value(t)).slice(0, 120), ok: has()};
  }
  if (o.do === 'enter') {
    const t = activeEl() || document.body, k = {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true};
    const go = t.dispatchEvent(new KeyboardEvent('keydown', k)) & t.dispatchEvent(new KeyboardEvent('keypress', k));
    t.dispatchEvent(new KeyboardEvent('keyup', k));
    if (go && t.form && t.tagName === 'INPUT') t.form.requestSubmit();
    return {ok: true};
  }
  if (o.do === 'select') {
    if (!el || el.tagName !== 'SELECT') return {error: `[${o.ref}] is not a list: click it and pick from what opens`};
    const want = clean(o.option).toLowerCase(), opts = [...el.options];
    const hit = opts.find(x => clean(x.text).toLowerCase() === want || x.value.toLowerCase() === want) || opts.find(x => want && clean(x.text).toLowerCase().includes(want));
    if (!hit) return {error: `“${o.option}” is not in the list: ${opts.slice(0, 30).map(x => clean(x.text)).join(' | ')}`};
    el.value = hit.value;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    return {ok: true, said: clean(hit.text)};
  }
  if (o.do === 'state') return {on: !!(el.checked ?? (el.getAttribute('aria-checked') === 'true'))};
  if (o.do === 'scroll') {
    let box = document.scrollingElement || document.documentElement;
    if (box.scrollHeight - innerHeight < 40) {            // mail and chat apps scroll a panel, not the page
      const area = e => { const r = e.getBoundingClientRect(); return Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0)) * Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0)); };
      const inner = [...document.querySelectorAll('*')].filter(e => e.scrollHeight > e.clientHeight + 40 && e.clientHeight > 120 && /auto|scroll/.test(getComputedStyle(e).overflowY));
      box = inner.sort((a, b) => area(b) - area(a))[0] || box;
    }
    const page = Math.min(box.clientHeight || innerHeight, innerHeight) * 0.85, before = box.scrollTop;
    const to = {top: 0, bottom: box.scrollHeight, up: before - page * o.amount, down: before + page * o.amount}[o.direction];
    box.scrollTo({top: to, behavior: 'instant'});
    return {ok: true, moved: Math.round(box.scrollTop - before)};
  }
  return {error: 'unknown step ' + o.do};
}

// ---- the debugger: real mouse and keyboard input, also for a tab that is not in front ----------------
const attachedTabs = new Set();
const dialogs = [];
let quietTimer = 0;

chrome.debugger.onDetach.addListener((src, why) => {
  if (!src || !src.tabId) return;
  attachedTabs.delete(src.tabId);
  if (why === 'canceled_by_user') stoppedAt = Date.now();        // "Cancel" in Chrome's bar means stop
});
chrome.debugger.onEvent.addListener((src, method, p) => {
  if (method !== 'Page.javascriptDialogOpening') return;
  const fine = p.type === 'alert' || p.type === 'beforeunload';   // a question of the page is the user's to answer
  dialogs.push(`the page ${p.type === 'alert' ? 'said' : 'asked'}: “${(p.message || '').slice(0, 200)}”` + (fine ? '' : ' (AGX answered no)'));
  chrome.debugger.sendCommand({tabId: src.tabId}, 'Page.handleJavaScriptDialog', {accept: fine}).catch(() => {});
});

const cdp = (tabId, method, params = {}, ms = 4000) => {
  let t;
  return Promise.race([chrome.debugger.sendCommand({tabId}, method, params),
    new Promise((_, no) => { t = setTimeout(() => no(new Error(method + ' took too long')), ms); })]).finally(() => clearTimeout(t));
};

async function ensureDebugger(tabId) {
  clearTimeout(quietTimer);
  quietTimer = setTimeout(() => {                                 // Chrome's "is debugging this browser" bar goes when AGX rests
    for (const id of [...attachedTabs]) chrome.debugger.detach({tabId: id}).catch(() => {});
    attachedTabs.clear();
  }, 25000);
  if (attachedTabs.has(tabId)) return true;
  try {
    await chrome.debugger.attach({tabId}, '1.3');
  } catch (e) {
    if (!/already attached/i.test(String(e))) return false;       // DevTools are open there, or a page Chrome protects
  }
  try {
    await cdp(tabId, 'Page.enable');
    await cdp(tabId, 'Emulation.setFocusEmulationEnabled', {enabled: true});   // a tab in the background takes input like one in front
  } catch { return false; }
  attachedTabs.add(tabId);
  return true;
}

const lastPos = new Map();

async function cdpMove(tabId, tx, ty, seen) {
  if (!seen) {                                            // at the back Chrome takes one movement a second: straight there, no waiting
    cdp(tabId, 'Input.dispatchMouseEvent', {type: 'mouseMoved', x: tx, y: ty}).catch(() => {});
    return;
  }
  const a = lastPos.get(tabId) || {x: Math.max(20, tx - 140), y: Math.max(20, ty - 90)};
  const steps = 5;
  for (let i = 1; i <= steps; i++) {
    const t = 1 - (1 - i / steps) ** 3;
    await cdp(tabId, 'Input.dispatchMouseEvent', {type: 'mouseMoved', x: Math.round(a.x + (tx - a.x) * t), y: Math.round(a.y + (ty - a.y) * t)});
  }
  lastPos.set(tabId, {x: tx, y: ty});
}

async function cdpClick(tabId, x, y, seen) {
  await cdpMove(tabId, x, y, seen);
  const b = {x, y, button: 'left', clickCount: 1};
  await cdp(tabId, 'Input.dispatchMouseEvent', {...b, type: 'mousePressed', buttons: 1});
  await new Promise(r => setTimeout(r, 35));
  await cdp(tabId, 'Input.dispatchMouseEvent', {...b, type: 'mouseReleased'});
}

const KEYS = {Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, Space: 32, PageUp: 33, PageDown: 34, End: 35, Home: 36,
              ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40};
const KEY_WORDS = {ctrl: 'Control', control: 'Control', cmd: 'Meta', meta: 'Meta', shift: 'Shift', alt: 'Alt', esc: 'Escape', return: 'Enter',
                   del: 'Delete', up: 'ArrowUp', down: 'ArrowDown', left: 'ArrowLeft', right: 'ArrowRight', pgup: 'PageUp', pgdn: 'PageDown'};

function keyEvent(said) {
  const parts = String(said || 'Enter').trim().split('+').map(p => p.trim()).filter(Boolean)
    .map(p => KEY_WORDS[p.toLowerCase()] || Object.keys(KEYS).find(k => k.toLowerCase() === p.toLowerCase()) || p);
  const main = parts.pop(), bits = {Alt: 1, Control: 2, Meta: 4, Shift: 8};
  let modifiers = 0;
  for (const m of parts) { if (!bits[m]) return null; modifiers |= bits[m]; }
  const plain = !(modifiers & 7);
  if (KEYS[main]) {
    const text = !plain ? '' : {Enter: '\r', Space: ' '}[main] || '';
    return {key: main === 'Space' ? ' ' : main, code: main, windowsVirtualKeyCode: KEYS[main], modifiers, ...(text ? {text} : {})};
  }
  if (!/^[A-Za-z0-9]$/.test(main || '')) return null;
  const up = main.toUpperCase();
  return {key: modifiers & 8 ? up : main, code: (/\d/.test(main) ? 'Digit' : 'Key') + up, windowsVirtualKeyCode: up.charCodeAt(0), modifiers,
          ...(plain ? {text: modifiers & 8 ? up : main} : {}), ...(modifiers === 2 && up === 'A' ? {commands: ['selectAll']} : {})};
}

async function cdpKey(tabId, said) {
  const k = keyEvent(said);
  if (!k) return {error: 'press takes one key like Enter, Escape, Tab, ArrowDown, PageDown or Control+Enter'};
  await cdp(tabId, 'Input.dispatchKeyEvent', {...k, type: k.text ? 'keyDown' : 'rawKeyDown'});
  const {text, commands, ...up} = k;
  await cdp(tabId, 'Input.dispatchKeyEvent', {...up, type: 'keyUp'});
  return {ok: true};
}

async function waitForTab(tabId, maxMs = 8000) {
  const end = Date.now() + maxMs;
  while (Date.now() < end) {
    try {
      const t = await chrome.tabs.get(tabId);
      if (t && t.status === 'complete') return t;
    } catch { break; }
    await new Promise(r => setTimeout(r, 120));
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
  if (e.here) s += ' (the cursor is here)';
  if (e.off) s += ' ·';
  return s;
}

const isInternalUrl = u => /^(chrome|chrome-extension|chrome-search|devtools|about|edge|view-source):/i.test(u || '');

// Pages of this computer and the home network are not AGX's business, its own dashboard least of all. (AGX checks the names
// that need looking up; this is for what can be told from the address.)
function staysOff(url, cmd, cfg) {
  let u;
  try { u = new URL(url); } catch { return false; }
  if (!/^https?:$/.test(u.protocol)) return false;
  if (u.origin === new URL(cfg.url).origin || (u.port === new URL(cfg.url).port && /^(127\.|localhost$|\[::1\])/.test(u.hostname))) return true;
  if (cmd.local) return false;
  return /^(localhost|.*\.(localhost|local|lan|internal|home|ts\.net)|0\.|127\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|\[.*)/i.test(u.hostname);
}
const OFF = 'this tab is on your own computer or network; AGX does not read or use pages there. Open a public site instead.';

// ---- the tab AGX works in ----------------------------------------------------------------------------
// AGX has one tab, in the blue "AGX" group, and stays in it whatever the user looks at meanwhile. It opens its own; one of
// the user's becomes it when they point at it ("this page", or a tab by number), and is never navigated away from.
const REST_MS = 15 * 60 * 1000;
const FRAME = 10000;                                      // [30012] is number 12 in the third frame
let work = null;                                          // {id, own, at, next, frames}
let stoppedAt = 0;
const windowGroups = new Map();

async function loadWork() {
  try { work = (await chrome.storage.session.get(['agxWork'])).agxWork || null; } catch {}
}

async function saveWork() {
  try { await chrome.storage.session.set({agxWork: work}); } catch {}
}

async function workTab() {
  if (!work) return null;
  const tab = await chrome.tabs.get(work.id).catch(() => null);
  if (!tab || Date.now() - work.at > REST_MS) { await release(); return null; }
  return tab;
}

async function takeTab(tab, own) {
  if (work && work.id === tab.id) return;
  if (work) await release();
  work = {id: tab.id, own, at: Date.now(), next: {}, frames: [0]};
  await saveWork();
}

async function release() {
  const id = work && work.id;
  work = null;
  await saveWork();
  if (id == null) return;
  if (attachedTabs.has(id)) chrome.debugger.detach({tabId: id}).catch(() => {});
  attachedTabs.delete(id);
  lastPos.delete(id);
  await chrome.scripting.executeScript({target: {tabId: id}, func: clearBarInPage}).catch(() => {});
  if (chrome.tabs.ungroup) await chrome.tabs.ungroup([id]).catch(() => {});
}

async function frontTab() {                               // the tab the user is looking at, in a normal window
  const wins = await chrome.windows.getAll({populate: true, windowTypes: ['normal']}).catch(() => []);
  const last = await chrome.windows.getLastFocused({windowTypes: ['normal']}).catch(() => null);
  const win = wins.find(w => w.focused) || wins.find(w => last && w.id === last.id) || wins[0];
  return win ? win.tabs.find(t => t.active) || null : null;
}

async function groupTab(tab) {
  if (!tab || !chrome.tabs.group || !chrome.tabGroups) return;
  try {
    const none = chrome.tabGroups.TAB_GROUP_ID_NONE ?? -1;
    if (tab.pinned) return;
    if (tab.groupId != null && tab.groupId !== none) return;       // in AGX's group already, or in one of the user's: left there
    const mine = (await chrome.tabGroups.query({windowId: tab.windowId}).catch(() => [])).find(g => g.title === 'AGX');
    const gid = await chrome.tabs.group(mine ? {groupId: mine.id, tabIds: [tab.id]} : {tabIds: [tab.id], createProperties: {windowId: tab.windowId}});
    windowGroups.set(tab.windowId, gid);
    await chrome.tabGroups.update(gid, {title: 'AGX', color: 'blue', collapsed: false}).catch(() => {});
  } catch {}
}

async function visuals(tabId, label = '', busy = false) {       // only for eyes that are there: Chrome slows the page's clock in a tab at the back
  if (!((await chrome.tabs.get(tabId).catch(() => null)) || {}).active) return;
  await withTimeout(chrome.scripting.executeScript({target: {tabId}, func: installAgxVisuals, args: [true, label, !!busy]}).catch(() => {}), 1500);
}

function stepLabel(cmd) {
  return {read: 'Reading', find: 'Searching', click: 'Clicking', hover: 'Pointing', type: 'Typing', scroll: 'Scrolling', open: 'Opening',
          press: 'Key ' + (cmd.key || cmd.text || 'Enter'), select: 'Choosing', check: 'Ticking', screenshot: 'Taking a picture',
          back: 'Going back', forward: 'Going forward', reload: 'Loading again'}[cmd.action] || 'Working';
}

const inFrame = async (tabId, frameId, func, args = [], ms = 6000) => {
  const r = await withTimeout(chrome.scripting.executeScript({target: {tabId, frameIds: [frameId]}, func, args}), ms, null);
  return r && r[0] ? r[0].result : null;
};

function place(ref) {                                     // a number from the list: which frame, and which number there
  const n = parseInt(String(ref).replace(/[^\d]/g, ''), 10);
  if (!n) return null;
  const frameId = (work.frames || [0])[Math.floor(n / FRAME)];
  return frameId == null ? null : {ref: n, n: n % FRAME, frameId};
}

async function look(tab, cmd, cfg, chars) {
  const probes = await withTimeout(chrome.scripting.executeScript({target: {tabId: tab.id, allFrames: true}, func: pageProbe}).catch(() => null), 4000, null) || [];
  const others = probes.filter(p => p.frameId && p.result && p.result.w > 80 && p.result.h > 40 && (p.result.n || 0) && !staysOff(p.result.url, cmd, cfg)).slice(0, 5);
  for (const p of others) if (!work.frames.includes(p.frameId)) work.frames.push(p.frameId);
  const snap = async (frameId, max) => {
    const s = await inFrame(tab.id, frameId, pageSnapshot, [{max, auto: true, badges: tab.active, base: work.frames.indexOf(frameId) * FRAME, start: work.next[frameId] || 1}]);
    if (s) work.next[frameId] = s.next;
    return s;
  };
  const s = await snap(0, 150) || {};
  const parts = await Promise.all(others.map(p => snap(p.frameId, 50)));
  await saveWork();
  const els = [...(s.elements || []), ...parts.flatMap(p => (p ? p.elements : []))];
  const inner = parts.filter(p => p && p.text).map(p => `\n(in a frame of ${new URL(p.url).hostname || 'the page'}:)\n${p.text.slice(0, 4000)}`).join('');
  const text = (s.front ? `(in front:)\n${s.front}\n(the page:)\n` : '') + (s.text || '') + inner, from = Math.max(0, cmd.offset || 0);
  const left = text.length - from - chars;
  return {s, whole: (s.whole || '') + inner, out: {
    url: s.url || tab.url, title: s.title || tab.title,
    scroll: `${s.scrollY || 0} of ${Math.max((s.height || 0) - (s.vh || 0), 0)} px`,
    elements: (els.map(fmtElement).join('\n') || '(nothing to click or type into)') + (s.more > 0 ? `\n(+${s.more} more: scroll to reach them)` : '')
      + (els.some(e => e.off) ? '\n(· = not visible right now)' : ''),
    refs_meta: els.map(e => ({ref: e.ref, k: e.k, name: e.name})),
    text: text.slice(from, from + chars) + (left > 0 ? ` … (${left} more characters: read with offset ${from + chars})` : ''),
    via: 'chrome-extension',
  }};
}

async function openPage(cmd, tab) {
  if (tab && work.own && !cmd.new_tab) return await chrome.tabs.update(tab.id, {url: cmd.url});
  const wins = await chrome.windows.getAll({windowTypes: ['normal']}).catch(() => []);
  const last = await chrome.windows.getLastFocused({windowTypes: ['normal']}).catch(() => null);
  const win = wins.find(w => w.focused) || wins.find(w => last && w.id === last.id) || wins[0];
  let made;
  if (win) made = await chrome.tabs.create({url: cmd.url, windowId: win.id, active: false});
  else made = (await chrome.windows.create({url: cmd.url, focused: false})).tabs[0];
  await takeTab(made, true);
  return made;
}

async function runCmd(cmd, cfg) {
  const act = cmd.action;
  if (Date.now() - stoppedAt < 30000) return {error: 'The user pressed Cancel in Chrome: stop here and tell them so.'};
  if (act === 'tabs') {
    let all = await chrome.tabs.query({windowType: 'normal'}).catch(() => []);
    const mine = await workTab(), front = await frontTab();
    return {tabs: all.map((t, i) => ({tab: i + 1, title: t.title, url: t.url, current: !!mine && t.id === mine.id, in_front: !!front && t.id === front.id}))};
  }
  let tab = await workTab(), note = '';
  if (act === 'open') {
    if (staysOff(cmd.url, cmd, cfg)) return {error: OFF};
    tab = await openPage(cmd, tab);
    await new Promise(r => setTimeout(r, 250));
  } else if (act === 'tab') {
    const all = await chrome.tabs.query({windowType: 'normal'}).catch(() => []);
    tab = all[(cmd.tab || 0) - 1];
    if (!tab) return {error: `there are ${all.length} tabs; say which one by its number in tabs`};
    if (staysOff(tab.url, cmd, cfg)) return {error: OFF};
    await takeTab(tab, false);
  } else if (!tab) {                                      // nothing of its own yet: the page the user is looking at
    tab = await frontTab();
    if (!tab || isInternalUrl(tab.url) || staysOff(tab.url, cmd, cfg)) return {error: 'AGX has no page yet: open one, or pick one of the user\'s tabs with tabs and tab'};
    await takeTab(tab, false);
  }
  work.at = Date.now();
  const id = tab.id;
  if (act === 'close_tab') {
    await chrome.tabs.remove(id);
    work = null;
    await saveWork();
    return {note: 'closed the tab', title: tab.title};
  }
  tab = (await waitForTab(id, act === 'open' ? 12000 : 8000)) || tab;
  if (staysOff(tab.url, cmd, cfg)) return {error: OFF};
  if (isInternalUrl(tab.url) && !['open', 'back', 'forward', 'wait', 'show'].includes(act)) return {error: 'this is a page of the browser itself; open a website first'};
  if (cmd.on_host && ['click', 'type', 'select', 'check', 'press', 'hover'].includes(act) && new URL(tab.url).hostname !== cmd.on_host) {
    return {error: `the tab is on ${new URL(tab.url).hostname} now, not on ${cmd.on_host} any more: read it before you act on it`};
  }
  await groupTab(tab);
  dialogs.length = 0;
  work.popup = null;
  work.acting = act === 'click' || act === 'press' || !!cmd.submit;
  const live = isInternalUrl(tab.url) ? false : await ensureDebugger(id);
  if (!isInternalUrl(tab.url)) await visuals(id, stepLabel(cmd), true);

  if (act === 'show') {
    const w = await chrome.windows.get(tab.windowId).catch(() => null);
    await chrome.windows.update(tab.windowId, {focused: true, ...(w && w.state === 'minimized' ? {state: 'normal'} : {})}).catch(() => {});
    await chrome.tabs.update(id, {active: true}).catch(() => {});
  } else if (act === 'back' || act === 'forward' || act === 'reload') {
    try { await {back: chrome.tabs.goBack, forward: chrome.tabs.goForward, reload: chrome.tabs.reload}[act](id); } catch { note = 'there is no page to go ' + act + ' to'; }
    await new Promise(r => setTimeout(r, 250));
  } else if (act === 'wait') {
    const end = Date.now() + Math.min(Math.max((cmd.seconds || (cmd.text ? 10 : 2)) * 1000, 200), 12000);
    const want = (cmd.text || '').toLowerCase();
    let there = false;
    while (Date.now() < end && !there) {
      await new Promise(r => setTimeout(r, 250));
      if (want) there = !!await inFrame(id, 0, w => document.body.innerText.toLowerCase().includes(w), [want], 2000);
    }
    if (want) note = there ? `“${cmd.text}” is there` : `“${cmd.text}” did not appear`;
  } else if (act === 'screenshot') {
    await inFrame(id, 0, clearBarInPage, [], 1500);
    let data = null;
    if (live) data = await cdp(id, 'Page.captureScreenshot', {format: 'png', captureBeyondViewport: !!cmd.full}, 6000).catch(() => null);
    const shot = data ? 'data:image/png;base64,' + data.data : tab.active ? await chrome.tabs.captureVisibleTab(tab.windowId, {format: 'png'}).catch(() => null) : null;
    await visuals(id);
    return shot ? {image_data_url: shot, url: tab.url, title: tab.title, via: 'chrome-extension'} : {error: 'Chrome gave no picture of this tab; call show, then try again'};
  } else if (act === 'press') {
    if (!live) return {error: 'the keyboard cannot be used on this tab (are its DevTools open?)'};
    const r = await cdpKey(id, cmd.key || cmd.text);
    if (r.error) return r;
    note = `pressed ${cmd.key || cmd.text || 'Enter'}`;
  } else if (act === 'scroll') {
    const direction = ['up', 'down', 'top', 'bottom'].includes(cmd.direction) ? cmd.direction : 'down';
    const r = await inFrame(id, 0, pageDo, [{do: 'scroll', direction, amount: Math.min(Math.max(cmd.amount || 1, 1), 10)}]);
    note = r && r.moved === 0 ? `cannot scroll ${direction} any further` : `scrolled ${direction}`;
  } else if (['click', 'hover', 'type', 'select', 'check'].includes(act)) {
    const at = cmd.ref != null ? place(cmd.ref) : cmd.x != null && cmd.y != null && ['click', 'hover'].includes(act) ? {frameId: 0} : null;
    if (!at) return {error: cmd.ref != null ? `there is no element [${cmd.ref}]: use the numbers in the newest list` : 'say which element by its number, e.g. ref 7'};
    const step = (what, more = {}) => inFrame(id, at.frameId, pageDo, [{do: what, ref: at.ref, n: at.n, show: tab.active, ...more}]);
    if (act === 'select') {
      const r = await step('select', {option: cmd.option || cmd.text || ''});
      if (!r || r.error) return r || {error: 'the page did not answer'};
      note = `chose “${r.said}”`;
    } else {
      if (act === 'check') {
        const is = await step('state');
        if (!is || is.error) return is || {error: 'the page did not answer'};
        if (is.on === (cmd.on !== false)) note = `[${at.ref}] was ${is.on ? 'ticked' : 'unticked'} already`;
      }
      if (!note) {
        const loc = await step('at', {x: cmd.x, y: cmd.y, hover: act === 'hover', typing: act === 'type'});
        if (!loc || loc.error) return loc || {error: 'the page did not answer'};
        const {x, y} = loc, byMouse = live && loc.reach && !(loc.covered && at.n);
        if (act === 'hover') { if (byMouse) await cdpMove(id, x, y, tab.active); }
        else if (byMouse) await cdpClick(id, x, y, tab.active);
        else { const r = await step('press'); if (!r || r.error) return r || {error: 'the page did not answer'}; }
        const said = at.ref ? `[${at.ref}]` : `(${cmd.x}, ${cmd.y})`;
        note = {click: 'clicked ', hover: 'pointed at ', check: cmd.on === false ? 'unticked ' : 'ticked '}[act] + said;
        if (loc.covered && at.n) note += ` (it lies behind “${loc.covered}”)`;
        if (act === 'type') {
          const text = String(cmd.text || ''), box = await step('focus');
          if (!box || box.error) return box || {error: 'the page did not answer'};
          const keys = live && at.frameId === 0;
          if (keys && text) await cdp(id, 'Input.insertText', {text}).catch(() => {});
          const got = await step('typed', {text}) || {};
          note = `typed into ${said}` + (got.value ? `; it now says “${got.value}”` : '');
          if (cmd.submit) {
            const r = keys ? await cdpKey(id, 'Enter') : await step('enter');
            if (r && r.error) return r;
            note += ' and pressed Enter';
          }
        }
      }
    }
  }
  // Let the page react, follow a tab the click opened, then look.
  await new Promise(r => setTimeout(r, 150));
  if (work) work.acting = false;
  if (work && work.popup) {
    const t = await waitForTab(work.popup);
    if (t && !staysOff(t.url || t.pendingUrl, cmd, cfg)) { await takeTab(t, true); note += '; it opened a new tab, which this is'; await groupTab(t); }
  }
  tab = (await waitForTab(work ? work.id : id)) || tab;
  if (staysOff(tab.url, cmd, cfg)) return {error: OFF};
  if (isInternalUrl(tab.url)) return {url: tab.url, title: tab.title, elements: '(an empty page: open a website)', text: '', note, via: 'chrome-extension'};
  await inFrame(tab.id, 0, pageQuiet, [], 3000);
  await visuals(tab.id);
  const {out, whole} = await look(tab, cmd, cfg, act === 'read' ? 12000 : 3500);
  if (act === 'find') {
    const q = (cmd.text || '').toLowerCase(), low = whole.toLowerCase(), hits = [];
    let count = 0;
    for (let i = q ? low.indexOf(q) : -1; i >= 0; i = low.indexOf(q, i + q.length)) {
      if (count++ < 8) hits.push(whole.slice(Math.max(0, i - 160), i + 220).replace(/\n/g, ' '));
    }
    return {url: out.url, title: out.title, count, matches: hits, via: 'chrome-extension'};
  }
  if (note) out.note = note.replace(/^; /, '');
  if (dialogs.length) out.dialogs = dialogs.splice(0);
  return out;
}

async function pointWord(cmd) {                           // what is at (x, y), so that AGX can name it when it asks
  const tab = await workTab();
  return tab ? await inFrame(tab.id, 0, pageDo, [{do: 'word', x: cmd.x, y: cmd.y}], 2000) || {} : {};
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
    if (Date.now() - pollStartedAt > 32000) {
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
    if (cmd && cmd.build) {
      if (build && build !== cmd.build && !cmd.id) { chrome.runtime.reload(); return; }
      build = build || cmd.build;
    }
    if (cmd && cmd.id) {
      let out;
      try {
        out = await withTimeout(cmd.action === 'word' ? pointWord(cmd) : runCmd(cmd, cfg), 24000, {error: 'the page took too long; read it again'});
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
      const tab = await workTab();
      sendResponse({connected, tab: tab ? {title: tab.title, url: tab.url} : null});
    })();
    return true;
  }
  if (msg && msg.type === 'agx_kick') {
    kick(true);
    sendResponse({ok: true});
    return true;
  }
  if (msg && msg.type === 'agx_clear_session') {
    release().then(() => sendResponse({ok: true}));
    return true;
  }
  return false;
});

try {
  chrome.tabs.onCreated.addListener(t => { if (work && (t.openerTabId === work.id || (work.acting && !isInternalUrl(t.pendingUrl || t.url)))) work.popup = t.id; });
  chrome.tabs.onRemoved.addListener(id => {
    if (work && work.id === id) { work = null; saveWork(); }
    attachedTabs.delete(id);
    lastPos.delete(id);
  });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'local') {
      if (changes.enabled && changes.enabled.newValue === false) release();
      kick(true);
    }
  });
} catch {}

try {
  chrome.alarms.create('agx_keepalive', {periodInMinutes: 0.5});
  chrome.alarms.onAlarm.addListener(a => { if (a && a.name === 'agx_keepalive') kick(); });
} catch {}

loadWork().then(() => poll());
