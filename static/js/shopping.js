// Alışveriş görünümü: solda firmalar (toplam TL ile), sağda firmanın tekil alışverişleri; alışveriş seçilince altında iletileri, iletinin yanında ön izlemesi.
// Sipariş + kargo + fatura iletileri tek alışveriştir; yabancı para o günkü TCMB kuruyla TL'ye çevrilir. Reklam iletileri gösterilmez.
import { get, post } from './api.js';
import { mailPane } from './mailpane.js';
import { $, btn, confirmBox, ctxMenu, fail, fmtCount, fmtDate, h, icon, modal, store, toast } from './ui.js';

const tl = n => new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY' }).format(n || 0);
const cash = (n, cur) => { try { return new Intl.NumberFormat('tr-TR', { style: 'currency', currency: cur, currencyDisplay: 'code' }).format(n); } catch { return `${n} ${cur}`; } };
const KIND = { order: 'Sipariş', ship: 'Kargo', invoice: 'Fatura' };
const dayTr = iso => iso.slice(0, 10).split('-').reverse().join('.');
const rateSrc = o => (o.rate_day || '').endsWith('AMB') ? 'Avrupa Merkez Bankası gösterge kuru (TCMB\'ye ulaşılamadı)' : 'TCMB döviz satış kuru';
const site = v => v.vendor.includes('@') ? '' : v.vendor;                                   // kişisel posta adresinin sitesi olmaz
const isoDay = ts => new Date((ts + 3 * 3600) * 1000).toISOString().slice(0, 10);          // Türkiye saatiyle gün

