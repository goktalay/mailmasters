"""Harita görünümü için konum çıkarma. Üç kaynak, hepsi sunucu içinde işlenir (hiçbir IP, adres ya da fotoğraf dışarı gönderilmez):

- photo: JPEG eklerindeki GPS bilgisi (EXIF) — kesin konum, çekim tarihiyle.
- link : ileti metnindeki harita bağlantıları ve koordinatlar.
- ip   : iletinin geldiği IP ("Received" / "X-Originating-IP" başlıkları), yerel IP konum veritabanıyla şehir düzeyinde.
         Büyük sağlayıcılar (Gmail, Outlook...) gönderenin IP'sini yazmaz; o durumda görünen sağlayıcının sunucusudur ('provider').
         Veritabanı bugünkü durumu gösterir: eski iletide IP o tarihte başka yerde olmuş olabilir.
"""
import ipaddress
import logging
import mmap
import re
import struct
import threading
import time
from email.parser import BytesHeaderParser
from html import unescape
from urllib.parse import unquote

from . import config, security
from . import db as dbm
from .imapc import Imap, ImapError

log = logging.getLogger('mm.geo')
MAX_PLACES = 12                       # ileti başına en çok konum
HEADER_BATCH = 200

# ---- IP konum veritabanı (MaxMind DB biçimi; DB-IP City Lite ya da GeoLite2 City) -----------------------------------------

_MARK = b'\xab\xcd\xefMaxMind.com'


class Mmdb:
    """MMDB okuyucu (salt okunur, mmap). Yalnız gereken alanlar çözülür."""

    def __init__(self, path):
        self.f = open(path, 'rb')
        self.m = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        at = self.m.rfind(_MARK, max(0, len(self.m) - 131072))
        if at < 0:
            raise ValueError('MMDB imzası yok')
        meta, _ = self._decode(at + len(_MARK), at + len(_MARK))
        self.nodes, self.rec, self.ipv = meta['node_count'], meta['record_size'], meta['ip_version']
        if self.rec not in (24, 28, 32):
            raise ValueError('desteklenmeyen kayıt boyutu')
        self.tree = self.nodes * self.rec // 4
        self.data = self.tree + 16
        self.built = meta.get('build_epoch', 0)
        self.kind = meta.get('database_type', '')
        self._v4 = None

    def close(self):
        self.m.close()
        self.f.close()

    def _node(self, n, bit):
        m, o = self.m, n * self.rec // 4
        if self.rec == 24:
            o += 3 * bit
            return int.from_bytes(m[o:o + 3], 'big')
        if self.rec == 28:
            if bit:
                return ((m[o + 3] & 0x0f) << 24) | int.from_bytes(m[o + 4:o + 7], 'big')
            return ((m[o + 3] >> 4) << 24) | int.from_bytes(m[o:o + 3], 'big')
        o += 4 * bit
        return int.from_bytes(m[o:o + 4], 'big')

    def _decode(self, at, base):
        m = self.m
        ctrl = m[at]
        at += 1
        kind = ctrl >> 5
        if kind == 1:                                           # işaretçi
            sz = (ctrl >> 3) & 3
            if sz == 0:
                p, at = ((ctrl & 7) << 8) | m[at], at + 1
            elif sz == 1:
                p, at = 2048 + (((ctrl & 7) << 16) | int.from_bytes(m[at:at + 2], 'big')), at + 2
            elif sz == 2:
                p, at = 526336 + (((ctrl & 7) << 24) | int.from_bytes(m[at:at + 3], 'big')), at + 3
            else:
                p, at = int.from_bytes(m[at:at + 4], 'big'), at + 4
            return self._decode(base + p, base)[0], at
        if kind == 0:
            kind, at = 7 + m[at], at + 1
        size = ctrl & 0x1f
        if size == 29:
            size, at = 29 + m[at], at + 1
        elif size == 30:
            size, at = 285 + int.from_bytes(m[at:at + 2], 'big'), at + 2
        elif size == 31:
            size, at = 65821 + int.from_bytes(m[at:at + 3], 'big'), at + 3
        if kind == 7:                                           # eşleme
            out = {}
            for _ in range(size):
                k, at = self._decode(at, base)
                out[k], at = self._decode(at, base)
            return out, at
        if kind == 11:                                          # dizi
            out = []
            for _ in range(size):
                v, at = self._decode(at, base)
                out.append(v)
            return out, at
        if kind == 14:
            return bool(size), at
        raw = m[at:at + size]
        at += size
        if kind == 2:
            return raw.decode('utf-8', 'replace'), at
        if kind == 3:
            return struct.unpack('>d', raw)[0], at
        if kind == 15:
            return struct.unpack('>f', raw)[0], at
        if kind == 8:
            return int.from_bytes(raw, 'big', signed=True), at
        if kind in (5, 6, 9, 10):
            return int.from_bytes(raw, 'big'), at
        return raw, at                                          # bayt dizisi ve bilinmeyen türler

    def get(self, ip):
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return None
        n = 0
        if a.version == 4:
            if self.ipv == 6:
                if self._v4 is None:                            # ::/96 altındaki IPv4 kökü
                    v = 0
                    for _ in range(96):
                        if v >= self.nodes:
                            break
                        v = self._node(v, 0)
                    self._v4 = v
                n = self._v4
            bits = 32
        else:
            if self.ipv == 4:
                return None
            bits = 128
        val = int(a)
        for i in range(bits - 1, -1, -1):
            if n >= self.nodes:
                break
            n = self._node(n, (val >> i) & 1)
        if n <= self.nodes:
            return None
        return self._decode(self.tree + n - self.nodes, self.data)[0]


