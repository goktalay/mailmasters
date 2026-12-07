// Ek ön izlemesi: görsel, PDF, ses, video ve metin dosyaları pencere içinde açılır; diğer türler için indirme önerilir.
// HTML / SVG gibi dosyalar yalnız kaynak metni olarak gösterilir, asla çalıştırılmaz.
import { get, post } from './api.js';
import { showTranslation } from './translate.js';
import { btn, fmtSize, h, icon, iconBtn, modal, store, toast } from './ui.js';

const EXT = {
  png: 'image', jpg: 'image', jpeg: 'image', gif: 'image', webp: 'image', svg: 'image', bmp: 'image', ico: 'image', avif: 'image', pdf: 'pdf',
  mp3: 'audio', wav: 'audio', ogg: 'audio', m4a: 'audio', mp4: 'video', webm: 'video',
};
const MIME = {
  'image/png': 'image', 'image/jpeg': 'image', 'image/gif': 'image', 'image/webp': 'image', 'application/pdf': 'pdf',
  'audio/mpeg': 'audio', 'audio/wav': 'audio', 'audio/ogg': 'audio', 'audio/mp4': 'audio', 'video/mp4': 'video', 'video/webm': 'video',
};
const TEXT = new Set(['txt', 'csv', 'tsv', 'log', 'md', 'json', 'xml', 'html', 'htm', 'css', 'js', 'ini', 'yml', 'yaml', 'ics', 'vcf', 'eml', 'sql', 'py', 'sh']);
// Sunucuda LibreOffice ile PDF'e çevrilenler (app/preview.py OFFICE_EXT ile aynı)
const OFFICE = new Set(['doc', 'docx', 'docm', 'dot', 'dotx', 'odt', 'ott', 'rtf', 'wpd', 'pages', 'xls', 'xlsx', 'xlsm', 'xlsb', 'xlt', 'xltx', 'ods', 'ots', 'numbers',
  'ppt', 'pptx', 'pptm', 'pps', 'ppsx', 'pot', 'potx', 'odp', 'otp', 'key', 'vsd', 'vsdx', 'odg', 'pub', 'cdr', 'emf', 'wmf', 'tif', 'tiff', 'psd', 'dxf', 'eps']);
const ARCHIVE = new Set(['zip', 'jar', 'apk', 'epub', 'tar', 'tgz', 'gz', 'bz2', 'tbz2', 'xz', 'txz', 'rar', '7z', 'cab', 'iso', 'lzh', 'lha', 'cpio', 'zst']);
const ARCHIVE_MIME = new Set(['application/zip', 'application/x-zip-compressed', 'application/vnd.rar', 'application/x-rar-compressed', 'application/x-rar', 'application/x-7z-compressed']);
const MODEL = new Set(['stl', 'obj', 'ply', 'glb', 'gltf', '3mf', 'step', 'stp', 'iges', 'igs', 'brep', 'brp']);

const extOf = f => ((f.filename || '').includes('.') ? f.filename.split('.').pop().toLowerCase() : '');

/** Her dosyanın bir ön izlemesi vardır; hiçbiri uymazsa 'raw' (tür bilgisi + ilk baytlar). */
export function previewKind(f) {
  const ext = extOf(f), mime = f.mime || '';
  if (MODEL.has(ext)) return 'model';
  if (OFFICE.has(ext)) return 'office';
  if (ARCHIVE.has(ext) || ARCHIVE_MIME.has(mime)) return 'archive';
  if (ext === 'html' || ext === 'htm' || ext === 'xhtml' || mime === 'text/html') return 'html';
  return MIME[mime] || EXT[ext] || (mime.startsWith('text/') || mime === 'application/json' || mime === 'application/xml' || TEXT.has(ext) ? 'text' : 'raw');
}

const TR_IMAGE = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp']);
/** Çevrilebilen ön izlemeler: metin, Office belgesi, PDF ve içinde yazı olabilecek görseller. */
export function canTranslate(f) {
  const kind = previewKind(f);
  return kind === 'text' || kind === 'html' || kind === 'office' || kind === 'pdf' || (kind === 'image' && TR_IMAGE.has(extOf(f)));
}
/** Ön izleme alanında dosyanın çevirisini gösterir; "Özgün" ön izlemeyi yeniden çizer. */
export async function translatePreview(stage, f) {
  const host = h('div', { class: 'tr-host' });
  if (!await showTranslation(host, { attachment_id: f.id }, () => renderPreview(stage, f))) return;
  stage.dispose?.(); stage.dispose = null;
  stage.dataset.file = 'tr' + f.id;                                 // süren ön izleme yüklemesi çevirinin üstüne yazmasın
  stage.replaceChildren(host);
}

