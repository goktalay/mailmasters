// İleti listesi + okuyucu. Hesap, klasör, kişi ve arama görünümleri aynı bileşeni farklı süzgeçlerle kullanır.
import { get, patch, post } from './api.js';
import { pickFolder } from './tree.js';
import { openPreview } from './preview.js';
import { showTranslation } from './translate.js';
import { btn, confirmBox, ctxMenu, drag, fail, fmtCount, fmtDate, fmtFull, fmtSize, h, icon, iconBtn, menu, keyFree, modal, person, sortBtn, splitter, store, toast } from './ui.js';

const QUICK = [['all', 'Tümü'], ['unread', 'Okunmamış'], ['flagged', 'Yıldızlı'], ['att', 'Ekli']];

export async function moveMessages(ids, ctx, folderId) {
  if (folderId === undefined) folderId = await pickFolder('mail', 'İletiyi klasöre taşı');
  if (folderId === undefined) return false;
  await patch('/messages', { ids, folder_id: folderId });
  toast(ids.length > 1 ? `${ids.length} ileti taşındı` : 'İleti taşındı', 'ok');
  ctx.changed();
  return true;
}

export async function moveFiles(ids, ctx, folderId) {
  if (folderId === undefined) folderId = await pickFolder('file', 'Dosyayı klasöre taşı');
  if (folderId === undefined) return false;
  await patch('/attachments', { ids, folder_id: folderId });
  toast(ids.length > 1 ? `${ids.length} dosya taşındı` : 'Dosya taşındı', 'ok');
  ctx.changed();
  return true;
}

/** İletileri projeye ekler; proje verilmezse seçtirir (yeni proje de açılabilir). */
export async function addToProject(ids, ctx, projectId) {
  if (projectId === undefined) projectId = await pickProject();
  if (projectId == null) return false;
  await post(`/projects/${projectId}/messages`, { ids });
  toast(ids.length > 1 ? `${ids.length} ileti projeye eklendi` : 'İleti projeye eklendi', 'ok');
  ctx.changed();
  return true;
}

function pickProject() {
  return new Promise(resolve => {
    let done = false, m = null;
    const finish = v => { done = true; m.close(); resolve(v); };
    const list = h('div', { class: 'pick-list' }, h('div', { class: 'muted' }, 'Yükleniyor…'));
    const name = h('input', { placeholder: 'Yeni proje adı', maxLength: 120 });
    const create = async () => { if (!name.value.trim()) return; try { finish((await post('/projects', { name: name.value.trim() })).id); } catch (e) { fail(e); } };
    name.addEventListener('keydown', e => { if (e.key === 'Enter') create(); });
    m = modal({ title: 'Projeye ekle', body: [list, h('div', { class: 'pick-new' }, name, btn('Oluştur ve ekle', create, 'small primary', 'plus'))], onClose: () => { if (!done) resolve(null); } });
    get('/projects').then(d => list.replaceChildren(...(d.projects.length
      ? d.projects.map(p => h('button', { type: 'button', class: 'pick-item', onclick: () => finish(p.id) }, icon('briefcase'), h('span', { class: 'grow' }, p.name), h('small', {}, `${fmtCount(p.count)} ileti`)))
      : [h('div', { class: 'muted' }, 'Henüz proje yok. Aşağıdan ilk projenizi oluşturun.')]))).catch(fail);
  });
}

