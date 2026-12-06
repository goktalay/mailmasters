// Hesap ekleme ve içe aktarma sihirbazı; hesap ayarları; kişi ve etkinlik pencereleri.
import { del, get, patch, post } from './api.js';
import { confirmBox, fail, fromLocalInput, h, modal, toast, toLocalInput } from './ui.js';

export const ROLE = { inbox: 'Gelen Kutusu', sent: 'Gönderilenler', drafts: 'Taslaklar', trash: 'Çöp Kutusu', junk: 'Gereksiz', all: 'Tüm Postalar',
  archive: 'Arşiv', flagged: 'Yıldızlı', important: 'Önemli' };
const SEC = [['ssl', 'SSL/TLS'], ['starttls', 'STARTTLS'], ['none', 'Şifresiz']];
const RANGES = [['', 'Tüm iletiler'], ['30', 'Son 30 gün'], ['90', 'Son 3 ay'], ['365', 'Son 1 yıl']];
const JOB_ERR = { auth_failed: 'Parola kabul edilmedi; hesap ayarlarından parolayı güncelleyin', connect_failed: 'Sunucuya bağlanılamadı', quota_exceeded: 'Depolama sınırına ulaşıldı',
  imap_failed: 'Posta sunucusu isteği reddetti', internal: 'Beklenmeyen bir hata oluştu' };
export const jobError = code => JOB_ERR[code] || 'Eşitleme başarısız oldu';

const sel = (options, value) => h('select', {}, options.map(([v, label]) => h('option', { value: v, selected: v === value }, label)));

