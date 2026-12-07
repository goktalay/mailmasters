"""İletideki bağlantının uygulama içinde ön izlenmesi.

Bağlantı yalnız kullanıcı tıklayınca, sunucudan getirilir: çerez ya da kimlik gönderilmez, iç ağ adresleri reddedilir
(her yönlendirme adımı yeniden denetlenir ve denetlenen IP'ye bağlanılır), boyut ve süre sınırlıdır.
İçerik diske yazılmaz; kısa süre bellekte tutulur ve ek ön izlemesiyle aynı kurallarla gösterilir.
"""
import hashlib
import http.client
import mimetypes
import re
import secrets
import socket
import ssl
import threading
import time
import zlib
from collections import OrderedDict
from email.message import Message
from urllib.parse import unquote, urljoin, urlsplit

from . import security

MAX_BYTES = 30 * 1024 * 1024
MAX_REDIRECTS = 5
TIMEOUT = 10                 # tek ağ işlemi
DEADLINE = 25                # bütün getirme
TTL = 30 * 60
PER_USER = 6
TOTAL_BYTES = 300 * 1024 * 1024
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 MailMastersPreview'

_MAGIC = ((b'%PDF-', 'application/pdf'), (b'\x89PNG\r\n', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'), (b'GIF8', 'image/gif'),
          (b'PK\x03\x04', 'application/zip'), (b'Rar!', 'application/vnd.rar'))
_META_CHARSET = re.compile(rb'<meta[^>]+charset\s*=\s*["\']?\s*([\w.:-]+)', re.I)
_BAD_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]+')


class LinkError(Exception):
    def __init__(self, code, detail=''):
        super().__init__(code)
        self.code, self.detail = code, detail


class _Http(http.client.HTTPConnection):
    """Adı yeniden çözmeden, denetlenmiş IP'ye bağlanır."""
    def __init__(self, host, port, ip):
        super().__init__(host, port, timeout=TIMEOUT)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _Https(_Http):
    def connect(self):
        super().connect()
        self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)


def _one(url):
    """Tek istek: (durum, başlıklar, gövde | None, yönlendirme adresi | None)"""
    u = urlsplit(url)
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise LinkError('bad_url')
    try:
        port = u.port or (443 if u.scheme == 'https' else 80)
    except ValueError:
        raise LinkError('bad_url')
    try:
        ip = security.vet_host(u.hostname, port, (80, 443))
    except security.HostError as e:
        raise LinkError({'private_host': 'blocked', 'bad_port': 'blocked', 'bad_host': 'bad_url'}.get(str(e), 'dns'))
    host = u.hostname.encode('idna').decode() if not u.hostname.isascii() else u.hostname
    conn = (_Https if u.scheme == 'https' else _Http)(host, port, ip)
    try:
        path = (u.path or '/') + ('?' + u.query if u.query else '')
        conn.request('GET', path, headers={'User-Agent': UA, 'Accept': '*/*', 'Accept-Language': 'tr,en;q=0.8', 'Accept-Encoding': 'gzip, deflate'})
        res = conn.getresponse()
        if res.status in (301, 302, 303, 307, 308) and res.getheader('Location'):
            return res.status, res.headers, None, urljoin(url, res.getheader('Location').strip())
        if res.status >= 400:
            raise LinkError('status', str(res.status))
        end, raw = time.monotonic() + DEADLINE, bytearray()
        while True:
            chunk = res.read(65536)
            if not chunk:
                break
            raw += chunk
            if len(raw) > MAX_BYTES:
                raise LinkError('too_big')
            if time.monotonic() > end:
                raise LinkError('timeout')
        enc = (res.getheader('Content-Encoding') or '').lower()
        if enc in ('gzip', 'x-gzip', 'deflate'):
            d = zlib.decompressobj(47 if enc != 'deflate' or raw[:1] == b'\x78' else -15)
            try:
                data = d.decompress(bytes(raw), MAX_BYTES + 1)
            except zlib.error:
                raise LinkError('failed')
            if len(data) > MAX_BYTES:
                raise LinkError('too_big')
        else:
            data = bytes(raw)
        return res.status, res.headers, data, None
    except ssl.SSLError:
        raise LinkError('tls')
    except (socket.timeout, TimeoutError):
        raise LinkError('timeout')
    except (OSError, http.client.HTTPException):
        raise LinkError('failed')
    finally:
        conn.close()