/**
 * Arşiv görünümü: solda klasör ağacı, ortada seçilen klasörün içeriği, sağda seçilen dosyanın ön izlemesi.
 * Dosyalar sunucuda bellekte açılır; ön izleme eklerle aynı kurallarla yapılır (HTML / SVG yalnız kaynak olarak).
 */
function archiveView(f, r) {
  const nf = new Intl.NumberFormat('tr-TR');
  const root = { name: f.filename || 'Arşiv', path: '', dirs: new Map(), files: [], open: true };
  const dirAt = parts => parts.reduce((d, name) => {
    if (!d.dirs.has(name)) d.dirs.set(name, { name, path: d.path + name + '/', dirs: new Map(), files: [], open: false });
    return d.dirs.get(name);
  }, root);
  for (const e of r.entries) {
    const parts = e.name.split('/').filter(p => p && p !== '.');
    if (!parts.length) continue;
    if (e.dir) dirAt(parts); else dirAt(parts.slice(0, -1)).files.push({ n: e.n, name: parts.at(-1), size: e.size });
  }
  const count = d => d.files.length + [...d.dirs.values()].reduce((n, x) => n + count(x), 0);
  let cur = root, picked = null;
  while (!cur.files.length && cur.dirs.size === 1) { cur = cur.dirs.values().next().value; cur.open = true; }      // tek klasörlü arşiv: içine in
  const treeEl = h('div', { class: 'arc-tree' }), listEl = h('div', { class: 'arc-list' }), pv = h('div', { class: 'preview-stage arc-stage' });
  const pvName = h('b', { class: 'grow' }), pvSize = h('span', { class: 'muted' }), pvDown = h('a', { class: 'btn small' }, icon('download'), 'İndir');
  const pvBox = h('div', { class: 'arc-pv' }, h('div', { class: 'preview-bar' }, iconBtn('back', 'Dosya listesine dön', () => pick(null), 'arc-back'), pvName, pvSize, pvDown), pv);
  const el = h('div', { class: 'arc' }, treeEl, listEl, pvBox);
  const sorted = (items) => [...items].sort((a, b) => a.name.localeCompare(b.name, 'tr', { numeric: true }));

  function drawTree() {
    const node = (d, depth) => {
      const row = h('div', { class: 'arc-node' + (d === cur ? ' on' : ''), title: d.name, onclick: () => { d.open = d === cur ? !d.open : true; go(d); } },
        h('span', { class: 'twist ' + (d.dirs.size ? (d.open ? 'open' : '') : 'none') }, icon('chevron')), icon(d === root ? 'file' : 'folder'), h('span', { class: 'label' }, d.name),
        h('span', { class: 'count' }, nf.format(count(d))));
      row.style.paddingLeft = 6 + depth * 14 + 'px';
      return [row, d.open ? sorted(d.dirs.values()).map(x => node(x, depth + 1)) : null];
    };
    treeEl.replaceChildren(...node(root, 0).flat(Infinity).filter(Boolean));
  }
  function drawList() {
    const up = cur !== root ? h('tr', { class: 'click', onclick: () => go(parentOf(cur)) }, h('td', { class: 'path' }, icon('back'), '..'), h('td', {})) : null;
    listEl.replaceChildren(h('table', { class: 'grid' },
      h('thead', {}, h('tr', {}, h('th', {}, cur === root ? `Arşivdeki dosyalar (${nf.format(r.total)})` : cur.path), h('th', {}, 'Boyut'))),
      h('tbody', {}, up,
        sorted(cur.dirs.values()).map(d => h('tr', { class: 'click', onclick: () => { d.open = true; go(d); } }, h('td', { class: 'path' }, icon('folder'), d.name), h('td', { class: 'muted' }, `${nf.format(count(d))} dosya`))),
        sorted(cur.files).map(x => h('tr', { class: 'click' + (picked === x ? ' on' : ''), onclick: () => pick(x) }, h('td', { class: 'path' }, icon('file'), x.name), h('td', { style: 'white-space:nowrap' }, fmtSize(x.size)))),
        !cur.dirs.size && !cur.files.length ? h('tr', {}, h('td', { class: 'muted' }, 'Bu klasör boş'), h('td', {})) : null)),
    ...(r.truncated ? [h('div', { class: 'preview-note' }, `Arşivdeki ilk ${nf.format(r.entries.length)} öğe gösteriliyor.`)] : []));
  }
  const parentOf = d => { let p = root; for (const name of d.path.split('/').filter(Boolean).slice(0, -1)) p = p.dirs.get(name); return p; };
  function go(d) { cur = d; for (let p = d; p !== root; p = parentOf(p)) parentOf(p).open = true; drawTree(); drawList(); }
  function pick(x) {
    picked = x; el.classList.toggle('has-file', !!x); drawList();
    if (!x) { pv.dispose?.(); pv.dispose = null; pv.replaceChildren(h('div', { class: 'empty' }, icon('file'), 'Ön izlemek için bir dosya seçin')); return; }
    const base = `/attachments/${f.id}/entry/${x.n}`;
    pvName.textContent = x.name; pvName.title = cur.path + x.name; pvSize.textContent = fmtSize(x.size); pvDown.href = '/api' + base + '/download';
    renderPreview(pv, { id: `${f.id}-${x.n}`, filename: x.name, mime: '', size: x.size, base });
  }
  el.dispose = () => pv.dispose?.();
  drawTree(); drawList(); pick(null);
  return el;
}

