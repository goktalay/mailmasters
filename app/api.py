"""Oturum açmış kullanıcının API uçları: hesaplar, iletiler, klasörler, kişiler, dosyalar, takvim, arama, gönderim."""
import base64
import codecs
import hashlib
import html
import json
import mimetypes
import re
import secrets
from email.utils import getaddresses
from urllib.parse import quote as urlquote

from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response

from . import agenda, aijson, config, geo, links, preview, projects, providers, security, shopping, smtpc, status, store, sync, threads, translate
from . import db as dbm
from .errors import Err
from .imapc import Imap, ImapError

router = APIRouter(prefix='/api')

MAIL_ERRORS = {
    'auth_failed': 'Kullanıcı adı ya da parola kabul edilmedi',
    'connect_failed': 'Sunucuya bağlanılamadı',
    'dns_failed': 'Sunucu adresi bulunamadı',
    'bad_host': 'Sunucu adresi geçersiz',
    'bad_port': 'Bu port posta için kullanılamaz',
    'private_host': 'Bu sunucu adresine bağlanılamaz',
    'imap_failed': 'Posta sunucusu isteği reddetti',
    'send_failed': 'İleti gönderilemedi',
    'recipients_refused': 'Alıcı adresleri sunucu tarafından reddedildi',
}
SKIP_ROLES = {'all', 'junk', 'trash', 'drafts', 'flagged', 'important'}
KINDS = {'mail', 'file', 'contact'}
INLINE_IMAGES = {'image/png', 'image/jpeg', 'image/gif', 'image/webp'}
# Ön izleme: tarayıcının kendi gösterebildiği türler. Uzantıdan da tanınır, çünkü ekler çoğu kez application/octet-stream gelir.
PREVIEW_EXT = {
    'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp', 'pdf': 'application/pdf',
    'svg': 'image/svg+xml', 'bmp': 'image/bmp', 'ico': 'image/x-icon', 'avif': 'image/avif',      # SVG yalnız <img> içinde gösterilir: betik çalışmaz
    'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'ogg': 'audio/ogg', 'm4a': 'audio/mp4', 'mp4': 'video/mp4', 'webm': 'video/webm'}
PREVIEW_MIMES = set(PREVIEW_EXT.values())
TEXT_EXT = {'txt', 'csv', 'tsv', 'log', 'md', 'json', 'xml', 'html', 'htm', 'svg', 'css', 'js', 'ini', 'yml', 'yaml', 'ics', 'vcf', 'eml', 'sql', 'py', 'sh'}
TEXT_PREVIEW_MAX = 256 * 1024


def _ext(filename):
    return (filename or '').rsplit('.', 1)[-1].lower() if '.' in (filename or '') else ''


def _preview_mime(filename, mime):
    """Satır içinde gösterilebilecek tür ya da None. İçerik imzası tutmayan PDF gösterilmez."""
    return mime if mime in PREVIEW_MIMES else PREVIEW_EXT.get(_ext(filename))
_CID = re.compile(r'cid:([^"\'\s>)]+)', re.I)
_REMOTE = re.compile(r'<img\b[^>]*\bsrc\s*=\s*["\']?\s*https?:', re.I)
_BODY_TOKEN = re.compile(r'[A-Za-z0-9_-]{16,48}')
# İleti çerçevesindeki tek betik: bağlantı tıklamasını ve birkaç kısayol tuşunu üst pencereye bildirir. İletinin içeriğine dokunmaz.
BODY_SCRIPT = """(function(){var T='__T__',P=window.parent,C=Element.prototype.closest,G=Element.prototype.getAttribute;
function send(m){m.mm=T;try{P.postMessage(m,'*')}catch(e){}}
window.addEventListener('click',function(e){if(e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey)return;
var t=e.target;if(!t||t.nodeType!==1)return;var a=C.call(t,'a[href],area[href]');if(!a)return;
var raw=String(G.call(a,'href')||'');if(raw.charAt(0)==='#')return;var u=String(a.href||'');
if(!/^(https?:|mailto:)/i.test(u))return;e.preventDefault();send({link:u})},true);
var K={Delete:1,Escape:1,j:1,k:1,r:1,a:1,f:1,s:1,u:1,o:1,n:1,'/':1,'?':1};
window.addEventListener('keydown',function(e){if(e.ctrlKey||e.metaKey||e.altKey)return;var k=e.key.length===1?e.key.toLowerCase():e.key;
if(K[k]!==1)return;if(k==='/')e.preventDefault();send({key:e.key})},true)})();"""
_URL = re.compile(r'(https?://[^\s<>"]+)')


class Ctx:
    def __init__(self, user, con):
        self.user, self.con, self.uid = user, con, user['id']


def ctx(request: Request):
    token = request.cookies.get(config.COOKIE)
    if not token:
        raise Err(401, 'session_expired', 'Oturum açmanız gerekiyor')
    cen = dbm.central()
    try:
        now = dbm.now()
        user = cen.execute('SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?',
                           (hashlib.sha256(token.encode()).hexdigest(), now)).fetchone()
        if not user:
            raise Err(401, 'session_expired', 'Oturum açmanız gerekiyor')
        if now - user['last_seen'] > 3600:
            cen.execute('UPDATE users SET last_seen=? WHERE id=?', (now, user['id']))
            cen.execute('UPDATE sessions SET expires=? WHERE token_hash=?',
                        (now + config.SESSION_DAYS * 86400, hashlib.sha256(token.encode()).hexdigest()))
            cen.commit()
    finally:
        cen.close()
    con = dbm.user_db(user['id'])
    try:
        yield Ctx(user, con)
    finally:
        con.close()


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _ids(body):
    ids = body.get('ids')
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        raise Err(422, 'invalid', 'İleti seçilmedi')
    return [int(i) for i in ids]


def _marks(ids):
    return ','.join('?' * len(ids))


def _mail_err(e, prefix=''):
    return Err(422, prefix + e.code, ('Giden sunucu: ' if prefix else '') + MAIL_ERRORS.get(e.code, 'Posta sunucusu hatası'))


@router.get('/unread')
def unread(c: Ctx = Depends(ctx)):
    """Okunmamış ileti sayısı (tarayıcı eklentisinin rozeti için; başka veri verilmez)."""
    return {'unread': c.con.execute('SELECT COUNT(*) FROM messages WHERE seen=0 AND deleted=0 AND draft=0').fetchone()[0]}


@router.get('/me')
def me(c: Ctx = Depends(ctx)):
    n = c.con.execute('SELECT COUNT(*) FROM accounts').fetchone()[0]
    return {'user': {'email': c.user['email'], 'name': c.user['name']}, 'accounts': n}


# ---- hesaplar ---------------------------------------------------------------------------------

def _account(c, account_id):
    acc = c.con.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
    if not acc:
        raise Err(404, 'not_found', 'Hesap bulunamadı')
    return acc


def _account_public(c, a):
    return {'id': a['id'], 'email': a['email'], 'name': a['name'], 'provider': a['provider'], 'color': a['color'], 'signature': a['signature'],
            'imap_host': a['imap_host'], 'imap_port': a['imap_port'], 'imap_sec': a['imap_sec'],
            'smtp_host': a['smtp_host'], 'smtp_port': a['smtp_port'], 'smtp_sec': a['smtp_sec'], 'username': a['username'],
            'setup_done': a['setup_done'], 'import_since': a['import_since'], 'last_sync': a['last_sync'], 'last_error': a['last_error'],
            'job': sync.job_state(c.uid, a['id'])}


def _folders_public(c, account_id):
    return [dict(r) for r in c.con.execute(
        'SELECT id, path, name, delim, role, selected, total FROM rfolders WHERE account_id=? ORDER BY (role=?) DESC, path', (account_id, 'inbox'))]


@router.get('/providers')
def provider_guess(email: str, provider: str = '', c: Ctx = Depends(ctx)):
    if '@' not in email:
        raise Err(422, 'invalid', 'E-posta adresi geçersiz')
    return providers.guess(email, provider or None, mx=True) | {'choices': providers.CHOICES}


@router.get('/accounts')
def accounts(c: Ctx = Depends(ctx)):
    return {'accounts': [_account_public(c, a) for a in c.con.execute('SELECT * FROM accounts ORDER BY id')]}


@router.post('/accounts')
def account_add(body: dict = Body(...), c: Ctx = Depends(ctx)):
    email = str(body.get('email') or '').strip().lower()
    password = str(body.get('password') or '')
    if '@' not in email or not password:
        raise Err(422, 'invalid', 'E-posta adresi ve parola gerekli')
    if c.con.execute('SELECT 1 FROM accounts WHERE email=?', (email,)).fetchone():
        raise Err(409, 'exists', 'Bu e-posta adresi zaten ekli')
    chosen = str(body.get('provider') or '')
    g = providers.guess(email, chosen if chosen in providers.PRESETS or chosen == 'custom' else None)
    acc = {'email': email, 'name': str(body.get('name') or '').strip()[:100], 'provider': g['provider'],
           'username': str(body.get('username') or email).strip()}
    for k in ('imap_host', 'smtp_host'):
        acc[k] = str(body.get(k) or g[k]).strip().lower()
    for k in ('imap_port', 'smtp_port'):
        acc[k] = _int(body.get(k), g[k])
    for k in ('imap_sec', 'smtp_sec'):
        acc[k] = body.get(k) if body.get(k) in ('ssl', 'starttls', 'none') else g[k]
    try:
        with Imap(acc, password) as imap:
            folders = imap.folders()
            for f in folders[:200]:
                try:
                    f['total'] = imap.status(f['path'])['messages']
                except ImapError:
                    f['total'] = 0
    except ImapError as e:
        raise _mail_err(e)
    try:
        smtpc.check(acc, password)
    except smtpc.SmtpError as e:
        raise _mail_err(e, 'smtp_')
    cur = c.con.execute(
        'INSERT INTO accounts(email,name,provider,imap_host,imap_port,imap_sec,smtp_host,smtp_port,smtp_sec,username,secret,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
        (acc['email'], acc['name'], acc['provider'], acc['imap_host'], acc['imap_port'], acc['imap_sec'], acc['smtp_host'], acc['smtp_port'],
         acc['smtp_sec'], acc['username'], security.seal(password), dbm.now()))
    aid = cur.lastrowid
    for f in folders:
        c.con.execute('INSERT OR IGNORE INTO rfolders(account_id,path,name,delim,role,selected,total) VALUES(?,?,?,?,?,?,?)',
                      (aid, f['path'], f['name'], f['delim'], f['role'], int(f['role'] not in SKIP_ROLES), f.get('total', 0)))
    c.con.commit()
    return {'account': _account_public(c, _account(c, aid)), 'folders': _folders_public(c, aid)}


@router.get('/accounts/{account_id}/folders')
def account_folders(account_id: int, c: Ctx = Depends(ctx)):
    _account(c, account_id)
    return {'folders': _folders_public(c, account_id)}


@router.post('/accounts/{account_id}/import')
def account_import(account_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    """İçe aktarma sihirbazının son adımı: seçilen klasörleri ve tarih sınırını kaydeder, indirmeyi başlatır."""
    _account(c, account_id)
    ids = {int(i) for i in body.get('folder_ids') or []}
    since = _int(body.get('since'))
    for f in c.con.execute('SELECT id FROM rfolders WHERE account_id=?', (account_id,)).fetchall():
        c.con.execute('UPDATE rfolders SET selected=? WHERE id=?', (int(f['id'] in ids), f['id']))
    c.con.execute('UPDATE accounts SET import_since=?, setup_done=1 WHERE id=?', (since, account_id))
    c.con.commit()
    sync.start(c.uid, account_id)
    return {'ok': True}


@router.post('/accounts/{account_id}/sync')
def account_sync(account_id: int, c: Ctx = Depends(ctx)):
    _account(c, account_id)
    sync.start(c.uid, account_id)
    return {'ok': True}


@router.patch('/accounts/{account_id}')
def account_edit(account_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    acc = _account(c, account_id)
    if 'password' in body and body['password']:
        try:
            Imap(acc, str(body['password'])).close()
        except ImapError as e:
            raise _mail_err(e)
        c.con.execute("UPDATE accounts SET secret=?, last_error='' WHERE id=?", (security.seal(str(body['password'])), account_id))
    for k, limit in (('name', 100), ('signature', 20_000), ('color', 20)):
        if k in body:
            c.con.execute(f'UPDATE accounts SET {k}=? WHERE id=?', (str(body[k] or '')[:limit], account_id))
    c.con.commit()
    return {'account': _account_public(c, _account(c, account_id))}


@router.delete('/accounts/{account_id}')
def account_delete(account_id: int, c: Ctx = Depends(ctx)):
    _account(c, account_id)
    store.delete_account(c.con, account_id)
    c.con.commit()
    return {'ok': True}


@router.get('/jobs')
def jobs(c: Ctx = Depends(ctx)):
    return {'jobs': {str(r['id']): sync.job_state(c.uid, r['id']) for r in c.con.execute('SELECT id FROM accounts')}}


@router.get('/status')
def server_status(c: Ctx = Depends(ctx)):
    """Durum çubuğu: sunucu ölçümleri + bu kullanıcının posta kutusu (depolama, sayılar, süren eşitlemeler)."""
    out = status.snapshot()
    try:
        db_bytes = sum(p.stat().st_size for p in dbm.user_dir(c.uid).glob('mail.db*'))
    except OSError:
        db_bytes = 0
    m = c.con.execute('SELECT COUNT(*), SUM(size), SUM(seen=0 AND deleted=0 AND draft=0) FROM messages').fetchone()
    f = c.con.execute('SELECT COUNT(*), SUM(size) FROM attachments WHERE inline=0').fetchone()
    acc = c.con.execute('SELECT COUNT(*), MAX(last_sync), SUM(last_error!=\'\') FROM accounts').fetchone()
    jobs_now = [sync.job_state(c.uid, r['id']) for r in c.con.execute('SELECT id FROM accounts')]
    out['mailbox'] = {
        'db': db_bytes, 'quota': config.QUOTA_MB * 1024 * 1024, 'messages': m[0], 'messages_size': m[1] or 0, 'unread': m[2] or 0,
        'files': f[0], 'files_size': f[1] or 0, 'accounts': acc[0], 'last_sync': acc[1], 'errors': acc[2] or 0,
        'syncing': sum(1 for j in jobs_now if j.get('state') == 'running'), 'sync_interval': config.SYNC_INTERVAL_S,
    }
    out['features'] = {'office': bool(preview.soffice()), 'ai': bool(config.AI_KEY or c.con.execute("SELECT 1 FROM settings WHERE key='ai_key'").fetchone())}
    return out


# ---- harita ------------------------------------------------------------------------------------

MAP_LIMIT = 6000


@router.get('/map')
def map_points(request: Request, c: Ctx = Depends(ctx)):
    """Haritadaki noktalar. kind: photo (fotoğraf GPS'i), link (metindeki konum), ip (iletinin geldiği IP; quality: sender | provider)."""
    p = request.query_params
    w, a = ['m.deleted=0', 'm.draft=0'], []
    if _int(p.get('account')) is not None:
        w.append('m.account_id=?')
        a.append(int(p['account']))
    if _int(p.get('date_from')) is not None:
        w.append('m.date>=?')
        a.append(int(p['date_from']))
    if _int(p.get('date_to')) is not None:
        w.append('m.date<?')
        a.append(int(p['date_to']))
    where = ' AND '.join(w)
    cols = 'm.id mid, m.subject, m.from_name, m.from_addr, m.date'
    points = []
    for r in c.con.execute(f'SELECT {cols}, x.kind, x.lat, x.lon, x.label, x.attachment_id, x.taken FROM places x JOIN messages m ON m.id=x.message_id '
                           f'WHERE {where} ORDER BY m.date DESC LIMIT ?', a + [MAP_LIMIT]):
        points.append({'kind': r['kind'], 'lat': r['lat'], 'lon': r['lon'], 'label': r['label'], 'attachment_id': r['attachment_id'], 'taken': r['taken'],
                       'message_id': r['mid'], 'subject': r['subject'], 'from': r['from_name'] or r['from_addr'], 'date': r['date']})
    info = geo.geoip_info()
    if info['ready']:
        for r in c.con.execute(f"SELECT {cols}, m.origin_ip, m.origin_kind FROM messages m WHERE {where} AND m.outgoing=0 AND m.origin_ip!='' "
                               f'ORDER BY m.date DESC LIMIT ?', a + [MAP_LIMIT]):
            g = geo.lookup(r['origin_ip'])
            if g:
                points.append({'kind': 'ip', 'quality': r['origin_kind'] or 'sender', 'lat': g['lat'], 'lon': g['lon'],
                               'label': ', '.join(x for x in (g['city'], g['country']) if x), 'ip': r['origin_ip'],
                               'message_id': r['mid'], 'subject': r['subject'], 'from': r['from_name'] or r['from_addr'], 'date': r['date']})
    content, heads = geo.pending(c.con)
    with_ip = c.con.execute("SELECT COUNT(*) FROM messages WHERE origin_ip!='' AND deleted=0").fetchone()[0]
    return {'points': points, 'geoip': info, 'pending': {'content': content, 'headers': heads}, 'with_ip': with_ip, 'job': geo.job_state(c.uid),
            'tiles': config.MAP_TILES, 'attribution': config.MAP_ATTRIBUTION}


@router.post('/map/scan')
def map_scan(c: Ctx = Depends(ctx)):
    """Eski iletileri konum için tarar: metin ve fotoğraflar veritabanından, geliş IP'si için yalnız başlıklar posta sunucusundan."""
    geo.start(c.uid)
    return {'job': geo.job_state(c.uid)}


# ---- ağaçlar -----------------------------------------------------------------------------------

@router.get('/tree/accounts')
def tree_accounts(c: Ctx = Depends(ctx)):
    counts = {r['rfolder_id']: (r['n'], r['unread'], r['size'] or 0) for r in c.con.execute(
        'SELECT l.rfolder_id, COUNT(*) n, SUM(m.seen=0) unread, SUM(m.size) size FROM msg_loc l JOIN messages m ON m.id=l.message_id '
        'WHERE m.deleted=0 AND m.draft=0 GROUP BY l.rfolder_id')}
    per_acc = {r['account_id']: r for r in c.con.execute(
        'SELECT account_id, SUM(seen=0 AND deleted=0 AND draft=0) unread, SUM(draft=1 AND deleted=0) drafts, SUM(deleted=1) trash, '
        'SUM(deleted=0 AND draft=0) total, SUM(CASE WHEN deleted=0 AND draft=0 THEN size END) size, '
        'SUM(CASE WHEN draft=1 AND deleted=0 THEN size END) drafts_size, SUM(CASE WHEN deleted=1 THEN size END) trash_size FROM messages GROUP BY account_id')}
    out = []
    for a in c.con.execute('SELECT * FROM accounts ORDER BY id'):
        pub = _account_public(c, a)
        stat = per_acc.get(a['id'])
        pub.update(unread=(stat['unread'] or 0) if stat else 0, drafts=(stat['drafts'] or 0) if stat else 0,
                   trash=(stat['trash'] or 0) if stat else 0, total=(stat['total'] or 0) if stat else 0,
                   size=(stat['size'] or 0) if stat else 0, drafts_size=(stat['drafts_size'] or 0) if stat else 0,
                   trash_size=(stat['trash_size'] or 0) if stat else 0)
        pub['folders'] = [{**f, 'count': counts.get(f['id'], (0, 0, 0))[0], 'unread': counts.get(f['id'], (0, 0, 0))[1] or 0,
                           'size': counts.get(f['id'], (0, 0, 0))[2]}
                          for f in _folders_public(c, a['id']) if f['selected']]
        out.append(pub)
    return {'accounts': out}


@router.get('/tree/folders')
def tree_folders(kind: str, c: Ctx = Depends(ctx)):
    if kind not in KINDS:
        raise Err(422, 'invalid', 'Geçersiz tür')
    if kind == 'mail':
        counts = {r[0]: (r[1], r[2] or 0, r[3] or 0) for r in c.con.execute(
            'SELECT folder_id, COUNT(*), SUM(seen=0), SUM(size) FROM messages WHERE deleted=0 AND draft=0 GROUP BY folder_id')}
    elif kind == 'file':
        counts = {r[0]: (r[1], 0, r[2] or 0) for r in c.con.execute(
            'SELECT a.folder_id, COUNT(*), SUM(a.size) FROM attachments a JOIN messages m ON m.id=a.message_id WHERE a.inline=0 AND m.deleted=0 GROUP BY a.folder_id')}
    else:
        counts = {r[0]: (r[1], 0, 0) for r in c.con.execute('SELECT folder_id, COUNT(*) FROM contacts GROUP BY folder_id')}
    folders = [{'id': f['id'], 'parent_id': f['parent_id'], 'name': f['name'], 'count': counts.get(f['id'], (0, 0, 0))[0],
                'unread': counts.get(f['id'], (0, 0, 0))[1], 'size': counts.get(f['id'], (0, 0, 0))[2]}
               for f in c.con.execute('SELECT * FROM folders WHERE kind=? ORDER BY name COLLATE NOCASE', (kind,))]
    none = counts.get(None, (0, 0, 0))
    return {'folders': folders, 'none': {'count': none[0], 'unread': none[1], 'size': none[2]},
            'all': {'count': sum(v[0] for v in counts.values()), 'unread': sum(v[1] for v in counts.values()), 'size': sum(v[2] for v in counts.values())}}


def _folder(c, folder_id, kind):
    f = c.con.execute('SELECT * FROM folders WHERE id=?', (folder_id,)).fetchone()
    if not f or f['kind'] != kind:
        raise Err(404, 'not_found', 'Klasör bulunamadı')
    return f


@router.post('/folders')
def folder_add(body: dict = Body(...), c: Ctx = Depends(ctx)):
    kind, name = body.get('kind'), str(body.get('name') or '').strip()[:120]
    if kind not in KINDS or not name:
        raise Err(422, 'invalid', 'Klasör adı gerekli')
    parent = _int(body.get('parent_id'))
    if parent is not None:
        _folder(c, parent, kind)
    cur = c.con.execute('INSERT INTO folders(kind,parent_id,name,created) VALUES(?,?,?,?)', (kind, parent, name, dbm.now()))
    c.con.commit()
    return {'id': cur.lastrowid}


@router.patch('/folders/{folder_id}')
def folder_edit(folder_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    f = c.con.execute('SELECT * FROM folders WHERE id=?', (folder_id,)).fetchone()
    if not f:
        raise Err(404, 'not_found', 'Klasör bulunamadı')
    if 'name' in body:
        name = str(body['name'] or '').strip()[:120]
        if not name:
            raise Err(422, 'invalid', 'Klasör adı gerekli')
        c.con.execute('UPDATE folders SET name=? WHERE id=?', (name, folder_id))
    if 'parent_id' in body:
        parent = _int(body['parent_id'])
        p = parent
        while p is not None:
            if p == folder_id:
                raise Err(422, 'cycle', 'Klasör kendi alt klasörüne taşınamaz')
            p = _folder(c, p, f['kind'])['parent_id']
        c.con.execute('UPDATE folders SET parent_id=? WHERE id=?', (parent, folder_id))
    c.con.commit()
    return {'ok': True}


@router.delete('/folders/{folder_id}')
def folder_delete(folder_id: int, c: Ctx = Depends(ctx)):
    c.con.execute('DELETE FROM folders WHERE id=?', (folder_id,))
    c.con.commit()
    return {'ok': True}


# ---- iletiler ----------------------------------------------------------------------------------

LIST_COLS = ('m.id, m.account_id, m.subject, m.from_name, m.from_addr, m.to_addrs, m.date, m.seen, m.flagged, m.has_att, m.snippet, '
             'm.folder_id, m.draft, m.outgoing, m.deleted, m.size')


def _row(r):
    d = dict(r)
    d['to'] = json.loads(d.pop('to_addrs') or '[]')[:3]
    return d


def _where(c, p):
    w, a = [], []
    box = p.get('box')
    if box == 'trash':
        w.append('m.deleted=1')
    elif box == 'drafts':
        w.append('m.draft=1 AND m.deleted=0')
    else:
        w.append('m.deleted=0 AND m.draft=0')
        if box == 'sent':
            w.append('m.outgoing=1')
        elif box == 'flagged':
            w.append('m.flagged=1')
    if _int(p.get('account')) is not None:
        w.append('m.account_id=?')
        a.append(int(p['account']))
    if _int(p.get('rfolder')) is not None:
        w.append('m.id IN (SELECT message_id FROM msg_loc WHERE rfolder_id=?)')
        a.append(int(p['rfolder']))
    if p.get('folder') == 'none':
        w.append('m.folder_id IS NULL')
    elif _int(p.get('folder')) is not None:
        w.append('m.folder_id=?')
        a.append(int(p['folder']))
    if p.get('vendor'):
        w.append(f'm.id IN (SELECT message_id FROM purchases WHERE vendor=? AND score>={shopping.RELATED})')
        a.append(str(p['vendor']).lower())
    elif _int(p.get('order')) is not None:
        w.append('m.id IN (SELECT message_id FROM purchases WHERE order_id=?)')
        a.append(int(p['order']))
    elif p.get('shop') == '1':
        w.append(f'm.id IN (SELECT message_id FROM purchases WHERE vendor IN ({shopping.VENDORS}))')
    if _int(p.get('project')) is not None:
        w.append('m.id IN (SELECT message_id FROM project_messages WHERE project_id=?)')
        a.append(int(p['project']))
    if _int(p.get('candidate')) is not None:
        w.append('m.id IN (SELECT value FROM json_each((SELECT mids FROM project_candidates WHERE id=?)))')
        a.append(int(p['candidate']))
    if _int(p.get('contact')) is not None:
        w.append('m.id IN (SELECT message_id FROM msg_addr WHERE addr IN (SELECT email FROM contact_emails WHERE contact_id=?))')
        a.append(int(p['contact']))
    if p.get('addr'):
        w.append('m.id IN (SELECT message_id FROM msg_addr WHERE addr=?)')
        a.append(str(p['addr']).lower())
    if p.get('q'):
        fq = store.fts_query(p['q'])
        if not fq:
            w.append('0')
        else:
            w.append('m.id IN (SELECT rowid FROM msg_fts WHERE msg_fts MATCH ?)')
            a.append(fq)
    if p.get('unread') == '1':
        w.append('m.seen=0')
    if p.get('flagged') == '1':
        w.append('m.flagged=1')
    if p.get('att') == '1':
        w.append('m.has_att=1')
    if _int(p.get('date_from')) is not None:
        w.append('m.date>=?')
        a.append(int(p['date_from']))
    if _int(p.get('date_to')) is not None:
        w.append('m.date<?')
        a.append(int(p['date_to']))
    return ' AND '.join(w), a


def _order(p, cols, default):
    """Sütun başlığından gelen sıralama isteği: yalnız izinli sütunlar; metin artan, sayı ve tarih azalan başlar."""
    key = p.get('sort') if p.get('sort') in cols else default
    expr, desc = cols[key]
    if p.get('dir') in ('asc', 'desc'):
        desc = p.get('dir') == 'desc'
    return f"{expr} {'DESC' if desc else 'ASC'}"


_WHO = "COALESCE(NULLIF(m.from_name,''), m.from_addr) COLLATE NOCASE"
MSG_SORT = {'date': ('m.date', True), 'from': (_WHO, False), 'subject': ('m.subject COLLATE NOCASE', False), 'size': ('m.size', True)}
FILE_SORT = {'date': ('m.date', True), 'name': ('a.filename COLLATE NOCASE', False), 'size': ('a.size', True), 'from': (_WHO, False),
             'subject': ('m.subject COLLATE NOCASE', False)}
ADDR_SORT = {'count': ('n', True), 'size': ('size', True), 'addr': ('x.addr', False), 'name': ("COALESCE(name,'') COLLATE NOCASE", False)}


@router.get('/messages')
def messages(request: Request, c: Ctx = Depends(ctx)):
    p = request.query_params
    where, args = _where(c, p)
    limit = max(1, min(_int(p.get('limit'), 50), 200))
    offset = max(0, _int(p.get('offset'), 0))
    if p.get('threads') == '1' and not p.get('q'):
        if threads.ready(c.con):
            return _thread_list(c, p, where, args, limit, offset)
        threads.start(c.uid)                              # eski iletiler arka planda bağlanıyor: o bitene kadar liste gruplanmadan gösterilir
    total = c.con.execute(f'SELECT COUNT(*), SUM(m.seen=0), SUM(m.size) FROM messages m WHERE {where}', args).fetchone()
    rows = c.con.execute(f'SELECT {LIST_COLS} FROM messages m WHERE {where} ORDER BY {_order(p, MSG_SORT, "date")}, m.id DESC LIMIT ? OFFSET ?',
                         args + [limit, offset]).fetchall()
    return {'messages': [_row(r) for r in rows], 'total': total[0], 'unread': total[1] or 0, 'size': total[2] or 0}


_TKEY = 'CASE WHEN m.draft=1 THEN -m.id ELSE COALESCE(m.thread_id, m.id) END'       # taslaklar gruplanmaz
_TWHO = "CASE WHEN m.outgoing=1 THEN '' ELSE REPLACE(COALESCE(NULLIF(m.from_name,''), m.from_addr), ',', ' ') END"


def _thread_list(c, p, where, args, limit, offset):
    """Yazışmalara göre gruplu liste: her yazışma, süzgece uyan en yeni iletisiyle tek satırdır.

    thread_ids: yazışmanın bu listede görünen iletileri (toplu işlemler bunlara uygulanır); thread_n: yazışmadaki toplam ileti."""
    total = c.con.execute(f'SELECT COUNT(DISTINCT {_TKEY}), SUM(m.seen=0), SUM(m.size) FROM messages m WHERE {where}', args).fetchone()
    # Tek MAX(): SQLite gruplanmamış sütunları en yeni iletinin satırından alır.
    rows = c.con.execute(
        f"SELECT {LIST_COLS}, MAX(m.date) AS _latest, SUM(m.seen=0) AS thread_unread, SUM(m.flagged) AS thread_flagged, SUM(m.has_att) AS thread_att, "
        f"SUM(m.size) AS thread_size, GROUP_CONCAT(m.id) AS thread_ids, GROUP_CONCAT(DISTINCT {_TWHO}) AS thread_who, SUM(m.outgoing) AS thread_out, "
        "(SELECT COUNT(*) FROM messages x WHERE x.thread_id=m.thread_id AND x.draft=0 AND x.deleted=m.deleted) AS thread_n "
        f"FROM messages m WHERE {where} GROUP BY {_TKEY} ORDER BY {_order(p, MSG_SORT, 'date')}, m.id DESC LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    out = []
    for r in rows:
        d = _row(r)
        d.pop('_latest')
        d['thread_ids'] = [int(i) for i in d['thread_ids'].split(',')]
        d['thread_who'] = [w for w in (d['thread_who'] or '').split(',') if w][:4]
        if d['draft'] or (d['thread_n'] <= 1 and len(d['thread_ids']) <= 1):
            for k in [k for k in d if k.startswith('thread_')]:
                del d[k]
        else:
            d.update(size=d.pop('thread_size'), has_att=int(bool(d.pop('thread_att'))), thread_n=max(d['thread_n'], len(d['thread_ids'])))
        out.append(d)
    return {'messages': out, 'total': total[0], 'unread': total[1] or 0, 'size': total[2] or 0}


@router.get('/messages/{message_id}/thread')
def message_thread(message_id: int, c: Ctx = Depends(ctx)):
    """İletinin yazışmasındaki bütün iletiler, eskiden yeniye (silinmişler çöp kutusundaki yazışmada görünür)."""
    m = _message(c, message_id)
    if m['draft'] or m['thread_id'] is None:
        return {'messages': []}
    rows = c.con.execute(f'SELECT {LIST_COLS} FROM messages m WHERE m.thread_id=? AND m.draft=0 AND m.deleted=? ORDER BY m.date, m.id', (m['thread_id'], m['deleted'])).fetchall()
    return {'messages': [_row(r) for r in rows]}


def _message(c, message_id):
    m = c.con.execute('SELECT * FROM messages WHERE id=?', (message_id,)).fetchone()
    if not m:
        raise Err(404, 'not_found', 'İleti bulunamadı')
    return m


@router.get('/messages/{message_id}')
def message(message_id: int, c: Ctx = Depends(ctx)):
    m = _message(c, message_id)
    atts = [dict(r) for r in c.con.execute(
        'SELECT id, filename, mime, size, folder_id FROM attachments WHERE message_id=? AND inline=0 ORDER BY id', (message_id,))]
    contact = c.con.execute('SELECT c.id, c.name FROM contact_emails e JOIN contacts c ON c.id=e.contact_id WHERE e.email=?', (m['from_addr'],)).fetchone()
    events = [dict(r) for r in c.con.execute('SELECT id, title, start FROM events WHERE message_id=? ORDER BY start', (message_id,))]
    return {'id': m['id'], 'account_id': m['account_id'], 'subject': m['subject'], 'from_name': m['from_name'], 'from_addr': m['from_addr'],
            'to': json.loads(m['to_addrs']), 'cc': json.loads(m['cc_addrs']), 'bcc': json.loads(m['bcc_addrs']), 'date': m['date'],
            'seen': m['seen'], 'flagged': m['flagged'], 'draft': m['draft'], 'outgoing': m['outgoing'], 'deleted': m['deleted'],
            'folder_id': m['folder_id'], 'body_text': m['body_text'], 'has_html': bool(m['body_html']),
            'body_html': m['body_html'] if m['draft'] else '',
            'remote_images': bool(_REMOTE.search(m['body_html'] or '')), 'message_id': m['message_id'], 'refs': m['refs'],
            'attachments': atts, 'contact': dict(contact) if contact else None, 'events': events,
            'projects': [dict(r) for r in c.con.execute('SELECT p.id, p.name FROM projects p JOIN project_messages x ON x.project_id=p.id WHERE x.message_id=? ORDER BY p.name', (message_id,))]}


BODY_STYLE = ('<style>html{color-scheme:light}body{font:14px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;margin:14px;color:#1a2233;'
              'background:#fff;overflow-wrap:anywhere}img{max-width:100%;height:auto}pre{white-space:pre-wrap;font:inherit;margin:0}'
              'blockquote{margin:8px 0 8px 4px;padding-left:10px;border-left:3px solid #c9d3e3;color:#51607a}table{max-width:100%}a{color:#0b6bcb}</style>')


@router.get('/messages/{message_id}/body')
def message_body(message_id: int, images: int = 0, t: str = '', c: Ctx = Depends(ctx)):
    """İleti gövdesi, yalıtılmış bir çerçevede gösterilmek üzere. Betikler çalışmaz; uzak görseller ancak kullanıcı isterse yüklenir."""
    m = _message(c, message_id)
    if m['body_html']:
        cids = {r['cid']: r for r in c.con.execute(
            "SELECT a.cid, a.mime, b.data FROM attachments a JOIN blobs b ON b.sha=a.sha WHERE a.message_id=? AND a.cid!='' AND a.size<=2000000", (message_id,))}

        def inline(mt):
            r = cids.get(mt.group(1))
            if not r or r['mime'] not in INLINE_IMAGES:
                return mt.group(0)
            return f"data:{r['mime']};base64,{base64.b64encode(r['data']).decode()}"
        body = _CID.sub(inline, m['body_html'])
    else:
        body = '<pre>' + _URL.sub(r'<a href="\1">\1</a>', html.escape(m['body_text'] or '', quote=False)) + '</pre>'
    script, src, allow = '', '', ''
    if _BODY_TOKEN.fullmatch(t):
        # Yalnız bu tek kullanımlık imli (nonce) betik çalışır; iletinin kendi betikleri, olay öznitelikleri ve javascript: adresleri CSP ile engellidir.
        nonce = secrets.token_urlsafe(16)
        script = f'<script nonce="{nonce}">{BODY_SCRIPT.replace("__T__", t)}</script>'
        src, allow = f" script-src 'nonce-{nonce}';", ' allow-scripts'
    doc = f'<!doctype html><html><head><meta charset="utf-8">{script}<base target="_blank">{BODY_STYLE}</head><body>{body}</body></html>'
    img = "img-src data: https: http:" if images else "img-src data:"
    return Response(doc, media_type='text/html; charset=utf-8', headers={
        'Content-Security-Policy': f"default-src 'none';{src} style-src 'unsafe-inline'; {img}; font-src data:; form-action 'none'; base-uri 'none'; "
                                   f"sandbox allow-popups allow-popups-to-escape-sandbox{allow}",
        'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'})


@router.patch('/messages')
def messages_edit(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ids = _ids(body)
    marks = _marks(ids)
    for key, flag in (('seen', '\\Seen'), ('flagged', '\\Flagged')):
        if key in body:
            on = int(bool(body[key]))
            changed = [r['id'] for r in c.con.execute(f'SELECT id FROM messages WHERE id IN ({marks}) AND {key}!=?', ids + [on])]
            c.con.execute(f'UPDATE messages SET {key}=? WHERE id IN ({marks})', [on] + ids)
            sync.push_flag(c.uid, changed, flag, on)
    if 'folder_id' in body:
        folder = _int(body['folder_id'])
        if folder is not None:
            _folder(c, folder, 'mail')
        c.con.execute(f'UPDATE messages SET folder_id=? WHERE id IN ({marks})', [folder] + ids)
    if 'deleted' in body:
        c.con.execute(f'UPDATE messages SET deleted=? WHERE id IN ({marks})', [int(bool(body['deleted']))] + ids)
    c.con.commit()
    return {'ok': True}


@router.post('/messages/purge')
def messages_purge(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Çöp kutusundaki ya da taslak iletileri kalıcı olarak siler (yalnız Mail Masters'tan; posta sunucusundaki kopya durur)."""
    if body.get('all'):
        ids = [r['id'] for r in c.con.execute('SELECT id FROM messages WHERE deleted=1')]
    else:
        ids = _ids(body)
        ids = [r['id'] for r in c.con.execute(f'SELECT id FROM messages WHERE id IN ({_marks(ids)}) AND (deleted=1 OR draft=1)', ids)]
    for i in range(0, len(ids), 400):
        store.delete_messages(c.con, ids[i:i + 400])
    c.con.commit()
    return {'deleted': len(ids)}


# ---- dosyalar (ekler) -----------------------------------------------------------------------------

@router.get('/attachments')
def attachments(request: Request, c: Ctx = Depends(ctx)):
    p = request.query_params
    w, a = ['a.inline=0', 'm.deleted=0'], []
    if p.get('folder') == 'none':
        w.append('a.folder_id IS NULL')
    elif _int(p.get('folder')) is not None:
        w.append('a.folder_id=?')
        a.append(int(p['folder']))
    if _int(p.get('account')) is not None:
        w.append('m.account_id=?')
        a.append(int(p['account']))
    if p.get('q'):
        w.append('a.filename LIKE ?')
        a.append('%' + p['q'].replace('%', '') + '%')
    if p.get('type'):
        w.append('a.mime LIKE ?')
        a.append(p['type'].replace('%', '') + '%')
    limit = max(1, min(_int(p.get('limit'), 100), 300))
    offset = max(0, _int(p.get('offset'), 0))
    where = ' AND '.join(w)
    total, size = c.con.execute(f'SELECT COUNT(*), SUM(a.size) FROM attachments a JOIN messages m ON m.id=a.message_id WHERE {where}', a).fetchone()
    rows = c.con.execute(
        f'SELECT a.id, a.filename, a.mime, a.size, a.folder_id, a.message_id, m.subject, m.from_name, m.from_addr, m.date '
        f'FROM attachments a JOIN messages m ON m.id=a.message_id WHERE {where} ORDER BY {_order(p, FILE_SORT, "date")}, a.id DESC LIMIT ? OFFSET ?', a + [limit, offset])
    return {'files': [dict(r) for r in rows], 'total': total, 'size': size or 0}


@router.get('/attachments/{att_id}/entry/{entry}/download')
@router.get('/attachments/{att_id}/download')
def attachment_download(att_id: str, entry: int | None = None, inline: int = 0, c: Ctx = Depends(ctx)):
    r = _att(c, att_id, entry)
    data = bytes(r['data'])
    mime = _preview_mime(r['filename'], r['mime']) if inline else None
    if mime == 'application/pdf' and not data.startswith(b'%PDF-'):
        mime = None
    name = f"filename*=UTF-8''{urlquote(r['filename'] or 'dosya')}"
    if mime == 'application/pdf':
        return _pdf(data, name)
    return Response(data, media_type=mime or 'application/octet-stream', headers={
        'Content-Disposition': f"{'inline' if mime else 'attachment'}; {name}",
        'Content-Security-Policy': "default-src 'none'; sandbox", 'Cache-Control': 'private, max-age=3600'})


def _pdf(data, name):
    """Satır içi PDF: tarayıcının görüntüleyicisi sandbox altında açılmaz; yalnız kendi sayfamız çerçeveleyebilir."""
    return Response(data, media_type='application/pdf', headers={
        'Content-Disposition': 'inline; ' + name, 'Content-Security-Policy': "frame-ancestors 'self'; base-uri 'none'; form-action 'none'",
        'X-Frame-Options': 'SAMEORIGIN', 'Cache-Control': 'private, max-age=3600'})


def _att(c, att_id, entry=None):
    """Ek satırı; entry verilirse arşiv ekinin içindeki o sıradaki dosya (bellekte açılır, diske yazılmaz)."""
    if str(att_id).startswith('L'):                     # iletideki bağlantıdan getirilen içerik (bellekte, kısa süreli)
        r = links.get(c.uid, att_id)
        if not r:
            raise Err(404, 'not_found', 'Bağlantı ön izlemesinin süresi doldu; yeniden açın')
    else:
        r = c.con.execute('SELECT a.filename, a.mime, a.size, a.sha, b.data FROM attachments a JOIN blobs b ON b.sha=a.sha WHERE a.id=?',
                          (_int(att_id) or 0,)).fetchone()
    if not r:
        raise Err(404, 'not_found', 'Dosya bulunamadı')
    if entry is None:
        return r
    got = preview.archive_entry(r['sha'], bytes(r['data']), _ext(r['filename']), entry)
    if not got:
        raise Err(404, 'not_found', 'Arşivdeki dosya okunamadı (şifreli ya da bozuk olabilir)')
    name, data = got
    if data is None:
        raise Err(413, 'too_big', 'Bu dosya arşivden ön izleme için çok büyük')
    name = name.rstrip('/').rsplit('/', 1)[-1] or 'dosya'
    return {'filename': name, 'mime': mimetypes.guess_type(name)[0] or 'application/octet-stream', 'size': len(data), 'sha': hashlib.sha256(data).hexdigest(), 'data': data}


@router.get('/attachments/{att_id}/entry/{entry}/pdf')
@router.get('/attachments/{att_id}/pdf')
def attachment_pdf(att_id: str, entry: int | None = None, c: Ctx = Depends(ctx)):
    """Office belgesi, sunum, tablo ve çizimlerin PDF'e çevrilmiş ön izlemesi (sunucudaki LibreOffice)."""
    r = _att(c, att_id, entry)
    pdf = preview.office_pdf(r['sha'], bytes(r['data']), _ext(r['filename']))
    if pdf is None:
        raise Err(415, 'no_preview', 'Bu belge PDF\'e çevrilemedi')
    return _pdf(pdf, f"filename*=UTF-8''{urlquote((r['filename'] or 'belge') + '.pdf')}")


@router.get('/attachments/{att_id}/entry/{entry}/entries')
@router.get('/attachments/{att_id}/entries')
def attachment_entries(att_id: str, entry: int | None = None, c: Ctx = Depends(ctx)):
    """Arşivin (zip, rar, 7z, tar…) içindeki dosyaların listesi; hiçbir şey diske açılmaz ya da çalıştırılmaz."""
    r = _att(c, att_id, entry)
    out = preview.archive_entries(bytes(r['data']), _ext(r['filename']))
    if out is None:
        raise Err(415, 'no_preview', 'Bu arşiv okunamadı')
    return out


HTML_PAGE_MAX = 8 * 1024 * 1024


@router.get('/attachments/{att_id}/entry/{entry}/page')
@router.get('/attachments/{att_id}/page')
def attachment_page(att_id: str, entry: int | None = None, images: int = 1, c: Ctx = Depends(ctx)):
    """HTML ekini sayfa olarak gösterir: yalıtılmış çerçeve içindir. Betikler çalışmaz, formlar gönderilemez, sayfa oturuma erişemez
    (CSP sandbox: ayrı köken); yalnız biçim, yazı ve görseller yüklenir. Bağlantılar yeni sekmede açılır."""
    r = _att(c, att_id, entry)
    if _ext(r['filename']) not in ('html', 'htm', 'xhtml') and r['mime'] not in ('text/html', 'application/xhtml+xml'):
        raise Err(415, 'no_preview', 'Bu dosya bir HTML sayfası değil')
    data = bytes(r['data'][:HTML_PAGE_MAX])
    try:
        text = codecs.getincrementaldecoder('utf-8-sig')().decode(data, final=False)
    except UnicodeDecodeError:
        text = data.decode('cp1254', errors='replace')
    img = 'img-src data: https: http:; media-src data:' if images else 'img-src data:'
    head, style, fonts, base = '<base target="_blank">', "'unsafe-inline'", 'data:', "'none'"
    if 'final' in r:                                    # bağlantı: göreli adresler özgün siteye göre çözülür; biçim ve yazı tipleri oradan yüklenir
        head = f'<base href="{html.escape(r["final"], quote=True)}" target="_blank">'
        style, fonts, base = "'unsafe-inline' https: http:", 'data: https:', 'https: http:'
    return Response(head + text, media_type='text/html; charset=utf-8', headers={
        'Content-Security-Policy': f"default-src 'none'; style-src {style}; {img}; font-src {fonts}; form-action 'none'; base-uri {base}; "
                                   'sandbox allow-popups allow-popups-to-escape-sandbox',
        'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, max-age=600'})


_LINK_ERR = {'bad_url': 'Bağlantı adresi geçersiz', 'blocked': 'Bu adres iç ağa ait ya da izin verilmeyen bir kapı kullanıyor', 'dns': 'Site adı çözülemedi',
             'too_big': 'İçerik ön izleme için çok büyük (en çok 30 MB)', 'timeout': 'Site zamanında yanıt vermedi', 'tls': 'Sitenin güvenlik sertifikası doğrulanamadı',
             'redirects': 'Bağlantı çok fazla yönlendiriyor', 'failed': 'Siteye bağlanılamadı'}


@router.post('/links/open')
def link_open(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """İletideki bağlantıyı sunucudan getirir (yalnız kullanıcı tıklayınca; çerez gönderilmez, iç ağ adresleri reddedilir) ve ön izleme için
    kısa süre bellekte tutar. Dönen anahtar ek uç noktalarında (/attachments/{anahtar}/…) kullanılır."""
    try:
        item = links.fetch(str(body.get('url') or ''))
    except links.LinkError as e:
        msg = f'Site {e.detail} hata kodu döndürdü' if e.code == 'status' else _LINK_ERR.get(e.code, 'Bağlantı açılamadı')
        raise Err(400 if e.code in ('bad_url', 'blocked') else 502, 'link_' + e.code, msg)
    return {'id': links.put(c.uid, item), 'url': item['url'], 'final': item['final'], 'filename': item['filename'], 'mime': item['mime'], 'size': item['size']}


@router.get('/attachments/{att_id}/entry/{entry}/raw')
@router.get('/attachments/{att_id}/raw')
def attachment_raw(att_id: str, entry: int | None = None, c: Ctx = Depends(ctx)):
    """Başka ön izlemesi olmayan dosyalar için: tür tahmini, ilk baytlar ve içindeki okunabilir metin."""
    r = _att(c, att_id, entry)
    data = bytes(r['data'])
    return {'kind': preview.describe(data), 'mime': r['mime'], 'size': r['size'], 'hex': preview.hexdump(data), 'strings': preview.strings(data)}


@router.get('/attachments/{att_id}/entry/{entry}/text')
@router.get('/attachments/{att_id}/text')
def attachment_text(att_id: str, entry: int | None = None, c: Ctx = Depends(ctx)):
    """Metin dosyalarının ön izlemesi: içerik yalnız kaynak olarak döner (HTML / SVG çalıştırılmaz)."""
    r = _att(c, att_id, entry)
    if _ext(r['filename']) in preview.OFFICE_EXT:                     # LibreOffice yokken: belgenin düz metni
        text = preview.office_text(bytes(r['data']), _ext(r['filename']))
        if not text:
            raise Err(415, 'no_preview', 'Bu belgeden metin çıkarılamadı')
        return {'text': text[:TEXT_PREVIEW_MAX], 'truncated': len(text) > TEXT_PREVIEW_MAX}
    if not (r['mime'].startswith('text/') or r['mime'] in ('application/json', 'application/xml') or _ext(r['filename']) in TEXT_EXT):
        raise Err(415, 'no_preview', 'Bu dosya türü için ön izleme yok')
    data = bytes(r['data'][:TEXT_PREVIEW_MAX])
    if b'\x00' in data[:4096]:
        raise Err(415, 'no_preview', 'Bu dosya türü için ön izleme yok')
    try:      # artımlı çözücü: kesilen son harf hata sayılmaz
        text = codecs.getincrementaldecoder('utf-8-sig')().decode(data, final=False)
    except UnicodeDecodeError:
        text = data.decode('cp1254', errors='replace')
    return {'text': text, 'truncated': r['size'] > TEXT_PREVIEW_MAX}


@router.post('/translate')
def translate_item(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """İletiyi ya da eki çevirir (yalnız kullanıcı isteyince; içerik Anthropic'e gider). Sonuç saklanır."""
    lang = str(body.get('lang') or 'tr')
    mid, aid = _int(body.get('message_id')), _int(body.get('attachment_id'))
    if lang not in translate.LANGS or (mid is None) == (aid is None):
        raise Err(422, 'bad_request', 'Geçersiz çeviri isteği')
    kind, ref = ('m', mid) if mid is not None else ('a', aid)
    if not body.get('again'):
        hit = translate.cached(c.con, kind, ref, lang)
        if hit:
            return hit
    key = aijson.key_if_enabled(c.con)
    if not key:
        raise Err(409, 'ai_off', 'Çeviri yapay zekâ ile yapılır. Önce AI görünümünden yapay zekâyı açın.')
    try:
        if kind == 'm':
            m = c.con.execute('SELECT subject, body_text, body_html FROM messages WHERE id=?', (mid,)).fetchone()
            if not m:
                raise Err(404, 'not_found', 'İleti bulunamadı')
            content, cut = translate.message_content(m)
        else:
            r = _att(c, aid)
            content, cut = translate.file_content(r['filename'] or '', r['mime'] or '', bytes(r['data']), TEXT_EXT)
        return translate.run(c.con, key, kind, ref, lang, content, cut)
    except translate.Unsupported as e:
        raise Err(415, 'no_translation', str(e))
    except aijson.AiError as e:
        raise Err(502, 'ai_error', str(e))


@router.patch('/attachments')
def attachments_edit(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ids = _ids(body)
    folder = _int(body.get('folder_id'))
    if folder is not None:
        _folder(c, folder, 'file')
    c.con.execute(f'UPDATE attachments SET folder_id=? WHERE id IN ({_marks(ids)})', [folder] + ids)
    c.con.commit()
    return {'ok': True}


# ---- kişiler -------------------------------------------------------------------------------------

@router.get('/contacts')
def contacts(c: Ctx = Depends(ctx)):
    emails = {}
    for r in c.con.execute(
            'SELECT e.contact_id, e.email, (SELECT COUNT(DISTINCT message_id) FROM msg_addr WHERE addr=e.email) n, '
            '(SELECT SUM(size) FROM messages WHERE id IN (SELECT message_id FROM msg_addr WHERE addr=e.email)) size FROM contact_emails e ORDER BY e.email'):
        emails.setdefault(r['contact_id'], []).append({'email': r['email'], 'count': r['n'], 'size': r['size'] or 0})
    out = []
    for r in c.con.execute('SELECT * FROM contacts ORDER BY name COLLATE NOCASE'):
        es = emails.get(r['id'], [])
        out.append({'id': r['id'], 'name': r['name'], 'note': r['note'], 'folder_id': r['folder_id'], 'emails': es,
                    'count': sum(e['count'] for e in es), 'size': sum(e['size'] for e in es)})
    return {'contacts': out}


@router.get('/addresses')
def addresses(request: Request, q: str = '', c: Ctx = Depends(ctx)):
    """Rehbere henüz eklenmemiş, iletilerde geçen adresler (en çok yazışılandan aza)."""
    w, a = '', []
    if q.strip():
        w, a = 'AND x.addr LIKE ?', ['%' + q.strip().lower().replace('%', '') + '%']
    rows = c.con.execute(
        "SELECT x.addr, COUNT(*) n, SUM(m.size) size, (SELECT from_name FROM messages WHERE from_addr=x.addr AND from_name!='' LIMIT 1) name "
        'FROM (SELECT DISTINCT x.addr, x.message_id FROM msg_addr x WHERE x.addr NOT IN (SELECT email FROM contact_emails) '
        f'AND x.addr NOT IN (SELECT email FROM accounts) {w}) x JOIN messages m ON m.id=x.message_id GROUP BY x.addr ORDER BY {_order(request.query_params, ADDR_SORT, "count")}, x.addr LIMIT 300', a)
    return {'addresses': [{'email': r['addr'], 'count': r['n'], 'size': r['size'] or 0, 'name': r['name'] or ''} for r in rows]}


def _contact(c, contact_id):
    r = c.con.execute('SELECT * FROM contacts WHERE id=?', (contact_id,)).fetchone()
    if not r:
        raise Err(404, 'not_found', 'Kişi bulunamadı')
    return r


def _set_emails(c, contact_id, emails):
    clean = []
    for e in emails:
        e = str(e).strip().lower()
        if '@' in e and e not in clean:
            clean.append(e)
    c.con.execute('DELETE FROM contact_emails WHERE contact_id=?', (contact_id,))
    for e in clean:
        c.con.execute('INSERT INTO contact_emails(email,contact_id) VALUES(?,?) ON CONFLICT(email) DO UPDATE SET contact_id=excluded.contact_id', (e, contact_id))


@router.post('/contacts')
def contact_add(body: dict = Body(...), c: Ctx = Depends(ctx)):
    name = str(body.get('name') or '').strip()[:120]
    if not name:
        raise Err(422, 'invalid', 'Kişi adı gerekli')
    folder = _int(body.get('folder_id'))
    if folder is not None:
        _folder(c, folder, 'contact')
    cur = c.con.execute('INSERT INTO contacts(name,note,folder_id,created) VALUES(?,?,?,?)', (name, str(body.get('note') or '')[:2000], folder, dbm.now()))
    _set_emails(c, cur.lastrowid, body.get('emails') or [])
    c.con.commit()
    return {'id': cur.lastrowid}


@router.patch('/contacts/{contact_id}')
def contact_edit(contact_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    _contact(c, contact_id)
    if 'name' in body:
        name = str(body['name'] or '').strip()[:120]
        if not name:
            raise Err(422, 'invalid', 'Kişi adı gerekli')
        c.con.execute('UPDATE contacts SET name=? WHERE id=?', (name, contact_id))
    if 'note' in body:
        c.con.execute('UPDATE contacts SET note=? WHERE id=?', (str(body['note'] or '')[:2000], contact_id))
    if 'folder_id' in body:
        folder = _int(body['folder_id'])
        if folder is not None:
            _folder(c, folder, 'contact')
        c.con.execute('UPDATE contacts SET folder_id=? WHERE id=?', (folder, contact_id))
    if 'emails' in body:
        _set_emails(c, contact_id, body['emails'] or [])
    if body.get('add_email'):
        e = str(body['add_email']).strip().lower()
        if '@' in e:
            c.con.execute('INSERT INTO contact_emails(email,contact_id) VALUES(?,?) ON CONFLICT(email) DO UPDATE SET contact_id=excluded.contact_id', (e, contact_id))
    c.con.commit()
    return {'ok': True}


@router.delete('/contacts/{contact_id}')
def contact_delete(contact_id: int, c: Ctx = Depends(ctx)):
    c.con.execute('DELETE FROM contacts WHERE id=?', (contact_id,))
    c.con.commit()
    return {'ok': True}


# ---- projeler ------------------------------------------------------------------------------------

def _project(c, project_id):
    r = c.con.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone()
    if not r:
        raise Err(404, 'not_found', 'Proje bulunamadı')
    return r


def _project_name(c, body, skip=None):
    name = re.sub(r'\s+', ' ', str(body.get('name') or '')).strip()[:120]
    if not name:
        raise Err(422, 'invalid', 'Proje adı gerekli')
    if any(projects.fold(r['name']) == projects.fold(name) and r['id'] != skip for r in c.con.execute('SELECT id, name FROM projects')):
        raise Err(409, 'exists', 'Bu adda bir proje zaten var')
    return name


@router.get('/projects')
def project_list(c: Ctx = Depends(ctx)):
    """Projeler (ileti sayısı, okunmamış, boyut, son ileti) ve reddedilmemiş aday projeler."""
    rows = c.con.execute(
        'SELECT p.id, p.name, p.note, COUNT(m.id) count, COALESCE(SUM(m.seen=0),0) unread, COALESCE(SUM(m.size),0) size, MAX(m.date) last FROM projects p '
        'LEFT JOIN project_messages x ON x.project_id=p.id LEFT JOIN messages m ON m.id=x.message_id AND m.deleted=0 AND m.draft=0 '
        'GROUP BY p.id ORDER BY p.name COLLATE NOCASE').fetchall()
    cands = [{'id': r['id'], 'name': r['name'], 'count': r['n'], 'threads': r['threads'], 'people': r['people'], 'first': r['first'], 'last': r['last'],
              'samples': json.loads(r['samples'] or '[]')}
             for r in c.con.execute('SELECT * FROM project_candidates WHERE dismissed=0 ORDER BY score DESC')]
    scanned = c.con.execute('SELECT MAX(created) FROM project_candidates').fetchone()[0]
    return {'projects': [dict(r) for r in rows], 'candidates': cands, 'job': projects.job_state(c.uid), 'scanned': scanned,
            'ai': bool(aijson.key_if_enabled(c.con))}


@router.post('/projects')
def project_add(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Yeni proje. candidate_id verilirse adayın iletileri projeye bağlanır ve aday listeden kalkar."""
    name = _project_name(c, body)
    cur = c.con.execute('INSERT INTO projects(name,note,created) VALUES(?,?,?)', (name, str(body.get('note') or '')[:2000], dbm.now()))
    pid, cid = cur.lastrowid, _int(body.get('candidate_id'))
    if cid is not None:
        c.con.execute('INSERT OR IGNORE INTO project_messages(project_id,message_id) SELECT ?, m.id FROM messages m '
                      'WHERE m.id IN (SELECT value FROM json_each((SELECT mids FROM project_candidates WHERE id=?)))', (pid, cid))
        c.con.execute('DELETE FROM project_candidates WHERE id=?', (cid,))
    c.con.commit()
    return {'id': pid}


@router.patch('/projects/{project_id}')
def project_edit(project_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    _project(c, project_id)
    if 'name' in body:
        c.con.execute('UPDATE projects SET name=? WHERE id=?', (_project_name(c, body, project_id), project_id))
    if 'note' in body:
        c.con.execute('UPDATE projects SET note=? WHERE id=?', (str(body['note'] or '')[:2000], project_id))
    c.con.commit()
    return {'ok': True}


@router.delete('/projects/{project_id}')
def project_delete(project_id: int, c: Ctx = Depends(ctx)):
    """Projeyi siler; iletiler silinmez, yalnız projeyle bağları kalkar."""
    c.con.execute('DELETE FROM projects WHERE id=?', (project_id,))
    c.con.commit()
    return {'ok': True}


@router.post('/projects/{project_id}/messages')
def project_messages_set(project_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    """İletileri projeye ekler; remove: true ile projeden çıkarır."""
    _project(c, project_id)
    ids = _ids(body)
    if body.get('remove'):
        c.con.execute(f'DELETE FROM project_messages WHERE project_id=? AND message_id IN ({_marks(ids)})', [project_id] + ids)
    else:
        c.con.execute(f'INSERT OR IGNORE INTO project_messages(project_id,message_id) SELECT ?, id FROM messages WHERE id IN ({_marks(ids)})', [project_id] + ids)
    c.con.commit()
    return {'ok': True}


@router.post('/projects/candidates/scan')
def project_scan(c: Ctx = Depends(ctx)):
    """Bütün iletilerin konu başlıklarını proje adı adayları için tarar (yalnız kullanıcı isteyince)."""
    projects.start(c.uid)
    return {'job': projects.job_state(c.uid)}


@router.delete('/projects/candidates/{candidate_id}')
def project_candidate_dismiss(candidate_id: int, c: Ctx = Depends(ctx)):
    """Adayı reddeder; sonraki taramalarda yeniden önerilmez."""
    c.con.execute("UPDATE project_candidates SET dismissed=1, mids='[]', samples='[]' WHERE id=?", (candidate_id,))
    c.con.commit()
    return {'ok': True}


# ---- alışveriş -----------------------------------------------------------------------------------

@router.get('/shopping')
def shopping_list(c: Ctx = Depends(ctx)):
    """Bir şey satın alınan firmalar (reklam gönderenler değil) ve tarama durumu."""
    if shopping.job_state(c.uid)['state'] not in ('running', 'error') and shopping.may_auto(c.uid) and shopping.stale(c.con):          # yeni gelen / silinen iletiler: alışverişler arka planda yeniden kurulur
        shopping.start(c.uid)
    return {'vendors': shopping.vendors(c.con), 'pending': shopping.pending(c.con), 'job': shopping.job_state(c.uid), 'ai': bool(aijson.key_if_enabled(c.con)),
            'ai_checked': c.con.execute('SELECT COUNT(*) FROM shop_ai').fetchone()[0],
            'hidden': [r['vendor'] for r in c.con.execute('SELECT vendor FROM shop_hidden ORDER BY vendor')]}


@router.get('/shopping/orders')
def shopping_orders(vendor: str = '', c: Ctx = Depends(ctx)):
    """Tekil alışverişler (sipariş + kargo + fatura iletileri tek kayıt); tutarlar özgün para biriminde ve o günkü TCMB kuruyla TL olarak."""
    return {'orders': shopping.orders(c.con, vendor.lower()[:255] or None)}


@router.post('/shopping/orders/{order_id}/amount')
def shopping_order_amount(order_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Alışverişin tutarını elle düzeltir ({amount, cur}), yok sayar ({amount: null}) ya da iletiden okunana döner ({reset: true})."""
    if not c.con.execute('SELECT 1 FROM orders WHERE id=?', (order_id,)).fetchone():
        raise Err(404, 'not_found', 'Alışveriş bulunamadı')
    if body.get('reset'):
        c.con.execute('DELETE FROM order_fix WHERE id=?', (order_id,))
    else:
        amount, cur = body.get('amount'), str(body.get('cur') or 'TRY').upper()[:3]
        if amount is not None:
            try:
                amount = float(amount)
            except (TypeError, ValueError):
                raise Err(422, 'invalid', 'Tutar sayı olmalı')
            if not 0 < amount < 1e9 or not (len(cur) == 3 and cur.isalpha()):
                raise Err(422, 'invalid', 'Tutar ya da para birimi geçersiz')
        c.con.execute('INSERT OR REPLACE INTO order_fix(id,amount,cur) VALUES(?,?,?)', (order_id, amount, cur if amount is not None else ''))
    c.con.commit()
    shopping.build_orders(c.con)
    return {'ok': True}


@router.post('/shopping/scan')
def shopping_scan(body: dict = Body(default={}), c: Ctx = Depends(ctx)):
    if body.get('ai') and not aijson.key_if_enabled(c.con):
        raise Err(409, 'ai_off', 'AI kapalı. Önce AI ayarlarından açın.')
    shopping.start(c.uid, reset=bool(body.get('reset')), ai=bool(body.get('ai')))
    return {'job': shopping.job_state(c.uid)}


@router.post('/shopping/hidden')
def shopping_hide(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Firmayı alışveriş listesinden gizler (hide: false ile geri getirir; vendor verilmezse hepsini geri getirir)."""
    vendor = str(body.get('vendor') or '').lower()[:255]
    if body.get('hide', True) and vendor:
        c.con.execute('INSERT OR IGNORE INTO shop_hidden(vendor) VALUES(?)', (vendor,))
    elif vendor:
        c.con.execute('DELETE FROM shop_hidden WHERE vendor=?', (vendor,))
    else:
        c.con.execute('DELETE FROM shop_hidden')
    c.con.commit()
    shopping.build_orders(c.con, fetch=False)                # firma listesi değişti: alışverişler yeniden kurulur (kur yalnız önbellekten)
    return {'ok': True}


# ---- takvim --------------------------------------------------------------------------------------

def _event_fields(body, partial=False):
    out = {}
    if 'title' in body or not partial:
        out['title'] = str(body.get('title') or '').strip()[:200]
        if not out['title']:
            raise Err(422, 'invalid', 'Başlık gerekli')
    if 'start' in body or not partial:
        out['start'] = _int(body.get('start'))
        if out['start'] is None:
            raise Err(422, 'invalid', 'Başlangıç zamanı gerekli')
    if 'end' in body or not partial:
        out['end'] = _int(body.get('end'), out.get('start'))
    if 'all_day' in body:
        out['all_day'] = int(bool(body['all_day']))
    if 'note' in body:
        out['note'] = str(body['note'] or '')[:5000]
    if 'remind_at' in body:
        out['remind_at'] = _int(body['remind_at'])
        out['reminded'] = 0
    if 'reminded' in body:
        out['reminded'] = int(bool(body['reminded']))
    if 'start' in out and 'end' in out and out['end'] is not None and out['end'] < out['start']:
        out['end'] = out['start']
    return out


@router.get('/events')
def events(start: int = 0, end: int = 2 ** 40, q: str = '', c: Ctx = Depends(ctx)):
    w, a = 'e.start<? AND e.end>=? AND NOT (e.auto=1 AND COALESCE(m.deleted,0)=1)', [end, start]
    if q.strip():
        w += ' AND e.title LIKE ?'
        a.append('%' + q.strip().replace('%', '') + '%')
    rows = c.con.execute(f'SELECT e.*, m.subject msg_subject FROM events e LEFT JOIN messages m ON m.id=e.message_id WHERE {w} ORDER BY e.start LIMIT 2000', a)
    return {'events': [dict(r) for r in rows]}


@router.get('/agenda')
def agenda_state(c: Ctx = Depends(ctx)):
    """İletilerden kendiliğinden bulunan takvim önerilerinin durumu."""
    return {'pending': agenda.pending(c.con), 'job': agenda.job_state(c.uid), 'counts': agenda.counts(c.con)}


@router.post('/agenda/scan')
def agenda_scan(body: dict = Body(default={}), c: Ctx = Depends(ctx)):
    """Taranmamış iletileri tarar; reset ile önceki öneriler silinip baştan taranır. tz: tarayıcının saat dilimi."""
    if body.get('tz') and agenda.set_zone(c.con, body['tz']):
        c.con.commit()
    agenda.start(c.uid, reset=bool(body.get('reset')))
    return {'job': agenda.job_state(c.uid)}


@router.get('/events/due')
def events_due(c: Ctx = Depends(ctx)):
    rows = c.con.execute('SELECT id, title, start, message_id FROM events WHERE reminded=0 AND remind_at IS NOT NULL AND remind_at<=? ORDER BY remind_at LIMIT 20',
                         (dbm.now(),))
    return {'events': [dict(r) for r in rows]}


@router.post('/events')
def event_add(body: dict = Body(...), c: Ctx = Depends(ctx)):
    f = _event_fields(body)
    mid = _int(body.get('message_id'))
    if mid is not None:
        _message(c, mid)
    cur = c.con.execute('INSERT INTO events(message_id,title,note,start,end,all_day,remind_at,created) VALUES(?,?,?,?,?,?,?,?)',
                        (mid, f['title'], f.get('note', ''), f['start'], f['end'], f.get('all_day', 0), f.get('remind_at'), dbm.now()))
    c.con.commit()
    return {'id': cur.lastrowid}


@router.patch('/events/{event_id}')
def event_edit(event_id: int, body: dict = Body(...), c: Ctx = Depends(ctx)):
    f = _event_fields(body, partial=True)
    for k, v in f.items():
        c.con.execute(f'UPDATE events SET {k}=? WHERE id=?', (v, event_id))
    if f:
        c.con.execute('UPDATE events SET auto=0 WHERE id=?', (event_id,))        # kullanıcı düzenledi: artık onaylanmış etkinlik
    c.con.commit()
    return {'ok': True}


@router.delete('/events/{event_id}')
def event_delete(event_id: int, c: Ctx = Depends(ctx)):
    c.con.execute('DELETE FROM events WHERE id=?', (event_id,))
    c.con.commit()
    return {'ok': True}


# ---- arama ---------------------------------------------------------------------------------------

@router.get('/search')
def search(q: str, c: Ctx = Depends(ctx)):
    q = q.strip()
    if len(q) < 2:
        return {'messages': [], 'total': 0, 'contacts': [], 'files': [], 'events': []}
    like = '%' + q.replace('%', '') + '%'
    fq = store.fts_query(q)
    msgs, total = [], 0
    if fq:
        total = c.con.execute('SELECT COUNT(*) FROM messages m WHERE m.deleted=0 AND m.id IN (SELECT rowid FROM msg_fts WHERE msg_fts MATCH ?)', (fq,)).fetchone()[0]
        msgs = [_row(r) for r in c.con.execute(
            f'SELECT {LIST_COLS} FROM messages m WHERE m.deleted=0 AND m.id IN (SELECT rowid FROM msg_fts WHERE msg_fts MATCH ?) ORDER BY m.date DESC LIMIT 100', (fq,))]
    people = [dict(r) for r in c.con.execute(
        'SELECT DISTINCT c.id, c.name FROM contacts c LEFT JOIN contact_emails e ON e.contact_id=c.id WHERE c.name LIKE ? OR e.email LIKE ? OR c.note LIKE ? LIMIT 30',
        (like, like, like))]
    files = [dict(r) for r in c.con.execute(
        'SELECT a.id, a.filename, a.mime, a.size, a.message_id, m.subject, m.date FROM attachments a JOIN messages m ON m.id=a.message_id '
        'WHERE a.inline=0 AND m.deleted=0 AND a.filename LIKE ? ORDER BY m.date DESC LIMIT 50', (like,))]
    evs = [dict(r) for r in c.con.execute('SELECT id, title, start, message_id FROM events WHERE title LIKE ? OR note LIKE ? ORDER BY start DESC LIMIT 30', (like, like))]
    return {'messages': msgs, 'total': total, 'contacts': people, 'files': files, 'events': evs}


# ---- yazma / gönderme ---------------------------------------------------------------------------

def _recipients(values):
    out = []
    for n, a in getaddresses([str(v) for v in values or [] if str(v).strip()]):
        a = a.strip().lower()
        if re.fullmatch(r'[^@\s<>"]+@[^@\s<>"]+\.[^@\s<>"]+', a):
            out.append((n.strip(), a))
        elif a or n:
            raise Err(422, 'bad_recipient', f'Alıcı adresi geçersiz: {a or n}')
    return out


def _compose(c, payload, files):
    try:
        p = json.loads(payload)
    except ValueError:
        raise Err(422, 'invalid', 'İstek geçersiz')
    acc = _account(c, _int(p.get('account_id'), 0))
    to, cc, bcc = _recipients(p.get('to')), _recipients(p.get('cc')), _recipients(p.get('bcc'))
    atts, size = [], 0
    for f in files or []:
        data = f.file.read(config.MAX_SEND_BYTES + 1)
        atts.append({'filename': (f.filename or 'dosya')[:200], 'mime': f.content_type or 'application/octet-stream', 'data': data})
    keep = [int(i) for i in p.get('keep_att_ids') or []][:50]
    if keep:
        for r in c.con.execute(f'SELECT a.filename, a.mime, b.data FROM attachments a JOIN blobs b ON b.sha=a.sha WHERE a.id IN ({_marks(keep)}) AND a.inline=0', keep):
            atts.append({'filename': r['filename'], 'mime': r['mime'], 'data': bytes(r['data'])})
    size = sum(len(a['data']) for a in atts)
    if size > config.MAX_SEND_BYTES:
        raise Err(413, 'too_large', 'Ekler 25 MB sınırını aşıyor')
    in_reply_to = refs = ''
    if _int(p.get('reply_to_id')) is not None:
        src = _message(c, int(p['reply_to_id']))
        in_reply_to, refs = src['message_id'], src['refs']
    msg, raw = smtpc.build(acc, to, cc, bcc, str(p.get('subject') or '')[:500], str(p.get('html') or '')[:config.MAX_BODY_CHARS], atts, in_reply_to, refs)
    return p, acc, msg, raw, to, cc, bcc


@router.post('/send')
def send(payload: str = Form(...), files: list[UploadFile] = File(default=[]), c: Ctx = Depends(ctx)):
    p, acc, msg, raw, to, cc, bcc = _compose(c, payload, files)
    rcpt = [a for _, a in to + cc + bcc]
    if not rcpt:
        raise Err(422, 'no_recipient', 'En az bir alıcı gerekli')
    try:
        smtpc.send(acc, security.unseal(acc['secret']), msg, rcpt)
    except smtpc.SmtpError as e:
        raise _mail_err(e)
    mid, _ = store.add_message(c.con, acc['id'], raw, seen=1, outgoing=1, bcc=[list(x) for x in bcc])
    if _int(p.get('draft_id')) is not None:
        store.delete_messages(c.con, [r['id'] for r in c.con.execute('SELECT id FROM messages WHERE id=? AND draft=1', (int(p['draft_id']),))])
    c.con.commit()
    if providers.PRESETS.get(acc['provider'], {}).get('saves_sent'):
        sync.start(c.uid, acc['id'])
    else:
        sync.append_sent(c.uid, acc['id'], raw)
    return {'id': mid}


@router.post('/drafts')
def draft_save(payload: str = Form(...), files: list[UploadFile] = File(default=[]), c: Ctx = Depends(ctx)):
    p, acc, msg, raw, to, cc, bcc = _compose(c, payload, files)
    mid, _ = store.add_message(c.con, acc['id'], raw, seen=1, draft=1, bcc=[list(x) for x in bcc])
    if _int(p.get('draft_id')) is not None:
        store.delete_messages(c.con, [r['id'] for r in c.con.execute('SELECT id FROM messages WHERE id=? AND draft=1', (int(p['draft_id']),))])
    c.con.commit()
    return {'id': mid}
