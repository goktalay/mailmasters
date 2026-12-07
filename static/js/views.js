// Görünümler: hesaplara göre, kendi klasörlerimize göre, kişilere göre, dosyalar, arama.
import { get, patch, post, del } from './api.js';
import { mailPane, moveFiles, moveMessages } from './mailpane.js';
import { folderMenu, nest, pickFolder, renderTree } from './tree.js';
import { canTranslate, openPreview, renderPreview, translatePreview } from './preview.js';
import { $, ask, btn, confirmBox, ctxMenu, drag, fail, fmtCount, fmtDate, fmtSize, h, icon, iconBtn, menu, sortBtn, sortRows, sortTh, splitter, store, toast } from './ui.js';
import { accountSettings, accountWizard, jobError, ROLE } from './wizard.js';

const fapi = { post, patch, del, fail, confirmBox };
const ROLE_ICON = { inbox: 'inbox', sent: 'send', drafts: 'draft', trash: 'trash' };

function treeHead(title, addTitle, onAdd) {
  return h('div', { class: 'tree-head' }, h('h2', {}, title), onAdd && iconBtn('plus', addTitle, onAdd));
}

// ---- hesaplara göre ---------------------------------------------------------------------------------
export function accountsView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const pane = mailPane(ctx);
  let sel = 'all', data = [];

  function folderNodes(acc) {
    const root = [];
    const index = new Map();
    for (const f of acc.folders) {
      const parts = f.delim ? f.path.split(f.delim) : [f.path];
      let level = root, key = '';
      parts.forEach((part, i) => {
        key += (i ? '/' : '') + part;
        let node = index.get(key);
        if (!node) {
          node = { key: `a${acc.id}:${key}`, label: part, icon: 'folder', children: [] };
          index.set(key, node);
          level.push(node);
        }
        if (i === parts.length - 1) {
          Object.assign(node, {
            label: f.role === 'inbox' ? 'Gelen Kutusu' : part, icon: ROLE_ICON[f.role] || 'folder', count: f.count, unread: f.unread, size: f.size, title: ROLE[f.role] || f.path,
            select: () => pick(node.key, { rfolder: f.id }, `${node.label} — ${acc.email}`),
          });
        }
        level = node.children;
      });
    }
    return root;
  }

  function nodes() {
    const unread = data.reduce((n, a) => n + a.unread, 0);
    return [
      { key: 'all', label: 'Tüm iletiler', icon: 'mail', unread, count: data.reduce((n, a) => n + a.total, 0), size: data.reduce((n, a) => n + a.size, 0), select: () => pick('all', {}, 'Tüm iletiler') },
      { key: 'starred', label: 'Yıldızlılar', icon: 'star', select: () => pick('starred', { box: 'flagged' }, 'Yıldızlılar') },
      ...data.map(a => {
        const running = a.job.state === 'running';
        return {
          key: 'acc' + a.id, label: a.name || a.email, sub: a.name ? a.email : (a.setup_done ? '' : 'Kurulum tamamlanmadı'), icon: 'user', unread: a.unread, count: a.total, size: a.size,
          spin: running, spinText: running && a.job.total ? `${a.job.done} / ${a.job.total} ileti` : 'Eşitleniyor',
          err: !running && a.last_error ? jobError(a.last_error) : null,
          select: () => a.setup_done ? pick('acc' + a.id, { account: a.id }, a.email) : accountWizard(ctx, a),
          menu: () => [
            { label: 'Şimdi eşitle', icon: 'refresh', fn: async () => { await post(`/accounts/${a.id}/sync`); toast('Eşitleme başladı'); ctx.changed(); } },
            { label: 'Klasörleri seç / içe aktar', icon: 'folder', fn: () => accountWizard(ctx, a) },
            { label: 'Hesap ayarları ve imza', icon: 'pen', fn: () => accountSettings(ctx, a) },
          ],
          children: [
            ...folderNodes(a),
            { key: `a${a.id}:drafts`, label: 'Taslaklar', icon: 'draft', count: a.drafts, size: a.drafts_size, select: () => pick(`a${a.id}:drafts`, { account: a.id, box: 'drafts' }, `Taslaklar — ${a.email}`) },
            { key: `a${a.id}:trash`, label: 'Çöp kutusu', icon: 'trash', count: a.trash, size: a.trash_size, select: () => pick(`a${a.id}:trash`, { account: a.id, box: 'trash' }, `Çöp kutusu — ${a.email}`) },
          ],
        };
      }),
    ];
  }

  function draw() {
    tree.replaceChildren(treeHead('Hesaplar', 'Hesap ekle', () => accountWizard(ctx)));
    if (!data.length) {
      tree.append(h('div', { class: 'tree-empty' }, 'Henüz e-posta hesabı eklenmedi.', btn('Hesap ekle', () => accountWizard(ctx), 'primary', 'plus')));
      return;
    }
    renderTree(tree, nodes(), sel);
  }

  function pick(key, filter, title) {
    sel = key;
    draw();
    pane.load(filter, title);
  }

  async function refreshTree() {
    data = (await get('/tree/accounts')).accounts;
    ctx.setAccounts(data);
    draw();
  }

  return {
    async mount() {
      content.replaceChildren(pane.el);
      await refreshTree();
      if (!data.length) {
        pane.el.replaceWith(h('div', { class: 'empty' }, icon('mail'), h('h2', {}, 'Mail Masters\'a hoş geldiniz'),
          h('p', { style: 'max-width:420px;margin:0' }, 'Gmail dahil tüm e-posta hesaplarınızı ekleyin; iletileriniz tek yerde toplansın, kendi klasörlerinize, kişilerinize ve takviminize göre düzenleyin.'),
          btn('İlk hesabınızı ekleyin', () => accountWizard(ctx), 'primary', 'plus')));
        return;
      }
      pick('all', {}, 'Tüm iletiler');
    },
    refreshTree: async full => { const had = data.length; await refreshTree(); if (!had && data.length) { content.replaceChildren(pane.el); pick('all', {}, 'Tüm iletiler'); } else if (full) pane.reload(); },
    reloadList: () => pane.reload(),
  };
}