_db, _db_sig, _db_lock, _cache = None, None, threading.Lock(), {}


def _open():
    """Veritabanını açar; dosya değişmişse (aylık yenileme) yeniden açar. Yoksa None."""
    global _db, _db_sig
    path = config.GEOIP_DB
    try:
        st = path.stat()
    except OSError:
        return None
    sig = (st.st_mtime_ns, st.st_size)
    with _db_lock:
        if sig != _db_sig:
            try:
                new = Mmdb(path)
            except (OSError, ValueError, KeyError, IndexError, struct.error) as e:
                log.warning('IP konum veritabanı açılamadı: %s', e)
                _db, _db_sig = None, sig
                return None
            _db, _db_sig = new, sig                              # eskisi kapatılmaz: başka istek hâlâ okuyor olabilir
            _cache.clear()
        return _db


def geoip_info():
    db = _open()
    return {'ready': bool(db), 'built': db.built if db else 0}


def _name(d):
    names = (d or {}).get('names') or {}
    return names.get('tr') or names.get('en') or ''


def lookup(ip):
    """IP → {'lat', 'lon', 'city', 'country'} ya da None."""
    if ip in _cache:
        return _cache[ip]
    db, out = _open(), None
    if db:
        try:
            r = db.get(ip)
        except (IndexError, KeyError, ValueError, struct.error, RecursionError):
            r = None
        loc = (r or {}).get('location') or {} if isinstance(r, dict) else {}
        if isinstance(loc.get('latitude'), (int, float)) and isinstance(loc.get('longitude'), (int, float)):
            out = {'lat': round(float(loc['latitude']), 4), 'lon': round(float(loc['longitude']), 4),
                   'city': _name(r.get('city')), 'country': _name(r.get('country'))}
        if len(_cache) > 50000:
            _cache.clear()
        _cache[ip] = out
    return out


# ---- iletinin geldiği IP ------------------------------------------------------------------------------------------------------

_IP4 = re.compile(r'(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])')
_IP6 = re.compile(r'\[(?:IPv6:)?([0-9a-fA-F:]{6,39})\]')
_PROVIDERS = ('google.com', 'googlemail.com', 'outlook.com', 'office365', 'hotmail.com', 'microsoft.com', 'yahoo.', 'yahoodns', 'icloud.com', 'apple.com',
              'yandex.', 'amazonses.com', 'sendgrid', 'mailgun', 'mcsv.net', 'mailchimp', 'zoho.', 'protonmail', 'proton.me', 'mail.ru', 'gmx.', 'mandrill', 'sparkpost')
