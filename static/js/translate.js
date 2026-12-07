// Çeviri: ileti okuyucusu ve dosya ön izlemesi aynı görünümü kullanır. Çeviri sunucuda Claude ile yapılır (app/translate.py).
import { post } from './api.js';
import { btn, confirmBox, h, icon, store } from './ui.js';

export const LANGS = [['tr', 'Türkçe'], ['en', 'İngilizce'], ['de', 'Almanca'], ['fr', 'Fransızca'], ['es', 'İspanyolca'], ['it', 'İtalyanca'],
  ['ar', 'Arapça'], ['ru', 'Rusça'], ['zh', 'Çince'], ['ja', 'Japonca']];
const SOURCE = { Turkish: 'Türkçe', English: 'İngilizce', German: 'Almanca', French: 'Fransızca', Spanish: 'İspanyolca', Italian: 'İtalyanca', Arabic: 'Arapça',
  Russian: 'Rusça', Chinese: 'Çince', Japanese: 'Japonca', Dutch: 'Felemenkçe', Portuguese: 'Portekizce', Greek: 'Yunanca', Polish: 'Lehçe' };

/** İlk kullanımda dışarı ne gittiğini söyler; kullanıcı onaylamazsa çeviri yapılmaz. */
async function allowed() {
  if (store.get('tr.ok', false)) return true;
  const ok = await confirmBox('Çeviri', 'Çeviri yapay zekâ (Claude) ile yapılır: çevirdiğiniz iletinin ya da dosyanın içeriği Anthropic\'e gönderilir. Başka ileti ya da adres gönderilmez; çeviri hesabınızda saklanır.', 'Çevir');
  if (ok) store.set('tr.ok', true);
  return ok;
}

/**
 * Çeviriyi host içine çizer. what: {message_id} ya da {attachment_id}; onOriginal: özgün içeriğe dönüş.
 * Dönen değer: çeviri başladıysa true (kullanıcı vazgeçtiyse false).
 */
export async function showTranslation(host, what, onOriginal) {
  if (!await allowed()) return false;
  const sel = h('select', { title: 'Hedef dil', 'aria-label': 'Hedef dil', onchange: () => { store.set('tr.lang', sel.value); load(); } },
    LANGS.map(([k, label]) => h('option', { value: k }, label)));
  sel.value = store.get('tr.lang', 'tr');
  const info = h('span', { class: 'muted grow' }), body = h('div', { class: 'tr-body' });
  const again = btn('Yeniden çevir', () => load(true), 'small', 'refresh');
  const view = h('div', { class: 'tr-view' }, h('div', { class: 'banner tr-bar' }, icon('translate'), sel, info, again, btn('Özgün', onOriginal, 'small')), body);
  let turn = 0;
  async function load(force = false) {
    const mine = ++turn;
    info.textContent = ''; again.hidden = true;
    body.replaceChildren(h('div', { class: 'empty' }, h('span', { class: 'spin' }), 'Çevriliyor…'));
    try {
      const r = await post('/translate', { ...what, lang: sel.value, again: force });
      if (mine !== turn || !view.isConnected) return;
      info.textContent = [r.source ? `${SOURCE[r.source] || r.source} dilinden çevrildi` : 'Çevrildi', r.truncated ? 'metnin yalnız başı' : '', r.cached ? 'kayıtlı çeviri' : ''].filter(Boolean).join(' · ');
      again.hidden = false;
      body.replaceChildren(...(r.subject ? [h('h2', {}, r.subject)] : []), h('pre', { dir: 'auto' }, r.text));
    } catch (e) {
      if (mine !== turn || !view.isConnected) return;
      body.replaceChildren(h('div', { class: 'empty' }, icon('translate'), e.message || 'Çeviri yapılamadı'));
    }
  }
  host.replaceChildren(view);
  load();
  return true;
}
