// Mail Masters araç çubuğu eklentisi: okunmamış ileti sayısını rozet olarak gösterir, tıklanınca Mail Masters'ı açar.
// Sunucudan yalnız /api/unread okunur (tarayıcıdaki oturum çereziyle); ileti içeriği, adres ya da parola eklentiye gelmez, hiçbir yere gönderilmez.
const DEFAULT_URL = 'https://mailmasters.app';
const t = (key, arg) => chrome.i18n.getMessage(key, arg === undefined ? undefined : [String(arg)]);
const icons = on => ({ 16: `icons/${on ? '' : 'off-'}16.png`, 32: `icons/${on ? '' : 'off-'}32.png` });

async function baseUrl() {
  const { url } = await chrome.storage.sync.get({ url: DEFAULT_URL });
  return String(url || DEFAULT_URL).replace(/\/+$/, '');
}

async function paint(state, unread = 0) {
  const signedIn = state === 'in';
  await chrome.action.setIcon({ path: icons(signedIn) });
  await chrome.action.setBadgeText({ text: signedIn && unread > 0 ? (unread > 999 ? '999+' : String(unread)) : '' });
  await chrome.action.setTitle({ title: 'Mail Masters — ' + (signedIn ? (unread > 0 ? t('unread', unread) : t('none')) : state === 'out' ? t('signin') : t('offline')) });
}

let turn = 0;
async function check() {
  const mine = ++turn;                                               // eski (yavaş) yanıt yenisinin üstüne yazmasın
  const show = (...a) => (mine === turn ? paint(...a) : null);
  try {
    const r = await fetch((await baseUrl()) + '/api/unread', { credentials: 'include', cache: 'no-store' });
    if (r.status === 401) return show('out');
    if (!r.ok) throw new Error(String(r.status));
    return show('in', Number((await r.json()).unread) || 0);
  } catch {
    return show('off');
  }
}

function schedule() {
  chrome.action.setBadgeBackgroundColor({ color: '#4f46e5' });
  chrome.action.setBadgeTextColor?.({ color: '#ffffff' });
  chrome.alarms.create('check', { periodInMinutes: 1 });
  check();
}

chrome.runtime.onInstalled.addListener(schedule);
chrome.runtime.onStartup.addListener(schedule);
chrome.alarms.onAlarm.addListener(a => { if (a.name === 'check') check(); });
chrome.storage.onChanged.addListener((changes, area) => { if (area === 'sync' && changes.url) check(); });

// Mail Masters sekmesinde bir şey olunca (oturum açma, ileti okuma) rozet beklemeden yenilensin
let soon = 0;
chrome.tabs.onUpdated.addListener(async (id, info, tab) => {
  if (info.status !== 'complete' && !info.title) return;
  if (!tab.url || !tab.url.startsWith(await baseUrl())) return;       // url yalnız izinli adreste görünür
  clearTimeout(soon);
  soon = setTimeout(check, 1500);
});

chrome.action.onClicked.addListener(async () => {
  const base = await baseUrl();
  const [tab] = await chrome.tabs.query({ url: base + '/*' });
  if (tab) {
    await chrome.tabs.update(tab.id, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
  } else {
    await chrome.tabs.create({ url: base + '/' });
  }
  check();
});
