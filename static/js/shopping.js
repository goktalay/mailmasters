// Alışveriş görünümü: gerçekten bir şey satın alınan firmalar ve o alışverişlerin iletileri (reklamlar gösterilmez).
import { get, post } from './api.js';
import { mailPane } from './mailpane.js';
import { renderTree } from './tree.js';
import { $, btn, confirmBox, fail, fmtCount, h, toast } from './ui.js';

export function shoppingView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const pane = mailPane(ctx);
  let sel = 'all', data = { vendors: [], pending: 0, job: {}, hidden: [] }, timer = 0;

  async function scan(reset = false, ai = false) {
    try { data.job = (await post('/shopping/scan', { reset, ai })).job; } catch (e) { fail(e); return; }
    draw(); watch();
  }
  async function verify() {
    if (await confirmBox('Yapay zekâ ile doğrula', 'Firma listesi Claude\'a doğrulatılır. Anthropic\'e her firma için alan adı, gönderen adı ve en çok 5 konu başlığı gönderilir; ileti içeriği, adresleriniz ve ekler gönderilmez.', 'Doğrula')) scan(false, true);
  }
  function watch() { clearTimeout(timer); timer = setTimeout(async () => { if (!pane.el.isConnected) return; const was = data.job.state; await refreshTree(); if (was === 'running' && data.job.state !== 'running') { if (data.job.ai_error) toast(`Yapay zekâ doğrulaması yapılamadı: ${data.job.ai_error}`, 'err'); else if (data.job.mode === 'ai') toast(`Yapay zekâ ${fmtCount(data.job.found)} firmayı doğruladı`, 'ok'); pane.reload(); } }, 1200); }

  async function hide(v) {
    try { await post('/shopping/hidden', { vendor: v.vendor }); toast(`${v.name} alışveriş listesinden çıkarıldı`, 'ok'); if (sel === 'v' + v.vendor) pick('all'); else refreshTree(); } catch (e) { fail(e); }
  }

  function draw() {
    const job = data.job || {}, running = job.state === 'running';
    const total = data.vendors.reduce((n, v) => n + v.count, 0), size = data.vendors.reduce((n, v) => n + v.size, 0);
    tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'Alışveriş')));
    renderTree(tree, [
      { key: 'all', label: 'Tüm alışverişler', icon: 'cart', count: total, size, select: () => pick('all') },
      ...data.vendors.map(v => ({
        key: 'v' + v.vendor, label: v.name, icon: 'briefcase', count: v.count, unread: v.unread, size: v.size, sub: v.category ? `${v.vendor} · ${v.category}` : v.vendor,
        select: () => pick('v' + v.vendor), menu: () => [{ label: 'Alışveriş değil, listeden çıkar', icon: 'close', fn: () => hide(v) }],
      })),
    ], sel);
    const fill = h('i', {}); fill.style.width = (job.total ? Math.min(100, Math.floor(job.done * 100 / job.total)) : 0) + '%';
    tree.append(h('div', { class: 'map-side shop-side' },
      running ? h('div', { class: 'map-note' }, h('b', {}, job.mode === 'ai' ? 'Yapay zekâ firmaları doğruluyor…' : 'İletiler taranıyor…'), h('div', { class: 'progress' + (job.total ? '' : ' busy') }, fill),
        h('span', {}, job.mode === 'ai' ? `${fmtCount(job.done)} / ${fmtCount(job.total)} firma · ${fmtCount(job.found)} gerçek alışveriş`
          : `${fmtCount(job.done)} / ${fmtCount(job.total)} ileti · ${fmtCount(job.found)} alışveriş iletisi`)) : null,
      !running && !data.vendors.length ? h('div', { class: 'tree-empty' }, 'Sipariş onayı, fatura, makbuz ya da lisans iletisi bulunan firma yok.') : null,
      !running ? h('div', { class: 'map-note muted' },
        'Yalnız sipariş onayı, fatura, makbuz, ödeme ya da lisans iletisi gönderen firmalar listelenir; indirim ve kampanya iletileri gösterilmez. İletiler sunucuda kurallarla taranır. Yanlış firmayı satırındaki ⋯ menüsünden çıkarabilirsiniz.',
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

  function pick(key) {
    sel = key;
    const v = data.vendors.find(x => 'v' + x.vendor === key);
    refreshTree();
    if (v) pane.load({ vendor: v.vendor }, v.name); else { sel = 'all'; pane.load({ shop: '1' }, 'Tüm alışverişler'); }
  }

  return {
    async mount() {
      content.replaceChildren(pane.el);
      await refreshTree();
      pick('all');
      if (data.pending && data.job.state !== 'running') scan();                    // yeni / hiç taranmamış iletiler
    },
    refreshTree: async full => { await refreshTree(); if (full) pane.reload(); },
    reloadList: () => pane.reload(),
  };
}
