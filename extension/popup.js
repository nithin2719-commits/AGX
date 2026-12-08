const $ = id => document.getElementById(id);
let curAuto = true;

async function refresh() {
  const cfg = await chrome.storage.local.get(['url', 'token', 'enabled', 'autoMode']);
  curAuto = cfg.autoMode !== false;
  $('url').value = cfg.url || 'http://127.0.0.1:8765';
  $('tok').value = cfg.token || '';
  $('en').checked = cfg.enabled !== false;
  $('m-auto').classList.toggle('on', curAuto);
  $('m-manual').classList.toggle('on', !curAuto);
  const st = await chrome.runtime.sendMessage({type: 'agx_status'}).catch(() => null);
  const ok = !!(st && st.connected);
  $('dot').className = 'dot' + (ok ? ' on' : '');
  const mb = $('modebadge');
  mb.textContent = curAuto ? 'AUTO' : 'MANUAL';
  mb.className = 'badge' + (curAuto ? ' auto' : '');
  $('status').textContent = !cfg.enabled ? 'Disabled'
    : ok ? `Connected · ${curAuto ? 'Auto' : 'Manual'} mode`
    : (cfg.token ? 'Waiting for AGX…' : 'Paste AGX token or open dashboard');
  if (st && st.tab && st.tab.title) {
    $('tabinfo').textContent = `Working tab: ${st.windowState ? st.windowState + ' · ' : ''}${st.tab.title}`;
    $('tabinfo').title = st.tab.url || '';
  } else {
    $('tabinfo').textContent = 'No working tab attached';
  }
}

async function saveCfg() {
  await chrome.storage.local.set({
    url: ($('url').value || 'http://127.0.0.1:8765').replace(/\/+$/, ''),
    token: $('tok').value.trim(),
    enabled: $('en').checked,
    autoMode: curAuto,
  });
  await chrome.runtime.sendMessage({type: 'agx_kick'}).catch(() => {});
  setTimeout(refresh, 250);
}

$('save').onclick = saveCfg;
$('en').onchange = saveCfg;
$('m-auto').onclick = () => { curAuto = true; saveCfg(); };
$('m-manual').onclick = () => { curAuto = false; saveCfg(); };

$('clear').onclick = async () => {
  await chrome.runtime.sendMessage({type: 'agx_clear_session'}).catch(() => {});
  setTimeout(refresh, 150);
};

refresh();
