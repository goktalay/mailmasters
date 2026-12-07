// Mail Masters uygulama kabuğu: oturum, görünüm geçişi, arka plan eşitleme takibi, takvim uyarıları.
import { del, get, patch, post, setExpiredHandler } from './api.js';
import { initLogin } from './auth.js';
import { calendarView } from './calendar.js';
import { compose } from './compose.js';
import { openMessage } from './mailpane.js';
import { $, fail, h, icon, keyFree, menu, modal, splitter, store, toast } from './ui.js';
import { projectsView } from './projects.js';
import { shoppingView } from './shopping.js';
import { initStatusbar } from './statusbar.js';
import { aiView } from './ai.js';
import { mapView } from './map.js';
import { accountsView, contactsView, filesView, foldersView, searchView } from './views.js';
import { contactDialog, eventDialog } from './wizard.js';

const VIEWS = [
  ['accounts', 'Hesaplar', 'mail', accountsView], ['folders', 'Klasörler', 'folder', foldersView], ['projects', 'Projeler', 'briefcase', projectsView], ['shopping', 'Alışveriş', 'cart', shoppingView], ['contacts', 'Kişiler', 'users', contactsView],
  ['files', 'Dosyalar', 'file', filesView], ['calendar', 'Takvim', 'calendar', calendarView], ['map', 'Harita', 'pin', mapView], ['search', 'Arama', 'search', searchView], ['ai', 'AI', 'spark', aiView],
];
const app = $('#app');
let statusbar = null, user = null, view = null, viewName = '', accountsCache = null, changeTimer = 0, changeFull = false, pollTimer = 0;
const running = new Set(), seenRun = {};
let polled = false;
let fresh = 0;       // eşitlemeyle gelen, listeye henüz yansıtılmamış ileti sayısı

/** Yeni ileti gelince liste kendiliğinden yenilenmez (seçimler bozulmasın); üstte "Tümünü yenile" düğmesi çıkar. */
function setFresh(n) {
  fresh = n;
  const b = $('#btn-fresh');
  b.hidden = !n;
  if (n) { b.replaceChildren(icon('refresh'), `${n} yeni ileti · Tümünü yenile`); b.title = 'Listeleri yeni iletilerle yenile'; }
}

const ctx = {
  pane: name => { app.dataset.pane = name; },
  go,
  /** Veri değişti: ağaçtaki sayıları yenile; full ise açık listeyi de yeniden yükle. */
  changed(full = false) {
    changeFull = changeFull || full;
    clearTimeout(changeTimer);
    changeTimer = setTimeout(() => { const f = changeFull; changeFull = false; accountsCache = null; view?.refreshTree(f).catch(fail); schedulePoll(1500); }, 250);
  },
  compose: opts => compose(ctx, opts).catch(fail),
  eventDialog: ev => eventDialog(ctx, ev),
  contactDialog: c => contactDialog(ctx, c),
  openMessage: id => openMessage(id, ctx),
  setAccounts: list => { accountsCache = list; },
  async accounts() { return accountsCache || (accountsCache = (await get('/accounts')).accounts); },
  async syncAll() {
    for (const a of await ctx.accounts()) if (a.setup_done) post(`/accounts/${a.id}/sync`).catch(() => {});
    schedulePoll(800);
  },
};

async function go(name, args) {
  const def = VIEWS.find(v => v[0] === name) || VIEWS[0];
  viewName = def[0];
  store.set('view', viewName);
  document.querySelectorAll('#rail button').forEach(b => b.classList.toggle('on', b.dataset.view === viewName));
  ctx.pane('list');
  setFresh(0);                       // yeni görünüm zaten güncel veriyle açılır
  view = def[3](ctx);
  try { await view.mount(args); } catch (e) { fail(e); }
}

const SHORTCUTS = [['Del', 'Seçili ya da açık iletiyi sil (sormadan; "Geri al" ile döner)'], ['↓ / J', 'Sonraki ileti'], ['↑ / K', 'Önceki ileti'],
  ['R', 'Yanıtla'], ['A', 'Tümünü yanıtla'], ['F', 'İlet'], ['S', 'Yıldızla / yıldızı kaldır'], ['U', 'Okunmadı işaretle'], ['O', 'Okundu işaretle'],
  ['Ctrl + A', 'Listedeki iletilerin tümünü seç'], ['Esc', 'Seçimi bırak / pencereyi kapat'], ['N', 'Yeni ileti'], ['/', 'Aramaya git'], ['?', 'Bu listeyi göster'],
  ['Sağ tık', 'İleti, dosya, klasör, kişi, proje ve etkinliklerde işlem menüsü']];
