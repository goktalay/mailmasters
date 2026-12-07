// İleti yazma penceresi: yeni ileti, yanıt, iletme, taslak düzenleme.
import { api, get } from './api.js';
import { ask, btn, confirmBox, fail, fmtFull, fmtSize, h, icon, iconBtn, modal, person, toast } from './ui.js';

const TOOLS = [['bold', 'B', 'Kalın'], ['italic', 'I', 'Eğik'], ['underline', 'U', 'Altı çizili']];

/** Taslak gövdesini düzenleyiciye koymadan önce betik ve olay özniteliklerinden arındırır. */
function clean(html) {
  const doc = new DOMParser().parseFromString(html || '', 'text/html');
  doc.querySelectorAll('script,style,iframe,object,embed,link,meta,form,input,button,base').forEach(n => n.remove());
  doc.querySelectorAll('*').forEach(n => {
    for (const a of [...n.attributes]) {
      if (a.name.startsWith('on') || (/^(href|src)$/.test(a.name) && /^\s*(javascript|data|vbscript):/i.test(a.value))) n.removeAttribute(a.name);
    }
  });
  return doc.body.innerHTML;
}

function lines(text, into) {
  String(text || '').split('\n').forEach((line, i) => { if (i) into.append(h('br')); into.append(line); });
  return into;
}

const prefixed = (subject, p) => new RegExp('^\\s*' + p + ':', 'i').test(subject || '') ? subject : `${p}: ${subject || ''}`;

