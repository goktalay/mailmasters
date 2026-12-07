// Ortak arayüz yardımcıları: öğe oluşturma, simgeler, pencere, menü, bildirim, biçimlendirme.
const P = {
  mail: '<path d="M4 6h16v12H4z"/><path d="m4 7 8 6 8-6"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.5a6.5 6.5 0 0 1 3.5 5.5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.3-4.3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  more: '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  back: '<path d="m15 6-6 6 6 6"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
  clip: '<path d="m20 11-8.5 8.5a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L14 7"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  reply: '<path d="M9 7 4 12l5 5"/><path d="M4 12h9a7 7 0 0 1 7 7"/>',
  replyall: '<path d="M11 7 6 12l5 5M6 7 1 12l5 5"/><path d="M6 12h9a7 7 0 0 1 7 7"/>',
  forward: '<path d="m15 7 5 5-5 5"/><path d="M20 12h-9a7 7 0 0 0-7 7"/>',
  move: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M10 13h6m-2.5-2.5L16 13l-2.5 2.5"/>',
  download: '<path d="M12 4v11m-4-4 4 4 4-4M5 20h14"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  inbox: '<path d="M4 13 6.5 5h11L20 13v6H4z"/><path d="M4 13h5l1 2h4l1-2h5"/>',
  send: '<path d="M21 3 10 14M21 3l-7 18-4-7-7-4z"/>',
  draft: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/>',
  pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  logout: '<path d="M10 4H5v16h5M15 8l4 4-4 4M19 12H9"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01"/>',
  translate: '<path d="M4 5h8M8 3v2M5.5 9.5c1.6 1.9 3.4 3 5.5 3.6M11 5c-.6 3.4-2.9 6.2-6.5 7.8"/><path d="M12.5 20l4-9 4 9M14 17h5"/>',
  chat: '<path d="M4 5h12v9H9l-3 3v-3H4z"/><path d="M10 17h6l3 3v-3h1V9h-2"/>',
  spark: '<path d="M11 3l1.9 5.1L18 10l-5.1 1.9L11 17l-1.9-5.1L4 10l5.1-1.9z"/><path d="M18.5 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
  expand: '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>',
  pin: '<path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0 1 13 0c0 4.800-6.5 11-6.500 11z"/><circle cx="12" cy="10" r="2.4"/>',
  image: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m4.500 17 4.500-4 3.500 3 3-2.500 4 3.500"/>',
  panel: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15"/>',
  split: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M14.5 4.5v15"/>',
  server: '<rect x="4" y="4" width="16" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="16" height="6.5" rx="1.5"/><path d="M7.5 7.3h.01M7.5 16.8h.01M11 7.3h5M11 16.8h5"/>',
  disk: '<ellipse cx="12" cy="6.5" rx="7.5" ry="3"/><path d="M4.5 6.5v11c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-11M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"/>',
  cpu: '<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/><path d="M10 10h4v4h-4zM9.5 3.5v3M14.5 3.5v3M9.5 17.5v3M14.5 17.5v3M3.5 9.5h3M3.5 14.5h3M17.5 9.5h3M17.5 14.5h3"/>',
  chip: '<rect x="3.5" y="7" width="17" height="9" rx="1.5"/><path d="M7 16v3M11 16v3M15 16v3M19 16v3M7.5 10v3M11.5 10v3M15.5 10v3"/>',
  alert: '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.5M12 17.2h.01"/>',
  briefcase: '<rect x="3.5" y="7.5" width="17" height="12" rx="2"/><path d="M9 7.5V5.5a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 5.5v2M3.5 13h17"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  cart: '<path d="M3.5 4.5h2.2l2.3 10.5h9.6l1.9-7.5H7"/><circle cx="9.5" cy="19" r="1.3"/><circle cx="17" cy="19" r="1.3"/>',
  coin: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v10M14.6 9.6c-.6-.8-1.5-1.1-2.6-1.1-1.5 0-2.6.7-2.6 1.8 0 2.5 5.2 1.2 5.2 3.7 0 1.1-1.1 1.8-2.6 1.8-1.2 0-2.1-.4-2.7-1.2"/>',
  flag: '<path d="M6 21V4M6 5h12l-2.5 4 2.5 4H6"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
};

