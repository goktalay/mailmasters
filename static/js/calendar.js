// Takvim görünümü: gün, hafta, ay, yıl. Etkinlikler iletilere bağlanabilir ve uyarı verebilir.
import { del, get, post } from './api.js';
import { $, btn, ctxMenu, DOW, fail, fmtCount, fmtFull, h, icon, iconBtn, MONTHS, store } from './ui.js';

const DAY = 86400, HOUR_PX = 44;
// İletilerden kendiliğinden bulunan etkinlik türleri: [anahtar, simge, ad, açıklama]
const KINDS = [
  ['meeting', 'calendar', 'Randevular', 'Toplantı, görüşme, randevu; takvim daveti ekleri (.ics)'],
  ['payment', 'coin', 'Ödeme ve alacaklar', 'Son ödeme / vade tarihleri; gönderdiğiniz faturalar alacak olarak görünür'],
  ['promise', 'flag', 'Verilen sözler', '"Cuma gününe kadar göndereceğim" gibi tarih verilmiş sözler, teslim tarihleri'],
];
const KIND_ICON = Object.fromEntries(KINDS.map(k => [k[0], k[1]]));
const MODES = [['day', 'Gün'], ['week', 'Hafta'], ['month', 'Ay'], ['year', 'Yıl']];
const startOfDay = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monday = d => addDays(startOfDay(d), -((d.getDay() + 6) % 7));
const ts = d => Math.floor(d.getTime() / 1000);
const same = (a, b) => a.toDateString() === b.toDateString();
const hm = t => { const d = new Date(t * 1000); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

export function calendarView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const st = { mode: 'month', date: new Date(), on: store.get('cal.kinds', { meeting: true, payment: true, promise: true }), agenda: null, timer: 0 };
  const shown = list => list.filter(e => !e.kind || st.on[e.kind] !== false);
  const title = h('h2', {}), body = h('div', { class: 'page-body' }), modes = h('div', { class: 'chips' });

  const newAt = (d, hour = null) => {
    const s = new Date(d.getFullYear(), d.getMonth(), d.getDate(), hour ?? Math.min(23, new Date().getHours() + 1));
    ctx.eventDialog({ start: ts(s), end: ts(s) + 3600 });
  };
  const evEl = (e, withTime = true) => ctxMenu(h('div', {
    class: 'ev' + (e.kind ? ' k-' + e.kind : e.message_id ? ' mail' : '') + (e.auto ? ' auto' : ''),
    title: `${e.title} — ${fmtFull(e.start)}${e.auto ? '\nİletiden kendiliğinden bulundu' : ''}`, onclick: x => { x.stopPropagation(); ctx.eventDialog(e); },
  }, e.kind ? icon(KIND_ICON[e.kind] || 'calendar') : null, withTime && !e.all_day ? hm(e.start) + ' ' : '', e.title), () => [
    { label: 'Düzenle', icon: 'pen', fn: () => ctx.eventDialog(e) },
    e.message_id && { label: 'İletiyi aç', icon: 'mail', fn: () => ctx.openMessage(e.message_id) },
    'sep',
    { label: 'Sil', icon: 'trash', danger: true, fn: async () => { try { await del('/events/' + e.id); ctx.changed(true); } catch (err) { fail(err); } } }]);
  const onDay = (events, d) => { const a = ts(d), b = a + DAY; return events.filter(e => e.start < b && Math.max(e.end, e.start + 1) > a); };

  function range() {
    const d = st.date;
    if (st.mode === 'day') return [startOfDay(d), addDays(startOfDay(d), 1)];
    if (st.mode === 'week') return [monday(d), addDays(monday(d), 7)];
    if (st.mode === 'year') return [new Date(d.getFullYear(), 0, 1), new Date(d.getFullYear() + 1, 0, 1)];
    const first = monday(new Date(d.getFullYear(), d.getMonth(), 1));
    return [first, addDays(first, 42)];
  }

  function step(n) {
    const d = st.date;
    st.date = st.mode === 'day' ? addDays(d, n) : st.mode === 'week' ? addDays(d, 7 * n)
      : st.mode === 'year' ? new Date(d.getFullYear() + n, d.getMonth(), 1) : new Date(d.getFullYear(), d.getMonth() + n, 1);
    draw();
  }

  function monthGrid(events, from) {
    const today = new Date();
    return [h('div', { class: 'cal-dow' }, DOW.map(d => h('div', {}, d))),
      h('div', { class: 'cal-month' }, Array.from({ length: 42 }, (_, i) => {
        const d = addDays(from, i), list = onDay(events, d);
        return h('div', { class: 'cal-cell' + (d.getMonth() !== st.date.getMonth() ? ' out' : '') + (same(d, today) ? ' today' : ''), onclick: () => newAt(d) },
          h('span', { class: 'd', title: 'Günü aç', onclick: e => { e.stopPropagation(); st.mode = 'day'; st.date = d; draw(); } }, d.getDate()),
          list.slice(0, 3).map(e => evEl(e)), list.length > 3 ? h('span', { class: 'muted', style: 'font-size:11px' }, `+${list.length - 3} daha`) : null);
      }))];
  }

  function timeGrid(events, from, days) {
    const today = new Date();
    const cols = Array.from({ length: days }, (_, i) => addDays(from, i));
    const grid = h('div', { class: 'cal-week', style: `grid-template-columns:48px repeat(${days},minmax(0,1fr))` });
    grid.append(h('div', { class: 'cal-colhead', style: 'border-left:0' }));
    for (const d of cols) {
      grid.append(h('div', { class: 'cal-colhead' + (same(d, today) ? ' today' : '') }, h('b', {}, `${DOW[(d.getDay() + 6) % 7]} ${d.getDate()}`),
        onDay(events, d).filter(e => e.all_day).map(e => evEl(e, false))));
    }
    grid.append(h('div', { class: 'hours' }, Array.from({ length: 24 }, (_, i) => h('div', {}, i ? `${String(i).padStart(2, '0')}:00` : ''))));
    for (const d of cols) {
      const a = ts(d);
      const col = h('div', { class: 'cal-col', style: `height:${24 * HOUR_PX}px`, onclick: e => { if (e.target === col) newAt(d, Math.floor(e.offsetY / HOUR_PX)); } });
      const list = onDay(events, d).filter(e => !e.all_day);
      list.forEach((e, i) => {
        const s = Math.max(e.start, a), en = Math.min(Math.max(e.end, e.start + 1800), a + DAY);
        const el = evEl(e);
        el.style.top = (s - a) / 3600 * HOUR_PX + 'px';
        el.style.height = Math.max(20, (en - s) / 3600 * HOUR_PX - 2) + 'px';
        const overlap = list.filter((o, j) => j < i && o.start < e.end && Math.max(o.end, o.start + 1800) > e.start).length;
        if (overlap) el.style.left = 3 + Math.min(overlap, 3) * 22 + 'px';
        col.append(el);
      });
      grid.append(col);
    }
    setTimeout(() => { body.scrollTop = 7.5 * HOUR_PX; });
    return [grid];
  }

  function yearGrid(events) {
    const y = st.date.getFullYear(), today = new Date();
    const days = new Set();
    for (const e of events) for (let t = e.start; t <= Math.max(e.end, e.start); t += DAY) days.add(new Date(t * 1000).toDateString());
    return [h('div', { class: 'cal-year' }, MONTHS.map((name, mi) => {
      const first = new Date(y, mi, 1), lead = (first.getDay() + 6) % 7, n = new Date(y, mi + 1, 0).getDate();
      return h('div', { class: 'mini' }, h('h4', { onclick: () => { st.mode = 'month'; st.date = first; draw(); } }, name),
        h('div', { class: 'g' }, DOW.map(d => h('span', { class: 'h' }, d[0])), Array.from({ length: lead }, () => h('span', { class: 'h' })),
          Array.from({ length: n }, (_, i) => {
            const d = new Date(y, mi, i + 1);
            return h('span', { class: (days.has(d.toDateString()) ? 'has ' : '') + (same(d, today) ? 'today' : ''), onclick: () => { st.mode = 'day'; st.date = d; draw(); } }, i + 1);
          })));
    }))];
  }

  async function draw() {
    modes.replaceChildren(...MODES.map(([k, label]) => h('button', { type: 'button', class: 'chip' + (st.mode === k ? ' on' : ''), onclick: () => { st.mode = k; draw(); } }, label)));
    const [from, to] = range(), d = st.date;
    title.textContent = st.mode === 'year' ? String(d.getFullYear()) : st.mode === 'month' ? `${MONTHS[d.getMonth()]} ${d.getFullYear()}`
      : st.mode === 'day' ? `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}, ${DOW[(d.getDay() + 6) % 7]}`
        : `${from.getDate()} ${MONTHS[from.getMonth()]} – ${addDays(to, -1).getDate()} ${MONTHS[addDays(to, -1).getMonth()]} ${addDays(to, -1).getFullYear()}`;
    let events;
    try { events = shown((await get('/events', { start: ts(from), end: ts(to) })).events); } catch (e) { fail(e); return; }
    body.replaceChildren(...(st.mode === 'month' ? monthGrid(events, from) : st.mode === 'year' ? yearGrid(events) : timeGrid(events, from, st.mode === 'day' ? 1 : 7)));
  }

  // ---- iletilerden bulunanlar: tarama durumu ve tür süzgeci
  async function scan(reset = false) {
    try { st.agenda = { ...(st.agenda || {}), job: (await post('/agenda/scan', { tz: Intl.DateTimeFormat().resolvedOptions().timeZone, reset })).job }; } catch (e) { fail(e); return; }
    watch();
  }
  function watch() { clearTimeout(st.timer); st.timer = setTimeout(async () => { if (body.isConnected) { await loadAgenda(); } }, 1200); }
  async function loadAgenda(first = false) {
    const was = st.agenda?.job?.state;
    try { st.agenda = await get('/agenda'); } catch { return; }
    const job = st.agenda.job;
    if (job.state === 'running') watch();
    else if (first && st.agenda.pending) { scan(); return; }                    // yeni gelmiş / hiç taranmamış iletiler: kendiliğinden tara
    if (was === 'running' || job.state === 'running') await Promise.all([draw(), drawTree()]);
  }

  function agendaBox() {
    const a = st.agenda, job = a?.job || {};
    const fill = h('i', {}); fill.style.width = (job.total ? Math.min(100, Math.floor(job.done * 100 / job.total)) : 0) + '%';
    return h('div', { class: 'map-side cal-auto' },
      h('div', { class: 'map-field' }, h('span', {}, 'İletilerden bulunanlar'),
        h('div', { class: 'map-kinds' }, KINDS.map(([k, ic, label, hint]) => {
          const c = h('input', { type: 'checkbox', checked: st.on[k] !== false, onchange: () => { st.on[k] = c.checked; store.set('cal.kinds', st.on); draw(); drawTree(); } });
          return h('label', { class: 'map-kind', title: hint }, c, h('span', { class: 'mk k-' + k }, icon(ic)), h('span', { class: 'grow' }, label), h('span', { class: 'count' }, a ? fmtCount(a.counts[k] || 0) : ''));
        }))),
      job.state === 'running' ? h('div', { class: 'map-note' }, h('b', {}, 'İletiler taranıyor…'), h('div', { class: 'progress' }, fill),
        h('span', {}, `${fmtCount(job.done)} / ${fmtCount(job.total)} ileti · ${fmtCount(job.found)} etkinlik bulundu`)) : null,
      job.state !== 'running' && a ? h('div', { class: 'map-note muted' },
        'Randevu, verilen söz ve ödeme tarihleri iletilerden kendiliğinden yerleştirilir (kesik çizgili). İletiler sunucuda taranır, dışarı gönderilmez. Yanlış olanı silin; düzenlediğiniz kalıcı olur.',
        btn('Yeniden tara', () => { if (confirm('Kendiliğinden bulunan etkinlikler silinip bütün iletiler yeniden taranacak. Düzenledikleriniz korunur.')) scan(true); }, 'small', 'refresh')) : null);
  }

  async function drawTree() {
    const now = Math.floor(Date.now() / 1000);
    let events = [];
    try { events = shown((await get('/events', { start: now, end: now + 60 * DAY })).events).slice(0, 30); } catch { /* yaklaşanlar isteğe bağlı */ }
    tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'Takvim'), iconBtn('plus', 'Yeni etkinlik', () => newAt(st.date))),
      agendaBox(),
      h('div', { class: 'cal-upcoming' }, 'Yaklaşanlar'),
      events.length ? h('ul', {}, events.map(e => h('li', {}, h('div', { class: 'node', onclick: () => { st.date = new Date(e.start * 1000); st.mode = 'day'; ctx.pane('list'); draw(); } },
        icon(e.kind ? KIND_ICON[e.kind] : e.remind_at != null && !e.reminded ? 'bell' : 'calendar'), h('span', { class: 'label' }, e.title, h('small', {}, fmtFull(e.start)))))))
        : h('div', { class: 'tree-empty' }, 'Önümüzdeki 60 günde etkinlik yok. Bir iletiyi açıp "Takvime ekle" ile tarihe bağlayabilir, uyarı kurabilirsiniz.',
          btn('Yeni etkinlik', () => newAt(st.date), 'primary', 'plus')));
  }

  return {
    async mount(args = {}) {
      if (args.date) { st.date = new Date(args.date * 1000); st.mode = 'day'; }
      content.replaceChildren(h('div', { class: 'page' },
        h('div', { class: 'page-head' }, iconBtn('menu', 'Yaklaşanlar', () => ctx.pane('tree'), 'only-narrow'), btn('Bugün', () => { st.date = new Date(); draw(); }, 'small'),
          iconBtn('back', 'Önceki', () => step(-1)), iconBtn('chevron', 'Sonraki', () => step(1)), title, modes), body));
      ctx.pane('list');
      await Promise.all([draw(), drawTree()]);
      loadAgenda(true).then(drawTree);
    },
    refreshTree: async () => { await Promise.all([draw(), drawTree()]); },
  };
}