/** Tek iletiyi verilen kutuya çizer. hooks: {onChange(msg), onGone(id), onBack()} */
export async function renderReader(box, id, ctx, hooks = {}) {
  box.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' })));
  let m;
  try { m = await get('/messages/' + id); } catch (e) { box.replaceChildren(h('div', { class: 'empty' }, e.message)); return; }
  if (!m.seen) {
    patch('/messages', { ids: [id], seen: true }).then(() => { m.seen = 1; hooks.onChange?.(m); ctx.changed(); }).catch(() => {});
  }
  const frame = h('iframe', { sandbox: 'allow-popups allow-popups-to-escape-sandbox', referrerPolicy: 'no-referrer', title: 'İleti içeriği', src: `/api/messages/${id}/body` + (store.get('img.block', false) ? '' : '?images=1') });
  // Uzak görseller varsayılan olarak gösterilir; kullanıcı menüsünden engellenebilir.
  const banner = m.remote_images && store.get('img.block', false) ? h('div', { class: 'banner' }, 'Uzak görseller engellendi (kullanıcı menüsünden açabilirsiniz).',
    btn('Görselleri göster', e => { frame.src = `/api/messages/${id}/body?images=1`; e.currentTarget.parentElement.remove(); }, 'small')) : null;

  // Çeviri iletinin yerinde gösterilir; "Özgün" ileti çerçevesini geri getirir.
  const trHost = h('div', { class: 'tr-host', hidden: true });
  const original = () => { trHost.hidden = true; trHost.replaceChildren(); frame.hidden = false; if (banner) banner.hidden = false; trBtn.classList.remove('on'); };
  const trBtn = iconBtn('translate', 'Çevir', async () => {
    if (!trHost.hidden) { original(); return; }
    if (!await showTranslation(trHost, { message_id: id }, original)) return;
    trHost.hidden = false; frame.hidden = true; if (banner) banner.hidden = true; trBtn.classList.add('on');
  });

  const star = iconBtn('star', 'Yıldızla', async () => {
    await patch('/messages', { ids: [id], flagged: !m.flagged });
    m.flagged = m.flagged ? 0 : 1;
    star.classList.toggle('on', !!m.flagged);
    hooks.onChange?.(m); ctx.changed();
  }, 'star' + (m.flagged ? ' on' : ''));

  const remove = async () => {
    if (m.deleted || m.draft) {
      if (!await confirmBox('Kalıcı olarak sil', 'Bu ileti Mail Masters\'tan kalıcı olarak silinsin mi? Posta sunucunuzdaki kopyaya dokunulmaz.', 'Kalıcı sil', true)) return;
      await post('/messages/purge', { ids: [id] });
    } else {
      await patch('/messages', { ids: [id], deleted: true });
      toast('İleti çöp kutusuna taşındı', '', { label: 'Geri al', fn: async () => { await patch('/messages', { ids: [id], deleted: false }); ctx.changed(); hooks.onRestore?.(); } });
    }
    ctx.changed(); hooks.onGone?.(id);
  };

  const actions = h('div', { class: 'actions' },
    hooks.onBack && iconBtn('back', 'Listeye dön', hooks.onBack, 'only-narrow'),
    m.draft ? btn('Düzenle', () => ctx.compose({ draft: m }), 'small primary', 'pen') : [
      btn('Yanıtla', () => ctx.compose({ reply: m }), 'small', 'reply'),
      btn('Tümünü yanıtla', () => ctx.compose({ reply: m, all: true }), 'small', 'replyall'),
      btn('İlet', () => ctx.compose({ forward: m }), 'small', 'forward'),
    ],
    m.deleted ? btn('Geri yükle', async () => { await patch('/messages', { ids: [id], deleted: false }); ctx.changed(); hooks.onGone?.(id); }, 'small') : null,
    h('span', { class: 'grow' }), m.draft ? null : trBtn, star,
    iconBtn('more', 'Diğer işlemler', e => menu(e.currentTarget, [
      { label: 'Klasöre taşı', icon: 'move', fn: () => moveMessages([id], ctx).catch(fail) },
      { label: 'Projeye ekle', icon: 'briefcase', fn: () => addToProject([id], ctx).catch(fail) },
      { label: 'Takvime ekle', icon: 'calendar', fn: () => ctx.eventDialog({ title: m.subject || 'İleti', message_id: id }) },
      { label: 'Okunmadı olarak işaretle', icon: 'eye', fn: async () => { await patch('/messages', { ids: [id], seen: false }); m.seen = 0; hooks.onChange?.(m); ctx.changed(); } },
      !m.contact && m.from_addr && { label: 'Göndereni rehbere ekle', icon: 'user', fn: () => ctx.contactDialog({ name: m.from_name || m.from_addr, emails: [m.from_addr] }) },
      'sep',
      { label: m.deleted || m.draft ? 'Kalıcı olarak sil' : 'Sil', icon: 'trash', danger: true, fn: () => remove().catch(fail) },
    ])),
    iconBtn('trash', 'Sil', () => remove().catch(fail)));

  const meta = h('div', { class: 'reader-meta' },
    h('div', { class: 'from' }, h('b', {}, m.from_name || m.from_addr || '(gönderen yok)'), m.from_name ? ` <${m.from_addr}>` : '',
      m.contact && h('span', { class: 'chip', style: 'margin-left:8px', onclick: () => ctx.go('contacts', { contact: m.contact.id }) }, icon('user'), m.contact.name)),
    m.to.length ? h('div', { class: 'line' }, 'Kime: ' + m.to.map(person).join(', ')) : null,
    m.cc.length ? h('div', { class: 'line' }, 'Bilgi: ' + m.cc.map(person).join(', ')) : null,
    m.bcc.length ? h('div', { class: 'line' }, 'Gizli: ' + m.bcc.map(person).join(', ')) : null,
    h('div', { class: 'line' }, fmtFull(m.date)));

  const atts = m.attachments.length ? h('div', { class: 'atts' }, m.attachments.map((a, n) => ctxMenu(h('span', { class: 'att' },
    icon('file'), h('a', { class: 'name', href: `/api/attachments/${a.id}/download`, title: `${a.filename} — ön izle`, onclick: e => { e.preventDefault(); openPreview(m.attachments, n, ctx); } }, a.filename), h('span', { class: 'size' }, fmtSize(a.size)),
    h('a', { class: 'icon-btn', href: `/api/attachments/${a.id}/download`, title: 'İndir', 'aria-label': 'İndir' }, icon('download')),
    iconBtn('move', 'Dosya klasörüne taşı', () => moveFiles([a.id], ctx).catch(fail))), () => [
    { label: 'Ön izle', icon: 'eye', fn: () => openPreview(m.attachments, n, ctx) },
    { label: 'İndir', icon: 'download', fn: () => { location.href = `/api/attachments/${a.id}/download`; } },
    { label: 'Dosya klasörüne taşı', icon: 'move', fn: () => moveFiles([a.id], ctx).catch(fail) }]))) : null;
  const evs = m.events.length ? h('div', { class: 'atts' }, m.events.map(e => h('span', { class: 'chip', onclick: () => ctx.go('calendar', { date: e.start }) },
    icon('calendar'), `${e.title} — ${fmtFull(e.start)}`))) : null;

  box.replaceChildren(h('div', { class: 'reader-head' }, actions, h('h1', {}, m.subject || '(konu yok)'), meta, atts, evs), ...(banner ? [banner] : []), frame, trHost);
}

