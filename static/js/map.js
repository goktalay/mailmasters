// Harita görünümü: iletilerin geldiği yer (IP), ileti metnindeki konumlar ve fotoğraf eklerindeki GPS noktaları.
// Konumlar sunucuda çıkarılır; tarayıcı yalnız harita karolarını harita sağlayıcısından ister (ileti içeriği oraya gitmez).
import { get, post } from './api.js';
import { $, btn, fail, fmtCount, fmtDate, fmtFull, h, icon, iconBtn, store } from './ui.js';

const KINDS = [
  ['ip', 'mail', 'Gönderim konumu (IP)', 'İletinin gönderildiği ağın yeri; şehir düzeyinde yaklaşık'],
  ['link', 'pin', 'İletideki konumlar', 'Metindeki harita bağlantıları ve koordinatlar'],
  ['photo', 'image', 'Fotoğraf konumları', 'Fotoğraf eklerine kaydedilmiş GPS konumu'],
];
const KIND_ICON = Object.fromEntries(KINDS.map(k => [k[0], k[1]]));
const NOTE = {
  sender: 'Gönderenin ağı — şehir düzeyinde yaklaşık konum. IP bugünkü kayıtlara göre yerleştirilir; ileti tarihinde başka yerde olmuş olabilir.',
  provider: 'Posta sağlayıcısının sunucusu — gönderenin kendi konumu değildir (Gmail, Outlook gibi sağlayıcılar gönderenin IP\'sini yazmaz).',
  link: 'İleti metninde geçen konum.',
  photo: 'Fotoğrafa kaydedilmiş GPS konumu.',
};

let leaflet = null, live = null;
function loadLeaflet() {
  return leaflet || (leaflet = (async () => {
    document.head.append(h('link', { rel: 'stylesheet', href: '/static/vendor/leaflet/leaflet.css' }));
    for (const src of ['/static/vendor/leaflet/leaflet.js', '/static/vendor/leaflet/leaflet.markercluster.js']) {
      await new Promise((ok, bad) => document.head.append(h('script', { src, onload: ok, onerror: () => bad(new Error('Harita kitaplığı yüklenemedi')) })));
    }
    return window.L;
  })().catch(e => { leaflet = null; throw e; }));
}