_HEADERS = BytesHeaderParser()


def _public(ip):
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def origin(raw):
    """Ham ileti ya da başlıklardan (bayt) gönderim IP'si: (ip, 'sender' | 'provider') ya da ('', '')."""
    try:
        msg = _HEADERS.parsebytes(raw[:200_000], headersonly=True)
    except Exception:
        return '', ''
    for h in ('X-Originating-IP', 'X-Sender-IP', 'X-Source-IP'):       # web postası / sunucu gönderenin kendi IP'sini açıkça yazmışsa
        m = _IP4.search(str(msg.get(h) or '')) or _IP6.search('[' + str(msg.get(h) or '').strip(' []') + ']')
        if m and _public(m.group(1)):
            return m.group(1), 'sender'
    for line in reversed(msg.get_all('Received') or []):                  # en alttaki satır iletinin yola çıktığı yerdir
        text = ' '.join(str(line).split())
        frm = text.split(' by ', 1)[0]
        for ip in _IP4.findall(frm) + _IP6.findall(frm):
            if _public(ip):
                return ip, ('provider' if any(p in text.lower() for p in _PROVIDERS) else 'sender')
    return '', ''


# ---- metindeki konumlar ---------------------------------------------------------------------------------------------------------

_NUM = r'(-?\d{1,3}\.\d{3,})'
_PAIR = _NUM + r'\s*(?:,|%2C)\s*' + _NUM
_LINKS = [
    re.compile(r'https?://[^\s"\'<>]*?(?:google\.[a-z.]+/maps|maps\.google\.[a-z.]+|goo\.gl/maps)[^\s"\'<>]*?(?:@|[?&](?:q|ll|query|center|destination|daddr)=(?:loc:)?)' + _PAIR, re.I),
    re.compile(r'https?://[^\s"\'<>]*?google\.[a-z.]+/maps[^\s"\'<>]*?!3d' + _NUM + r'!4d' + _NUM, re.I),
    re.compile(r'https?://maps\.apple\.com/[^\s"\'<>]*?[?&](?:ll|sll|q)=' + _PAIR, re.I),
    re.compile(r'https?://[^\s"\'<>]*?openstreetmap\.org/[^\s"\'<>]*?[?&]mlat=' + _NUM + r'&(?:amp;)?mlon=' + _NUM, re.I),
    re.compile(r'https?://[^\s"\'<>]*?openstreetmap\.org/[^\s"\'<>]*?#map=\d+/' + _NUM + '/' + _NUM, re.I),
    re.compile(r'https?://(?:www\.)?(?:yandex\.[a-z.]+/maps|maps\.yandex\.[a-z.]+)[^\s"\'<>]*?[?&](?:ll|pt)=' + _PAIR, re.I),      # Yandex: boylam, enlem
    re.compile(r'\bgeo:' + _PAIR, re.I),
]
_BARE = re.compile(r'(?<![\d.,\w/=-])(-?\d{1,2}\.\d{4,})\s*°?\s*[NK]?\s*,\s*(-?\d{1,3}\.\d{4,})\s*°?\s*[ED]?(?![\d.\w])')


def _ok(lat, lon):
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (abs(lat) < 0.01 and abs(lon) < 0.01)


def links(text, html=''):
    """Metindeki harita bağlantıları ve açık koordinatlar: [(lat, lon, etiket)]"""
    blob = unquote(unescape((text or '') + '\n' + (html or '')))[:400_000]
    out, seen = [], set()

    def add(lat, lon, label):
        try:
            lat, lon = float(lat), float(lon)
        except ValueError:
            return
        key = (round(lat, 4), round(lon, 4))
        if _ok(lat, lon) and key not in seen and len(out) < MAX_PLACES:
            seen.add(key)
            out.append((round(lat, 6), round(lon, 6), label))

    for i, rx in enumerate(_LINKS):
        for m in rx.finditer(blob):
            a, b = m.group(1), m.group(2)
            if i == 5:
                a, b = b, a
            add(a, b, 'Harita bağlantısı' if i != 6 else 'Konum (geo:)')
    for m in _BARE.finditer(text or ''):
        add(m.group(1), m.group(2), 'Metindeki koordinat')
    return out