// ---- kendi klasörlerimize göre ----------------------------------------------------------------------
export function foldersView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const pane = mailPane(ctx);
  let sel = 'none';

  async function addFolder() {
    const name = await ask('Yeni klasör', 'Klasör adı');
    if (name) { await post('/folders', { kind: 'mail', name }); refreshTree(); }
  }

  async function refreshTree() {
    const t = await get('/tree/folders', { kind: 'mail' });
    const drop = id => ids => moveMessages(ids, ctx, id).then(() => pane.reload()).catch(fail);
    const toNode = f => ({
      key: 'f' + f.id, label: f.name, icon: 'folder', count: f.count, unread: f.unread, size: f.size, accepts: 'msg', drop: drop(f.id),
      select: () => pick('f' + f.id, { folder: f.id }, f.name), menu: () => folderMenu('mail', f, refreshTree, fapi), children: f.children.map(toNode),
    });
    tree.replaceChildren(treeHead('Klasörlerim', 'Yeni klasör', addFolder));
    renderTree(tree, [
      { key: 'all', label: 'Tüm iletiler', icon: 'mail', count: t.all.count, size: t.all.size, select: () => pick('all', {}, 'Tüm iletiler') },
      { key: 'none', label: 'Klasörsüz', icon: 'inbox', count: t.none.count, unread: t.none.unread, size: t.none.size, accepts: 'msg', drop: drop(null), select: () => pick('none', { folder: 'none' }, 'Klasörsüz iletiler') },
      ...nest(t.folders).map(toNode),
    ], sel);
    if (!t.folders.length) {
      tree.append(h('div', { class: 'tree-empty' }, 'Kendi klasörlerinizi oluşturun; iletileri sürükleyerek ya da "Taşı" ile içine koyun. Bu klasörler posta sağlayıcınızdan bağımsızdır.',
        btn('Yeni klasör', addFolder, 'primary', 'plus')));
    }
  }

  function pick(key, filter, title) { sel = key; refreshTree(); pane.load(filter, title); }

  return {
    async mount() { content.replaceChildren(pane.el); pick('none', { folder: 'none' }, 'Klasörsüz iletiler'); },
    refreshTree: async full => { await refreshTree(); if (full) pane.reload(); },
    reloadList: () => pane.reload(),
  };
}