def _name(headers, url, mime):
    name = ''
    cd = headers.get('Content-Disposition')
    if cd:
        m = Message()
        m['Content-Disposition'] = cd
        try:
            name = m.get_filename() or ''
        except Exception:
            name = ''
    if not name:
        name = unquote(urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1])
    name = _BAD_NAME.sub('_', name).strip(' ._')[:150]
    if not name:
        name = urlsplit(url).hostname or 'sayfa'
    known = mimetypes.guess_type(name)[0]
    if mime and known != mime:                      # uzantı yok ya da türü tutmuyor (ör. invoice.php → PDF)
        ext = {'text/html': '.html', 'application/pdf': '.pdf', 'image/jpeg': '.jpg', 'text/plain': '.txt'}.get(mime) or mimetypes.guess_extension(mime) or ''
        if ext and not name.lower().endswith(ext):
            name += ext
    return name


def fetch(url):
    """Bağlantıyı getirir → {url, final, filename, mime, size, sha, data}"""
    url = (url or '').strip()
    if len(url) > 4000:
        raise LinkError('bad_url')
    cur = url
    for _ in range(MAX_REDIRECTS + 1):
        status, headers, data, nxt = _one(cur)
        if nxt is None:
            break
        cur = nxt
    else:
        raise LinkError('redirects')
    ctype = (headers.get('Content-Type') or '').split(';')[0].strip().lower()
    for magic, mt in _MAGIC:
        if data.startswith(magic) and (mt != 'application/zip' or ctype in ('', 'application/octet-stream', 'binary/octet-stream')):
            ctype = mt
            break
    if ctype in ('', 'application/octet-stream', 'binary/octet-stream', 'application/force-download', 'application/download'):
        guess = mimetypes.guess_type(urlsplit(cur).path)[0]
        head = data[:2000].lstrip().lower()
        ctype = guess or ('text/html' if head.startswith((b'<!doctype html', b'<html')) else 'application/octet-stream')
    if ctype in ('text/html', 'application/xhtml+xml'):       # sayfa UTF-8 olarak saklanır
        cs = headers.get_content_charset() or ''
        if not cs:
            m = _META_CHARSET.search(data[:4096])
            cs = m.group(1).decode('ascii', 'replace') if m else ''
        if cs and cs.lower().replace('_', '-') not in ('utf-8', 'utf8'):
            try:
                data = data.decode(cs, errors='replace').encode('utf-8')
            except LookupError:
                pass
        ctype = 'text/html'
    return {'url': url, 'final': cur, 'filename': _name(headers, cur, ctype), 'mime': ctype, 'size': len(data),
            'sha': hashlib.sha256(data).hexdigest(), 'data': data}


_lock = threading.Lock()
_cache = OrderedDict()        # anahtar → (uid, zaman, kayıt)


def put(uid, item):
    key = 'L' + secrets.token_urlsafe(12)
    now = time.time()
    with _lock:
        for k in [k for k, (_, at, _i) in _cache.items() if now - at > TTL]:
            del _cache[k]
        mine = [k for k, (u, _a, _i) in _cache.items() if u == uid]
        for k in mine[:max(0, len(mine) - PER_USER + 1)]:
            del _cache[k]
        _cache[key] = (uid, now, item)
        while len(_cache) > 1 and sum(i['size'] for _u, _a, i in _cache.values()) > TOTAL_BYTES:
            _cache.popitem(last=False)
    return key


def get(uid, key):
    with _lock:
        got = _cache.get(key)
        if not got or got[0] != uid or time.time() - got[1] > TTL:
            return None
        return got[2]