function shortcutsDialog() {
  modal({ title: 'Klavye kısayolları', body: h('div', { class: 'keys' }, SHORTCUTS.map(([k, t]) => [h('kbd', {}, k), h('span', {}, t)])) });
}

function extensionDialog() {
  modal({
    title: 'Chrome eklentisi',
    body: [h('p', {}, 'Araç çubuğunda okunmamış ileti sayısını gösterir; simgeye tıklayınca Mail Masters açılır. Eklenti yalnız okunmamış sayısını okur.'),
      h('ol', { class: 'steps' }, h('li', {}, 'Eklentiyi indirin ve zip dosyasını bir klasöre açın.'), h('li', {}, 'Chrome\'da ', h('code', {}, 'chrome://extensions'), ' sayfasını açıp sağ üstten "Geliştirici modu"nu etkinleştirin.'),
        h('li', {}, '"Paketlenmemiş öğe yükle" ile açtığınız klasörü seçin, ardından simgeyi araç çubuğuna sabitleyin.')),
      h('a', { class: 'btn primary', href: '/static/ext/mailmasters-chrome.zip', download: 'mailmasters-chrome.zip' }, icon('download'), 'Eklentiyi indir')],
  });
}

// ---- eşitleme işlerinin takibi
function schedulePoll(ms) { clearTimeout(pollTimer); pollTimer = setTimeout(poll, ms); }
async function poll() {
  let jobs;
  try { jobs = (await get('/jobs')).jobs; } catch { schedulePoll(30000); return; }
  let active = false, finished = 0, added = 0;
  drawSync(jobs);
  for (const [id, j] of Object.entries(jobs)) {
    // Biten iş, başlangıç zamanından tanınır: iki yoklama arasında başlayıp biten kısa eşitlemeler de yakalanır.
    if (j.state === 'running') { active = true; running.add(id); }
    else if (running.delete(id) || (polled && seenRun[id] !== j.started)) { finished++; if (j.state === 'done' && j.added) added += j.added; }
    if (j.state !== 'running') seenRun[id] = j.started;
  }
  polled = true;
  if (finished) statusbar?.refresh();
  if (added) setFresh(fresh + added);
  if (active || finished) { accountsCache = null; view?.refreshTree(false).catch(() => {}); }      // yalnız ağaçtaki sayılar; açık liste ve seçimler yerinde kalır
  schedulePoll(active ? 2500 : 30000);
}

/** Süren indirmeleri hesap başına yüzdeyle gösterir; indirilecek ileti yoksa (olağan denetim) hiçbir şey göstermez. */
async function drawSync(jobs) {
  const bar = $('#syncbar');
  const now = Date.now() / 1000;   // tarama 5 sn'yi geçerse (ilk içe aktarma) o da gösterilir
  const list = Object.entries(jobs).filter(([, j]) => j.state === 'running' && (j.total > 0 || now - j.started > 5));
  if (!list.length) { bar.hidden = true; return; }
  let accounts = [];
  try { accounts = await ctx.accounts(); } catch { /* ad yerine genel başlık */ }
  const nf = new Intl.NumberFormat('tr-TR');
  bar.replaceChildren(...list.map(([id, j]) => {
    const pct = j.total ? Math.min(100, Math.floor(j.done * 100 / j.total)) : 0;
    const fill = h('i', {}); fill.style.width = pct + '%';
    return h('div', { class: 'job' },
      h('div', { class: 'head' }, h('span', { class: 'who' }, accounts.find(a => String(a.id) === id)?.email || 'İletiler indiriliyor'), h('span', { class: 'pct' }, j.total ? `%${pct}` : '')),
      h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': pct }, fill),
      h('div', { class: 'sub' }, j.total ? `${nf.format(j.done)} / ${nf.format(j.total)} ileti${j.folder ? ' · ' + j.folder : ''}` : `Klasörler taranıyor…${j.scan_total ? ` ${j.scan_done} / ${j.scan_total}` : ''}`));
  }));
  bar.hidden = false;
}

// ---- takvim uyarıları
async function reminders() {
  try {
    for (const e of (await get('/events/due')).events) {
      const when = new Date(e.start * 1000).toLocaleString('tr-TR', { dateStyle: 'medium', timeStyle: 'short' });
      toast(`Hatırlatma: ${e.title} (${when})`, '', { label: 'Aç', fn: () => (e.message_id ? ctx.openMessage(e.message_id) : go('calendar', { date: e.start })) });
      if ('Notification' in window && Notification.permission === 'granted') new Notification('Mail Masters', { body: `${e.title} — ${when}`, icon: '/static/img/icon.svg' });
      await patch('/events/' + e.id, { reminded: true });
    }
  } catch { /* bir sonraki turda yeniden denenir */ }
}

