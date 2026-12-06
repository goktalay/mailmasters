"""IMAP istemcisi: klasör listesi, yeni iletileri bulma, toplu indirme, bayrak yazma, Gönderilenler'e ekleme."""
import base64
import imaplib
import re
import socket
import ssl
import time

from . import config, security

imaplib._MAXLINE = 10_000_000

_LIST = re.compile(rb'\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.*)$', re.S)
_UID = re.compile(rb'UID (\d+)')
_SIZE = re.compile(rb'RFC822\.SIZE (\d+)')
_FLAGS = re.compile(rb'FLAGS \(([^)]*)\)')
_DATE = re.compile(rb'INTERNALDATE "([^"]+)"')

ROLE_FLAGS = {'\\sent': 'sent', '\\drafts': 'drafts', '\\trash': 'trash', '\\junk': 'junk', '\\all': 'all',
              '\\archive': 'archive', '\\flagged': 'flagged', '\\important': 'important'}
ROLE_NAMES = (('sent', ('sent', 'gönderil', 'gonderil')), ('drafts', ('draft', 'taslak')), ('trash', ('trash', 'deleted', 'çöp', 'cop', 'silinmi')),
              ('junk', ('junk', 'spam', 'gereksiz', 'önemsiz')), ('archive', ('archive', 'arşiv', 'arsiv')))


class ImapError(Exception):
    def __init__(self, code, detail=''):
        super().__init__(code)
        self.code, self.detail = code, detail


def utf7_decode(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == '&':
            j = s.find('-', i)
            if j < 0:
                out.append(s[i:])
                break
            if j == i + 1:
                out.append('&')
            else:
                b = s[i + 1:j].replace(',', '/')
                try:
                    out.append(base64.b64decode(b + '=' * (-len(b) % 4)).decode('utf-16-be'))
                except Exception:
                    out.append(s[i:j + 1])
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def utf7_encode(s):
    out, buf = [], []

    def flush():
        if buf:
            b = base64.b64encode(''.join(buf).encode('utf-16-be')).decode().rstrip('=').replace('/', ',')
            out.append('&' + b + '-')
            buf.clear()
    for ch in s:
        if 0x20 <= ord(ch) <= 0x7e:
            flush()
            out.append('&-' if ch == '&' else ch)
        else:
            buf.append(ch)
    flush()
    return ''.join(out)


def quote(path):
    return '"' + utf7_encode(path).replace('\\', '\\\\').replace('"', '\\"') + '"'


def _unquote(b):
    b = b.strip()
    if len(b) >= 2 and b[:1] == b'"' and b[-1:] == b'"':
        b = re.sub(rb'\\(.)', rb'\1', b[1:-1])
    return b.decode('utf-8', 'replace')


class _Plain(imaplib.IMAP4):
    def __init__(self, host, port, ip, timeout):
        self._ip = ip
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout):
        return socket.create_connection((self._ip, self.port), timeout)


class _Tls(_Plain):
    def _create_socket(self, timeout):
        sock = super()._create_socket(timeout)
        return ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)


def role_of(flags, path):
    for f in flags:
        if f.lower() in ROLE_FLAGS:
            return ROLE_FLAGS[f.lower()]
    if path.upper() == 'INBOX':
        return 'inbox'
    leaf = path.lower()
    for role, words in ROLE_NAMES:
        if any(w in leaf for w in words):
            return role
    return ''


