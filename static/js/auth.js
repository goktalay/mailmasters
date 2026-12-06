// Giriş: mastertool.download hesap servisi (uygulama kodu mm).
//   prelogin {email} → {kdf} → auth_hash = b64(PBKDF2(PBKDF2(parola, salt, iter), parola, 1))  (parola sunucuya gitmez)
//   login → {token}; belirteç kendi sunucumuza verilir (POST /api/session), o da HttpOnly oturum çerezi kurar.
import { post } from './api.js';
import { $ } from './ui.js';

const utf8 = s => new TextEncoder().encode(s);
const b64enc = bytes => btoa(String.fromCharCode(...bytes));
function b64dec(s) {
  const bin = atob(s.replace(/-/g, '+').replace(/_/g, '/'));
  const o = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) o[i] = bin.charCodeAt(i);
  return o;
}
async function pbkdf2(keyBytes, saltBytes, iterations) {
  const key = await crypto.subtle.importKey('raw', keyBytes, 'PBKDF2', false, ['deriveBits']);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: saltBytes, iterations }, key, 256));
}
async function authHash(password, kdf) {
  const master = await pbkdf2(utf8(password), b64dec(kdf.salt), kdf.iter);
  return b64enc(await pbkdf2(master, utf8(password), 1));
}

const ERRORS = {
  bad_credentials: 'E-posta ya da parola hatalı', unverified: 'E-posta adresiniz henüz doğrulanmamış', suspended: 'Hesabınız askıya alınmış',
  rate_limited: 'Çok fazla deneme yapıldı, biraz sonra yeniden deneyin', exists: 'Bu e-posta ile bir hesap zaten var', email_taken: 'Bu e-posta ile bir hesap zaten var',
  network: 'Hesap servisine ulaşılamadı', bad_token: 'Oturum doğrulanamadı', mt_unreachable: 'Hesap servisine ulaşılamadı',
};

export function initLogin(meta, onLogin) {
  const root = $('#login'), msg = $('#login-msg');
  const views = [...root.querySelectorAll('[data-view]')];
  let lastEmail = '';
  const url = path => `${meta.mt_url}/api/${meta.mt_app}${path}`;
  const say = (kind, text) => { msg.hidden = !text; msg.className = 'msg ' + kind; msg.textContent = text || ''; };
  const show = view => { views.forEach(v => { v.hidden = v.dataset.view !== view; }); say('', ''); };
  const busy = (form, on) => form.querySelectorAll('button, input').forEach(el => { el.disabled = on; });
  const errText = e => ERRORS[e.code] || e.message || 'Bir şeyler ters gitti';

  async function mt(path, body, headers = {}) {
    let res;
    try {
      res = await fetch(url(path), { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-SSHM': '1', ...headers }, body: JSON.stringify(body), credentials: 'omit' });
    } catch { throw { code: 'network' }; }
    let data = null;
    try { data = await res.json(); } catch { /* gövdesiz */ }
    if (!res.ok) throw { code: data?.code || (res.status === 429 ? 'rate_limited' : 'generic'), message: data?.message };
    return data || {};
  }

  root.addEventListener('click', e => {
    const a = e.target.closest('[data-go]');
    if (a) { e.preventDefault(); show(a.dataset.go); }
  });

  $('#f-login').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, email = f.email.value.trim().toLowerCase();
    busy(f, true); say('', '');
    try {
      const pre = await mt('/auth/prelogin', { email });
      const data = await mt('/auth/login', { email, auth_hash: await authHash(f.password.value, pre.kdf), device: 'Mail Masters Web', app_version: 'web-' + meta.version });
      await post('/session', { token: data.token });
      try { await mt('/auth/logout', {}, { Authorization: `Bearer ${data.token}` }); } catch { /* belirteç artık gerekmiyor */ }
      f.reset();
      onLogin();
    } catch (err) {
      if (err.code === 'unverified') { lastEmail = email; show('verify'); $('#verify-text').textContent = `${email} adresine gönderilen bağlantıyla hesabınızı doğrulayın.`; }
      else say('err', errText(err));
    } finally { busy(f, false); }
  });

  $('#f-register').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, email = f.email.value.trim().toLowerCase();
    if (f.password.value !== f.password2.value) return say('err', 'Parolalar aynı değil');
    busy(f, true); say('', '');
    try {
      const pre = await mt('/auth/prelogin', { email });
      await mt('/auth/register', { email, name: f.name.value.trim(), auth_hash: await authHash(f.password.value, pre.kdf), brand: meta.mt_app });
      lastEmail = email; show('verify');
      $('#verify-text').textContent = `${email} adresine bir doğrulama bağlantısı gönderdik. Bağlantıya tıkladıktan sonra giriş yapabilirsiniz.`;
    } catch (err) { say('err', errText(err)); } finally { busy(f, false); }
  });

  $('#f-forgot').addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target;
    busy(f, true); say('', '');
    try { await mt('/auth/forgot', { email: f.email.value.trim().toLowerCase(), brand: meta.mt_app }); say('ok', 'Adres kayıtlıysa sıfırlama bağlantısı gönderildi.'); }
    catch (err) { say('err', errText(err)); } finally { busy(f, false); }
  });

  $('#resend').addEventListener('click', async () => {
    try { await mt('/auth/resend-verify', { email: lastEmail, brand: meta.mt_app }); say('ok', 'Doğrulama e-postası yeniden gönderildi.'); }
    catch (err) { say('err', errText(err)); }
  });

  const dev = $('#f-dev');
  dev.hidden = !meta.dev_login;
  dev.addEventListener('submit', async e => {
    e.preventDefault();
    try { await post('/session/dev', { email: dev.email.value.trim() }); onLogin(); } catch (err) { say('err', errText(err)); }
  });

  return { show: () => { show('login'); root.hidden = false; } };
}