// ---- kişilere göre ------------------------------------------------------------------------------------
export function contactsView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const pane = mailPane(ctx);
  let sel = 'unknown', contacts = [];

  function contactHeader(c) {
    return h('div', { class: 'contact-head' }, h('div', { class: 'avatar' }, (c.name[0] || '?').toUpperCase()),
      h('div', { class: 'grow' }, h('b', {}, c.name), h('div', { class: 'muted', style: 'font-size:12px;overflow-wrap:anywhere' }, c.emails.map(e => e.email).join(', ') || 'E-posta adresi yok'),
        c.note && h('div', { style: 'font-size:12px' }, c.note)),
      btn('Yaz', () => ctx.compose({ to: c.emails.map(e => `${c.name} <${e.email}>`).join(', ') }), 'small', 'pen'),
      iconBtn('pen', 'Kişiyi düzenle', () => ctx.contactDialog(c)));
  }

  function showContact(c) {
    sel = 'c' + c.id;
    content.replaceChildren(pane.el);
    pane.load({ contact: c.id }, c.name, { header: contactHeader(c), empty: 'Bu kişiyle yazışma bulunamadı' });
    draw();
  }

  async function showUnknown() {
    sel = 'unknown';
    draw();
    const q = h('input', { type: 'search', placeholder: 'Adres ara', oninput: () => { clearTimeout(q.t); q.t = setTimeout(load, 250); } });
    const body = h('div', { class: 'page-body' });
    content.replaceChildren(h('div', { class: 'page' },
      h('div', { class: 'page-head' }, iconBtn('menu', 'Rehber', () => ctx.pane('tree'), 'only-narrow'), h('h2', {}, 'Rehberde olmayan adresler'), q), body));
    ctx.pane('list');
    const sort = store.get('sort.addr', { key: 'count', dir: 'desc' });
    const resort = () => { store.set('sort.addr', sort); load().catch(fail); };
    async function load() {
      const list = (await get('/addresses', { q: q.value, sort: sort.key, dir: sort.dir })).addresses;
      if (!list.length) { body.replaceChildren(h('div', { class: 'empty' }, 'Yazıştığınız tüm adresler rehberde ya da henüz ileti yok.')); return; }
      body.replaceChildren(h('table', { class: 'grid' },
        h('thead', {}, h('tr', {}, sortTh('Adres', 'addr', sort, false, resort), sortTh('Ad', 'name', sort, false, resort, 'sub'), sortTh('İleti', 'count', sort, true, resort), sortTh('Boyut', 'size', sort, true, resort), h('th', {}))),
        h('tbody', {}, list.map(a => h('tr', {},
          h('td', { class: 'name' }, h('a', { href: '#', onclick: e => { e.preventDefault(); content.replaceChildren(pane.el); pane.load({ addr: a.email }, a.email); } }, a.email)),
          h('td', { class: 'sub' }, a.name), h('td', {}, fmtCount(a.count)), h('td', { style: 'white-space:nowrap' }, fmtSize(a.size)),
          h('td', { style: 'text-align:right;white-space:nowrap' },
            btn('Kişi oluştur', () => ctx.contactDialog({ name: a.name || a.email.split('@')[0], emails: [a.email] }), 'small', 'plus'), ' ',
            contacts.length ? btn('Kişiye ekle', e => menu(e.currentTarget, contacts.map(c => ({
              label: c.name, icon: 'user', fn: async () => { await patch('/contacts/' + c.id, { add_email: a.email }); toast(`${a.email}, ${c.name} kişisine eklendi`, 'ok'); await refreshTree(); load(); },
            }))), 'small') : null))))));
    }
    load().catch(fail);
  }

  function draw() {
    tree.replaceChildren(treeHead('Rehber', 'Yeni kişi', e => menu(e.currentTarget, [
      { label: 'Yeni kişi', icon: 'user', fn: () => ctx.contactDialog({}) },
      { label: 'Yeni grup', icon: 'folder', fn: async () => { const name = await ask('Yeni grup', 'Grup adı'); if (name) { await post('/folders', { kind: 'contact', name }); refreshTree(); } } },
    ])));
    const person = c => ({
      key: 'c' + c.id, label: c.name, icon: 'user', count: c.count, size: c.size, select: () => showContact(c),
      menu: () => [
        { label: 'Düzenle', icon: 'pen', fn: () => ctx.contactDialog(c) },
        { label: 'Gruba taşı', icon: 'move', fn: async () => { const g = await pickFolder('contact', 'Kişiyi gruba taşı'); if (g !== undefined) { await patch('/contacts/' + c.id, { folder_id: g }); refreshTree(); } } },
        'sep',
        { label: 'Kişiyi sil', icon: 'trash', danger: true, fn: async () => { if (await confirmBox('Kişiyi sil', `${c.name} rehberden silinsin mi? İletiler silinmez.`, 'Sil', true)) { await del('/contacts/' + c.id); if (sel === 'c' + c.id) showUnknown(); refreshTree(); } } },
      ],
    });
    const group = g => ({
      key: 'g' + g.id, label: g.name, icon: 'users', children: [...g.children.map(group), ...contacts.filter(c => c.folder_id === g.id).map(person)],
      menu: () => [{ label: 'Bu gruba kişi ekle', icon: 'plus', fn: () => ctx.contactDialog({ folder_id: g.id }) }, ...folderMenu('contact', g, refreshTree, fapi)],
    });
    renderTree(tree, [
      { key: 'unknown', label: 'Rehberde olmayanlar', icon: 'mail', select: showUnknown },
      ...nest(draw.groups || []).map(group),
      ...contacts.filter(c => c.folder_id == null).map(person),
    ], sel);
    if (!contacts.length) tree.append(h('div', { class: 'tree-empty' }, 'Kişi oluşturup e-posta adreslerini bağlayın; farklı adreslerden gelen iletiler o kişinin altında toplanır.'));
  }

  async function refreshTree() {
    const [c, g] = await Promise.all([get('/contacts'), get('/tree/folders', { kind: 'contact' })]);
    contacts = c.contacts; draw.groups = g.folders;
    draw();
  }

  return {
    async mount(args = {}) {
      await refreshTree();
      const c = args.contact && contacts.find(x => x.id === args.contact);
      c ? showContact(c) : showUnknown();
    },
    refreshTree: async full => {
      await refreshTree();
      if (!full) return;
      const c = contacts.find(x => 'c' + x.id === sel);
      c ? showContact(c) : showUnknown();
    },
    reloadList: () => pane.reload(),
  };
}