export function icon(name) {
  const s = document.createElement('span');
  s.className = 'ic';
  s.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${P[name] || ''}</svg>`;
  return s;
}

export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== 'list' && k !== 'form') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(3)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);

export function iconBtn(name, title, onclick, cls = '') {
  return h('button', { class: 'icon-btn ' + cls, type: 'button', title, 'aria-label': title, onclick }, icon(name));
}

export function btn(label, onclick, cls = '', ic = null) {
  return h('button', { class: 'btn ' + cls, type: 'button', onclick }, ic && icon(ic), label);
}

export function toast(text, kind = '', action = null) {
  const t = h('div', { class: 'toast ' + kind }, h('span', { class: 'grow' }, text));
  if (action) t.append(btn(action.label, () => { t.remove(); action.fn(); }, 'small'));
  $('#toasts').append(t);
  setTimeout(() => t.remove(), action ? 12000 : 4500);
}

export const fail = e => { if (e && !e.code) console.error(e); toast(e?.message || 'Bir şeyler ters gitti', 'err'); };

/** Pencere açar. build(close) gövde öğelerini döndürür; buttons: [{label, cls, fn(close)}]. */
export function modal({ title, body, buttons = [], wide = false, flush = false, onClose = null }) {
  const overlay = h('div', { class: 'overlay' });
  const close = () => { overlay.remove(); document.removeEventListener('keydown', onKey); onClose?.(); };
  const onKey = e => { if (e.key === 'Escape' && overlay === $('#modals').lastElementChild) close(); };
  const foot = h('div', { class: 'modal-foot' });
  for (const b of buttons) {
    const el = btn(b.label, async () => {
      el.disabled = true;
      try { await b.fn(close); } catch (e) { fail(e); } finally { el.disabled = false; }
    }, b.cls || '');
    foot.append(el);
  }
  const box = h('div', { class: 'modal' + (wide ? ' wide' : ''), role: 'dialog', 'aria-modal': 'true' },
    h('div', { class: 'modal-head' }, h('h2', {}, title), iconBtn('close', 'Kapat', close)),
    h('div', { class: 'modal-body' + (flush ? ' flush' : '') }, body),
    buttons.length ? foot : null);
  overlay.append(box);
  overlay.addEventListener('mousedown', e => { if (e.target === overlay && !wide) close(); });
  document.addEventListener('keydown', onKey);
  $('#modals').append(overlay);
  (box.querySelector('input:not([type=checkbox]), textarea, select') || box.querySelector('button.primary'))?.focus();
  return { close, box, setTitle: t => { box.querySelector('.modal-head h2').textContent = t; } };
}

export function ask(title, label, value = '') {
  return new Promise(resolve => {
    const input = h('input', { value, maxLength: 120 });
    let done = false;
    const finish = (v, close) => { done = true; close(); resolve(v); };
    const m = modal({
      title, body: h('label', {}, label, input), onClose: () => { if (!done) resolve(null); },
      buttons: [{ label: 'Vazgeç', fn: c => finish(null, c) }, { label: 'Tamam', cls: 'primary', fn: c => finish(input.value.trim() || null, c) }],
    });
    input.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); finish(input.value.trim() || null, m.close); } });
    input.select();
  });
}

export function confirmBox(title, text, okLabel = 'Evet', danger = false) {
  return new Promise(resolve => {
    let done = false;
    const finish = (v, close) => { done = true; close(); resolve(v); };
    modal({
      title, body: h('p', { style: 'margin:0' }, text), onClose: () => { if (!done) resolve(false); },
      buttons: [{ label: 'Vazgeç', fn: c => finish(false, c) }, { label: okLabel, cls: danger ? 'danger' : 'primary', fn: c => finish(true, c) }],
    });
  });
}

/** Açılır menü: items = [{label, icon, fn, danger} | 'sep'] */
/** Menü. anchor: öğe ya da {x, y} (sağ tık noktası). */
export function menu(anchor, items) {
  document.querySelector('.menu')?.remove();
  const m = h('div', { class: 'menu', role: 'menu' });
  const list = items.filter(Boolean).filter((it, i, a) => it !== 'sep' || (i > 0 && a[i - 1] !== 'sep'));      // baştaki ve yinelenen ayırıcılar atılır
  while (list.at(-1) === 'sep') list.pop();
  for (const it of list) {
    if (it === 'sep') { m.append(h('div', { class: 'sep' })); continue; }
    m.append(h('button', { type: 'button', class: it.danger ? 'danger' : '', onclick: () => { m.remove(); it.fn(); } }, it.icon && icon(it.icon), it.label));
  }
  document.body.append(m);
  const r = anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: anchor.x, top: anchor.y, bottom: anchor.y };
  m.style.left = Math.max(6, Math.min(r.left, innerWidth - m.offsetWidth - 6)) + 'px';
  m.style.top = (r.bottom + m.offsetHeight + 6 > innerHeight ? Math.max(6, r.top - m.offsetHeight - 4) : r.bottom + 4) + 'px';
  setTimeout(() => {
    const off = e => { if (!m.contains(e.target)) { m.remove(); document.removeEventListener('mousedown', off, true); } };
    document.addEventListener('mousedown', off, true);
  });
}

/** Öğeye sağ tık menüsü bağlar. items: olay alıp menü öğelerini döndüren işlev (boş dönerse tarayıcı menüsü açılır). */
export function ctxMenu(el, items) {
  el.addEventListener('contextmenu', e => {
    if (e.target.closest('input:not([type=checkbox]), textarea, [contenteditable=true]')) return;
    const list = (items(e) || []).filter(Boolean);
    if (!list.length) return;
    e.preventDefault(); e.stopPropagation();
    menu({ x: e.clientX, y: e.clientY }, list);
  });
  return el;
}
/** Klavye kısayolu şu an uygulanabilir mi: pencere / menü açık değil, yazı alanında değil, değiştirici tuş yok. */
export const keyFree = (e, mods = false) => !e.defaultPrevented && (mods || !(e.ctrlKey || e.metaKey || e.altKey)) && !document.querySelector('.overlay, .menu')
  && !e.target.closest?.('input:not([type=checkbox]), textarea, select, [contenteditable=true]');

const pad = n => String(n).padStart(2, '0');
export const MONTHS = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'];
export const DOW = ['Pzt', 'Sal', 'Çar', 'Per', 'Cum', 'Cmt', 'Paz'];

export function fmtDate(ts) {
  const d = new Date(ts * 1000), now = new Date();
  if (d.toDateString() === now.toDateString()) return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.getFullYear() === now.getFullYear()) return `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)}`;
  return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
}
export function fmtFull(ts) {
  const d = new Date(ts * 1000);
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
const tr1 = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 1 }), tr2 = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 2 });
export const fmtCount = n => new Intl.NumberFormat('tr-TR').format(n || 0);
export function fmtSize(n) {
  n = n || 0;
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(0) + ' KB';
  if (n < 1073741824) return tr1.format(n / 1048576) + ' MB';
  return tr2.format(n / 1073741824) + ' GB';
}
export const toLocalInput = ts => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
export const fromLocalInput = s => Math.floor(new Date(s).getTime() / 1000);
export const person = ([name, addr]) => name ? `${name} <${addr}>` : addr;

export const store = {
  get(k, d = null) { try { const v = localStorage.getItem('mm.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('mm.' + k, JSON.stringify(v)); } catch { /* özel pencere */ } },
};

/** Sıralanabilir sütun başlığı. sort: {key, dir}; aynı sütuna yeniden tıklanınca yön döner. desc: ilk tıklamada azalan mı (tarih, boyut, sayı) */
export function sortBtn(label, key, sort, desc, onChange) {
  const on = sort.key === key;
  return h('button', {
    type: 'button', class: 'sort' + (on ? ' on' : ''), title: `${label} sütununa göre sırala` + (on ? ' (tekrar tıklayınca ters çevrilir)' : ''),
    onclick: () => { sort.dir = on ? (sort.dir === 'asc' ? 'desc' : 'asc') : (desc ? 'desc' : 'asc'); sort.key = key; onChange(sort); },
  }, label, on ? h('span', { class: 'arrow', 'aria-label': sort.dir === 'asc' ? 'artan' : 'azalan' }, sort.dir === 'asc' ? '▲' : '▼') : null);
}
export const sortTh = (label, key, sort, desc, onChange, cls) =>
  h('th', { class: cls, 'aria-sort': sort.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : null }, sortBtn(label, key, sort, desc, onChange));
/** Sunucudan gelmiş kısa listeyi tarayıcıda sıralar (arama sonuçları). val: satırdan karşılaştırılacak değeri verir */
export function sortRows(rows, sort, val) {
  const d = sort.dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => { const x = val(a), y = val(b); return d * (typeof x === 'number' ? x - y : String(x).localeCompare(String(y), 'tr', { sensitivity: 'base' })); });
}

/**
 * Paneller arası ayırıcı: sürükleyince genişlik --<name> CSS değişkenine yazılır ve tarayıcıda saklanır; çift tık varsayılana döner,
 * klavyede sol/sağ ok 16 px oynatır. side 'r': ayırıcı panelin sağ kenarında (panel solda); 'l': sol kenarında (panel sağda).
 */
export function splitter({ name, min, max, side = 'r', cls = '', panel = null }) {
  const root = document.documentElement, key = 'w.' + name, sign = side === 'r' ? 1 : -1;
  const apply = w => { if (w == null) root.style.removeProperty('--' + name); else root.style.setProperty('--' + name, w + 'px'); };
  const el = h('div', { class: `splitter ${side} ${cls}`.trim(), role: 'separator', tabIndex: 0, 'aria-orientation': 'vertical', 'aria-label': 'Panel genişliği', title: 'Sürükleyerek genişliği ayarlayın (çift tık: varsayılan genişlik)' });
  const width = () => (panel ? panel() : el.parentElement).getBoundingClientRect().width;
  const set = w => { w = Math.round(Math.max(min, Math.min(max, w))); apply(w); store.set(key, w); };
  apply(store.get(key));
  el.addEventListener('pointerdown', e => {
    if (e.button) return;
    e.preventDefault();
    const x0 = e.clientX, w0 = width();
    el.setPointerCapture(e.pointerId); el.classList.add('drag'); document.body.classList.add('resizing');
    const move = ev => set(w0 + sign * (ev.clientX - x0));
    const up = () => { el.classList.remove('drag'); document.body.classList.remove('resizing'); el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up); };
    el.addEventListener('pointermove', move); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
  });
  el.addEventListener('dblclick', () => { apply(null); store.set(key, null); });
  el.addEventListener('keydown', e => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    set(width() + sign * (e.key === 'ArrowRight' ? 16 : -16));
  });
  return el;
}

/** Sürükle-bırak yükü (ileti ya da dosya kimlikleri) */
export const drag = {
  set(e, type, ids) { e.dataTransfer.setData('application/x-mm', JSON.stringify({ type, ids })); e.dataTransfer.effectAllowed = 'move'; drag.cur = { type, ids }; },
  cur: null,
};