# ---- fotoğraf GPS'i (JPEG EXIF) ----------------------------------------------------------------------------------------------------

def exif_gps(data):
    """JPEG baytlarından (lat, lon, çekim_zamanı | None) ya da None."""
    if data[:2] != b'\xff\xd8':
        return None
    at, n = 2, min(len(data), 1 << 20)
    tiff = None
    while at + 4 <= n and data[at] == 0xff:
        marker, size = data[at + 1], int.from_bytes(data[at + 2:at + 4], 'big')
        if marker == 0xe1 and data[at + 4:at + 10] == b'Exif\x00\x00':
            tiff = data[at + 10:at + 2 + size]
            break
        if marker in (0xda, 0xd9) or size < 2:
            break
        at += 2 + size
    if not tiff or len(tiff) < 8 or tiff[:2] not in (b'II', b'MM'):
        return None
    e = '<' if tiff[:2] == b'II' else '>'
    try:
        def ifd(off):
            count = struct.unpack_from(e + 'H', tiff, off)[0]
            out = {}
            for i in range(min(count, 200)):
                tag, typ, cnt = struct.unpack_from(e + 'HHI', tiff, off + 2 + i * 12)
                out[tag] = (typ, cnt, off + 2 + i * 12 + 8)
            return out

        def value(entry):
            typ, cnt, pos = entry
            width = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}.get(typ, 0) * cnt
            if not width:
                return None
            if width > 4:
                pos = struct.unpack_from(e + 'I', tiff, pos)[0]
            if typ == 2:
                return tiff[pos:pos + cnt].split(b'\x00')[0].decode('ascii', 'replace')
            if typ == 5:
                vals = [struct.unpack_from(e + 'II', tiff, pos + 8 * i) for i in range(cnt)]
                return [a / b if b else 0.0 for a, b in vals]
            if typ in (3, 4):
                return struct.unpack_from(e + ('H' if typ == 3 else 'I'), tiff, pos)[0]
            return tiff[pos:pos + cnt]

        root = ifd(struct.unpack_from(e + 'I', tiff, 4)[0])
        if 0x8825 not in root:
            return None
        gps = ifd(value(root[0x8825]))
        lat, lon = value(gps[2]), value(gps[4])
        lat = lat[0] + lat[1] / 60 + lat[2] / 3600
        lon = lon[0] + lon[1] / 60 + lon[2] / 3600
        if str(value(gps[1]) if 1 in gps else 'N').upper().startswith('S'):
            lat = -lat
        if str(value(gps[3]) if 3 in gps else 'E').upper().startswith('W'):
            lon = -lon
        taken = None
        stamp = value(ifd(value(root[0x8769]))[0x9003]) if 0x8769 in root and 0x9003 in ifd(value(root[0x8769])) else (value(root[0x0132]) if 0x0132 in root else None)
        if stamp:
            try:
                taken = int(time.mktime(time.strptime(stamp[:19], '%Y:%m:%d %H:%M:%S')))
            except ValueError:
                taken = None
    except (struct.error, KeyError, IndexError, TypeError, ZeroDivisionError):
        return None
    return (round(lat, 6), round(lon, 6), taken) if _ok(lat, lon) else None


# ---- ileti taraması -----------------------------------------------------------------------------------------------------------------

def scan_message(con, mid, text, html):
    """İletinin metnini ve JPEG eklerini tarayıp places tablosuna yazar."""
    con.execute('DELETE FROM places WHERE message_id=?', (mid,))
    rows = [(mid, 'link', lat, lon, label, None, None) for lat, lon, label in links(text, html)]
    for a in con.execute("SELECT a.id, a.filename, b.data FROM attachments a JOIN blobs b ON b.sha=a.sha WHERE a.message_id=? AND "
                         "(a.mime IN ('image/jpeg','image/jpg','image/pjpeg') OR lower(a.filename) LIKE '%.jpg' OR lower(a.filename) LIKE '%.jpeg')", (mid,)):
        g = exif_gps(bytes(a['data'][:1 << 20]))
        if g and len(rows) < MAX_PLACES * 2:
            rows.append((mid, 'photo', g[0], g[1], a['filename'] or 'Fotoğraf', a['id'], g[2]))
    con.executemany('INSERT INTO places(message_id,kind,lat,lon,label,attachment_id,taken) VALUES(?,?,?,?,?,?,?)', rows)
    con.execute('UPDATE messages SET geo_scan=1 WHERE id=?', (mid,))
    return len(rows)


