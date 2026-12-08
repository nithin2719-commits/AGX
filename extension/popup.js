const $ = id => document.getElementById(id);

async function refresh() {
  const cfg = await chrome.storage.local.get(['url', 'token', 'enabled', 'autoMode']);
  const auto = cfg.autoMode !== false;
  $('url').value = cfg.url || 'http://127.0.0.1:8765';
  $('tok').value = cfg.token || '';
  $('en').checked = cfg.enabled !== false;
  $('auto').checked = auto;
  const st = await chrome.runtime.sendMessage({type: 'agx_status'}).catch(() => null);
  const ok = !!(st && st.connected);
  $('dot').className = 'dot' + (ok ? ' on' : '');
  const mb = $('modebadge');
  mb.textContent = auto ? 'AUTO' : 'MANUAL';
  mb.className = 'badge' + (auto ? ' auto' : '');
  $('status').textContent = !cfg.enabled ? 'Disabled'
    : ok ? `Connected to AGX (${auto ? 'auto mode' : 'manual'})`
    : (cfg.token ? 'Waiting for AGX…' : 'Paste your AGX token or open AGX dashboard');
  if (st && st.tab && st.tab.title) {
    $('tabinfo').textContent = `${st.windowState ? st.windowState + ' · ' : ''}${st.tab.title}`;
    $('tabinfo').title = st.tab.url || '';
  } else {
    $('tabinfo').textContent = 'No active tab detected';
  }
}

$('save').onclick = async () => {
  await chrome.storage.local.set({
    url: ($('url').value || 'http://127.0.0.1:8765').replace(/\/+$/, ''),
    token: $('tok').value.trim(),
    enabled: $('en').checked,
    autoMode: $('auto').checked,
  });
  await chrome.runtime.sendMessage({type: 'agx_kick'}).catch(() => {});
  setTimeout(refresh, 250);
};

$('auto').onchange = $('en').onchange = () => $('save').click();

$('clear').onclick = async () => {
  await chrome.runtime.sendMessage({type: 'agx_clear_session'}).catch(() => {});
  setTimeout(refresh, 150);
};

refresh();
