const DEFAULT_URL = 'https://mailmasters.app';
const t = k => chrome.i18n.getMessage(k);
for (const el of document.querySelectorAll('[data-t]')) el.textContent = t(el.dataset.t);
const input = document.getElementById('url'), msg = document.getElementById('msg');
chrome.storage.sync.get({ url: DEFAULT_URL }).then(v => { input.value = v.url; });

document.getElementById('save').addEventListener('click', async () => {
  let u;
  try { u = new URL(input.value.trim() || DEFAULT_URL); } catch { msg.textContent = t('optBad'); return; }
  const local = u.hostname === 'localhost' || u.hostname === '127.0.0.1';
  if (u.protocol !== 'https:' && !(local && u.protocol === 'http:')) { msg.textContent = t('optBad'); return; }
  // izin yalnız yazılan adres için istenir (kullanıcı eylemi içinde)
  const ok = u.origin === DEFAULT_URL || await chrome.permissions.request({ origins: [(local ? `${u.protocol}//${u.hostname}` : u.origin) + '/*'] });
  if (!ok) { msg.textContent = t('optDenied'); return; }
  await chrome.storage.sync.set({ url: u.origin });
  input.value = u.origin;
  msg.textContent = t('optSaved');
});
