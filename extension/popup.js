const $ = id => document.getElementById(id);

async function refresh() {
  const cfg = await chrome.storage.local.get(['url', 'token', 'enabled']);
  $('url').value = cfg.url || 'http://127.0.0.1:8765';
  $('tok').value = cfg.token || '';
  $('en').checked = cfg.enabled !== false;
  const st = await chrome.runtime.sendMessage({type: 'agx_status'}).catch(() => null);
  const ok = !!(st && st.connected);
  $('dot').className = 'dot' + (ok ? ' on' : '');
  $('status').textContent = ok ? 'Connected to AGX' : (cfg.token ? 'Waiting for AGX…' : 'Paste your AGX token to connect');
}

$('save').onclick = async () => {
  await chrome.storage.local.set({
    url: ($('url').value || 'http://127.0.0.1:8765').replace(/\/+$/, ''),
    token: $('tok').value.trim(),
    enabled: $('en').checked,
  });
  await chrome.runtime.sendMessage({type: 'agx_kick'}).catch(() => {});
  setTimeout(refresh, 300);
};

refresh();