export function accountWizard(ctx, existing = null) {
  const body = h('div', { style: 'display:grid;gap:12px' });
  let timer = 0;
  const m = modal({ title: 'E-posta hesabı ekle', body, onClose: () => { clearInterval(timer); ctx.changed(true); } });

  // ---- 1. adım: hesap bilgileri
  function stepAccount() {
    const email = h('input', { type: 'email', required: true, autocomplete: 'off', placeholder: 'ad@alan.com' });
    const name = h('input', { maxLength: 100, placeholder: 'Gönderdiğiniz iletilerde görünen ad' });
    const password = h('input', { type: 'password', required: true, autocomplete: 'new-password' });
    const info = h('div', { class: 'msg', hidden: true });
    const PROVIDERS = [['', 'Otomatik algıla'], ['gmail', 'Gmail / Google Workspace'], ['outlook', 'Outlook / Microsoft 365'], ['yahoo', 'Yahoo'], ['icloud', 'iCloud'],
      ['yandex', 'Yandex'], ['custom', 'Diğer (IMAP / SMTP)']];
    const provider = sel(PROVIDERS, '');
    let manual = false, current = '';
    const username = h('input', { autocomplete: 'off' });
    const ih = h('input', {}), ip = h('input', { type: 'number', value: 993 }), is = sel(SEC, 'ssl');
    const sh = h('input', {}), sp = h('input', { type: 'number', value: 465 }), ss = sel(SEC, 'ssl');
    const adv = h('details', {}, h('summary', { style: 'cursor:pointer;color:var(--muted)' }, 'Gelişmiş sunucu ayarları'),
      h('div', { style: 'display:grid;gap:10px;margin-top:10px' },
        h('label', {}, 'Kullanıcı adı (boşsa e-posta adresi)', username),
        h('div', { class: 'row3' }, h('label', {}, 'Gelen sunucu (IMAP)', ih), h('label', {}, 'Port', ip), h('label', {}, 'Güvenlik', is)),
        h('div', { class: 'row3' }, h('label', {}, 'Giden sunucu (SMTP)', sh), h('label', {}, 'Port', sp), h('label', {}, 'Güvenlik', ss))));
    const err = h('div', { class: 'msg err', hidden: true });
    let guessed = '';
    async function guess() {
      const v = email.value.trim().toLowerCase();
      const key = v + '|' + (manual ? provider.value : '');
      if (!v.includes('@') || key === guessed) return;
      guessed = key;
      try {
        const g = await get('/providers', { email: v, provider: manual ? provider.value : '' });
        current = g.provider;
        if (!manual) provider.value = g.detected === 'guess' ? '' : g.provider;
        ih.value = g.imap_host; ip.value = g.imap_port; is.value = g.imap_sec; sh.value = g.smtp_host; sp.value = g.smtp_port; ss.value = g.smtp_sec;
        info.hidden = false; info.className = 'msg' + (g.oauth_only ? ' warn' : '');
        const how = g.detected === 'mx' ? `Bu alan adının postası ${g.label} üzerinde barınıyor. ` : '';
        if (g.oauth_only) info.replaceChildren(how, 'Microsoft, Outlook / Microsoft 365 hesaplarında parolayla bağlantıyı çoğunlukla kapalı tutar. Bu hesap türü şimdilik eklenemeyebilir.');
        else if (g.app_password) {
          info.replaceChildren(how, `${g.label} hesapları normal parolayla değil, hesabınızdan üreteceğiniz "uygulama şifresi" ile bağlanır. `,
            g.help ? h('a', { href: g.help, target: '_blank', rel: 'noopener' }, 'Uygulama şifresi oluştur') : null);
        } else { info.replaceChildren('Sunucu ayarlarını alan adından tahmin ettik. Postanız Gmail gibi bir sağlayıcıdaysa yukarıdan seçin; değilse bağlantı kurulamazsa Gelişmiş sunucu ayarları\'ndan düzeltin.'); }
      } catch { /* tahmin isteğe bağlı */ }
    }
    email.addEventListener('blur', guess);
    provider.addEventListener('change', () => { manual = provider.value !== ''; guess(); });
    const go = h('button', { class: 'btn primary', type: 'submit' }, 'Bağlan');
    const form = h('form', { style: 'display:grid;gap:12px' },
      h('label', {}, 'E-posta adresi', email), h('label', {}, 'Sağlayıcı', provider), h('label', {}, 'Görünen ad', name), h('label', {}, 'Parola ya da uygulama şifresi', password), info, adv, err,
      h('div', { style: 'display:flex;justify-content:flex-end' }, go));
    form.addEventListener('submit', async e => {
      e.preventDefault();
      await guess();
      go.disabled = true; go.textContent = 'Bağlanılıyor…'; err.hidden = true;
      try {
        const r = await post('/accounts', {
          email: email.value.trim(), name: name.value.trim(), password: password.value, username: username.value.trim() || null, provider: current,
          imap_host: ih.value.trim(), imap_port: Number(ip.value), imap_sec: is.value, smtp_host: sh.value.trim(), smtp_port: Number(sp.value), smtp_sec: ss.value,
        });
        stepFolders(r.account, r.folders);
      } catch (e2) {
        err.hidden = false; err.textContent = e2.message;
        if (e2.code !== 'auth_failed' && e2.code !== 'exists') adv.open = true;
      } finally { go.disabled = false; go.textContent = 'Bağlan'; }
    });
    body.replaceChildren(form);
    email.focus();
  }

  // ---- 2. adım: hangi klasörler, ne kadar geriye
  function stepFolders(account, folders) {
    m.setTitle('İçe aktarma: ' + account.email);
    const boxes = folders.map(f => {
      const c = h('input', { type: 'checkbox', checked: !!f.selected });
      return { f, c, row: h('label', { class: 'check' }, c, h('span', {}, f.path.toUpperCase() === 'INBOX' ? 'Gelen Kutusu' : f.path, ROLE[f.role] && f.role !== 'inbox' ? ` (${ROLE[f.role]})` : ''),
        h('span', { class: 'n' }, f.total ? `${f.total} ileti` : '')) };
    });
    const sum = h('p', { class: 'muted', style: 'margin:0' });
    const count = () => { sum.textContent = `Seçili klasörlerde yaklaşık ${boxes.filter(b => b.c.checked).reduce((n, b) => n + (b.f.total || 0), 0)} ileti var.`; };
    boxes.forEach(b => b.c.addEventListener('change', count));
    count();
    const range = sel(RANGES, account.import_since ? '' : '');
    body.replaceChildren(
      h('p', { style: 'margin:0' }, 'Bağlantı kuruldu. Bu hesaptaki iletiler Mail Masters\'a indirilecek; posta sunucunuzdaki kopyalar yerinde kalır.'),
      h('label', {}, 'İndirilecek klasörler', h('div', { class: 'checklist' }, boxes.map(b => b.row))),
      h('label', {}, 'Ne kadar geriye gidilsin?', range), sum,
      h('div', { style: 'display:flex;justify-content:flex-end;gap:8px' },
        h('button', {
          class: 'btn primary', type: 'button', onclick: async e => {
            e.currentTarget.disabled = true;
            try {
              const days = Number(range.value);
              await post(`/accounts/${account.id}/import`, { folder_ids: boxes.filter(b => b.c.checked).map(b => b.f.id), since: days ? Math.floor(Date.now() / 1000) - days * 86400 : null });
              stepProgress(account);
            } catch (e2) { fail(e2); e.currentTarget.disabled = false; }
          },
        }, 'İçe aktarmayı başlat')));
  }

  // ---- 3. adım: ilerleme
  function stepProgress(account) {
    const bar = h('i', {}), text = h('p', { style: 'margin:0' }, 'Başlatılıyor…'), sub = h('p', { class: 'muted', style: 'margin:0' });
    const done = h('button', { class: 'btn', type: 'button', onclick: () => m.close() }, 'Arka planda sürdür');
    body.replaceChildren(text, h('div', { class: 'progress' }, bar), sub, h('div', { style: 'display:flex;justify-content:flex-end' }, done));
    const tick = async () => {
      let j;
      try { j = (await get('/jobs')).jobs[account.id]; } catch { return; }
      if (!j) return;
      if (j.state === 'running') {
        bar.style.width = (j.total ? Math.round(j.done / j.total * 100) : 3) + '%';
        text.textContent = j.total ? `%${Math.floor(j.done * 100 / j.total)} — ${j.done} / ${j.total} ileti indirildi` : 'Klasörler taranıyor…';
        sub.textContent = j.folder ? `Klasör: ${j.folder}` : '';
        return;
      }
      clearInterval(timer);
      if (j.state === 'error') { text.textContent = jobError(j.error); text.className = 'msg err'; sub.textContent = `${j.done || 0} ileti indirildi. Eşitle düğmesiyle kaldığı yerden sürdürebilirsiniz.`; }
      else { bar.style.width = '100%'; text.textContent = `Tamamlandı: ${j.added ?? 0} ileti indirildi.`; sub.textContent = 'Yeni iletiler bundan sonra kendiliğinden eşitlenir.'; }
      done.textContent = 'Kapat'; done.classList.add('primary');
      ctx.changed(true);
    };
    timer = setInterval(tick, 1000);
    tick();
  }

  if (existing) get(`/accounts/${existing.id}/folders`).then(r => stepFolders(existing, r.folders)).catch(fail);
  else stepAccount();
}