/** Dosyayı verilen alana çizer (pencere ve Dosyalar görünümündeki yan panel aynı işlevi kullanır). */
export async function renderPreview(stage, f) {
  const base = f.base || `/attachments/${f.id}`, url = '/api' + base + '/download', kind = previewKind(f);      // f.base: arşivin içindeki dosya
  stage.dispose?.(); stage.dispose = null;                          // önceki 3B sahnenin kaynaklarını bırak
  stage.dataset.file = f.id;
  const current = () => stage.dataset.file === String(f.id) && stage.isConnected;
  const put = (...kids) => { if (current()) stage.replaceChildren(...kids.filter(Boolean)); };
  const wait = text => stage.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' }), text));
  const note = text => h('div', { class: 'preview-note' }, text);
  const textView = async () => {
    const r = await get(base + '/text');
    put(h('pre', {}, r.text), r.truncated ? note('Dosyanın yalnız başı gösteriliyor; tamamı için indirin.') : null);
  };
  const raw = async () => {
    const r = await get(base + '/raw');
    put(h('div', { class: 'raw' },
      h('div', { class: 'card' }, icon('file'), h('div', { class: 'grow' }, h('b', {}, r.kind || 'Bilinmeyen dosya türü'),
        h('div', { class: 'muted' }, `${r.mime} · ${fmtSize(r.size)} — bu tür tarayıcıda görüntülenemiyor; içeriğin başı aşağıda.`)),
        h('a', { class: 'btn primary', href: url }, icon('download'), 'İndir')),
      r.strings.length ? [h('h3', {}, 'Dosyadaki okunabilir metin'), h('pre', {}, r.strings.join('\n'))] : null,
      h('h3', {}, 'İlk baytlar'), h('pre', {}, r.hex)));
  };
  try {
    if (kind === 'image') stage.replaceChildren(h('img', { src: url + '?inline=1', alt: f.filename || '' }));
    else if (kind === 'pdf') stage.replaceChildren(h('iframe', { src: url + '?inline=1', title: f.filename || 'PDF' }));
    else if (kind === 'audio') stage.replaceChildren(h('audio', { src: url + '?inline=1', controls: true }));
    else if (kind === 'video') stage.replaceChildren(h('video', { src: url + '?inline=1', controls: true }));
    else if (kind === 'text') { wait(); await textView(); }
    else if (kind === 'html') {
      // Sayfa yalıtılmış çerçevede açılır: betik çalışmaz, form gönderilemez, oturuma erişemez. "Kaynak" düz metni gösterir.
      const page = () => put(h('iframe', { sandbox: 'allow-popups allow-popups-to-escape-sandbox', referrerPolicy: 'no-referrer', title: f.filename || 'HTML sayfası',
        src: '/api' + base + '/page' + (store.get('img.block', false) ? '?images=0' : '') }), bar('Kaynağı göster', source));
      const source = async () => { wait(); await textView(); if (current()) stage.append(bar('Sayfa olarak göster', page)); };
      const bar = (label, fn) => h('div', { class: 'preview-note html-bar' }, h('span', { class: 'grow' }, f.link ? 'Sayfa sunucudan getirildi; betikler ve formlar çalışmaz. Eksik görünüyorsa tarayıcıda açın.' : 'Güvenlik için sayfadaki betikler ve formlar çalıştırılmaz.'), btn(label, fn, 'small'));
      page();
    }
    else if (kind === 'office') {
      wait('Belge hazırlanıyor…');
      const res = await fetch('/api' + base + '/pdf', { credentials: 'same-origin' });       // ilk açılışta dönüştürülür, sonra önbellekten gelir
      if (res.ok) { await res.arrayBuffer(); put(h('iframe', { src: '/api' + base + '/pdf', title: f.filename || 'Belge' })); }         // çerçeve aynı adresi önbellekten alır
      else { try { await textView(); if (current()) stage.append(note('Sayfa görünümü hazırlanamadı; yalnız belgenin metni gösteriliyor.')); } catch { await raw(); } }
    } else if (kind === 'archive') {
      wait();
      try {
        const r = await get(base + '/entries'), nf = new Intl.NumberFormat('tr-TR');
        if (!f.base) { const v = archiveView(f, r); put(v); if (current()) stage.dispose = v.dispose; }      // klasör ağacı + dosyalar + seçilen dosyanın ön izlemesi
        else put(h('div', { class: 'archive' }, h('table', { class: 'grid' },   // arşiv içindeki arşiv: yalnız liste
          h('thead', {}, h('tr', {}, h('th', {}, `Arşivdeki dosyalar (${nf.format(r.total)})`), h('th', {}, 'Boyut'))),
          h('tbody', {}, r.entries.map(e => h('tr', {}, h('td', { class: 'path' }, icon(e.dir ? 'folder' : 'file'), e.name), h('td', { style: 'white-space:nowrap' }, e.dir ? '' : fmtSize(e.size)))))),
        r.truncated ? note(`İlk ${nf.format(r.entries.length)} öğe gösteriliyor.`) : null));
      } catch { await raw(); }
    } else if (kind === 'model') {
      // İlerleme: indirme gerçek yüzdeyle; çözümleme (OpenCascade ilerleme bildirmez) geçen süreyle. Her aşamada vazgeçilebilir.
      const abort = new AbortController(), t0 = Date.now();
      const fill = h('i', {}), bar = h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100 }, fill);
      const label = h('b', {}, '3B görüntüleyici hazırlanıyor…'), sub = h('span', { class: 'muted' }, fmtSize(f.size || 0));
      const box = h('div', { class: 'model-box loading' }, h('div', { class: 'model-wait' }, label, bar, sub, btn('Vazgeç', () => abort.abort(), 'small')));
      const STAGE = { engine: '3B çekirdeği yükleniyor…', parse: 'Model çözümleniyor…', mesh: 'Yüzeyler hazırlanıyor…', draw: 'Çiziliyor…' };
      let stageName = '', tick = 0;
      const elapsed = () => { const s = Math.round((Date.now() - t0) / 1000); return s >= 60 ? `${Math.floor(s / 60)} dk ${s % 60} sn` : `${s} sn`; };
      const onProgress = p => {
        if (p.stage === 'download') {
          const pct = p.total ? Math.min(100, Math.floor(p.got * 100 / p.total)) : 0;
          bar.classList.remove('busy'); fill.style.width = pct + '%'; bar.setAttribute('aria-valuenow', pct);
          label.textContent = p.total ? `İndiriliyor… %${pct}` : 'İndiriliyor…'; sub.textContent = `${fmtSize(p.got)}${p.total ? ' / ' + fmtSize(p.total) : ''}`;
          return;
        }
        stageName = STAGE[p.stage] || stageName; label.textContent = stageName;
        bar.classList.add('busy'); fill.style.width = ''; bar.removeAttribute('aria-valuenow');
        sub.textContent = `${fmtSize(f.size || 0)} · ${elapsed()}` + (p.stage === 'parse' && (f.size || 0) > 5e6 ? ' · büyük dosya, birkaç dakika sürebilir' : '');
      };
      stage.dispose = () => { clearInterval(tick); abort.abort(); };
      stage.replaceChildren(box);
      tick = setInterval(() => { if (stageName) sub.textContent = sub.textContent.replace(/· [^·]*sn/, '· ' + elapsed()); }, 1000);
      try {
        const { show3d } = await import('./preview3d.js');
        if (!current()) return;
        const dispose = await show3d(box, url, extOf(f), { bytes: f.size, onProgress, signal: abort.signal });
        clearInterval(tick);
        if (current() && box.isConnected) stage.dispose = dispose; else dispose();
      } catch (e) {
        clearInterval(tick);
        if (!current()) return;
        stage.dispose = null;
        if (e.name === 'AbortError') put(h('div', { class: 'empty' }, icon('file'), '3B ön izleme durduruldu', h('a', { class: 'btn primary', href: url }, icon('download'), 'İndir')));
        else { await raw(); stage.prepend(note('3B ön izleme açılamadı: ' + (e.message || 'bilinmeyen hata'))); }
      }
    } else { wait(); await raw(); }
  } catch (e) {
    put(h('div', { class: 'empty' }, icon('file'), e.message || 'Ön izleme açılamadı', h('a', { class: 'btn primary', href: url }, icon('download'), 'İndir')));
  }
}