# ---- eski iletilerin geriye dönük taranması ----------------------------------------------------------------------------------------

JOBS = {}
_guard = threading.Lock()


def job_state(user_id):
    return dict(JOBS.get(user_id) or {'state': 'idle'})


def pending(con):
    r = con.execute('SELECT SUM(geo_scan=0), SUM(origin_ip IS NULL AND outgoing=0 AND draft=0) FROM messages').fetchone()
    return (r[0] or 0), (r[1] or 0)


def start(user_id):
    with _guard:
        if (JOBS.get(user_id) or {}).get('state') == 'running':
            return False
        job = JOBS[user_id] = {'state': 'running', 'phase': 'content', 'done': 0, 'total': 0, 'found': 0, 'error': ''}
    threading.Thread(target=_run, args=(user_id, job), name=f'mm-geo-{user_id}', daemon=True).start()
    return True


def _run(user_id, job):
    con = dbm.user_db(user_id)
    try:
        a, b = pending(con)
        job['total'] = a + b
        while True:                                              # 1) metin ve fotoğraflar: veritabanındaki içerikten
            rows = con.execute('SELECT id, body_text, body_html FROM messages WHERE geo_scan=0 LIMIT 100').fetchall()
            if not rows:
                break
            for r in rows:
                job['found'] += scan_message(con, r['id'], r['body_text'], r['body_html'])
                job['done'] += 1
            con.commit()
        job['phase'] = 'headers'                                 # 2) geliş IP'si: yalnız başlıklar posta sunucusundan yeniden okunur
        for acc in con.execute('SELECT * FROM accounts WHERE setup_done=1').fetchall():
            todo = con.execute(
                'SELECT l.rfolder_id, f.path, l.uid, m.id FROM messages m JOIN msg_loc l ON l.message_id=m.id JOIN rfolders f ON f.id=l.rfolder_id '
                'WHERE m.account_id=? AND m.origin_ip IS NULL AND m.outgoing=0 AND m.draft=0 GROUP BY m.id ORDER BY l.rfolder_id', (acc['id'],)).fetchall()
            if not todo:
                continue
            try:
                with Imap(acc, security.unseal(acc['secret'])) as imap:
                    by_folder = {}
                    for r in todo:
                        by_folder.setdefault(r['path'], []).append((r['uid'], r['id']))
                    for path, items in by_folder.items():
                        try:
                            imap.select(path)
                        except ImapError:
                            continue
                        for i in range(0, len(items), HEADER_BATCH):
                            part = items[i:i + HEADER_BATCH]
                            heads = imap.headers([u for u, _ in part])
                            for uid, mid in part:
                                ip, kind = origin(heads[uid]) if uid in heads else ('', '')
                                con.execute('UPDATE messages SET origin_ip=?, origin_kind=? WHERE id=?', (ip, kind, mid))
                                job['done'] += 1
                                job['found'] += int(bool(ip))
                            con.commit()
            except ImapError as e:
                log.warning('başlık taraması atlandı u%s a%s: %s', user_id, acc['id'], e.code)
                job['error'] = e.code
        # sunucuda artık bulunmayan (ya da hiç sunucudan gelmemiş) iletiler: yeniden denenmesin
        if not job['error']:
            con.execute("UPDATE messages SET origin_ip='', origin_kind='' WHERE origin_ip IS NULL AND outgoing=0 AND draft=0")
            con.commit()
        job['state'] = 'done'
    except Exception:
        log.exception('konum taraması çöktü u%s', user_id)
        job.update(state='error', error='internal')
    finally:
        con.close()