export function accountSettings(ctx, acc) {
  const name = h('input', { value: acc.name, maxLength: 100 });
  const signature = h('textarea', { rows: 5, value: acc.signature, placeholder: 'Örn.\nAd Soyad\nUnvan — Şirket' });
  const password = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'Değiştirmek istemiyorsanız boş bırakın' });
  modal({
    title: acc.email,
    body: [h('label', {}, 'Görünen ad', name), h('label', {}, 'İmza (yeni iletilerin sonuna eklenir)', signature), h('label', {}, 'Yeni parola / uygulama şifresi', password),
      h('p', { class: 'muted', style: 'margin:0;font-size:12px' }, `Gelen: ${acc.imap_host}:${acc.imap_port} — Giden: ${acc.smtp_host}:${acc.smtp_port}`)],
    buttons: [
      {
        label: 'Hesabı kaldır', cls: 'danger', fn: async close => {
          if (!await confirmBox('Hesabı kaldır', `${acc.email} ve indirilen tüm iletileri Mail Masters'tan silinsin mi? Posta sunucunuzdaki iletilere dokunulmaz.`, 'Kaldır', true)) return;
          await del('/accounts/' + acc.id); close(); toast('Hesap kaldırıldı'); ctx.changed(true);
        },
      },
      {
        label: 'Kaydet', cls: 'primary', fn: async close => {
          await patch('/accounts/' + acc.id, { name: name.value.trim(), signature: signature.value, ...(password.value ? { password: password.value } : {}) });
          close(); toast('Hesap ayarları kaydedildi', 'ok'); ctx.changed(true);
        },
      },
    ],
  });
}