export function mapView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const st = { on: store.get('map.kinds', { ip: true, link: true, photo: true }), providers: store.get('map.providers', false), from: '', to: '', account: '', data: null, timer: 0, fitted: false };
  const mapEl = h('div', { class: 'map' }), countEl = h('small', {}), empty = h('div', { class: 'map-empty', hidden: true });
  let L = null, map = null, layer = null;

  const visible = p => st.on[p.kind] && (p.kind !== 'ip' || p.quality !== 'provider' || st.providers);
  const dayStart = s => Math.floor(new Date(s + 'T00:00:00').getTime() / 1000);

  /** Aynı yerdeki noktalar tek işarette toplanır (özellikle IP: bir şehirden yüzlerce ileti gelebilir). */
  function groups() {
    const by = new Map();
    for (const p of st.data.points.filter(visible)) {
      const type = p.kind === 'ip' ? p.quality : p.kind, key = `${type}|${p.lat.toFixed(5)}|${p.lon.toFixed(5)}`;
      if (!by.has(key)) by.set(key, { type, kind: p.kind, lat: p.lat, lon: p.lon, label: p.label, items: [] });
      by.get(key).items.push(p);
    }
    return [...by.values()];
  }

  function popup(g) {
    const first = g.items[0], shown = g.items.slice(0, 25);
    const title = g.kind === 'photo' && g.items.length === 1 ? first.label : (g.label || `${g.lat.toFixed(4)}, ${g.lon.toFixed(4)}`);
    return h('div', { class: 'map-pop' },
      h('b', { class: 'ttl' }, icon(KIND_ICON[g.kind]), title),
      h('div', { class: 'note' }, NOTE[g.type]),
      g.kind === 'photo' ? h('div', { class: 'thumbs' }, g.items.slice(0, 4).map(p => h('img', { src: `/api/attachments/${p.attachment_id}/download?inline=1`, alt: p.label, loading: 'lazy', title: p.taken ? `${p.label} — çekim: ${fmtFull(p.taken)}` : p.label }))) : null,
      h('div', { class: 'msgs' }, shown.map(p => h('button', { type: 'button', class: 'msg', onclick: () => ctx.openMessage(p.message_id) },
        h('span', { class: 't' }, p.subject || '(konu yok)'), h('span', { class: 'm' }, `${p.from || ''} · ${fmtDate(p.date)}` + (p.ip ? ` · ${p.ip}` : '')))),
      g.items.length > shown.length ? h('div', { class: 'note' }, `ve ${fmtCount(g.items.length - shown.length)} ileti daha (tarih aralığını daraltarak görebilirsiniz)`) : null));
  }

  function drawMap() {
    if (!map) return;
    layer.clearLayers();
    const gs = groups();
    for (const g of gs) {
      const n = g.items.length;
      const html = `<span class="mk ${g.type}">${icon(KIND_ICON[g.kind]).innerHTML}${n > 1 ? `<i>${n > 999 ? '999+' : n}</i>` : ''}</span>`;
      const m = L.marker([g.lat, g.lon], { icon: L.divIcon({ className: 'mk-wrap', html, iconSize: [30, 30], iconAnchor: [15, 15], popupAnchor: [0, -14] }), title: `${g.label || ''} — ${fmtCount(n)} ileti`, keyboard: true, count: n });
      m.bindPopup(() => popup(g), { maxWidth: 320, minWidth: 240 });
      layer.addLayer(m);
    }
    const total = gs.reduce((s, g) => s + g.items.length, 0);
    countEl.textContent = `${fmtCount(gs.length)} yer · ${fmtCount(total)} konum`;
    empty.hidden = gs.length > 0;
    if (!gs.length) {
      const p = st.data.pending, busy = st.data.job.state === 'running' || p.content + p.headers > 0;
      empty.replaceChildren(icon('pin'), h('b', {}, busy ? 'İletiler konum için taranıyor…' : 'Gösterilecek konum yok'),
        h('span', {}, busy ? 'Bulunan konumlar haritaya eklenecek.' : 'Seçili türlerde ve tarih aralığında konum bulunamadı. Soldan türleri ve tarihi değiştirebilirsiniz.'));
    }
    if (gs.length && !st.fitted) { st.fitted = true; fit(); }
  }
  function fit() {
    const gs = groups();
    if (map && gs.length) map.fitBounds(L.latLngBounds(gs.map(g => [g.lat, g.lon])).pad(0.15), { maxZoom: 13 });
  }

  function drawTree() {
    const d = st.data, counts = { ip: 0, link: 0, photo: 0, provider: 0 };
    for (const p of d?.points || []) { if (p.kind === 'ip' && p.quality === 'provider') counts.provider++; else counts[p.kind]++; }
    const toggle = (key, on, set) => { const c = h('input', { type: 'checkbox', checked: on, onchange: () => { set(c.checked); drawMap(); } }); return c; };
    const from = h('input', { type: 'date', value: st.from, title: 'Başlangıç tarihi', onchange: () => { st.from = from.value; load(); } });
    const to = h('input', { type: 'date', value: st.to, title: 'Bitiş tarihi', onchange: () => { st.to = to.value; load(); } });
    const job = d?.job || {}, pend = d ? d.pending.content + d.pending.headers : 0;
    const fill = h('i', {}); fill.style.width = (job.total ? Math.min(100, Math.floor(job.done * 100 / job.total)) : 0) + '%';
    tree.replaceChildren(
      h('div', { class: 'tree-head' }, h('h2', {}, 'Harita')),
      h('div', { class: 'map-side' },
        h('div', { class: 'map-kinds' }, KINDS.map(([k, ic, label, hint]) => h('label', { class: 'map-kind', title: hint },
          toggle(k, st.on[k], v => { st.on[k] = v; store.set('map.kinds', st.on); }), h('span', { class: 'mk ' + (k === 'ip' ? 'sender' : k) }, icon(ic)), h('span', { class: 'grow' }, label), h('span', { class: 'count' }, fmtCount(counts[k])))),
        h('label', { class: 'map-kind sub', title: NOTE.provider },
          toggle('providers', st.providers, v => { st.providers = v; store.set('map.providers', v); }), h('span', { class: 'mk provider' }, icon('mail')), h('span', { class: 'grow' }, 'Sağlayıcı sunucuları'), h('span', { class: 'count' }, fmtCount(counts.provider)))),
        h('div', { class: 'map-field' }, h('span', {}, 'Tarih aralığı'), h('div', { class: 'dates' }, from, '–', to)),
        st.accounts?.length > 1 ? h('div', { class: 'map-field' }, h('span', {}, 'Hesap'), (() => {
          const s = h('select', { onchange: () => { st.account = s.value; load(); } }, h('option', { value: '' }, 'Tüm hesaplar'), st.accounts.map(a => h('option', { value: a.id, selected: String(a.id) === st.account }, a.email)));
          return s;
        })()) : null,
        job.state === 'running' ? h('div', { class: 'map-note' }, h('b', {}, job.phase === 'headers' ? 'Gönderim IP\'leri okunuyor…' : 'İletiler konum için taranıyor…'),
          h('div', { class: 'progress' }, fill), h('span', {}, `${fmtCount(job.done)} / ${fmtCount(job.total)} ileti · ${fmtCount(job.found)} konum bulundu`)) : null,
        job.state !== 'running' && pend ? h('div', { class: 'map-note' }, `${fmtCount(pend)} ileti henüz taranmadı.`, btn('Şimdi tara', scan, 'small primary', 'refresh')) : null,
        job.state === 'done' && job.error ? h('div', { class: 'map-note bad' }, 'Bazı hesaplarda posta sunucusuna bağlanılamadı; gönderim IP\'leri sonra yeniden denenecek.') : null,
        d && !d.geoip.ready ? h('div', { class: 'map-note' }, h('b', {}, 'IP konum veritabanı kurulu değil'),
          `Gönderim konumları gösterilemiyor (${fmtCount(d.with_ip)} iletinin IP'si biliniyor). Sunucu güncellenince veritabanı kendiliğinden indirilir.`) : null,
        h('div', { class: 'map-note muted' },
          'IP konumu şehir düzeyinde yaklaşıktır ve bugünkü kayıtlara dayanır. Konumlar sunucuda çıkarılır; yalnız harita görüntüleri harita sağlayıcısından gelir.',
          d?.geoip.ready ? h('span', {}, 'IP konum verisi: ', h('a', { href: 'https://db-ip.com', target: '_blank', rel: 'noopener noreferrer' }, 'DB-IP'), d.geoip.built ? ` (${new Date(d.geoip.built * 1000).toLocaleDateString('tr-TR', { month: 'long', year: 'numeric' })})` : '') : null)));
  }

  async function scan() { try { st.data.job = (await post('/map/scan')).job; drawTree(); watch(); } catch (e) { fail(e); } }
  function watch() { clearTimeout(st.timer); st.timer = setTimeout(() => { if (mapEl.isConnected) load(); }, 1500); }

  async function load() {
    clearTimeout(st.timer);
    try {
      st.data = await get('/map', { account: st.account, date_from: st.from ? dayStart(st.from) : null, date_to: st.to ? dayStart(st.to) + 86400 : null });
    } catch (e) { fail(e); return; }
    if (!mapEl.isConnected) return;
    if (map && !st.tiles) { st.tiles = L.tileLayer(st.data.tiles, { attribution: st.data.attribution, maxZoom: 19 }).addTo(map); }
    drawTree(); drawMap();
    const pend = st.data.pending.content + st.data.pending.headers;
    if (st.data.job.state === 'running') watch();
    else if (pend && !st.autoScan) { st.autoScan = true; scan(); }             // eski iletiler ilk açılışta kendiliğinden taranır
  }

  return {
    async mount() {
      live?.remove(); live = null;
      content.replaceChildren(h('div', { class: 'page' },
        h('div', { class: 'page-head' }, iconBtn('menu', 'Süzgeçler', () => ctx.pane('tree'), 'only-narrow'), h('h2', {}, 'Harita', countEl), btn('Tümünü göster', () => fit(), 'small', 'expand')),
        h('div', { class: 'map-box' }, mapEl, empty)));
      tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'Harita')));
      ctx.pane('list');
      try { st.accounts = await ctx.accounts(); } catch { st.accounts = []; }
      try { L = await loadLeaflet(); } catch (e) { empty.hidden = false; empty.replaceChildren(icon('pin'), h('b', {}, e.message)); return; }
      if (!mapEl.isConnected) return;
      map = live = L.map(mapEl, { worldCopyJump: true, minZoom: 2, maxZoom: 19, zoomControl: true }).setView([39, 35], 5);
      map.attributionControl.setPrefix(false);
      layer = L.markerClusterGroup({
        showCoverageOnHover: false, maxClusterRadius: 46, spiderfyOnMaxZoom: true,
        iconCreateFunction: c => { const n = c.getAllChildMarkers().reduce((s, m) => s + (m.options.count || 1), 0); return L.divIcon({ className: 'mk-wrap', html: `<span class="mk cluster">${n > 9999 ? '9999+' : n}</span>`, iconSize: [38, 38], iconAnchor: [19, 19] }); },
      }).addTo(map);
      new ResizeObserver(() => map.invalidateSize()).observe(mapEl);
      await load();
    },
    refreshTree: async full => { if (full && mapEl.isConnected) await load(); },
  };
}
