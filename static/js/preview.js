// Ek ön izlemesi: görsel, PDF, ses, video ve metin dosyaları pencere içinde açılır; diğer türler için indirme önerilir.
// HTML / SVG gibi dosyalar yalnız kaynak metni olarak gösterilir, asla çalıştırılmaz.
import { get } from './api.js';
import { showTranslation } from './translate.js';
import { btn, fmtSize, h, icon, iconBtn, modal } from './ui.js';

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
const ARCHIVE = new Set(['zip', 'jar', 'apk', 'epub', 'tar', 'tgz', 'gz', 'bz2', 'tbz2', 'xz', 'txz']);
const MODEL = new Set(['stl', 'obj', 'ply', 'glb', 'gltf', '3mf', 'step', 'stp', 'iges', 'igs', 'brep', 'brp']);

const extOf = f => ((f.filename || '').includes('.') ? f.filename.split('.').pop().toLowerCase() : '');

/** Her dosyanın bir ön izlemesi vardır; hiçbiri uymazsa 'raw' (tür bilgisi + ilk baytlar). */
export function previewKind(f) {
  const ext = extOf(f), mime = f.mime || '';
  if (MODEL.has(ext)) return 'model';
  if (OFFICE.has(ext)) return 'office';
  if (ARCHIVE.has(ext) || mime === 'application/zip') return 'archive';
  return MIME[mime] || EXT[ext] || (mime.startsWith('text/') || mime === 'application/json' || mime === 'application/xml' || TEXT.has(ext) ? 'text' : 'raw');
}

const TR_IMAGE = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp']);
/** Çevrilebilen ön izlemeler: metin, Office belgesi, PDF ve içinde yazı olabilecek görseller. */
export function canTranslate(f) {
  const kind = previewKind(f);
  return kind === 'text' || kind === 'office' || kind === 'pdf' || (kind === 'image' && TR_IMAGE.has(extOf(f)));
}
/** Ön izleme alanında dosyanın çevirisini gösterir; "Özgün" ön izlemeyi yeniden çizer. */
export async function translatePreview(stage, f) {
  const host = h('div', { class: 'tr-host' });
  if (!await showTranslation(host, { attachment_id: f.id }, () => renderPreview(stage, f))) return;
  stage.dispose?.(); stage.dispose = null;
  stage.dataset.file = 'tr' + f.id;                                 // süren ön izleme yüklemesi çevirinin üstüne yazmasın
  stage.replaceChildren(host);
}

/** Dosyayı verilen alana çizer (pencere ve Dosyalar görünümündeki yan panel aynı işlevi kullanır). */
export async function renderPreview(stage, f) {
  const base = `/attachments/${f.id}`, url = '/api' + base + '/download', kind = previewKind(f);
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
    else if (kind === 'office') {
      wait('Belge hazırlanıyor…');
      const res = await fetch('/api' + base + '/pdf', { credentials: 'same-origin' });       // ilk açılışta dönüştürülür, sonra önbellekten gelir
      if (res.ok) { await res.arrayBuffer(); put(h('iframe', { src: '/api' + base + '/pdf', title: f.filename || 'Belge' })); }         // çerçeve aynı adresi önbellekten alır
      else { try { await textView(); if (current()) stage.append(note('Sayfa görünümü hazırlanamadı; yalnız belgenin metni gösteriliyor.')); } catch { await raw(); } }
    } else if (kind === 'archive') {
      wait();
      try {
        const r = await get(base + '/entries'), nf = new Intl.NumberFormat('tr-TR');
        put(h('div', { class: 'archive' }, h('table', { class: 'grid' },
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