export function contactDialog(ctx, c = {}) {
  const name = h('input', { value: c.name || '', maxLength: 120, required: true });
  const emails = h('textarea', { rows: 3, value: (c.emails || []).map(e => e.email || e).join('\n'), placeholder: 'Her satıra bir e-posta adresi' });
  const note = h('textarea', { rows: 2, value: c.note || '' });
  modal({
    title: c.id ? 'Kişiyi düzenle' : 'Yeni kişi',
    body: [h('label', {}, 'Ad', name), h('label', {}, 'E-posta adresleri', emails), h('label', {}, 'Not', note),
      h('p', { class: 'muted', style: 'margin:0;font-size:12px' }, 'Bu adreslerden gelen ve bu adreslere giden tüm iletiler kişinin altında toplanır.')],
    buttons: [{
      label: 'Kaydet', cls: 'primary', fn: async close => {
        const body = { name: name.value.trim(), note: note.value, emails: emails.value.split(/[\s,;]+/).filter(Boolean) };
        if (c.id) await patch('/contacts/' + c.id, body); else await post('/contacts', { ...body, folder_id: c.folder_id ?? null });
        close(); toast('Kişi kaydedildi', 'ok'); ctx.changed(true);
      },
    }],
  });
}

const REMIND = [['', 'Uyarı yok'], ['0', 'Zamanında'], ['600', '10 dakika önce'], ['3600', '1 saat önce'], ['86400', '1 gün önce']];

export function eventDialog(ctx, ev = {}) {
  const now = Math.floor(Date.now() / 1000);
  const start0 = ev.start ?? Math.ceil(now / 3600) * 3600;
  const title = h('input', { value: ev.title || '', maxLength: 200 });
  const start = h('input', { type: 'datetime-local', value: toLocalInput(start0) });
  const end = h('input', { type: 'datetime-local', value: toLocalInput(ev.end ?? start0 + 3600) });
  const allDay = h('input', { type: 'checkbox', checked: !!ev.all_day });
  const lead = ev.remind_at != null ? String(Math.max(0, start0 - ev.remind_at)) : (ev.id && !ev.auto ? '' : '600');
  const remind = sel(REMIND.some(r => r[0] === lead) ? REMIND : [...REMIND, [lead, 'Özel']], lead);
  const note = h('textarea', { rows: 3, value: ev.note || '' });
  start.addEventListener('change', () => { if (fromLocalInput(end.value) <= fromLocalInput(start.value)) end.value = toLocalInput(fromLocalInput(start.value) + 3600); });
  modal({
    title: ev.id ? 'Etkinliği düzenle' : 'Takvime ekle',
    body: [h('label', {}, 'Başlık', title), h('div', { class: 'row2' }, h('label', {}, 'Başlangıç', start), h('label', {}, 'Bitiş', end)),
      h('label', { class: 'check' }, allDay, 'Tüm gün'), h('label', {}, 'Uyarı', remind), h('label', {}, 'Not', note),
      ev.auto ? h('p', { class: 'muted auto-hint' }, 'Bu etkinlik iletiden kendiliğinden bulundu. Kaydederseniz onaylanmış olur; yanlışsa silin.') : null,
      ev.message_id ? h('button', { class: 'btn small', type: 'button', onclick: () => ctx.openMessage(ev.message_id) }, 'Bağlı iletiyi aç') : null],
    buttons: [
      ev.id && { label: 'Sil', cls: 'danger', fn: async close => { await del('/events/' + ev.id); close(); ctx.changed(true); } },
      {
        label: 'Kaydet', cls: 'primary', fn: async close => {
          const s = fromLocalInput(start.value), e = Math.max(s, fromLocalInput(end.value));
          if (!title.value.trim() || !Number.isFinite(s)) { toast('Başlık ve başlangıç zamanı gerekli', 'err'); return; }
          const body = { title: title.value.trim(), start: s, end: e, all_day: allDay.checked, note: note.value, remind_at: remind.value === '' ? null : s - Number(remind.value) };
          if (ev.id) await patch('/events/' + ev.id, body); else await post('/events', { ...body, message_id: ev.message_id ?? null });
          if (remind.value !== '' && 'Notification' in window && Notification.permission === 'default') Notification.requestPermission().catch(() => {});
          close(); toast('Takvime kaydedildi', 'ok'); ctx.changed(true);
        },
      },
    ].filter(Boolean),
  });
}
