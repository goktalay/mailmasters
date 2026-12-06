// Sunucu istekleri. Oturum çerezle taşınır; yazma isteklerinde X-MM başlığı zorunludur.
export class ApiError extends Error {
  constructor(code, message, status) { super(message); this.code = code; this.status = status; }
}

let onExpired = () => {};
export const setExpiredHandler = fn => { onExpired = fn; };

export async function api(method, path, body, params) {
  let url = '/api' + path;
  if (params) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v != null && v !== '' && v !== false) q.set(k, v === true ? '1' : v);
    if ([...q].length) url += '?' + q;
  }
  const opt = { method, headers: { 'X-MM': '1' }, credentials: 'same-origin' };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  let res;
  try { res = await fetch(url, opt); } catch { throw new ApiError('network', 'Sunucuya ulaşılamadı', 0); }
  let data = null;
  try { data = await res.json(); } catch { /* gövdesiz */ }
  if (!res.ok) {
    if (res.status === 401 && path !== '/me' && !path.startsWith('/session')) onExpired();
    throw new ApiError(data?.code || 'generic', data?.message || 'İstek başarısız oldu', res.status);
  }
  return data || {};
}

export const get = (path, params) => api('GET', path, undefined, params);
export const post = (path, body) => api('POST', path, body ?? {});
export const patch = (path, body) => api('PATCH', path, body);
export const del = path => api('DELETE', path);
