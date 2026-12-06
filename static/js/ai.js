// AI: tüm iletiler hakkında soru sorulur; Claude iletilerde arar, okur ve kaynak göstererek yanıtlar.
import { api, get } from './api.js';
import { btn, confirmBox, fail, fmtDate, h, icon, iconBtn, modal, store, toast } from './ui.js';

const $ = sel => document.querySelector(sel);
const SAMPLES = [
  'Bu hafta yanıt bekleyen önemli iletiler hangileri?',
  'Son üç ayda gelen faturaları tutarlarıyla listele',
  'En son kargo bildirimim ne durumda?',
  'Geçen ay kimlerle en çok yazıştım?',
];
const newId = () => (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2));

/** Yanıt metnini güvenle çizer: yalnız metin düğümleri, **kalın** ve [#id] kaynak bağlantıları. */
function renderAnswer(el, text, sources, ctx) {
  const byId = new Map((sources || []).map((s, n) => [s.id, { ...s, n: n + 1 }]));
  el.replaceChildren(...text.split(/(\[#\d+\]|\*\*[^*\n]+\*\*)/).map(part => {
    const cite = /^\[#(\d+)\]$/.exec(part);
    if (cite) {
      const s = byId.get(Number(cite[1]));
      return s ? h('button', { type: 'button', class: 'cite', title: `${s.subject || '(konu yok)'} — ${s.from}`, onclick: () => ctx.openMessage(s.id) }, String(s.n)) : '';
    }
    return /^\*\*[^*\n]+\*\*$/.test(part) ? h('b', {}, part.slice(2, -2)) : part;
  }));
}

export function aiView(ctx) {
  const tree = $('#tree'), content = $('#content');
  let st = null, conv = newId(), busy = false, stopper = null;
  const log = h('div', { class: 'ai-log' });
  const input = h('textarea', { rows: 1, placeholder: 'İletileriniz hakkında bir şey sorun…', 'aria-label': 'Soru' });
  const sendBtn = iconBtn('send', 'Gönder', () => submit());
  input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } });
  input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 160) + 'px'; });

  function welcome() {
    log.replaceChildren(h('div', { class: 'ai-welcome' }, icon('spark'), h('h2', {}, 'İletilerinize sorun'),
      h('p', {}, 'Tüm hesaplarınızdaki iletilerde arar, ilgili olanları okur ve yanıtı kaynaklarıyla verir.'),
      h('div', { class: 'ai-samples' }, SAMPLES.map(q => h('button', { type: 'button', class: 'chip', onclick: () => submit(q) }, q)))));
  }

  function newChat() {
    stopper?.abort();
    api('DELETE', '/ai/conv/' + encodeURIComponent(conv)).catch(() => {});
    conv = newId();
    welcome();
    input.focus();
  }

  async function submit(text) {
    const q = (text ?? input.value).trim();
    if (!q || busy) return;
    if (log.querySelector('.ai-welcome')) log.replaceChildren();
    input.value = ''; input.style.height = 'auto';
    const body = h('div', { class: 'body' }), status = h('div', { class: 'ai-status' }, h('span', { class: 'spin' }), h('span', {}, 'Düşünüyor…'));
    const msg = h('div', { class: 'ai-msg bot' }, body, status);
    log.append(h('div', { class: 'ai-msg me' }, q), msg);
    msg.scrollIntoView({ block: 'end' });
    busy = true; sendBtn.disabled = true;
    stopper = new AbortController();
    let answer = '';
    const stick = () => { if (log.scrollHeight - log.scrollTop - log.clientHeight < 140) log.scrollTop = log.scrollHeight; };
    const onLine = ev => {
      if (ev.type === 'text') { answer += ev.delta; body.textContent = answer; status.lastChild.textContent = 'Yazıyor…'; }
      else if (ev.type === 'status') status.lastChild.textContent = ev.text + '…';
      else if (ev.type === 'error') { status.remove(); msg.append(h('div', { class: 'ai-err' }, ev.message)); }
      else if (ev.type === 'done') {
        status.remove();
        renderAnswer(body, answer.trim(), ev.sources, ctx);
        if (ev.sources.length) {
          msg.append(h('div', { class: 'ai-sources' }, ev.sources.map((s, n) => h('button', { type: 'button', class: 'src', onclick: () => ctx.openMessage(s.id) },
            h('span', { class: 'cite' }, String(n + 1)), h('span', { class: 't' }, s.subject || '(konu yok)'), h('span', { class: 'muted' }, `${s.from} · ${fmtDate(s.date)}`)))));
        }
        if (ev.full) msg.append(h('div', { class: 'ai-note' }, 'Bu sohbet uzadı; sonraki soru için yeni sohbet başlatın.'));
      }
      stick();
    };
    try {
      const res = await fetch('/api/ai/ask', {
        method: 'POST', credentials: 'same-origin', signal: stopper.signal, headers: { 'X-MM': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: q, conv, tz: -new Date().getTimezoneOffset() }),
      });
      if (!res.ok) { let d = null; try { d = await res.json(); } catch { /* gövdesiz */ } throw new Error(d?.message || 'İstek başarısız oldu'); }
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const lines = buf.split('\n'); buf = lines.pop();
        for (const l of lines) if (l.trim()) onLine(JSON.parse(l));
      }
      if (status.isConnected) { status.remove(); if (!answer) msg.append(h('div', { class: 'ai-err' }, 'Yanıt yarıda kesildi. Yeniden deneyin.')); }
    } catch (e) {
      status.remove();
      if (e.name !== 'AbortError') msg.append(h('div', { class: 'ai-err' }, e.message || 'Sunucuya ulaşılamadı'));
    } finally { busy = false; sendBtn.disabled = false; stopper = null; }
  }

  // ---- kurulum ve ayarlar
  const NOTICE = 'Soru sorduğunuzda sorunuz ve yanıt için bulunan iletilerin metni Anthropic\'in Claude hizmetine gönderilir. '
    + 'AI iletilerinizi yalnız okur; gönderme, silme ya da taşıma yapamaz. İstediğiniz an kapatabilirsiniz.';

  function setup() {
    const key = h('input', { type: 'password', placeholder: 'sk-ant-…', autocomplete: 'off', spellcheck: false });
    const go = btn('AI\'yı aç', async () => {
      try {
        st = await api('PUT', '/ai', st.key ? { enabled: true } : { key: key.value.trim(), enabled: true });
        if (!st.key) { st = await api('PUT', '/ai', { enabled: false }); toast('Önce bir API anahtarı girin', 'err'); return; }
        mountChat();
      } catch (e) { fail(e); }
    }, 'primary', 'spark');
    content.replaceChildren(h('div', { class: 'page' }, h('div', { class: 'ai-setup' }, h('div', { class: 'card' },
      h('h2', {}, icon('spark'), ' AI — iletilerinize sorun'),
      h('p', {}, 'Claude tüm iletilerinizde sizin yerinize arar ve sorunuzu kaynak göstererek yanıtlar: "geçen ayki elektrik faturası ne kadardı", "Ayşe sözleşme için ne demişti" gibi.'),
      h('p', { class: 'muted' }, NOTICE),
      st.key ? null : h('label', {}, 'Anthropic API anahtarı', key,
        h('span', { class: 'muted', style: 'font-size:12px' }, 'Anahtar platform.claude.com üzerinden alınır, şifrelenerek saklanır ve kullanım ücreti kendi Anthropic hesabınıza yansır.')),
      go))));
    ctx.pane('list');
  }

  function settings() {
    const key = h('input', { type: 'password', placeholder: st.key === 'own' ? 'Kayıtlı anahtarı değiştirmek için yenisini yazın' : 'sk-ant-…', autocomplete: 'off', spellcheck: false });
    const m = modal({
      title: 'AI ayarları',
      body: [h('p', { class: 'muted' }, NOTICE),
        h('p', {}, st.key === 'own' ? 'Kendi Anthropic API anahtarınız kullanılıyor.' : 'Mail Masters\'ın ortak anahtarı kullanılıyor. İsterseniz kendi anahtarınızı girebilirsiniz.'),
        h('label', {}, 'Anthropic API anahtarı', key), h('p', { class: 'muted', style: 'font-size:12px' }, `Model: ${st.model}`)],
      buttons: [
        { label: 'AI\'yı kapat', cls: 'danger', fn: async close => {
          if (!await confirmBox('AI\'yı kapat', 'AI kapatılsın ve kayıtlı anahtarınız silinsin mi?', 'Kapat', true)) return;
          st = await api('PUT', '/ai', { enabled: false, key: '' }); close(); setup(); drawTree();
        } },
        { label: 'Kaydet', cls: 'primary', fn: async close => { if (key.value.trim()) { st = await api('PUT', '/ai', { key: key.value.trim() }); toast('Anahtar kaydedildi', 'ok'); } close(); } },
      ],
    });
    return m;
  }

  function drawTree() {
    tree.replaceChildren(h('div', { class: 'tree-head' }, h('h2', {}, 'AI')),
      st?.enabled && st.key
        ? h('div', { class: 'tree-empty' }, btn('Yeni sohbet', () => { ctx.pane('list'); newChat(); }, 'primary', 'plus'), btn('AI ayarları', settings, '', 'pen'),
          h('span', {}, 'Sohbetler kaydedilmez; sayfayı kapatınca silinir.'))
        : h('div', { class: 'tree-empty' }, 'AI kapalı. Açmak için sağdaki adımı tamamlayın.'));
  }

  function mountChat() {
    content.replaceChildren(h('div', { class: 'page ai' },
      h('div', { class: 'page-head' }, iconBtn('menu', 'AI', () => ctx.pane('tree'), 'only-narrow'), h('h2', {}, 'AI'), btn('Yeni sohbet', newChat, 'small', 'plus'), iconBtn('pen', 'AI ayarları', settings)),
      log, h('div', { class: 'ai-input' }, input, sendBtn)));
    if (!log.childElementCount) welcome();
    drawTree();
    ctx.pane('list');
    input.focus();
  }

  return {
    async mount(args = {}) {
      st = await get('/ai');
      drawTree();
      if (st.enabled && st.key) { mountChat(); if (args.q) submit(args.q); } else setup();
    },
    refreshTree: async () => {},
  };
}