/** Bir iletiyi pencere içinde açar (dosyalar, takvim, arama görünümlerinden). */
export function openMessage(id, ctx) {
  const box = h('div', { class: 'reader' });
  const m = modal({ title: 'İleti', body: box, wide: true, flush: true });
  renderReader(box, id, ctx, { onGone: () => m.close() });
}

export function mailPane(ctx) {
  const st = { filter: {}, title: '', quick: 'all', from: '', to: '', items: [], total: 0, unread: 0, sel: new Set(), openId: null, loading: false, header: null,
    sort: store.get('sort.mail', { key: 'date', dir: 'desc' }) };
  const titleEl = h('h2', {}), countEl = h('span', { class: 'n' });
  const chips = h('div', { class: 'chips' });
  const dateFrom = h('input', { type: 'date', title: 'Başlangıç tarihi', onchange: () => { st.from = dateFrom.value; reload(); } });
  const dateTo = h('input', { type: 'date', title: 'Bitiş tarihi', onchange: () => { st.to = dateTo.value; reload(); } });
  const dates = h('div', { class: 'dates', hidden: true }, dateFrom, '–', dateTo, iconBtn('close', 'Tarih süzgecini kaldır', () => { dateFrom.value = dateTo.value = st.from = st.to = ''; reload(); }));
  const bulk = h('div', { class: 'bulk', hidden: true });
  const rows = h('div', { class: 'rows' });
  const selectAll = h('input', { type: 'checkbox', title: 'Tümünü seç', onchange: () => { st.sel = new Set(selectAll.checked ? st.items.map(m => m.id) : []); drawRows(); drawBulk(); } });
  const cols = h('div', { class: 'cols' });
  const headerSlot = h('div', {});
  const readerBtn = iconBtn('split', 'Okuma panelini gizle', () => setReader(el.dataset.reader === 'off'), 'only-wide');
  const listEl = h('div', { class: 'list' }, splitter({ name: 'list-w', min: 280, max: 1200 }), headerSlot,
    h('div', { class: 'list-head' },
      h('div', { class: 'list-title' }, iconBtn('menu', 'Klasörler', () => ctx.pane('tree'), 'only-narrow'), selectAll, titleEl, countEl,
        iconBtn('calendar', 'Tarihe göre süz', () => { dates.hidden = !dates.hidden; }), iconBtn('refresh', 'Yenile', () => { ctx.syncAll(); reload(); }), readerBtn),
      chips, dates, bulk),
    cols, rows);
  const readerEl = h('div', { class: 'reader' });
  const el = h('div', { class: 'mail' }, listEl, readerEl);
  /** Okuma paneli kapalıyken liste tüm genişliği kullanır; iletiler ayrı pencerede açılır. */
  function setReader(on) {
    el.dataset.reader = on ? 'on' : 'off'; store.set('reader.off', !on);
    readerBtn.title = on ? 'Okuma panelini gizle (liste tam genişlik)' : 'Okuma panelini göster'; readerBtn.setAttribute('aria-label', readerBtn.title); readerBtn.classList.toggle('on', !on);
  }
  setReader(!store.get('reader.off', false));

  const blank = () => readerEl.replaceChildren(h('div', { class: 'empty' }, icon('mail'), 'Okumak için bir ileti seçin'));

  function drawChips() {
    chips.replaceChildren(...QUICK.map(([k, label]) => h('button', { type: 'button', class: 'chip' + (st.quick === k ? ' on' : ''), onclick: () => { st.quick = k; drawChips(); reload(); } }, label)));
  }

  function drawCols() {
    const on = () => { store.set('sort.mail', st.sort); drawCols(); reload(); };
    cols.replaceChildren(sortBtn('Gönderen', 'from', st.sort, false, on), sortBtn('Konu', 'subject', st.sort, false, on), h('span', { class: 'grow' }),
      sortBtn('Boyut', 'size', st.sort, true, on), sortBtn('Tarih', 'date', st.sort, true, on));
  }

  function drawBulk() {
    const ids = [...st.sel];
    bulk.hidden = !ids.length;
    if (!ids.length) return;
    const act = (body, after) => async () => { try { await patch('/messages', { ids, ...body }); ctx.changed(); await reload(true); after?.(); } catch (e) { fail(e); } };
    bulk.replaceChildren(h('span', { class: 'muted' }, `${ids.length} seçili · ${fmtSize(st.items.filter(m => st.sel.has(m.id)).reduce((n, m) => n + m.size, 0))}`),
      btn('Okundu', act({ seen: true }), 'small'), btn('Okunmadı', act({ seen: false }), 'small'),
      btn('Taşı', async () => { try { if (await moveMessages(ids, ctx)) reload(true); } catch (e) { fail(e); } }, 'small', 'move'),
      st.filter.project != null
        ? btn('Projeden çıkar', async () => { try { await post(`/projects/${st.filter.project}/messages`, { ids, remove: true }); ctx.changed(); reload(true); } catch (e) { fail(e); } }, 'small')
        : btn('Projeye ekle', async () => { try { if (await addToProject(ids, ctx)) reload(true); } catch (e) { fail(e); } }, 'small', 'briefcase'),
      st.filter.box === 'trash'
        ? [btn('Geri yükle', act({ deleted: false }), 'small'), btn('Kalıcı sil', async () => {
          if (await confirmBox('Kalıcı olarak sil', `${ids.length} ileti kalıcı olarak silinsin mi?`, 'Kalıcı sil', true)) { await post('/messages/purge', { ids }); ctx.changed(); reload(true); }
        }, 'small danger', 'trash')]
        : btn('Sil', () => removeIds(ids).catch(fail), 'small danger', 'trash'));
  }

  function rowEl(m) {
    const check = h('input', { type: 'checkbox', checked: st.sel.has(m.id), onclick: e => e.stopPropagation(), onchange: () => { check.checked ? st.sel.add(m.id) : st.sel.delete(m.id); drawBulk(); } });
    const star = iconBtn('star', 'Yıldızla', async e => {
      e.stopPropagation();
      try { await patch('/messages', { ids: [m.id], flagged: !m.flagged }); m.flagged = m.flagged ? 0 : 1; star.classList.toggle('on', !!m.flagged); ctx.changed(); } catch (err) { fail(err); }
    }, 'star' + (m.flagged ? ' on' : ''));
    const who = m.outgoing || m.draft ? 'Kime: ' + (m.to.map(t => t[0] || t[1]).join(', ') || '—') : (m.from_name || m.from_addr || '(gönderen yok)');
    const row = h('div', { class: 'row' + (m.seen ? '' : ' unread') + (m.id === st.openId ? ' on' : ''), draggable: true, dataset: { id: m.id } },
      check, star, h('span', { class: 'who' }, who),
      h('span', { class: 'when' }, m.has_att ? icon('clip') : null, h('span', { class: 'sz', title: 'İleti boyutu' }, fmtSize(m.size)), fmtDate(m.date)),
      h('span', { class: 'subj' }, (m.draft ? '[Taslak] ' : '') + (m.subject || '(konu yok)')),
      h('span', { class: 'snip' }, m.snippet));
    row.addEventListener('click', () => open(m.id));
    ctxMenu(row, () => rowMenu(m));
    row.addEventListener('dragstart', e => drag.set(e, 'msg', st.sel.has(m.id) ? [...st.sel] : [m.id]));
    return row;
  }

  function drawRows() {
    countEl.textContent = st.total ? `${fmtCount(st.total)} ileti · ${fmtSize(st.size)}` + (st.unread ? ` · ${fmtCount(st.unread)} okunmamış` : '') : '';
    countEl.title = st.total ? `Bu listedeki ${fmtCount(st.total)} iletinin toplam boyutu ${fmtSize(st.size)}` : '';
    if (!st.items.length) {
      rows.replaceChildren(h('div', { class: 'empty' }, st.loading ? h('span', { class: 'spin' }) : [icon('inbox'), st.emptyText || 'Burada ileti yok']));
      return;
    }
    rows.replaceChildren(...st.items.map(rowEl));
    if (st.items.length < st.total) rows.append(h('div', { class: 'more-row' }, btn('Daha fazla göster', () => fetchPage(false), 'small')));
  }

  const wide = () => el.dataset.reader !== 'off' && matchMedia('(min-width: 901px)').matches;

  /** Listeden çıkan iletiler: açık olan da gittiyse yerine sıradaki (yoksa önceki) ileti açılır. */
  function gone(ids) {
    const set = new Set(ids), idx = st.items.findIndex(m => set.has(m.id)), wasOpen = set.has(st.openId);
    const lost = st.items.filter(m => set.has(m.id));
    if (!lost.length) return;
    st.items = st.items.filter(m => !set.has(m.id));
    st.total = Math.max(0, st.total - lost.length); st.unread = Math.max(0, st.unread - lost.filter(m => !m.seen).length);
    lost.forEach(m => st.sel.delete(m.id));
    if (wasOpen) st.openId = null;
    drawRows(); drawBulk();
    if (!wasOpen) return;
    const next = st.items[Math.min(idx, st.items.length - 1)];
    if (next && wide()) { open(next.id); rows.querySelector('.row.on')?.scrollIntoView({ block: 'nearest' }); } else { blank(); ctx.pane('list'); }
  }

  /** Siler: çöp kutusuna taşımak sorulmaz (geri alınabilir); çöpteki ileti ve taslak kalıcı silinir, o sorulur. */
  async function removeIds(ids) {
    const items = st.items.filter(m => ids.includes(m.id));
    const hard = items.filter(m => m.deleted || m.draft || st.filter.box === 'trash').map(m => m.id), soft = items.map(m => m.id).filter(i => !hard.includes(i));
    if (hard.length) {
      if (!await confirmBox('Kalıcı olarak sil', `${hard.length > 1 ? hard.length + ' ileti' : 'Bu ileti'} Mail Masters'tan kalıcı olarak silinsin mi? Posta sunucunuzdaki kopyaya dokunulmaz.`, 'Kalıcı sil', true)) return;
      await post('/messages/purge', { ids: hard });
    }
    if (soft.length) {
      await patch('/messages', { ids: soft, deleted: true });
      toast(soft.length > 1 ? `${soft.length} ileti çöp kutusuna taşındı` : 'İleti çöp kutusuna taşındı', '',
        { label: 'Geri al', fn: async () => { try { await patch('/messages', { ids: soft, deleted: false }); ctx.changed(); reload(true); } catch (e) { fail(e); } } });
    }
    ctx.changed(); gone([...hard, ...soft]);
  }

  /** Okundu / yıldız işaretleri: liste yerinde güncellenir. */
  async function flag(ids, body) {
    await patch('/messages', { ids, ...body });
    for (const it of st.items) if (ids.includes(it.id)) { if ('seen' in body) it.seen = body.seen ? 1 : 0; if ('flagged' in body) it.flagged = body.flagged ? 1 : 0; }
    drawRows(); ctx.changed();
    if ('flagged' in body && ids.includes(st.openId) && wide()) open(st.openId);
  }
  const answer = async (id, opts) => { const full = await get('/messages/' + id); ctx.compose(full.draft ? { draft: full } : { ...opts, [opts.forward ? 'forward' : 'reply']: full }); };

  /** Satırın sağ tık menüsü. Satır çoklu seçimin içindeyse işlem seçilenlerin hepsine uygulanır. */
  function rowMenu(m) {
    const ids = st.sel.has(m.id) && st.sel.size > 1 ? [...st.sel] : [m.id], many = ids.length > 1, n = many ? ` (${ids.length} ileti)` : '';
    const run = fn => () => Promise.resolve(fn()).catch(fail);
    return [
      !many && { label: 'Aç', icon: 'mail', fn: () => open(m.id) },
      !many && { label: 'Ayrı pencerede aç', icon: 'expand', fn: () => ctx.openMessage(m.id) },
      !many && m.draft && { label: 'Düzenle', icon: 'pen', fn: run(() => answer(m.id, {})) },
      !many && !m.draft && { label: 'Yanıtla', icon: 'reply', fn: run(() => answer(m.id, {})) },
      !many && !m.draft && { label: 'Tümünü yanıtla', icon: 'replyall', fn: run(() => answer(m.id, { all: true })) },
      !many && !m.draft && { label: 'İlet', icon: 'forward', fn: run(() => answer(m.id, { forward: true })) },
      'sep',
      (many || !m.seen) && { label: 'Okundu olarak işaretle' + n, icon: 'check', fn: run(() => flag(ids, { seen: true })) },
      (many || m.seen) && { label: 'Okunmadı olarak işaretle' + n, icon: 'eye', fn: run(() => flag(ids, { seen: false })) },
      (many || !m.flagged) && { label: 'Yıldızla' + n, icon: 'star', fn: run(() => flag(ids, { flagged: true })) },
      (many || m.flagged) && { label: 'Yıldızı kaldır' + n, icon: 'star', fn: run(() => flag(ids, { flagged: false })) },
      'sep',
      { label: 'Klasöre taşı' + n, icon: 'move', fn: run(async () => { if (await moveMessages(ids, ctx)) reload(true); }) },
      st.filter.project != null
        ? { label: 'Projeden çıkar' + n, icon: 'briefcase', fn: run(async () => { await post(`/projects/${st.filter.project}/messages`, { ids, remove: true }); ctx.changed(); gone(ids); }) }
        : { label: 'Projeye ekle' + n, icon: 'briefcase', fn: run(() => addToProject(ids, ctx)) },
      !many && { label: 'Takvime ekle', icon: 'calendar', fn: () => ctx.eventDialog({ title: m.subject || 'İleti', message_id: m.id }) },
      !many && !m.outgoing && m.from_addr && { label: 'Bu gönderenin iletileri', icon: 'user', fn: () => ctx.go('search', { q: m.from_addr }) },
      'sep',
      st.filter.box === 'trash' && { label: 'Geri yükle' + n, icon: 'refresh', fn: run(async () => { await patch('/messages', { ids, deleted: false }); ctx.changed(); gone(ids); }) },
      { label: (st.filter.box === 'trash' || (!many && m.draft) ? 'Kalıcı olarak sil' : 'Sil') + n, icon: 'trash', danger: true, fn: run(() => removeIds(ids)) },
    ];
  }

  /** Klavye: yalnız bu liste ekrandayken, pencere açık değilken ve yazı alanı dışında. */
  let live = false;
  function onKey(e) {
    if (!el.isConnected) { if (live) document.removeEventListener('keydown', onKey); return; }
    live = true;
    const k = e.key.length === 1 ? e.key.toLocaleLowerCase('en') : e.key;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && k === 'a' && keyFree(e, true) && st.items.length) {
      e.preventDefault(); st.sel = new Set(st.items.map(m => m.id)); selectAll.checked = true; drawRows(); drawBulk(); return;
    }
    if (!keyFree(e)) return;
    const cur = st.items.find(m => m.id === st.openId), ids = st.sel.size ? [...st.sel] : cur ? [cur.id] : [];
    const step = d => {
      if (!st.items.length || !wide()) return;
      const i = st.items.indexOf(cur), next = st.items[cur ? Math.max(0, Math.min(st.items.length - 1, i + d)) : 0];
      if (next && next !== cur) { open(next.id); rows.querySelector('.row.on')?.scrollIntoView({ block: 'nearest' }); }
    };
    const act = { Delete: () => ids.length && removeIds(ids), ArrowDown: () => step(1), j: () => step(1), ArrowUp: () => step(-1), k: () => step(-1),
      Escape: () => { if (st.sel.size) { st.sel.clear(); selectAll.checked = false; drawRows(); drawBulk(); } },
      r: () => cur && answer(cur.id, {}), a: () => cur && answer(cur.id, { all: true }), f: () => cur && answer(cur.id, { forward: true }),
      s: () => ids.length && flag(ids, { flagged: !(cur ? cur.flagged : false) }), u: () => ids.length && flag(ids, { seen: false }), o: () => ids.length && flag(ids, { seen: true }),
    }[k];
    if (!act) return;
    if (k !== 'Escape') e.preventDefault();
    Promise.resolve(act()).catch(fail);
  }
  document.addEventListener('keydown', onKey);

  const dayStart = s => Math.floor(new Date(s + 'T00:00:00').getTime() / 1000);
  async function fetchPage(reset) {
    if (st.loading) return;
    st.loading = true;
    if (reset) { st.items = []; drawRows(); }
    try {
      const r = await get('/messages', {
        ...st.filter, unread: st.quick === 'unread', flagged: st.quick === 'flagged', att: st.quick === 'att',
        date_from: st.from ? dayStart(st.from) : null, date_to: st.to ? dayStart(st.to) + 86400 : null, limit: 50, offset: reset ? 0 : st.items.length, sort: st.sort.key, dir: st.sort.dir,
      });
      st.items = reset ? r.messages : st.items.concat(r.messages);
      st.total = r.total; st.unread = r.unread; st.size = r.size;
    } catch (e) { fail(e); } finally { st.loading = false; drawRows(); }
  }

  async function reload(keepOpen = false) {
    st.sel.clear(); selectAll.checked = false; drawBulk();
    await fetchPage(true);
    if (!keepOpen || !st.items.some(m => m.id === st.openId)) { st.openId = null; blank(); if (!keepOpen) ctx.pane('list'); }
  }

  function open(id) {
    if (el.dataset.reader === 'off' && matchMedia('(min-width: 901px)').matches) { ctx.openMessage(id); return; }
    st.openId = id;
    rows.querySelectorAll('.row').forEach(r => r.classList.toggle('on', Number(r.dataset.id) === id));
    ctx.pane('reader');
    renderReader(readerEl, id, ctx, {
      onBack: () => ctx.pane('list'),
      onChange: m => { const it = st.items.find(x => x.id === m.id); if (it) { it.seen = m.seen; it.flagged = m.flagged; drawRows(); } },
      onGone: id => gone([id]),
      onRestore: () => reload(true),
    });
  }

  return {
    el,
    /** filter: sunucu süzgeci ({account, rfolder, folder, contact, addr, box, q}); header: listenin üstüne konacak öğe */
    load(filter, title, opts = {}) {
      st.filter = filter; st.title = title; st.emptyText = opts.empty; st.quick = 'all';
      titleEl.textContent = title;
      headerSlot.replaceChildren(...(opts.header ? [opts.header] : []));
      drawChips(); drawCols();
      return reload();
    },
    reload: () => reload(true),
    open,
  };
}
