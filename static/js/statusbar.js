// Alt durum çubuğu: sunucu, eşitleme, depolama, işlemci ve bellek göstergeleri. Her öğenin üstüne gelince (ya da tıklayınca) ayrıntılı,
// grafikli bir ön izleme kartı açılır. Veriler /api/status ucundan gelir; sunucu son 10 dakikanın örneklerini bellekte tutar.
import { get } from './api.js';
import { btn, fmtSize, h, icon, store } from './ui.js';

const nf = new Intl.NumberFormat('tr-TR');
const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs = {}, ...kids) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); e.append(...kids); return e; };
const pct = (a, b) => (b ? Math.min(100, Math.round(a * 100 / b)) : 0);
const clock = t => new Date(t * 1000).toLocaleTimeString('tr-TR');

function ago(ts) {
  if (!ts) return 'henüz eşitlenmedi';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'az önce';
  if (s < 3600) return `${Math.floor(s / 60)} dk önce`;
  if (s < 86400) return `${Math.floor(s / 3600)} sa önce`;
  return `${Math.floor(s / 86400)} gün önce`;
}
function uptime(s) {
  const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d} gün ${hh} sa` : hh ? `${hh} sa ${m} dk` : `${m} dk`;
}
const niceMax = (vals, floor) => { const m = Math.max(floor, ...vals); const p = 10 ** Math.floor(Math.log10(m)); return Math.ceil(m / p) * p; };

/** Çubuktaki küçük eğilim çizgisi (son 5 dakika) */
function spark(vals, max) {
  const w = 56, hh = 14, v = vals.slice(-60);
  const pts = v.map((y, i) => `${(v.length > 1 ? i * w / (v.length - 1) : w).toFixed(1)},${(hh - 1 - Math.min(1, y / max) * (hh - 2)).toFixed(1)}`).join(' ');
  return svg('svg', { class: 'spark', viewBox: `0 0 ${w} ${hh}`, width: w, height: hh, 'aria-hidden': 'true' }, svg('polyline', { points: pts || `0,${hh - 1} ${w},${hh - 1}` }));
}

/** Ön izleme kartındaki çizgi grafiği: tek ölçü, tek eksen; fareyle üzerinde gezinince o anın değeri okunur. */
function chart(t, vals, { max, fmt, label }) {
  const W = 300, H = 96, n = vals.length;
  const x = i => (n > 1 ? i * W / (n - 1) : W), y = v => H - 2 - Math.min(1, v / max) * (H - 6);
  const line = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const cross = svg('line', { class: 'cross', y1: 0, y2: H, visibility: 'hidden' }), dot = svg('circle', { class: 'dot', r: 4, visibility: 'hidden' });
  const plot = svg('svg', { class: 'plot', viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': `${label}: son değer ${n ? fmt(vals[n - 1]) : '—'}` },
    svg('line', { class: 'gridline', x1: 0, x2: W, y1: y(max), y2: y(max) }), svg('line', { class: 'gridline', x1: 0, x2: W, y1: y(max / 2), y2: y(max / 2) }),
    svg('line', { class: 'axis', x1: 0, x2: W, y1: H - 1, y2: H - 1 }),
    n > 1 ? svg('polygon', { class: 'area', points: `0,${H - 1} ${line} ${W},${H - 1}` }) : '', svg('polyline', { class: 'line', points: line }), cross, dot);
  const read = h('div', { class: 'chart-read' }, n ? `Şimdi: ${fmt(vals[n - 1])}` : 'Henüz ölçüm yok');
  const box = h('div', { class: 'chart' },
    h('div', { class: 'chart-top' }, h('b', {}, label), read),
    h('div', { class: 'chart-plot' }, plot, h('span', { class: 'ymax' }, fmt(max)), h('span', { class: 'ymid' }, fmt(max / 2))),
    h('div', { class: 'chart-x' }, h('span', {}, n > 1 ? clock(t[0]) : ''), h('span', {}, 'şimdi')));
  const hide = () => { cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); read.textContent = n ? `Şimdi: ${fmt(vals[n - 1])}` : 'Henüz ölçüm yok'; };
  plot.addEventListener('pointermove', e => {
    if (!n) return;
    const r = plot.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.round((e.clientX - r.left) / r.width * (n - 1))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', x(i)); dot.setAttribute('cy', y(vals[i])); dot.setAttribute('visibility', 'visible');
    read.textContent = `${clock(t[i])} · ${fmt(vals[i])}`;
  });
  plot.addEventListener('pointerleave', hide);
  return box;
}

const meter = (value, total, state) => { const i = h('i', {}); i.style.width = pct(value, total) + '%'; return h('div', { class: 'meter' + (state ? ' ' + state : ''), role: 'meter', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': pct(value, total) }, i); };
const line = (k, v) => h('div', { class: 'kv' }, h('span', {}, k), h('b', {}, v));

export function initStatusbar(ctx) {
  const bar = document.getElementById('statusbar'), pop = h('div', { class: 'status-pop', hidden: true, role: 'dialog' });
  document.body.append(pop);
  let data = null, online = true, timer = 0, open = null, pinned = false, closeTimer = 0;
  const ping = [];

  const items = {};
  function item(key, ic, title, render) {
    const text = h('span', { class: 'txt' }), extra = h('span', { class: 'extra' });
    const el = h('button', { type: 'button', class: 'status-item', title, 'aria-haspopup': 'dialog' }, icon(ic), text, extra);
    el.addEventListener('pointerenter', () => { clearTimeout(closeTimer); if (!pinned) show(key); });
    el.addEventListener('pointerleave', () => { if (!pinned) closeTimer = setTimeout(hide, 220); });
    el.addEventListener('click', () => { if (open === key && pinned) { hide(); return; } pinned = true; show(key); });
    items[key] = { el, text, extra, render };
    return el;
  }
  pop.addEventListener('pointerenter', () => clearTimeout(closeTimer));
  pop.addEventListener('pointerleave', () => { if (!pinned) closeTimer = setTimeout(hide, 220); });
  document.addEventListener('pointerdown', e => { if (open && !pop.contains(e.target) && !bar.contains(e.target)) hide(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && open) hide(); });

  function hide() { pop.hidden = true; items[open]?.el.classList.remove('on'); open = null; pinned = false; schedule(); }
  function show(key) {
    if (open && open !== key) items[open].el.classList.remove('on');
    open = key;
    const it = items[key];
    it.el.classList.add('on');
    pop.replaceChildren(...[it.render()].flat().filter(Boolean));
    pop.hidden = false;
    const r = it.el.getBoundingClientRect(), w = pop.offsetWidth;
    pop.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left)) + 'px';
    pop.style.bottom = (innerHeight - r.top + 6) + 'px';
    schedule();
  }

  const S = () => data.series, last = a => (a.length ? a[a.length - 1] : 0);
  const offline = () => h('div', { class: 'pop-note' }, 'Sunucuya ulaşılamıyor. Bağlantı gelince göstergeler kendiliğinden yenilenir.');

  const left = h('div', { class: 'status-group' },
    item('server', 'server', 'Sunucu durumu', () => (data ? [
      h('h3', {}, 'Sunucu'),
      line('Durum', online ? 'Çevrimiçi' : 'Ulaşılamıyor'), line('Sürüm', 'v' + data.version), line('Kesintisiz çalışma', uptime(data.uptime)),
      line('Bu tarayıcıdan yanıt süresi', ping.length ? `${last(ping)} ms` : '—'), line('İstek yoğunluğu', `${nf.format(last(S().rpm))} istek/dk`),
      chart(S().t, S().ms, { max: niceMax(S().ms, 50), fmt: v => `${nf.format(Math.round(v))} ms`, label: 'Ortalama yanıt süresi' }),
      line('Belge dönüştürücü (Office ön izleme)', data.features.office ? 'Hazır' : 'Kurulu değil'), line('AI', data.features.ai ? 'Anahtar tanımlı' : 'Anahtar yok'),
    ] : offline())),
    item('sync', 'refresh', 'Eşitleme durumu', () => (data ? [
      h('h3', {}, 'Eşitleme'),
      line('Hesap', nf.format(data.mailbox.accounts)), line('Son eşitleme', data.mailbox.syncing ? 'şimdi sürüyor' : ago(data.mailbox.last_sync)),
      line('Otomatik eşitleme', data.mailbox.sync_interval ? `${Math.round(data.mailbox.sync_interval / 60)} dakikada bir` : 'kapalı'),
      data.mailbox.errors ? h('div', { class: 'pop-note bad' }, icon('alert'), `${data.mailbox.errors} hesapta eşitleme hatası var; Hesaplar görünümünde ayrıntısını görebilirsiniz.`) : null,
      data.mailbox.accounts ? h('div', { class: 'pop-actions' }, btn('Şimdi eşitle', () => { ctx.syncAll(); hide(); setTimeout(refresh, 1200); }, 'small primary', 'refresh')) : null,
    ] : offline())),
    item('storage', 'disk', 'Depolama', () => {
      if (!data) return offline();
      const b = data.mailbox, full = pct(b.db, b.quota);
      return [
        h('h3', {}, 'Depolama'),
        h('div', { class: 'kv' }, h('span', {}, 'Posta kutunuz'), h('b', {}, `${fmtSize(b.db)} / ${fmtSize(b.quota)} (%${full})`)),
        meter(b.db, b.quota, full >= 90 ? 'bad' : full >= 75 ? 'warn' : ''),
        full >= 90 ? h('div', { class: 'pop-note bad' }, icon('alert'), 'Kotanız dolmak üzere; dolunca yeni iletiler indirilmez.') : null,
        line('İletiler', `${nf.format(b.messages)} · ${fmtSize(b.messages_size)}`), line('Ek dosyalar', `${nf.format(b.files)} · ${fmtSize(b.files_size)}`),
        h('div', { class: 'kv' }, h('span', {}, 'Sunucu diski'), h('b', {}, `${fmtSize(data.disk.used)} / ${fmtSize(data.disk.total)} (%${pct(data.disk.used, data.disk.total)})`)),
        meter(data.disk.used, data.disk.total, pct(data.disk.used, data.disk.total) >= 90 ? 'bad' : ''),
      ];
    }),
    item('cpu', 'cpu', 'İşlemci', () => (data ? [
      h('h3', {}, 'İşlemci'), chart(S().t, S().cpu, { max: 100, fmt: v => `%${Math.round(v)}`, label: 'İşlemci kullanımı' }),
      line('Çekirdek', nf.format(data.cpus)), line('Yük ortalaması (1 dk)', last(S().load).toLocaleString('tr-TR', { maximumFractionDigits: 2 })),
    ] : offline())),
    item('mem', 'chip', 'Bellek', () => (data ? [
      h('h3', {}, 'Bellek'), chart(S().t, S().mem, { max: 100, fmt: v => `%${Math.round(v)}`, label: 'Bellek kullanımı' }),
      line('Kullanılan', `${fmtSize(data.memory.used)} / ${fmtSize(data.memory.total)}`), line('Mail Masters', fmtSize(data.memory.app)),
    ] : offline())));
  const right = h('div', { class: 'status-group end' }, h('span', { class: 'status-text', id: 'status-total' }), h('span', { class: 'status-text ver' }));
  bar.replaceChildren(left, right);

  function draw() {
    const set = (key, text, ...extra) => { items[key].text.textContent = text; items[key].extra.replaceChildren(...extra.filter(Boolean)); };
    items.server.el.classList.toggle('bad', !online);
    if (!data || !online) {
      set('server', 'Sunucuya ulaşılamıyor');
      for (const k of ['sync', 'storage', 'cpu', 'mem']) items[k].el.hidden = !data;
      if (!data) return;
    } else set('server', `Çevrimiçi · ${last(ping)} ms`, spark(ping, niceMax(ping, 100)));
    for (const k of ['sync', 'storage', 'cpu', 'mem']) items[k].el.hidden = false;
    const b = data.mailbox;
    items.sync.el.classList.toggle('busy', b.syncing > 0);
    items.sync.el.classList.toggle('bad', !b.syncing && b.errors > 0);
    set('sync', !b.accounts ? 'Hesap yok' : b.syncing ? 'Eşitleniyor…' : b.errors ? 'Eşitleme hatası' : `Eşitlendi · ${ago(b.last_sync)}`);
    const full = pct(b.db, b.quota);
    items.storage.el.classList.toggle('bad', full >= 90);
    set('storage', `${fmtSize(b.db)} / ${fmtSize(b.quota)}`, meter(b.db, b.quota, full >= 90 ? 'bad' : full >= 75 ? 'warn' : ''));
    set('cpu', `İşlemci %${Math.round(last(S().cpu))}`, spark(S().cpu, 100));
    set('mem', `Bellek %${Math.round(last(S().mem))}`, spark(S().mem, 100));
    right.firstChild.textContent = `${nf.format(b.messages)} ileti · ${fmtSize(b.messages_size)}` + (b.unread ? ` · ${nf.format(b.unread)} okunmamış` : '');
    right.lastChild.textContent = 'v' + data.version;
    if (open) { const key = open, keep = pinned; pop.querySelector('.chart .cross[visibility=visible]') || (show(key), pinned = keep); }
  }

  async function refresh() {
    clearTimeout(timer);
    if (bar.offsetParent === null || document.hidden) { schedule(); return; }      // gizliyken (dar ekran, kapalı çubuk, arka sekme) sunucu yorulmaz
    const t0 = performance.now();
    try { data = await get('/status'); online = true; ping.push(Math.round(performance.now() - t0)); if (ping.length > 60) ping.shift(); } catch { online = false; }
    draw();
    schedule();
  }
  function schedule() { clearTimeout(timer); timer = setTimeout(refresh, open ? 5000 : 10000); }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

  const api = {
    refresh,
    toggle() { const off = !store.get('status.off', false); store.set('status.off', off); document.getElementById('app').dataset.status = off ? 'off' : 'on'; if (off) hide(); else refresh(); return !off; },
  };
  document.getElementById('app').dataset.status = store.get('status.off', false) ? 'off' : 'on';
  refresh();
  return api;
}
