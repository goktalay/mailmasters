// Projeler görünümü: iletileri projelere bağlama ve konu başlıklarından bulunan aday projeler.
import { del, get, patch, post } from './api.js';
import { addToProject, mailPane } from './mailpane.js';
import { renderTree } from './tree.js';
import { $, ask, btn, confirmBox, ctxMenu, fail, fmtCount, h, icon, iconBtn, toast } from './ui.js';

const day = t => new Date(t * 1000).toLocaleDateString('tr-TR', { month: 'short', year: 'numeric' });

export function projectsView(ctx) {
  const tree = $('#tree'), content = $('#content');
  const pane = mailPane(ctx);
  let sel = '', data = { projects: [], candidates: [], job: {} }, timer = 0;

  async function addProject() {
    const name = await ask('Yeni proje', 'Proje adı');
    if (!name) return;
    try { const { id } = await post('/projects', { name }); await refreshTree(); pickProject(id); } catch (e) { fail(e); }
  }

  function projectMenu(p) {
    return [
      { label: 'Yeniden adlandır', icon: 'pen', fn: async () => { const name = await ask('Yeniden adlandır', 'Proje adı', p.name); if (name) { try { await patch('/projects/' + p.id, { name }); refreshTree(); } catch (e) { fail(e); } } } },
      { label: 'Projeyi sil', icon: 'trash', fn: async () => {
        if (!await confirmBox('Projeyi sil', `"${p.name}" silinsin mi? İletiler silinmez, yalnız projeyle bağları kalkar.`, 'Sil', true)) return;
        try { await del('/projects/' + p.id); if (sel === 'p' + p.id) { sel = ''; welcome(); } refreshTree(); } catch (e) { fail(e); }
      } },
    ];
  }

  async function scan() {
    try { data.job = (await post('/projects/candidates/scan')).job; } catch (e) { fail(e); return; }
    draw(); watch();
  }
  function watch() { clearTimeout(timer); timer = setTimeout(async () => { if (!pane.el.isConnected && !$('.proj-welcome')) return; await refreshTree(); if (data.job.state === 'done') { if (data.job.ai_error) toast(`Yapay zekâ kullanılamadı (${data.job.ai_error}) Kurallarla tarandı.`, 'err'); toast(data.candidates.length ? `${data.candidates.length} aday proje bulundu` : 'Aday proje bulunamadı', 'ok'); } }, 900); }

  async function accept(c) {
    const name = await ask('Adayı projeye çevir', 'Proje adı', c.name);
    if (!name) return;
    try { const { id } = await post('/projects', { name, candidate_id: c.id }); toast(`"${name}" projesi oluşturuldu (${fmtCount(c.count)} ileti)`, 'ok'); await refreshTree(); pickProject(id); } catch (e) { fail(e); }
  }
  async function dismiss(c) {
    try { await del('/projects/candidates/' + c.id); if (sel === 'c' + c.id) { sel = ''; welcome(); } refreshTree(); } catch (e) { fail(e); }
  }

  function candidateBox() {
    const job = data.job || {}, running = job.state === 'running';
    const fill = h('i', {}); fill.style.width = (job.total ? Math.min(100, Math.floor(job.done * 100 / job.total)) : 0) + '%';
    return h('div', { class: 'cand' },
      h('div', { class: 'cand-head' }, h('span', {}, 'Aday projeler'), data.candidates.length ? h('small', {}, fmtCount(data.candidates.length)) : null),
      running ? h('div', { class: 'map-note' }, h('b', {}, data.ai ? 'Yapay zekâ konu başlıklarını inceliyor…' : 'Konu başlıkları taranıyor…'), h('div', { class: 'progress' + (job.total ? '' : ' busy') }, fill),
        job.total ? h('span', {}, `${fmtCount(job.done)} / ${fmtCount(job.total)} ileti`) : null)
        : btn(data.scanned ? 'Adayları yeniden tara' : 'Proje adaylarını tara', scan, 'primary cand-scan', data.ai ? 'spark' : 'search'),
      !running ? h('div', { class: 'cand-hint' }, data.ai
        ? 'Yapay zekâ açık: tarama sırasında yazışmalarınızın konu başlıkları (en çok 700) Anthropic\'e gönderilir; ileti içeriği, adresler ve ekler gönderilmez.'
        : 'Kurallarla, sunucuda taranır; dışarı veri gönderilmez. Daha isabetli adaylar için AI görünümünden yapay zekâyı açabilirsiniz.') : null,
      !running && !data.candidates.length ? h('div', { class: 'cand-hint' }, data.scanned
        ? 'Bekleyen aday yok. Yeni iletiler geldikçe yeniden tarayabilirsiniz.'
        : 'Bütün iletilerinizin konu başlıkları taranır; birden çok yazışmada geçen proje adları aday olarak listelenir.') : null,
      data.candidates.map(c => ctxMenu(h('div', { class: 'cand-item' + (sel === 'c' + c.id ? ' on' : ''), title: c.samples.join('\n'), onclick: () => pickCandidate(c) },
        h('div', { class: 'cand-text' }, h('b', {}, c.name),
          h('small', {}, `${fmtCount(c.count)} ileti · ${fmtCount(c.threads)} konu${c.people ? ` · ${fmtCount(c.people)} kişi` : ''} · ${c.first && day(c.first) !== day(c.last) ? day(c.first) + ' – ' : ''}${c.last ? day(c.last) : ''}`)),
        iconBtn('check', 'Projeye çevir', e => { e.stopPropagation(); accept(c); }), iconBtn('close', 'Aday değil, bir daha önerme', e => { e.stopPropagation(); dismiss(c); })), () => [
        { label: 'İletileri göster', icon: 'mail', fn: () => pickCandidate(c) }, { label: 'Projeye çevir', icon: 'check', fn: () => accept(c) },
        'sep', { label: 'Aday değil, bir daha önerme', icon: 'close', danger: true, fn: () => dismiss(c) }])));
  }

  function draw() {
    tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'Projeler'), iconBtn('plus', 'Yeni proje', addProject)));
    renderTree(tree, data.projects.map(p => ({
      key: 'p' + p.id, label: p.name, icon: 'briefcase', count: p.count, unread: p.unread, size: p.size, accepts: 'msg',
      drop: ids => addToProject(ids, ctx, p.id).then(() => { if (sel === 'p' + p.id) pane.reload(); }).catch(fail),
      select: () => pickProject(p.id), menu: () => projectMenu(p),
    })), sel);
    if (!data.projects.length) {
      tree.append(h('div', { class: 'tree-empty' }, 'Henüz proje yok. Bir proje oluşturup iletileri sürükleyerek ya da "Projeye ekle" ile bağlayın; bir ileti birden çok projede olabilir.',
        btn('Yeni proje', addProject, 'primary', 'plus')));
    }
    tree.append(candidateBox());
  }

  async function refreshTree() {
    try { data = await get('/projects'); } catch (e) { fail(e); return; }
    draw();
    if (data.job.state === 'running') watch();
  }

  function welcome() {
    content.replaceChildren(h('div', { class: 'page proj-welcome' }, h('div', { class: 'empty' }, icon('briefcase'),
      h('p', {}, 'Soldan bir proje ya da aday seçin. Adaylar için "Proje adaylarını tara" düğmesini kullanın.'))));
  }
  function pickProject(id) {
    const p = data.projects.find(x => x.id === id); if (!p) return;
    sel = 'p' + id; draw(); if (!pane.el.isConnected) content.replaceChildren(pane.el);
    pane.load({ project: id }, p.name);
  }
  function pickCandidate(c) {
    sel = 'c' + c.id; draw(); if (!pane.el.isConnected) content.replaceChildren(pane.el);
    pane.load({ candidate: c.id }, `Aday: ${c.name}`);
  }

  return {
    async mount() {
      welcome();
      await refreshTree();
      if (data.projects.length) pickProject(data.projects[0].id);
    },
    refreshTree: async full => { await refreshTree(); if (full && pane.el.isConnected) pane.reload(); },
    reloadList: () => pane.reload(),
  };
}