/** Ayrı pencerede ön izleme. files: [{id, filename, mime, size, message_id?}]; index: ilk gösterilecek dosya */
export function openPreview(files, index, ctx) {
  let i = Math.max(0, index);
  const stage = h('div', { class: 'preview-stage' });
  const pos = h('span', { class: 'muted' });
  const prev = iconBtn('back', 'Önceki dosya', () => show(i - 1));
  const next = iconBtn('chevron', 'Sonraki dosya', () => show(i + 1));
  const size = h('span', { class: 'muted' });
  const open = btn('İletiyi aç', () => { const id = files[i].message_id; m.close(); ctx.openMessage(id); }, 'small', 'mail');
  const down = h('a', { class: 'btn small primary' }, icon('download'), 'İndir');
  const tr = btn('Çevir', () => translatePreview(stage, files[i]), 'small', 'translate');
  const bar = h('div', { class: 'preview-bar' }, prev, pos, next, size, h('span', { class: 'grow' }), tr, open, down);
  const onKey = e => {
    if (e.target.closest?.('input, textarea, video, audio')) return;
    if (e.key === 'ArrowLeft') show(i - 1); else if (e.key === 'ArrowRight') show(i + 1);
  };
  const m = modal({ title: '', body: [bar, stage], wide: true, flush: true, onClose: () => { document.removeEventListener('keydown', onKey); stage.dispose?.(); } });
  m.box.classList.add('preview');
  document.addEventListener('keydown', onKey);

  function show(n) {
    if (n < 0 || n >= files.length) return;
    i = n;
    const f = files[i];
    m.setTitle(f.filename || 'dosya');
    pos.textContent = `${i + 1} / ${files.length}`;
    pos.hidden = prev.hidden = next.hidden = files.length < 2;
    prev.disabled = i === 0; next.disabled = i === files.length - 1;
    size.textContent = fmtSize(f.size);
    open.hidden = !f.message_id; tr.hidden = !canTranslate(f);
    down.href = `/api/attachments/${f.id}/download`;
    renderPreview(stage, f);
  }
  show(i);
}