function setTheme(t) { document.documentElement.dataset.theme = t; store.set('theme', t); }

function startApp() {
  $('#login').hidden = true; $('#boot').hidden = true; app.hidden = false;
  $('#rail').replaceChildren(...VIEWS.map(([name, label, ic]) => h('button', { type: 'button', dataset: { view: name }, title: label, onclick: () => go(name) }, icon(ic), label)));
  app.dataset.tree = store.get('tree.off', false) ? 'off' : 'on';
  app.append(splitter({ name: 'tree-w', min: 180, max: 640, cls: 'grid', panel: () => $('#tree') }));
  statusbar = initStatusbar(ctx);
  go(store.get('view', 'accounts'));
  poll();
  reminders();
  setInterval(reminders, 60000);
}

async function boot() {
  setTheme(store.get('theme', 'dark'));
  $('#btn-tree').append(icon('panel')); $('#btn-theme').append(icon('sun')); $('#btn-user').append(icon('user')); $('#btn-compose').prepend(icon('pen'));
  let meta;
  try { meta = await get('/meta'); } catch { $('#boot').textContent = 'Sunucuya ulaşılamadı. Sayfayı yenileyin.'; return; }
  const login = initLogin(meta, async () => { user = (await get('/me')).user; startApp(); });
  setExpiredHandler(() => location.reload());

  $('#btn-tree').addEventListener('click', () => {
    if (matchMedia('(max-width: 900px)').matches) { ctx.pane(app.dataset.pane === 'tree' ? 'list' : 'tree'); return; }
    const off = app.dataset.tree !== 'off';
    app.dataset.tree = off ? 'off' : 'on'; store.set('tree.off', off);
  });
  $('#btn-theme').addEventListener('click', () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
  $('#btn-compose').addEventListener('click', () => ctx.compose({}));
  $('#btn-fresh').addEventListener('click', () => { setFresh(0); accountsCache = null; view?.refreshTree(true).catch(fail); });
  document.addEventListener('keydown', e => {                       // genel kısayollar (liste kısayolları mailpane.js içinde)
    if (!user || !keyFree(e)) return;
    const act = { n: () => ctx.compose({}), '/': () => $('#searchbar').q.focus(), '?': shortcutsDialog }[!e.key ? '' : e.key.length === 1 ? e.key.toLocaleLowerCase('en') : e.key];
    if (act) { e.preventDefault(); act(); }
  });
  $('#searchbar').addEventListener('submit', e => { e.preventDefault(); go('search', { q: e.target.q.value }); e.target.q.value = ''; });
  $('#btn-user').addEventListener('click', e => menu(e.currentTarget, [
    { label: user?.email || '', icon: 'user', fn: () => window.open(meta.mt_url + '/hesap', '_blank', 'noopener') },
    { label: app.dataset.status === 'off' ? 'Durum çubuğunu göster' : 'Durum çubuğunu gizle', icon: 'server', fn: () => statusbar?.toggle() },
    { label: 'Panel genişliklerini sıfırla', icon: 'panel', fn: () => { for (const k of ['tree-w', 'list-w', 'side-w']) { store.set('w.' + k, null); document.documentElement.style.removeProperty('--' + k); } } },
    { label: 'Chrome eklentisi', icon: 'download', fn: extensionDialog },
    { label: 'Klavye kısayolları', icon: 'menu', fn: shortcutsDialog },
    { label: store.get('img.block', false) ? 'İletilerdeki görselleri göster' : 'İletilerdeki uzak görselleri engelle', icon: 'eye',
      fn: () => { const on = !store.get('img.block', false); store.set('img.block', on); toast(on ? 'Uzak görseller engellenecek' : 'İletilerdeki görseller gösterilecek', 'ok'); } },
    { label: store.get('link.inapp', true) ? 'Bağlantıları tarayıcıda aç' : 'Bağlantıları uygulama içinde ön izle', icon: 'link',
      fn: () => { const on = !store.get('link.inapp', true); store.set('link.inapp', on); toast(on ? 'İletilerdeki bağlantılar ön izleme penceresinde açılacak' : 'İletilerdeki bağlantılar tarayıcıda açılacak', 'ok'); } },
    'sep',
    { label: 'Çıkış yap', icon: 'logout', fn: async () => { try { await del('/session'); } finally { location.reload(); } } },
  ]));

  try { user = (await get('/me')).user; } catch { $('#boot').hidden = true; login.show(); return; }
  startApp();
}

boot();