// ---- dosyalar (ekler) -----------------------------------------------------------------------------------
const TYPES = [['', 'Tümü'], ['application/pdf', 'PDF'], ['image/', 'Görseller'], ['application/', 'Belgeler'], ['text/', 'Metin'], ['video/', 'Video'], ['audio/', 'Ses']];

export function filesView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const st = { key: 'all', folder: null, title: 'Tüm dosyalar', type: '', q: '', sel: new Set(), files: [], total: 0, sort: store.get('sort.files', { key: 'date', dir: 'desc' }) };
  const body = h('div', { class: 'page-body' }), chips = h('div', { class: 'chips' }), bulk = h('span', {}), titleEl = h('h2', {});
  // Sağ panel: seçilen dosyanın ön izlemesi. Dar ekranda panel yerine pencere açılır.
  const stage = h('div', { class: 'preview-stage' }), sideName = h('b', { class: 'grow' }), sideSize = h('span', { class: 'muted' });
  const sideOpen = btn('İletiyi aç', () => ctx.openMessage(st.cur.message_id), 'small', 'mail'), sideDown = h('a', { class: 'icon-btn', title: 'İndir', 'aria-label': 'İndir' }, icon('download'));
  const sideTr = iconBtn('translate', 'Çevir', () => translatePreview(stage, st.cur));
  const side = h('aside', { class: 'files-side', hidden: true }, splitter({ name: 'side-w', min: 320, max: 1400, side: 'l' }),
    h('div', { class: 'preview-bar' }, sideName, sideSize, sideTr, sideOpen,
      btn('Ayrı aç', () => { const set = previewSet(st.cur); openPreview(set, set.indexOf(st.cur), ctx); }, 'small', 'expand'), sideDown,
      iconBtn('close', 'Ön izlemeyi kapat', () => closeSide())),
    stage);
  const previewSet = f => (st.sel.has(f.id) && st.sel.size > 1 ? st.files.filter(x => st.sel.has(x.id)) : st.files);
  const mark = () => body.querySelectorAll('tr[data-id]').forEach(tr => tr.classList.toggle('on', !!st.cur && Number(tr.dataset.id) === st.cur.id));
  function closeSide() { st.cur = null; side.hidden = true; body.classList.remove('narrow'); stage.dispose?.(); stage.dispose = null; stage.replaceChildren(); mark(); }
  function view(f) {
    if (matchMedia('(max-width: 1000px)').matches) { const set = previewSet(f); openPreview(set, set.indexOf(f), ctx); return; }
    st.cur = f; side.hidden = false; body.classList.add('narrow');        // ön izleme açıkken ikincil sütunlar gizlenir: yatay kaydırma olmaz
    sideName.textContent = f.filename || 'dosya'; sideName.title = f.filename || ''; sideSize.textContent = fmtSize(f.size);
    sideDown.href = `/api/attachments/${f.id}/download`; sideTr.hidden = !canTranslate(f);
    renderPreview(stage, f); mark();
  }
  const q = h('input', { type: 'search', placeholder: 'Dosya adı ara', oninput: () => { clearTimeout(q.t); q.t = setTimeout(() => { st.q = q.value; load(); }, 250); } });

  function drawChips() {
    chips.replaceChildren(...TYPES.map(([v, label]) => h('button', { type: 'button', class: 'chip' + (st.type === v ? ' on' : ''), onclick: () => { st.type = v; drawChips(); load(); } }, label)));
  }
  function drawBulk() {
    const picked = st.files.filter(f => st.sel.has(f.id)).reduce((n, f) => n + f.size, 0);
    bulk.replaceChildren(...(st.sel.size ? [h('span', { class: 'muted', style: 'font-size:12px;white-space:nowrap' }, `${st.sel.size} seçili · ${fmtSize(picked)}`), btn(`${st.sel.size} dosyayı taşı`, async () => { try { if (await moveFiles([...st.sel], ctx)) load(); } catch (e) { fail(e); } }, 'small', 'move')] : []));
  }
  async function load(more = false) {
    try {
      const r = await get('/attachments', { folder: st.folder, type: st.type, q: st.q, limit: 100, offset: more ? st.files.length : 0, sort: st.sort.key, dir: st.sort.dir });
      st.files = more ? st.files.concat(r.files) : r.files; st.total = r.total; st.size = r.size;
    } catch (e) { fail(e); return; }
    if (!more) st.sel.clear();
    if (st.cur && !(st.cur = st.files.find(x => x.id === st.cur.id))) closeSide();
    drawBulk();
    titleEl.replaceChildren(st.title, h('small', {}, `${fmtCount(st.total)} dosya · ${fmtSize(st.size)}`));
    if (!st.files.length) { body.replaceChildren(h('div', { class: 'empty' }, icon('file'), 'Burada dosya yok')); return; }
    const resort = () => { store.set('sort.files', st.sort); load(); };
    const th = (label, key, desc, cls) => sortTh(label, key, st.sort, desc, resort, cls);
    body.replaceChildren(h('table', { class: 'grid' },
      h('thead', {}, h('tr', {}, h('th', {}), th('Dosya', 'name', false), th('Boyut', 'size', true), th('Gönderen', 'from', false, 'sub'), th('İleti', 'subject', false, 'sub'), th('Tarih', 'date', true), h('th', {}))),
      h('tbody', {}, st.files.map(f => {
        const check = h('input', { type: 'checkbox', checked: st.sel.has(f.id), onchange: () => { check.checked ? st.sel.add(f.id) : st.sel.delete(f.id); drawBulk(); } });
        const items = () => {
          const ids = st.sel.has(f.id) && st.sel.size > 1 ? [...st.sel] : [f.id], many = ids.length > 1;
          return [
            !many && { label: 'Ön izle', icon: 'eye', fn: () => view(f) },
            !many && { label: 'Ayrı pencerede aç', icon: 'expand', fn: () => { const set = previewSet(f); openPreview(set, set.indexOf(f), ctx); } },
            !many && { label: 'İndir', icon: 'download', fn: () => { location.href = `/api/attachments/${f.id}/download`; } },
            { label: 'Klasöre taşı' + (many ? ` (${ids.length} dosya)` : ''), icon: 'move', fn: async () => { try { if (await moveFiles(ids, ctx)) load(); } catch (err) { fail(err); } } },
            !many && { label: 'İletiyi aç', icon: 'mail', fn: () => ctx.openMessage(f.message_id) },
          ];
        };
        const tr = h('tr', { class: 'click' + (st.cur?.id === f.id ? ' on' : ''), draggable: true, dataset: { id: f.id } },
          h('td', {}, check), h('td', { class: 'name' }, h('a', { href: `/api/attachments/${f.id}/download`, title: `${f.filename} — ön izle`, onclick: e => { e.preventDefault(); view(f); } }, f.filename)),
          h('td', { style: 'white-space:nowrap' }, fmtSize(f.size)), h('td', { class: 'sub' }, f.from_name || f.from_addr),
          h('td', { class: 'sub' }, h('a', { href: '#', onclick: e => { e.preventDefault(); ctx.openMessage(f.message_id); } }, f.subject || '(konu yok)')),
          h('td', { style: 'white-space:nowrap' }, fmtDate(f.date)),
          h('td', {}, iconBtn('more', 'Seçenekler', e => menu(e.currentTarget, items()))));
        ctxMenu(tr, e => (e.target.closest('a[href="#"]') ? null : items()));
        tr.addEventListener('click', e => { if (!e.target.closest('a, button, input')) view(f); });
        tr.addEventListener('dragstart', e => drag.set(e, 'file', st.sel.has(f.id) ? [...st.sel] : [f.id]));
        return tr;
      }))),
    st.files.length < st.total ? h('div', { class: 'more-row' }, btn('Daha fazla göster', () => load(true), 'small')) : null);
  }

  async function refreshTree() {
    const t = await get('/tree/folders', { kind: 'file' });
    const drop = id => ids => moveFiles(ids, ctx, id).then(() => load()).catch(fail);
    const toNode = f => ({
      key: 'f' + f.id, label: f.name, icon: 'folder', count: f.count, size: f.size, accepts: 'file', drop: drop(f.id), select: () => pick('f' + f.id, f.id, f.name),
      menu: () => folderMenu('file', f, refreshTree, fapi), children: f.children.map(toNode),
    });
    const add = async () => { const name = await ask('Yeni dosya klasörü', 'Klasör adı'); if (name) { await post('/folders', { kind: 'file', name }); refreshTree(); } };
    tree.replaceChildren(treeHead('Dosyalar', 'Yeni klasör', add));
    renderTree(tree, [
      { key: 'all', label: 'Tüm dosyalar', icon: 'file', count: t.all.count, size: t.all.size, select: () => pick('all', null, 'Tüm dosyalar') },
      { key: 'none', label: 'Klasörsüz', icon: 'inbox', count: t.none.count, size: t.none.size, accepts: 'file', drop: drop(null), select: () => pick('none', 'none', 'Klasörsüz dosyalar') },
      ...nest(t.folders).map(toNode),
    ], st.key);
    if (!t.folders.length) tree.append(h('div', { class: 'tree-empty' }, 'İletilerle gelen ekler burada toplanır. Klasör oluşturup dosyaları içine taşıyabilirsiniz.', btn('Yeni klasör', add, 'primary', 'plus')));
  }
  function pick(key, folder, title) { st.key = key; st.folder = folder; st.title = title; ctx.pane('list'); refreshTree(); load(); }

  return {
    async mount() {
      content.replaceChildren(h('div', { class: 'page' },
        h('div', { class: 'page-head' }, iconBtn('menu', 'Klasörler', () => ctx.pane('tree'), 'only-narrow'), titleEl, bulk, q), h('div', { class: 'page-head' }, chips), h('div', { class: 'files-split' }, body, side)));
      drawChips();
      await refreshTree();
      await load();
    },
    refreshTree: async full => { await refreshTree(); if (full) load(); },
  };
}

