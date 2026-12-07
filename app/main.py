"""Mail Masters web sunucusu: oturum, statik dosyalar ve güvenlik başlıkları. API uçları app/api.py içinde."""
import hashlib
import logging
import secrets
import time
from urllib.parse import urlsplit
from contextlib import asynccontextmanager

import httpx
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import ai, api, config, status, sync
from . import db as dbm
from .errors import Err

COOKIE = config.COOKIE
# harita karoları: tarayıcı yalnız görüntüleri ister (ör. https://tile.openstreetmap.org); {s} alt alan adı kalıbı *. olarak izinlenir
_tiles = urlsplit(config.MAP_TILES.replace('{s}.', '*.'))
TILES_ORIGIN = f'{_tiles.scheme}://{_tiles.netloc}' if _tiles.scheme == 'https' and _tiles.netloc else ''
CSP = (f"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: {TILES_ORIGIN}; "
       f"connect-src 'self' blob: {config.MT_URL}; frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
# 3B çekirdeği (static/js/occt-worker.js, Web Worker): OpenCascade bağlayıcısı kod üretir; izin yalnız bu betiğin politikasındadır
CSP_OCCT = "default-src 'none'; script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
HEADERS = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin',
           'Permissions-Policy': 'geolocation=(), camera=(), microphone=()'}


@asynccontextmanager
async def lifespan(app):
    sync.start_periodic()
    yield
    sync.stop()


app = FastAPI(title='Mail Masters', version=config.VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.exception_handler(Err)
async def _err(request: Request, e: Err):
    return JSONResponse({'code': e.code, 'message': e.message}, status_code=e.status)


@app.exception_handler(Exception)
async def _crash(request: Request, e: Exception):
    logging.getLogger('mailmasters').exception('beklenmeyen hata: %s %s', request.method, request.url.path)
    import sqlite3
    if isinstance(e, sqlite3.OperationalError) and 'locked' in str(e):          # arka plandaki tarama / eşitleme yazarken: geçici
        return JSONResponse({'code': 'busy', 'message': 'Veritabanı şu an meşgul (arka planda tarama sürüyor). Birkaç saniye sonra yeniden deneyin.'}, status_code=503)
    detail = f'{type(e).__name__}: {str(e)[:120]}' if isinstance(e, sqlite3.Error) else type(e).__name__          # SQLite iletisi veri içermez; tanı için gösterilir
    return JSONResponse({'code': 'server_error', 'message': f'Beklenmeyen sunucu hatası ({detail}). Lütfen yeniden deneyin.'}, status_code=500)


@app.middleware('http')
async def _guard(request: Request, call_next):
    path = request.url.path
    if path.startswith('/api/') and request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('x-mm') != '1':
        return JSONResponse({'code': 'forbidden', 'message': 'İstek reddedildi'}, status_code=403)
    t0 = time.perf_counter()
    resp = await call_next(request)
    if path.startswith('/api/'):
        status.count_request(time.perf_counter() - t0)
    for k, v in HEADERS.items():
        resp.headers.setdefault(k, v)
    resp.headers.setdefault('Content-Security-Policy', CSP_OCCT if path == '/static/js/occt-worker.js' else CSP)
    if path.startswith('/api/'):
        resp.headers.setdefault('Cache-Control', 'no-store')
    elif path.startswith('/static/'):
        resp.headers.setdefault('Cache-Control', 'no-cache')
    return resp


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _open_session(mt_user_id, email, name):
    con = dbm.central()
    try:
        now = dbm.now()
        con.execute('INSERT INTO users(mt_user_id,email,name,created,last_seen) VALUES(?,?,?,?,?) '
                    'ON CONFLICT(mt_user_id) DO UPDATE SET email=excluded.email, name=excluded.name, last_seen=excluded.last_seen',
                    (str(mt_user_id), email, name or '', now, now))
        user = con.execute('SELECT * FROM users WHERE mt_user_id=?', (str(mt_user_id),)).fetchone()
        token = secrets.token_urlsafe(32)
        con.execute('DELETE FROM sessions WHERE expires<?', (now,))
        con.execute('INSERT INTO sessions(token_hash,user_id,expires,created) VALUES(?,?,?,?)',
                    (_hash(token), user['id'], now + config.SESSION_DAYS * 86400, now))
        con.commit()
    finally:
        con.close()
    resp = JSONResponse({'user': {'email': user['email'], 'name': user['name']}})
    resp.set_cookie(COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True, secure=config.COOKIE_SECURE, samesite='lax', path='/')
    return resp


@app.get('/api/meta')
def meta():
    return {'version': config.VERSION, 'mt_url': config.MT_URL, 'mt_app': config.MT_APP, 'dev_login': config.DEV_LOGIN}


@app.post('/api/session')
def session_open(body: dict = Body(...)):
    """Tarayıcının mastertool.download'dan aldığı belirteci doğrular ve kendi oturum çerezimizi verir."""
    token = str(body.get('token') or '')
    if not (16 <= len(token) <= 200):
        raise Err(401, 'bad_token', 'Oturum doğrulanamadı')
    try:
        r = httpx.get(f'{config.MT_INTERNAL}/api/{config.MT_APP}/me', headers={'Authorization': f'Bearer {token}'}, timeout=10)
    except httpx.HTTPError:
        raise Err(502, 'mt_unreachable', 'Hesap servisine ulaşılamadı')
    if r.status_code != 200:
        raise Err(401, 'bad_token', 'Oturum doğrulanamadı')
    data = r.json()
    u = data.get('user') or data
    if not u.get('id') or not u.get('email'):
        raise Err(401, 'bad_token', 'Oturum doğrulanamadı')
    if not u.get('verified', True):
        raise Err(403, 'unverified', 'E-posta adresiniz doğrulanmamış')
    return _open_session(u['id'], u['email'], u.get('name', ''))


@app.post('/api/session/dev')
def session_dev(body: dict = Body(...)):
    if not config.DEV_LOGIN:
        raise Err(404, 'not_found', 'Bulunamadı')
    email = str(body.get('email') or '').strip().lower()
    if '@' not in email:
        raise Err(422, 'invalid', 'E-posta geçersiz')
    return _open_session('dev:' + email, email, email.split('@')[0])


@app.delete('/api/session')
def session_close(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        con = dbm.central()
        con.execute('DELETE FROM sessions WHERE token_hash=?', (_hash(token),))
        con.commit()
        con.close()
    resp = JSONResponse({'ok': True})
    resp.delete_cookie(COOKIE, path='/')
    return resp


app.include_router(api.router)
app.include_router(ai.router)


@app.api_route('/api/{rest:path}', methods=['GET', 'POST', 'PATCH', 'PUT', 'DELETE'])
def api_404(rest: str):
    raise Err(404, 'not_found', 'Bulunamadı')


app.mount('/static', StaticFiles(directory=config.STATIC_DIR), name='static')


@app.get('/')
def index():
    return FileResponse(config.STATIC_DIR / 'index.html', headers={'Cache-Control': 'no-cache'})


@app.get('/favicon.ico')
def favicon():
    return FileResponse(config.STATIC_DIR / 'img' / 'icon.svg', media_type='image/svg+xml')


@app.get('/robots.txt')
def robots():
    return Response('User-agent: *\nDisallow: /api/\n', media_type='text/plain')