class Imap:
    def __init__(self, acc, password):
        """acc: imap_host, imap_port, imap_sec ('ssl' | 'starttls' | 'none'), username"""
        try:
            ip = security.vet_host(acc['imap_host'], acc['imap_port'], security.IMAP_PORTS)
        except security.HostError as e:
            raise ImapError(str(e))
        try:
            cls = _Tls if acc['imap_sec'] == 'ssl' else _Plain
            self.m = cls(acc['imap_host'], int(acc['imap_port']), ip, config.NET_TIMEOUT_S)
            if acc['imap_sec'] == 'starttls':
                self.m.starttls(ssl.create_default_context())
        except (OSError, imaplib.IMAP4.error) as e:
            raise ImapError('connect_failed', str(e)[:200])
        try:
            self.m._encoding = 'utf-8'   # ASCII dışı parola / kullanıcı adı (imaplib varsayılanı ascii: UnicodeEncodeError)
            self.m.login(acc['username'], password)
        except (imaplib.IMAP4.error, UnicodeError) as e:
            self.close()
            raise ImapError('auth_failed', str(e)[:200])
        except OSError as e:
            raise ImapError('connect_failed', str(e)[:200])
        self.selected = None

    def close(self):
        try:
            self.m.logout()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _ok(self, res, what):
        typ, data = res
        if typ != 'OK':
            raise ImapError('imap_failed', f'{what}: {data!r}'[:200])
        return data

    def folders(self):
        out = []
        for item in self._ok(self.m.list(), 'LIST'):
            if item is None:
                continue
            literal = None
            if isinstance(item, tuple):
                item, literal = item[0], item[1]
            mt = _LIST.match(item)
            if not mt:
                continue
            flags = mt.group('flags').decode('ascii', 'replace').split()
            if any(f.lower() in ('\\noselect', '\\nonexistent') for f in flags):
                continue
            raw = literal.decode('utf-8', 'replace') if literal is not None else _unquote(mt.group('name'))
            path = utf7_decode(raw)
            delim = '' if mt.group('delim') == b'NIL' else _unquote(mt.group('delim'))
            out.append({'path': path, 'delim': delim, 'role': role_of(flags, path),
                        'name': path.split(delim)[-1] if delim else path})
        return out

    def status(self, path):
        try:
            data = self._ok(self.m.status(quote(path), '(MESSAGES UIDVALIDITY)'), 'STATUS')
        except imaplib.IMAP4.error as e:
            raise ImapError('imap_failed', str(e)[:200])
        text = b' '.join(d if isinstance(d, bytes) else b' '.join(d) for d in data if d)
        g = lambda k: int(m.group(1)) if (m := re.search(k + rb' (\d+)', text)) else 0
        return {'messages': g(rb'MESSAGES'), 'uidvalidity': g(rb'UIDVALIDITY')}

    def select(self, path, readonly=True):
        if self.selected == (path, readonly):
            return
        try:
            self._ok(self.m.select(quote(path), readonly=readonly), 'SELECT')
        except imaplib.IMAP4.error as e:
            raise ImapError('imap_failed', str(e)[:200])
        self.selected = (path, readonly)

    def uids(self, since=None):
        crit = 'ALL' if not since else 'SINCE ' + time.strftime('%d-', time.gmtime(since)) + \
            ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')[time.gmtime(since).tm_mon - 1] + \
            time.strftime('-%Y', time.gmtime(since))
        data = self._ok(self.m.uid('SEARCH', None, crit), 'SEARCH')
        return sorted(int(x) for d in data if d for x in d.split())

    def meta(self, uids):
        """{uid: {'size', 'seen', 'flagged', 'internaldate'}}"""
        out = {}
        if not uids:
            return out
        for item in self._ok(self.m.uid('FETCH', ','.join(map(str, uids)), '(UID FLAGS RFC822.SIZE INTERNALDATE)'), 'FETCH'):
            line = item[0] if isinstance(item, tuple) else item
            if not line:
                continue
            u = _UID.search(line)
            if not u:
                continue
            flags = (_FLAGS.search(line).group(1).decode('ascii', 'replace').lower().split() if _FLAGS.search(line) else [])
            size = _SIZE.search(line)
            date = None
            d = _DATE.search(line)
            if d:
                try:
                    date = int(time.mktime(imaplib.Internaldate2tuple(b'INTERNALDATE "' + d.group(1) + b'"')))
                except Exception:
                    date = None
            out[int(u.group(1))] = {'size': int(size.group(1)) if size else 0, 'seen': int('\\seen' in flags),
                                    'flagged': int('\\flagged' in flags), 'internaldate': date}
        return out

    def bodies(self, uids):
        """{uid: ham ileti}"""
        out = {}
        if not uids:
            return out
        data = self._ok(self.m.uid('FETCH', ','.join(map(str, uids)), '(UID BODY.PEEK[])'), 'FETCH')
        for i, item in enumerate(data):
            if not isinstance(item, tuple):
                continue
            u = _UID.search(item[0])
            if not u and i + 1 < len(data) and isinstance(data[i + 1], bytes):
                u = _UID.search(data[i + 1])
            if u:
                out[int(u.group(1))] = item[1]
        return out

    def headers(self, uids):
        """{uid: yalnız yol başlıkları (Received, X-Originating-IP...)} — ileti gövdesi indirilmez"""
        out = {}
        if not uids:
            return out
        data = self._ok(self.m.uid('FETCH', ','.join(map(str, uids)), '(UID BODY.PEEK[HEADER.FIELDS (RECEIVED X-ORIGINATING-IP X-SENDER-IP X-SOURCE-IP)])'), 'FETCH')
        for i, item in enumerate(data):
            if not isinstance(item, tuple):
                continue
            u = _UID.search(item[0])
            if not u and i + 1 < len(data) and isinstance(data[i + 1], bytes):
                u = _UID.search(data[i + 1])
            if u:
                out[int(u.group(1))] = item[1]
        return out

    def set_flag(self, path, uid, flag, on):
        self.select(path, readonly=False)
        self._ok(self.m.uid('STORE', str(int(uid)), '+FLAGS.SILENT' if on else '-FLAGS.SILENT', f'({flag})'), 'STORE')

    def append(self, path, raw, seen=True):
        self._ok(self.m.append(quote(path), '(\\Seen)' if seen else None, None, raw), 'APPEND')


def _guarded(fn):
    """Bağlantı kopması, zaman aşımı ya da protokol hatası her zaman ImapError olarak çıkar (çağıranlar yalnız onu bekler)."""
    def wrapper(self, *a, **kw):
        try:
            return fn(self, *a, **kw)
        except ImapError:
            raise
        except (OSError, imaplib.IMAP4.error, UnicodeError, ValueError) as e:
            raise ImapError('imap_failed', f'{fn.__name__}: {e}'[:200])
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


for _n, _f in list(vars(Imap).items()):
    if callable(_f) and not _n.startswith('_') and _n != 'close':
        setattr(Imap, _n, _guarded(_f))
