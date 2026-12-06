// Ek ön izlemesi: görsel, PDF, ses, video ve metin dosyaları pencere içinde açılır; diğer türler için indirme önerilir.
// HTML / SVG gibi dosyalar yalnız kaynak metni olarak gösterilir, asla çalıştırılmaz.
import { get } from './api.js';
import { btn, fmtSize, h, icon, iconBtn, modal } from './ui.js';

const EXT = {
  png: 'image', jpg: 'image', jpeg: 'image', gif: 'image', webp: 'image', pdf: 'pdf',
  mp3: 'audio', wav: 'audio', ogg: 'audio', m4a: 'audio', mp4: 'video', webm: 'video',
};
const MIME = {
  'image/png': 'image', 'image/jpeg': 'image', 'image/gif': 'image', 'image/webp': 'image', 'application/pdf': 'pdf',
  'audio/mpeg': 'audio', 'audio/wav': 'audio', 'audio/ogg': 'audio', 'audio/mp4': 'audio', 'video/mp4': 'video', 'video/webm': 'video',
};
const TEXT = new Set(['txt', 'csv', 'tsv', 'log', 'md', 'json', 'xml', 'html', 'htm', 'svg', 'css', 'js', 'ini', 'yml', 'yaml', 'ics', 'vcf', 'eml', 'sql', 'py', 'sh']);

export function previewKind(f) {
  const ext = (f.filename || '').includes('.') ? f.filename.split('.').pop().toLowerCase() : '';
  const mime = f.mime || '';
  return MIME[mime] || EXT[ext] || (mime.startsWith('text/') || mime === 'application/json' || mime === 'application/xml' || TEXT.has(ext) ? 'text' : null);
}

/** Dosyayı verilen alana çizer (pencere ve Dosyalar görünümündeki yan panel aynı işlevi kullanır). */
export async function renderPreview(stage, f) {
  const url = `/api/attachments/${f.id}/download`, kind = previewKind(f);
  const none = text => h('div', { class: 'empty' }, icon('file'), text, h('a', { class: 'btn primary', href: url }, icon('download'), 'İndir'));
  stage.dataset.file = f.id;
  const current = () => stage.dataset.file === String(f.id);
  if (kind === 'image') stage.replaceChildren(h('img', { src: url + '?inline=1', alt: f.filename || '' }));
  else if (kind === 'pdf') stage.replaceChildren(h('iframe', { src: url + '?inline=1', title: f.filename || 'PDF' }));
  else if (kind === 'audio') stage.replaceChildren(h('audio', { src: url + '?inline=1', controls: true }));
  else if (kind === 'video') stage.replaceChildren(h('video', { src: url + '?inline=1', controls: true }));
  else if (kind === 'text') {
    stage.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' })));
    try {
      const r = await get(`/attachments/${f.id}/text`);
      if (current()) stage.replaceChildren(h('pre', {}, r.text), r.truncated ? h('div', { class: 'preview-note' }, 'Dosyanın yalnız başı gösteriliyor; tamamı için indirin.') : null);
    } catch (e) { if (current()) stage.replaceChildren(none(e.message)); }
  } else stage.replaceChildren(none('Bu dosya türü tarayıcıda ön izlenemiyor.'));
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
  const bar = h('div', { class: 'preview-bar' }, prev, pos, next, size, h('span', { class: 'grow' }), open, down);
  const onKey = e => {
    if (e.target.closest?.('input, textarea, video, audio')) return;
    if (e.key === 'ArrowLeft') show(i - 1); else if (e.key === 'ArrowRight') show(i + 1);
  };
  const m = modal({ title: '', body: [bar, stage], wide: true, flush: true, onClose: () => document.removeEventListener('keydown', onKey) });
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
    open.hidden = !f.message_id;
    down.href = `/api/attachments/${f.id}/download`;
    renderPreview(stage, f);
  }
  show(i);
}