export async function compose(ctx, opts = {}) {
  const accounts = (await ctx.accounts()).filter(a => a.setup_done);
  if (!accounts.length) { toast('İleti yazmak için önce bir e-posta hesabı ekleyin', 'err'); return; }
  const src = opts.reply || opts.forward || opts.draft;
  const own = new Set(accounts.map(a => a.email));
  const from = h('select', {}, accounts.map(a => h('option', { value: a.id, selected: src && src.account_id === a.id }, a.name ? `${a.name} <${a.email}>` : a.email)));
  const to = h('input', { placeholder: 'ornek@alan.com, …', autocomplete: 'off' }), cc = h('input', { autocomplete: 'off' }), bcc = h('input', { autocomplete: 'off' });
  const subject = h('input', { maxLength: 300 });
  if (opts.to) to.value = opts.to;                                  // iletideki mailto: bağlantısı
  const editor = h('div', { class: 'editor', contentEditable: 'true', role: 'textbox', 'aria-multiline': 'true', 'aria-label': 'İleti metni' });
  const ccRow = h('div', { class: 'field', hidden: true }, h('span', {}, 'Bilgi'), cc);
  const bccRow = h('div', { class: 'field', hidden: true }, h('span', {}, 'Gizli'), bcc);
  const files = [];              // yeni yüklenen File nesneleri
  let kept = [];                 // iletilen / taslaktan gelen ekler: {id, filename, size}
  const attBox = h('div', { class: 'atts' });
  const picker = h('input', { type: 'file', multiple: true, hidden: true, onchange: () => { files.push(...picker.files); picker.value = ''; drawAtts(); } });
  let dirty = false;

  function drawAtts() {
    attBox.replaceChildren(
      ...kept.map(a => h('span', { class: 'att' }, icon('file'), h('span', { class: 'name' }, a.filename), h('span', { class: 'size' }, fmtSize(a.size)),
        iconBtn('close', 'Eki kaldır', () => { kept = kept.filter(x => x !== a); drawAtts(); }))),
      ...files.map(f => h('span', { class: 'att' }, icon('file'), h('span', { class: 'name' }, f.name), h('span', { class: 'size' }, fmtSize(f.size)),
        iconBtn('close', 'Eki kaldır', () => { files.splice(files.indexOf(f), 1); drawAtts(); }))));
    attBox.hidden = !kept.length && !files.length;
  }

  function signature() {
    const acc = accounts.find(a => a.id === Number(from.value));
    editor.querySelector('.mm-sig')?.remove();
    if (!acc?.signature) return;
    const sig = lines(acc.signature, h('div', { class: 'mm-sig' }));
    const quote = editor.querySelector('blockquote, .mm-fwd');
    quote ? quote.before(sig) : editor.append(sig);
  }

  // ---- başlangıç içeriği
  if (opts.draft) {
    const d = opts.draft;
    to.value = d.to.map(person).join(', '); cc.value = d.cc.map(person).join(', '); bcc.value = d.bcc.map(person).join(', ');
    subject.value = d.subject;
    editor.innerHTML = clean(d.body_html);
    kept = d.attachments.map(a => ({ id: a.id, filename: a.filename, size: a.size }));
  } else {
    editor.append(h('br'), h('br'));
    if (opts.reply) {
      const m = opts.reply;
      const target = m.outgoing ? m.to : [[m.from_name, m.from_addr]];
      to.value = target.filter(p => p[1]).map(person).join(', ');
      if (opts.all) cc.value = [...(m.outgoing ? [] : m.to), ...m.cc].filter(p => !own.has(p[1]) && p[1] !== m.from_addr).map(person).join(', ');
      subject.value = prefixed(m.subject, 'Re');
      editor.append(h('div', { class: 'mm-fwd' }, `${fmtFull(m.date)} tarihinde ${m.from_name || m.from_addr} şunu yazdı:`), lines(m.body_text, h('blockquote', {})));
    } else if (opts.forward) {
      const m = opts.forward;
      subject.value = prefixed(m.subject, 'Fwd');
      editor.append(lines(`---------- İletilen ileti ----------\nKimden: ${person([m.from_name, m.from_addr])}\nTarih: ${fmtFull(m.date)}\nKonu: ${m.subject}\nKime: ${m.to.map(person).join(', ')}\n\n${m.body_text}`,
        h('div', { class: 'mm-fwd' })));
      kept = m.attachments.map(a => ({ id: a.id, filename: a.filename, size: a.size }));
    } else if (opts.to) to.value = opts.to;
    signature();
  }
  if (cc.value) ccRow.hidden = false;
  if (bcc.value) bccRow.hidden = false;
  from.addEventListener('change', signature);
  drawAtts();

  const exec = (cmd, val = null) => { editor.focus(); document.execCommand(cmd, false, val); };
  const tools = h('div', { class: 'tools' },
    TOOLS.map(([cmd, label, title]) => h('button', { type: 'button', class: 'icon-btn', title, onclick: () => exec(cmd) }, label)),
    iconBtn('list', 'Madde işaretli liste', () => exec('insertUnorderedList')),
    iconBtn('link', 'Bağlantı ekle', async () => { const url = await ask('Bağlantı ekle', 'Adres (https://…)', 'https://'); if (url && /^https?:\/\//i.test(url)) exec('createLink', url); }),
    iconBtn('clip', 'Dosya ekle', () => picker.click()),
    h('span', { class: 'grow' }),
    h('button', { type: 'button', class: 'chip', onclick: () => { ccRow.hidden = bccRow.hidden = false; } }, 'Bilgi / Gizli'));

  const split = v => v.split(/[,;]/).map(s => s.trim()).filter(Boolean);
  function form() {
    const fd = new FormData();
    fd.append('payload', JSON.stringify({
      account_id: Number(from.value), to: split(to.value), cc: split(cc.value), bcc: split(bcc.value), subject: subject.value, html: editor.innerHTML,
      reply_to_id: opts.reply?.id ?? null, draft_id: opts.draft?.id ?? null, keep_att_ids: kept.map(a => a.id),
    }));
    for (const f of files) fd.append('files', f, f.name);
    return fd;
  }

  const body = h('div', { class: 'compose' },
    h('div', { class: 'field' }, h('span', {}, 'Kimden'), from),
    h('div', { class: 'field' }, h('span', {}, 'Kime'), to),
    ccRow, bccRow,
    h('div', { class: 'field' }, h('span', {}, 'Konu'), subject),
    tools, editor, attBox, picker);
  body.addEventListener('input', () => { dirty = true; });

  let sent = false;
  const m = modal({
    title: opts.reply ? 'Yanıtla' : opts.forward ? 'İlet' : opts.draft ? 'Taslağı düzenle' : 'Yeni ileti', body, wide: true, flush: true,
    buttons: [
      {
        label: 'Taslağı kaydet', fn: async close => {
          const r = await api('POST', '/drafts', form());
          opts.draft = { ...(opts.draft || {}), id: r.id };
          sent = true; close(); toast('Taslak kaydedildi', 'ok'); ctx.changed(true);
        },
      },
      {
        label: 'Gönder', cls: 'primary', fn: async close => {
          if (!split(to.value).length && !split(cc.value).length && !split(bcc.value).length) { toast('En az bir alıcı yazın', 'err'); to.focus(); return; }
          if (!subject.value.trim() && !await confirmBox('Konu boş', 'İleti konusuz gönderilsin mi?', 'Gönder')) return;
          await api('POST', '/send', form());
          sent = true; close(); toast('İleti gönderildi', 'ok'); ctx.changed(true);
        },
      },
    ],
  });
  // X ile kapatılırken yazılanlar kaybolmasın
  const closeBtn = m.box.querySelector('.modal-head .icon-btn');
  const realClose = m.close;
  closeBtn.replaceWith(iconBtn('close', 'Kapat', async () => {
    if (sent || !dirty || await confirmBox('Kapat', 'Yazdıklarınız kaydedilmeden kapatılsın mı?', 'Kapat', true)) realClose();
  }));
  (to.value ? editor : to).focus();

  // alıcı önerileri (rehber + yazışılan adresler)
  try {
    const [c, a] = await Promise.all([get('/contacts'), get('/addresses')]);
    const list = h('datalist', { id: 'mm-people' },
      c.contacts.flatMap(p => p.emails.map(e => h('option', { value: `${p.name} <${e.email}>` }))),
      a.addresses.slice(0, 150).map(x => h('option', { value: x.name ? `${x.name} <${x.email}>` : x.email })));
    body.append(list);
    [to, cc, bcc].forEach(i => i.setAttribute('list', 'mm-people'));
  } catch (e) { fail(e); }
}
