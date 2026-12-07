// Ağaç bileşeni (hesap/klasör/kişi ağaçları) ve klasör seçme penceresi.
import { get, post } from './api.js';
import { ask, ctxMenu, drag, fmtCount, fmtSize, h, icon, iconBtn, menu, modal, store } from './ui.js';

/** Düz klasör listesini (id, parent_id) iç içe yapıya çevirir. */
export function nest(folders) {
  const by = new Map(folders.map(f => [f.id, { ...f, children: [] }]));
  const roots = [];
  for (const f of by.values()) (by.get(f.parent_id)?.children || roots).push(f);
  return roots;
}

/**
 * node: { key, label, sub, icon, count, unread, strong, children, select(), menu(): [...], drop(payload), accepts: 'msg' | 'file', spin, err }
 */
export function renderTree(container, nodes, selectedKey) {
  const open = store.get('open', {});
  const build = (list, depth) => h('ul', {}, list.map(n => {
    const kids = n.children || [];
    const isOpen = open[n.key] ?? depth === 0;
    const twist = h('span', { class: 'twist ' + (kids.length ? (isOpen ? 'open' : '') : 'none') }, icon('chevron'));
    const row = h('div', { class: 'node' + (n.key === selectedKey ? ' on' : '') + (n.strong || n.unread ? ' strong' : ''), title: n.title || n.label },
      twist, n.icon && icon(n.icon),
      h('span', { class: 'label' }, n.label, n.sub && h('small', {}, n.sub)),
      n.spin && h('span', { class: 'spin', title: n.spinText || 'Eşitleniyor' }),
      n.err && h('span', { class: 'state err', title: n.err }, '!'),
      n.size ? h('span', { class: 'size', title: `Toplam boyut: ${fmtSize(n.size)}` }, fmtSize(n.size)) : null,
      n.unread ? h('span', { class: 'badge', title: `${fmtCount(n.unread)} okunmamış` + (n.count ? `, toplam ${fmtCount(n.count)}` : '') }, fmtCount(n.unread)) : (n.count ? h('span', { class: 'count', title: `${fmtCount(n.count)} öğe` }, fmtCount(n.count)) : null),
      n.menu && iconBtn('more', 'Seçenekler', e => { e.stopPropagation(); menu(e.currentTarget, n.menu()); }, 'more'));
    if (n.menu) ctxMenu(row, () => n.menu());
    const sub = kids.length ? build(kids, depth + 1) : null;
    if (sub) sub.hidden = !isOpen;
    twist.addEventListener('click', e => {
      if (!sub) return;
      e.stopPropagation();
      sub.hidden = !sub.hidden;
      twist.classList.toggle('open', !sub.hidden);
      open[n.key] = !sub.hidden;
      store.set('open', open);
    });
    row.addEventListener('click', () => {
      if (n.select) n.select();
      else twist.click();
    });
    if (n.drop) {
      row.addEventListener('dragover', e => { if (drag.cur?.type === n.accepts) { e.preventDefault(); row.classList.add('drop'); } });
      row.addEventListener('dragleave', () => row.classList.remove('drop'));
      row.addEventListener('drop', e => { e.preventDefault(); row.classList.remove('drop'); if (drag.cur?.type === n.accepts) n.drop(drag.cur.ids); drag.cur = null; });
    }
    return h('li', {}, row, sub);
  }));
  container.append(build(nodes, 0));
}

/** Kendi klasörlerimizden birini seçtirir. Dönüş: klasör kimliği, null (klasörsüz) ya da undefined (vazgeçildi). */
export function pickFolder(kind, title) {
  return new Promise(resolve => {
    let done = false;
    const body = h('div', { class: 'tree', style: 'border:0;background:none;padding:0;min-height:160px' });
    const finish = (v, close) => { done = true; close(); resolve(v); };
    let m;
    const draw = async () => {
      const t = await get('/tree/folders', { kind });
      const toNode = f => ({ key: 'p' + f.id, label: f.name, icon: 'folder', children: f.children.map(toNode), select: () => finish(f.id, m.close) });
      body.replaceChildren();
      renderTree(body, [{ key: 'pnone', label: kind === 'contact' ? 'Grupsuz' : 'Klasörsüz', icon: 'inbox', select: () => finish(null, m.close) }, ...nest(t.folders).map(toNode)]);
    };
    m = modal({
      title, body, onClose: () => { if (!done) resolve(undefined); },
      buttons: [{
        label: 'Yeni klasör', fn: async () => {
          const name = await ask('Yeni klasör', 'Klasör adı');
          if (name) { await post('/folders', { kind, name }); await draw(); }
        },
      }, { label: 'Vazgeç', fn: c => finish(undefined, c) }],
    });
    draw();
  });
}

/** Klasör düğümleri için ortak menü: alt klasör, yeniden adlandır, taşı, sil. */
export function folderMenu(kind, f, after, api) {
  return [
    { label: 'Alt klasör ekle', icon: 'plus', fn: async () => { const name = await ask('Alt klasör', 'Klasör adı'); if (name) { await api.post('/folders', { kind, name, parent_id: f.id }); after(); } } },
    { label: 'Yeniden adlandır', icon: 'pen', fn: async () => { const name = await ask('Yeniden adlandır', 'Klasör adı', f.name); if (name) { await api.patch('/folders/' + f.id, { name }); after(); } } },
    {
      label: 'Başka klasörün altına taşı', icon: 'move', fn: async () => {
        const target = await pickFolder(kind, 'Hangi klasörün altına?');
        if (target === undefined || target === f.id) return;
        try { await api.patch('/folders/' + f.id, { parent_id: target }); after(); } catch (e) { api.fail(e); }
      },
    },
    'sep',
    {
      label: 'Klasörü sil', icon: 'trash', danger: true, fn: async () => {
        if (await api.confirmBox('Klasörü sil', `"${f.name}" ve alt klasörleri silinsin mi? İçindekiler silinmez, klasörsüz kalır.`, 'Sil', true)) { await api.del('/folders/' + f.id); after(); }
      },
    },
  ];
}