/** İletideki bağlantıyı tarayıcıda açmak yerine ön izleme penceresinde gösterir. İçerik sunucudan getirilir (yalnız tıklanınca). */
export function openLink(url) {
  let host = url;
  try { host = new URL(url).host; } catch { /* olduğu gibi */ }
  const stage = h('div', { class: 'preview-stage' });
  const addr = h('span', { class: 'muted link-addr', title: url }, url);
  const size = h('span', { class: 'muted' });
  const down = h('a', { class: 'btn small', hidden: true }, icon('download'), 'İndir');
  const outside = () => h('a', { class: 'btn small primary', href: url, target: '_blank', rel: 'noopener noreferrer' }, icon('link'), 'Tarayıcıda aç');
  const copy = btn('Adresi kopyala', async () => { try { await navigator.clipboard.writeText(url); toast('Bağlantı kopyalandı', 'ok'); } catch { toast('Kopyalanamadı', 'err'); } }, 'small');
  const bar = h('div', { class: 'preview-bar link-bar' }, icon('link'), addr, size, h('span', { class: 'grow' }), copy, down, outside());
  const m = modal({ title: host, body: [bar, stage], wide: true, flush: true, onClose: () => stage.dispose?.() });
  m.box.classList.add('preview');
  stage.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' }), 'Bağlantı getiriliyor…'));
  post('/links/open', { url }).then(r => {
    if (!stage.isConnected) return;
    m.setTitle(r.filename || host);
    size.textContent = fmtSize(r.size);
    down.href = `/api/attachments/${r.id}/download`; down.hidden = false;
    if (r.final && r.final !== url) { addr.textContent = r.final; addr.title = r.final; }
    const f = { id: r.id, filename: r.filename, mime: r.mime, size: r.size, base: `/attachments/${r.id}`, link: true };
    renderPreview(stage, f);
  }).catch(e => {
    if (!stage.isConnected) return;
    stage.replaceChildren(h('div', { class: 'empty' }, h('b', {}, 'Ön izleme açılamadı'), h('div', { class: 'muted' }, e.message || 'Bağlantı getirilemedi'),
      h('div', { class: 'muted' }, 'Giriş isteyen ya da yalnız tarayıcıda çalışan sayfalar burada gösterilemez.'), outside()));
  });
}
