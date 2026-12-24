const $ = id => document.getElementById(id);
async function refresh() {
  const cfg = await chrome.storage.local.get(['url', 'token', 'enabled']);
  $('url').value = cfg.url || 'http://127.0.0.1:8765';
  $('tok').value = cfg.token || '';
  $('en').checked = cfg.enabled !== false;
  const st = await chrome.runtime.sendMessage({type: 'agx_status'}).catch(() => null);
  const ok = !!(st && st.connected);
  $('dot').className = 'dot' + (ok ? ' on' : '');
  $('status').textContent = cfg.enabled === false ? 'Switched off'
    : ok ? 'Connected'
    : (cfg.token ? 'Waiting for AGX…' : 'Paste AGX token or open dashboard');
  if (st && st.tab && st.tab.title) {
    $('tabinfo').textContent = `Working in: ${st.tab.title}`;
    $('tabinfo').title = st.tab.url || '';
  } else {
    $('tabinfo').textContent = 'Not working in any tab now';
  }
}

async function saveCfg() {
  await chrome.storage.local.set({
    url: ($('url').value || 'http://127.0.0.1:8765').replace(/\/+$/, ''),
    token: $('tok').value.trim(),
    enabled: $('en').checked,
  });
  await chrome.runtime.sendMessage({type: 'agx_kick'}).catch(() => {});
  setTimeout(refresh, 250);
}

$('save').onclick = saveCfg;
$('en').onchange = saveCfg;

$('clear').onclick = async () => {
  await chrome.runtime.sendMessage({type: 'agx_clear_session'}).catch(() => {});
  setTimeout(refresh, 150);
};

refresh();