// ---- arama ------------------------------------------------------------------------------------------------
export function searchView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const input = h('input', { type: 'search', placeholder: 'İletilerde, kişilerde, dosyalarda ve takvimde ara', autofocus: true });
  const body = h('div', { class: 'page-body' });
  let last = '', res = null;
  const msort = { key: 'date', dir: 'desc' }, fsort = { key: 'date', dir: 'desc' };
  const who = m => (m.outgoing ? (m.to.map(t => t[0] || t[1]).join(', ') || '') : (m.from_name || m.from_addr || ''));

  const section = (title, items) => items.length ? h('div', { class: 'section' }, h('h3', {}, title), items) : null;
  async function run(q) {
    last = q = (q ?? input.value).trim();
    input.value = q;
    const recent = q ? [q, ...(JSON.parse(sessionStorage.getItem('mm.recent') || '[]')).filter(x => x !== q)].slice(0, 8) : null;
    if (recent) { sessionStorage.setItem('mm.recent', JSON.stringify(recent)); drawTree(); }
    if (q.length < 2) { body.replaceChildren(h('div', { class: 'empty' }, icon('search'), 'Aramak için en az iki harf yazın')); return; }
    body.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' })));
    let r;
    try { r = await get('/search', { q }); } catch (e) { fail(e); return; }
    if (q !== last) return;
    res = r; draw(q);
  }
  function draw(q) {
    const r = res, redraw = () => draw(q);
    const files = sortRows(r.files, fsort, f => (fsort.key === 'name' ? f.filename : f[fsort.key]));
    const msgs = sortRows(r.messages, msort, m => (msort.key === 'from' ? who(m) : msort.key === 'subject' ? m.subject : m.date));
    const none = !r.messages.length && !r.contacts.length && !r.files.length && !r.events.length;
    body.replaceChildren(...(none ? [h('div', { class: 'empty' }, `"${q}" için sonuç bulunamadı`)] : [
      section('Kişiler', r.contacts.map(c => h('div', { class: 'result', onclick: () => ctx.go('contacts', { contact: c.id }) }, icon('user'), h('span', { class: 't' }, c.name)))),
      section('Takvim', r.events.map(e => h('div', { class: 'result', onclick: () => ctx.go('calendar', { date: e.start }) }, icon('calendar'), h('span', { class: 't' }, e.title), h('span', { class: 'muted' }, fmtDate(e.start))))),
      section('Dosyalar', [h('div', { class: 'cols' }, sortBtn('Dosya', 'name', fsort, false, redraw), h('span', { class: 'grow' }), sortBtn('Boyut', 'size', fsort, true, redraw), sortBtn('Tarih', 'date', fsort, true, redraw)),
        ...files.map((f, n) => h('div', { class: 'result' }, icon('file'),
        h('a', { class: 't', href: `/api/attachments/${f.id}/download`, title: 'Ön izle', onclick: e => { e.preventDefault(); openPreview(files, n, ctx); } }, f.filename), h('span', { class: 'muted' }, fmtSize(f.size)),
        iconBtn('mail', 'İletiyi aç', () => ctx.openMessage(f.message_id))))].slice(r.files.length ? 0 : 1)),
      section(`İletiler (${r.total}${r.total > r.messages.length ? ', ilk ' + r.messages.length : ''})`, [h('div', { class: 'cols' }, sortBtn('Gönderen', 'from', msort, false, redraw), sortBtn('Konu', 'subject', msort, false, redraw), h('span', { class: 'grow' }), sortBtn('Tarih', 'date', msort, true, redraw)),
        ...msgs.map(m => h('div', { class: 'row' + (m.seen ? '' : ' unread'), onclick: () => ctx.openMessage(m.id) },
        h('span', {}), h('span', {}), h('span', { class: 'who' }, m.outgoing ? 'Kime: ' + (m.to.map(t => t[0] || t[1]).join(', ') || '—') : (m.from_name || m.from_addr)),
        h('span', { class: 'when' }, m.has_att ? icon('clip') : null, fmtDate(m.date)), h('span', { class: 'subj' }, m.subject || '(konu yok)'), h('span', { class: 'snip' }, m.snippet)))].slice(r.messages.length ? 0 : 1)),
    ].filter(Boolean)));
  }
  function drawTree() {
    const recent = JSON.parse(sessionStorage.getItem('mm.recent') || '[]');
    const keep = list => { sessionStorage.setItem('mm.recent', JSON.stringify(list)); drawTree(); };
    tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'Arama'), recent.length ? iconBtn('trash', 'Arama geçmişini temizle', () => keep([])) : null), recent.length
      ? h('ul', {}, recent.map(q => h('li', {}, h('div', { class: 'node', title: q, onclick: () => { ctx.pane('list'); run(q); } }, icon('search'), h('span', { class: 'label' }, q),
        iconBtn('close', 'Bu aramayı geçmişten sil', e => { e.stopPropagation(); keep(recent.filter(x => x !== q)); }, 'more')))))
      : h('div', { class: 'tree-empty' }, 'Konu, gönderen, alıcı, ileti metni ve ek adlarında arama yapılır. Türkçe harfler olmadan da yazabilirsiniz.'));
  }
  input.addEventListener('input', () => { clearTimeout(input.t); input.t = setTimeout(() => run(), 300); });

  return {
    async mount(args = {}) {
      content.replaceChildren(h('div', { class: 'page' }, h('div', { class: 'searchbig' }, input), body));
      drawTree();
      ctx.pane('list');
      await run(args.q ?? '');
      input.focus();
    },
    refreshTree: async full => { if (full && last) run(last); },
  };
}