export function shoppingView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const pane = mailPane(ctx);
  let sel = 'all', data = { vendors: [], pending: 0, job: {}, hidden: [] }, timer = 0, orders = [], order = null;
  const ordersBox = h('div', { class: 'orders' });
  let sort = store.get('shop.sort') || {};
  if (!['name', 'orders', 'total'].includes(sort.col) || ![1, -1].includes(sort.dir)) sort = {};

  async function scan(reset = false, ai = false) {
    try { data.job = (await post('/shopping/scan', { reset, ai })).job; } catch (e) { fail(e); return; }
    draw(); watch();
  }
  async function verify() {
    if (await confirmBox('Yapay zekâ ile doğrula', 'Firma listesi Claude\'a doğrulatılır. Anthropic\'e her firma için alan adı, gönderen adı ve en çok 5 konu başlığı gönderilir; ileti içeriği, adresleriniz ve ekler gönderilmez.', 'Doğrula')) scan(false, true);
  }
  function watch() { clearTimeout(timer); timer = setTimeout(async () => { if (!pane.el.isConnected) return; const was = data.job.state; await refreshTree(); if (was === 'running' && data.job.state !== 'running') { if (data.job.ai_error) toast(`Yapay zekâ doğrulaması yapılamadı: ${data.job.ai_error}`, 'err'); else if (data.job.mode === 'ai') toast(`Yapay zekâ ${fmtCount(data.job.found)} firmayı doğruladı`, 'ok'); loadOrders(true); } }, 1200); }

  async function hide(v) {
    try { await post('/shopping/hidden', { vendor: v.vendor }); toast(`${v.name} alışveriş listesinden çıkarıldı`, 'ok'); if (sel === 'v' + v.vendor) pick('all'); else refreshTree(); } catch (e) { fail(e); }
  }

  function draw() {
    const job = data.job || {}, running = job.state === 'running';
    const sum = k => data.vendors.reduce((n, v) => n + (v[k] || 0), 0);
    // Firma tablosu: Site | Alışveriş | Toplam. Başlığa tıklanınca o sütuna göre, yeniden tıklanınca tersine sıralanır.
    const cmp = { name: (a, b) => a.name.localeCompare(b.name, 'tr'), orders: (a, b) => a.orders - b.orders, total: (a, b) => a.total_tl - b.total_tl };
    const list = sort.col && cmp[sort.col] ? [...data.vendors].sort((a, b) => cmp[sort.col](a, b) * sort.dir || a.name.localeCompare(b.name, 'tr')) : data.vendors;
    const th = (col, label, cls) => h('th', { class: (cls || '') + (sort.col === col ? ' sorted' : ''), 'aria-sort': sort.col === col ? (sort.dir > 0 ? 'ascending' : 'descending') : 'none' },
      h('button', { type: 'button', title: `${label} sütununa göre sırala (yeniden tıklayınca tersine)`, onclick: () => {
        sort = sort.col === col ? { col, dir: -sort.dir } : { col, dir: col === 'name' ? 1 : -1 };
        store.set('shop.sort', sort); draw();
      } }, label, h('span', { class: 'arrow' }, sort.col === col ? (sort.dir > 0 ? '▲' : '▼') : '')));
    const money = (n, total, miss, blank) => n && blank === n ? h('span', { class: 'muted', title: 'Tutar okunamadı' }, '—') : h('span', { title: miss ? `${miss} alışverişin kuru yok` : '' }, tl(total) + (miss ? ' *' : ''));
    const vrow = (key, name, sub, n, cell, unread, v) => {
      const tr = h('tr', { class: 'click' + (sel === key ? ' on' : '') + (unread ? ' unread' : ''), title: sub || '', onclick: () => pick(key) },
        h('td', { class: 'site' }, h('b', {}, name), sub ? h('small', {}, sub) : null), h('td', { class: 'num' }, fmtCount(n)), h('td', { class: 'num' }, cell));
      if (v) ctxMenu(tr, () => [{ label: 'Alışveriş değil, listeden çıkar', icon: 'close', fn: () => hide(v) }]);
      return tr;
    };
    tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'Alışveriş')),
      h('table', { class: 'grid vendors' },
        h('thead', {}, h('tr', {}, th('name', 'Site'), th('orders', 'Alışveriş', 'num'), th('total', 'Toplam', 'num'))),
        h('tbody', {}, vrow('all', 'Tüm alışverişler', '', sum('orders'), money(sum('orders'), sum('total_tl'), sum('no_rate'))),
          ...list.map(v => vrow('v' + v.vendor, v.name, site(v) || v.vendor, v.orders, money(v.orders, v.total_tl, v.no_rate, v.no_amount), v.unread, v)))));
    const fill = h('i', {}); fill.style.width = (job.total ? Math.min(100, Math.floor(job.done * 100 / job.total)) : 0) + '%';
    tree.append(h('div', { class: 'map-side shop-side' },
      running ? h('div', { class: 'map-note' }, h('b', {}, job.mode === 'ai' ? 'Yapay zekâ firmaları doğruluyor…' : job.mode === 'orders' ? 'Alışverişler gruplanıyor, kurlar alınıyor…' : 'İletiler taranıyor…'), h('div', { class: 'progress' + (job.total ? '' : ' busy') }, fill),
        h('span', {}, job.mode === 'ai' ? `${fmtCount(job.done)} / ${fmtCount(job.total)} firma · ${fmtCount(job.found)} gerçek alışveriş`
          : `${fmtCount(job.done)} / ${fmtCount(job.total)} ileti · ${fmtCount(job.found)} alışveriş iletisi`)) : null,
      !running && job.state === 'error' ? h('div', { class: 'map-note err' }, h('b', {}, 'Alışveriş taraması tamamlanamadı'), h('div', {}, job.error || 'Bilinmeyen hata'),
        h('div', { class: 'shop-actions' }, btn('Yeniden dene', () => scan(), 'small primary'))) : null,
      !running && job.fx_error ? h('div', { class: 'map-note err' }, h('b', {}, 'Döviz kurları alınamadı'), h('div', {}, `Sunucu kur kaynaklarına ulaşamadı (${job.fx_error}). Yabancı para alışverişler özgün tutarıyla gösteriliyor.`),
        h('div', { class: 'shop-actions' }, btn('Kurları yeniden dene', () => scan(), 'small'))) : null,
      !running && !job.fx_error && data.vendors.some(v => v.no_rate) ? h('div', { class: 'map-note' }, 'Bazı alışverişlerin kuru yok.', h('div', { class: 'shop-actions' }, btn('Kurları al', () => scan(), 'small'))) : null,
      !running && job.fx_fallback ? h('div', { class: 'map-note muted' }, 'Sunucu TCMB\'ye ulaşamadığı için Avrupa Merkez Bankası gösterge kurları kullanıldı (satırlarda "AMB").') : null,
      !running && !data.vendors.length ? h('div', { class: 'tree-empty' }, 'Sipariş onayı, fatura, makbuz ya da lisans iletisi bulunan firma yok.') : null,
      !running ? h('div', { class: 'map-note muted' },
        'Aynı siparişin onay, kargo ve fatura iletileri tek alışveriş sayılır; reklam iletileri gösterilmez. Tutarlar iletiden okunur; TL dışındakiler alışveriş günündeki TCMB döviz satış kuruyla, TCMB\'ye ulaşılamazsa Avrupa Merkez Bankası kuruyla çevrilir (kaynağa yalnız tarih sorulur). Yanlış firmayı satırına sağ tıklayıp çıkarabilirsiniz.',
        h('div', {}, data.ai_checked ? `Yapay zekâ ${fmtCount(data.ai_checked)} göndereni değerlendirdi; liste onun kararına göre.`
          : data.ai ? 'Listeyi yapay zekâya doğrulatabilirsiniz: yalnız alan adı, gönderen adı ve birkaç konu başlığı gönderilir.'
            : 'Yapay zekâ ile doğrulamak için AI görünümünden yapay zekâyı açın.'),
        h('div', { class: 'shop-actions' }, data.ai ? btn(data.ai_checked ? 'Yeniden doğrula' : 'Yapay zekâ ile doğrula', verify, 'small primary', 'spark') : null, btn('Yeniden tara', async () => { if (await confirmBox('Yeniden tara', 'Bütün iletiler alışveriş için yeniden taransın mı?', 'Tara')) scan(true); }, 'small', 'refresh'),
          data.hidden.length ? btn(`Çıkarılan ${data.hidden.length} firmayı geri getir`, async () => { try { await post('/shopping/hidden', { hide: false }); refreshTree(); } catch (e) { fail(e); } }, 'small') : null)) : null));
  }

  async function refreshTree() {
    try { data = await get('/shopping'); } catch (e) { fail(e); return; }
    draw();
    if (data.job.state === 'running') watch();
  }

  function drawOrders() {
    const cur = data.vendors.find(v => 'v' + v.vendor === sel);
    const all = sel === 'all', names = Object.fromEntries(data.vendors.map(v => [v.vendor, v.name]));
    const total = orders.reduce((n, o) => n + (o.tl || 0), 0), miss = orders.filter(o => o.amount != null && o.tl == null).length;
    const row = o => {
      const other = o.amount != null && o.cur !== 'TRY';
      const tr = h('tr', { class: 'click' + (order === o.id ? ' on' : '') + (o.unread ? ' unread' : ''), onclick: () => pickOrder(o.id) },
        h('td', { class: 'when' }, fmtDate(o.date)),
        h('td', { class: 'what' }, h('b', {}, o.title || '(konu yok)'),
          h('small', {}, [all ? names[o.vendor] || o.vendor : null, o.ref ? `No ${o.ref}` : null, o.kinds.map(k => KIND[k]).join(' + ') || null, `${o.n} ileti`].filter(Boolean).join(' · '))),
        h('td', { class: 'num' },
          o.amount == null ? h('span', { class: 'muted', title: o.fixed ? 'Tutar yok sayıldı' : 'İletilerde tutar bulunamadı (sağ tıklayıp yazabilirsiniz)' }, '—')
            : o.tl != null ? h('b', { class: 'tl' }, tl(o.tl)) : h('b', { class: 'tl', title: 'Bu gün ya da para birimi için TCMB kuru alınamadı' }, cash(o.amount, o.cur)),
          other ? h('small', { title: o.rate ? `${rateSrc(o)}, ${dayTr(o.rate_day)} bülteni` : '' },
            o.rate ? `${cash(o.amount, o.cur)} × ${o.rate.toLocaleString('tr-TR', { minimumFractionDigits: 4, maximumFractionDigits: 4 })}`
              + (o.rate_day.slice(0, 10) !== isoDay(o.date) ? ` (${dayTr(o.rate_day).slice(0, 5)} kuru)` : '') + (o.rate_day.endsWith('AMB') ? ' · AMB' : '') : 'kur yok, TL\'ye çevrilemedi') : null));
      ctxMenu(tr, () => [
        { label: 'Tutarı düzelt…', icon: 'pen', fn: () => fixAmount(o) },
        { label: 'Tutarı yok say', icon: 'close', fn: () => setAmount(o, { amount: null }) },
        o.fixed ? { label: 'İletiden okunan tutara dön', icon: 'refresh', fn: () => setAmount(o, { reset: true }) } : null,
      ].filter(Boolean));
      return tr;
    };
    ordersBox.replaceChildren(
      h('div', { class: 'orders-head' }, h('b', { class: 'vname' }, cur ? cur.name : 'Tüm alışverişler'),
        cur && site(cur) ? h('a', { class: 'site-link', href: 'https://' + site(cur), target: '_blank', rel: 'noopener noreferrer', title: `${site(cur)} sitesini yeni sekmede aç` }, icon('link'), site(cur)) : null,
        h('span', { class: 'sum' }, `${fmtCount(orders.length)} alışveriş · ` + (miss ? `toplam (${miss} tanesi kursuz) ` : 'toplam '), h('b', { class: 'tl' }, tl(total)))),
      orders.length ? h('div', { class: 'orders-scroll' }, h('table', { class: 'grid' },
        h('thead', {}, h('tr', {}, h('th', {}, 'Tarih'), h('th', {}, 'Alışveriş'), h('th', { class: 'num' }, 'Tutar (TL) · kur'))),
        h('tbody', {}, orders.map(row)))) : h('div', { class: 'tree-empty' }, 'Bu firmada tekil alışveriş bulunamadı.'));
  }

  async function setAmount(o, body) {
    try { await post(`/shopping/orders/${o.id}/amount`, body); await refreshTree(); await loadOrders(true); } catch (e) { fail(e); }
  }
  function fixAmount(o) {
    const amount = h('input', { type: 'text', inputMode: 'decimal', value: o.amount != null ? String(o.amount).replace('.', ',') : '', placeholder: '1249,90' });
    const cur = h('select', {}, ['TRY', 'USD', 'EUR', 'GBP', 'CHF', 'JPY', 'CAD', 'AUD', 'SEK', 'NOK', 'DKK', 'RUB', 'SAR', 'AED', 'CNY'].map(c => h('option', { value: c, selected: (o.cur || 'TRY') === c }, c)));
    modal({ title: 'Tutarı düzelt', body: [h('p', { class: 'muted' }, o.title || 'Alışveriş'), h('div', { class: 'fix-amount' }, amount, cur),
      h('p', { class: 'muted' }, 'TL dışındaki tutar alışveriş günündeki kurla çevrilir.')],
    buttons: [{ label: 'Kaydet', cls: 'primary', fn: async close => {
      const t = amount.value.trim().replace(/\s/g, ''), n = Number(t.includes(',') ? t.replace(/\./g, '').replace(',', '.') : t);
      if (!(n > 0)) { toast('Geçerli bir tutar yazın', 'err'); return; }
      close(); await setAmount(o, { amount: n, cur: cur.value });
    } }] });
    amount.focus();
  }

  function pickOrder(id) {
    order = id;
    drawOrders();
    const o = orders.find(x => x.id === id);
    if (o) pane.load({ order: o.id }, o.title || 'Alışveriş', { header: ordersBox, empty: 'Bu alışverişin iletisi yok' });
    else pane.load({ order: 0 }, 'Alışveriş', { header: ordersBox, empty: 'Alışveriş seçin' });
  }

  async function loadOrders(keep = false) {
    const v = data.vendors.find(x => 'v' + x.vendor === sel);
    try { orders = (await get('/shopping/orders' + (v ? '?vendor=' + encodeURIComponent(v.vendor) : ''))).orders; } catch (e) { fail(e); return; }
    pickOrder(keep && orders.some(o => o.id === order) ? order : orders[0]?.id ?? null);
  }

  function pick(key) {
    sel = data.vendors.some(x => 'v' + x.vendor === key) ? key : 'all';
    refreshTree();
    loadOrders();
  }

  return {
    async mount() {
      content.replaceChildren(pane.el);
      await refreshTree();
      pick('all');
      if (data.pending && data.job.state !== 'running') scan();                    // yeni / hiç taranmamış iletiler
    },
    refreshTree: async full => { await refreshTree(); if (full) loadOrders(true); },
    reloadList: () => pane.reload(),
  };
}
