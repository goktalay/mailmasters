"""Testler ve yerel geliştirme için küçük sahte IMAP + SMTP sunucusu (şifresiz, yalnız 127.0.0.1).
Elle çalıştırma: python -m tests.fakemail  →  IMAP 127.0.0.1:1143, SMTP 127.0.0.1:1025, kullanıcı demo@ornek.test / parola 'demo'."""
import re
import struct
import socketserver
import threading
import time
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone

MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


class Mailbox:
    def __init__(self, name, flags='', uidvalidity=1):
        self.name, self.flags, self.uidvalidity, self.uidnext, self.msgs = name, flags, uidvalidity, 1, []

    def add(self, raw, flags=(), date=None):
        self.msgs.append({'uid': self.uidnext, 'flags': set(flags), 'raw': raw, 'date': date or time.time()})
        self.uidnext += 1
        return self.uidnext - 1


class World:
    def __init__(self, user='demo@ornek.test', password='demo'):
        self.user, self.password = user, password
        self.boxes = {}
        self.sent = []          # SMTP ile alınan (from, [rcpt], ham)
        for name, flags in (('INBOX', ''), ('Sent', '\\Sent'), ('Drafts', '\\Drafts'), ('Trash', '\\Trash'), ('Spam', '\\Junk'),
                            ('Projeler', ''), ('Projeler/&ANY-zel', '')):
            self.boxes[name] = Mailbox(name, flags)


def make(frm, to, subject, text, html=None, date=None, attachments=(), msgid=None, inline=None, received=(), origin_ip=None, reply_to=None, refs=None):
    m = EmailMessage()
    if reply_to:
        m['In-Reply-To'] = reply_to
        m['References'] = refs or reply_to
    for line in received:                                       # en üstteki en son sunucu, en alttaki iletinin yola çıktığı yer
        m['Received'] = line
    if origin_ip:
        m['X-Originating-IP'] = f'[{origin_ip}]'
    m['From'], m['To'], m['Subject'] = frm, to, subject
    m['Date'] = format_datetime(datetime.fromtimestamp(date or time.time(), timezone.utc))
    m['Message-ID'] = msgid or f'<{abs(hash((frm, subject, date)))}@ornek.test>'
    m.set_content(text)
    if html:
        m.add_alternative(html, subtype='html')
        if inline:
            m.get_payload()[1].add_related(inline[1], maintype='image', subtype='png', cid=f'<{inline[0]}>')
    for name, mime, data in attachments:
        main, sub = mime.split('/')
        m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return m.as_bytes()


def _args(s):
    return [a[1:-1].replace('\\"', '"').replace('\\\\', '\\') if a.startswith('"') else a
            for a in re.findall(r'"(?:[^"\\]|\\.)*"|\([^)]*\)|\S+', s)]


def _uidset(spec, box):
    out = set()
    top = max((m['uid'] for m in box.msgs), default=0)
    for part in spec.split(','):
        a, _, b = part.partition(':')
        lo = top if a == '*' else int(a)
        hi = lo if not b else (top if b == '*' else int(b))
        out.update(range(min(lo, hi), max(lo, hi) + 1))
    return [m for m in box.msgs if m['uid'] in out]


class ImapHandler(socketserver.StreamRequestHandler):
    def send(self, s):
        self.wfile.write(s if isinstance(s, bytes) else s.encode())
        self.wfile.flush()

    def handle(self):
        w = self.server.world
        self.send('* OK sahte IMAP hazir\r\n')
        authed, box = False, None
        while True:
            line = self.rfile.readline()
            if not line:
                return
            line = line.decode('utf-8', 'replace').rstrip('\r\n')
            tag, _, rest = line.partition(' ')
            cmd, _, rest = rest.partition(' ')
            cmd = cmd.upper()
            if cmd == 'UID':
                sub, _, rest = rest.partition(' ')
                cmd = 'UID ' + sub.upper()
            a = _args(rest)
            if cmd == 'CAPABILITY':
                self.send(f'* CAPABILITY IMAP4rev1\r\n{tag} OK tamam\r\n')
            elif cmd == 'LOGIN':
                authed = len(a) == 2 and a[0] == w.user and a[1] == w.password
                self.send(f'{tag} OK giris\r\n' if authed else f'{tag} NO [AUTHENTICATIONFAILED] hatali\r\n')
            elif cmd == 'LOGOUT':
                self.send(f'* BYE\r\n{tag} OK tamam\r\n')
                return
            elif not authed:
                self.send(f'{tag} NO giris gerekli\r\n')
            elif cmd == 'NOOP':
                self.send(f'{tag} OK tamam\r\n')
            elif cmd == 'LIST':
                for b in w.boxes.values():
                    self.send(f'* LIST ({b.flags}) "/" "{b.name}"\r\n')
                self.send(f'{tag} OK tamam\r\n')
            elif cmd == 'STATUS':
                b = w.boxes.get(a[0])
                if not b:
                    self.send(f'{tag} NO klasor yok\r\n')
                    continue
                self.send(f'* STATUS "{b.name}" (MESSAGES {len(b.msgs)} UIDVALIDITY {b.uidvalidity})\r\n{tag} OK tamam\r\n')
            elif cmd in ('SELECT', 'EXAMINE'):
                box = w.boxes.get(a[0])
                if not box:
                    self.send(f'{tag} NO klasor yok\r\n')
                    continue
                self.send(f'* {len(box.msgs)} EXISTS\r\n* OK [UIDVALIDITY {box.uidvalidity}]\r\n{tag} OK [READ-WRITE]\r\n')
            elif cmd == 'UID SEARCH':
                uids = [m['uid'] for m in box.msgs]
                if a and a[0].upper() == 'SINCE':
                    d, mon, y = a[1].split('-')
                    since = datetime(int(y), MONTHS.index(mon) + 1, int(d), tzinfo=timezone.utc).timestamp()
                    uids = [m['uid'] for m in box.msgs if m['date'] >= since]
                self.send('* SEARCH ' + ' '.join(map(str, uids)) + f'\r\n{tag} OK tamam\r\n')
            elif cmd == 'UID FETCH':
                for m in _uidset(a[0], box):
                    seq = box.msgs.index(m) + 1
                    if 'HEADER.FIELDS' in a[1]:
                        head = m['raw'].split(b'\r\n\r\n', 1)[0].split(b'\n\n', 1)[0]
                        keep, on = [], False
                        for line in head.splitlines():
                            if line[:1] not in (b' ', b'\t'):
                                on = line.split(b':', 1)[0].upper() in (b'RECEIVED', b'X-ORIGINATING-IP')
                            if on:
                                keep.append(line)
                        part = b'\r\n'.join(keep) + b'\r\n\r\n'
                        self.send(f'* {seq} FETCH (UID {m["uid"]} BODY[HEADER.FIELDS (RECEIVED)] {{{len(part)}}}\r\n'.encode() + part + b')\r\n')
                    elif 'BODY.PEEK[]' in a[1]:
                        self.send(f'* {seq} FETCH (UID {m["uid"]} BODY[] {{{len(m["raw"])}}}\r\n'.encode() + m['raw'] + b')\r\n')
                    else:
                        t = time.gmtime(m['date'])
                        idate = f'{t.tm_mday:02d}-{MONTHS[t.tm_mon - 1]}-{t.tm_year} {t.tm_hour:02d}:{t.tm_min:02d}:{t.tm_sec:02d} +0000'
                        self.send(f'* {seq} FETCH (UID {m["uid"]} FLAGS ({" ".join(sorted(m["flags"]))}) RFC822.SIZE {len(m["raw"])} INTERNALDATE "{idate}")\r\n')
                self.send(f'{tag} OK tamam\r\n')
            elif cmd == 'UID STORE':
                flags = a[2].strip('()').split()
                for m in _uidset(a[0], box):
                    (m['flags'].update if a[1].startswith('+') else m['flags'].difference_update)(flags)
                self.send(f'{tag} OK tamam\r\n')
            elif cmd == 'APPEND':
                b = w.boxes.get(a[0])
                n = int(re.search(r'\{(\d+)\}$', rest).group(1))
                self.send('+ devam\r\n')
                raw = self.rfile.read(n)
                self.rfile.readline()
                if b:
                    b.add(raw, [f for f in a[1].strip('()').split()] if len(a) > 2 else [])
                    self.send(f'{tag} OK tamam\r\n')
                else:
                    self.send(f'{tag} NO [TRYCREATE] yok\r\n')
            else:
                self.send(f'{tag} BAD bilinmeyen komut\r\n')


class SmtpHandler(socketserver.StreamRequestHandler):
    def handle(self):
        w = self.server.world
        say = lambda s: (self.wfile.write((s + '\r\n').encode()), self.wfile.flush())
        say('220 sahte SMTP')
        frm, rcpt = None, []
        while True:
            line = self.rfile.readline()
            if not line:
                return
            line = line.decode('utf-8', 'replace').rstrip('\r\n')
            up = line.upper()
            if up.startswith('EHLO') or up.startswith('HELO'):
                say('250-sahte\r\n250-AUTH PLAIN\r\n250 SIZE 30000000')
            elif up.startswith('AUTH PLAIN'):
                import base64
                parts = base64.b64decode(line.split()[-1]).split(b'\0')
                ok = parts[-2].decode() == w.user and parts[-1].decode() == w.password
                say('235 tamam' if ok else '535 hatali')
            elif up.startswith('MAIL FROM'):
                frm, rcpt = re.search(r'<([^>]*)>', line).group(1), []
                say('250 ok')
            elif up.startswith('RCPT TO'):
                rcpt.append(re.search(r'<([^>]*)>', line).group(1))
                say('250 ok')
            elif up == 'DATA':
                say('354 gonder')
                data = b''
                while True:
                    ln = self.rfile.readline()
                    if ln in (b'.\r\n', b''):
                        break
                    data += ln[1:] if ln.startswith(b'..') else ln
                w.sent.append((frm, rcpt, data))
                say('250 alindi')
            elif up == 'QUIT':
                say('221 bye')
                return
            elif up == 'RSET' or up == 'NOOP':
                say('250 ok')
            else:
                say('502 bilinmeyen')


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(world, imap_port=0, smtp_port=0):
    """(imap_portu, smtp_portu, kapat) döndürür."""
    servers = []
    for handler, port in ((ImapHandler, imap_port), (SmtpHandler, smtp_port)):
        s = _Server(('127.0.0.1', port), handler)
        s.world = world
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers.append(s)

    def close():
        for s in servers:
            s.shutdown()
            s.server_close()
    return servers[0].server_address[1], servers[1].server_address[1], close


PNG = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc00000030101'
                    '00c9fe92ef0000000049454e44ae426082')


JPEG = bytes.fromhex(
    'ffd8ffe000104a46494600010100000100010000ffe201d84943435f50524f46494c45000101000001c800000000043000006d6e74725247422058595a2007e00001000100000000000061'
    '637370000000000000000000000000000000000000000000000000000000010000f6d6000100000000d32d0000000000000000000000000000000000000000000000000000000000000000'
    '000000000000000000000000000000000000000964657363000000f0000000247258595a00000114000000146758595a00000128000000146258595a0000013c0000001477747074000001'
    '5000000014725452430000016400000028675452430000016400000028625452430000016400000028637072740000018c0000003c6d6c756300000000000000010000000c656e55530000'
    '00080000001c007300520047004258595a200000000000006fa2000038f50000039058595a2000000000000062990000b785000018da58595a2000000000000024a000000f840000b6cf58'
    '595a20000000000000f6d6000100000000d32d706172610000000000040000000266660000f2a700000d59000013d000000a5b00000000000000006d6c756300000000000000010000000c'
    '656e5553000000200000001c0047006f006f0067006c006500200049006e0063002e00200032003000310036ffdb0043000d090a0b0a080d0b0a0b0e0e0d0f13201513121213271c1e1720'
    '2e2931302e292d2c333a4a3e333646372c2d405741464c4e525352323e5a615a50604a51524fffdb0043010e0e0e131113261515264f352d354f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f'
    '4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4f4fffc00011080020003003012200021101031101ffc400190000020301000000000000000000000000010204'
    '050603ffc4002010010002020201050000000000000000000100020304051141062131a1f0ffc400190100020301000000000000000000000000020401030506ffc4001911010101010101'
    '00000000000000000000010200031104ffda000c03010002110311003f00b2588b0ac459b81b9489c162d297cb90c78eadaf67a00ed605963e9ed8c3afca56d9ed5a96ab5adadf03fbb934'
    'b32a6738c1540e8bb7c76eea63326c60b528f9ec4fa90566eb9ddad7c5c567ae4bd17251295efdd7c3306b07e6eb5d67da33d7c48af0d39622c2b39ac30d991382c4585622cb03351382c4'
    '585622c30cd44effd9')


def jpeg_gps(lat, lon, when='2026:11:20 14:30:00'):
    """Konum (EXIF GPS) ve çekim tarihi taşıyan küçük bir JPEG."""
    def dms(v):
        v = abs(v)
        d, m = int(v), int((v - int(v)) * 60)
        return struct.pack('>IIIIII', d, 1, m, 1, round((v - d - m / 60) * 3600 * 10000), 10000)
    stamp = when.encode() + b'\x00'
    # IFD0 (2 kayıt) @8 → 38; tarih @38 (20) → 58; GPS IFD (4 kayıt) @58 → 112; enlem @112, boylam @136
    ifd0 = struct.pack('>H', 2) + struct.pack('>HHII', 0x0132, 2, 20, 38) + struct.pack('>HHII', 0x8825, 4, 1, 58) + struct.pack('>I', 0)
    gps = (struct.pack('>H', 4) + struct.pack('>HHI4s', 1, 2, 2, b'N\x00\x00\x00' if lat >= 0 else b'S\x00\x00\x00') + struct.pack('>HHII', 2, 5, 3, 112)
           + struct.pack('>HHI4s', 3, 2, 2, b'E\x00\x00\x00' if lon >= 0 else b'W\x00\x00\x00') + struct.pack('>HHII', 4, 5, 3, 136) + struct.pack('>I', 0))
    tiff = b'MM\x00\x2a' + struct.pack('>I', 8) + ifd0 + stamp + gps + dms(lat) + dms(lon)
    app1 = b'Exif\x00\x00' + tiff
    return JPEG[:2] + b'\xff\xe1' + struct.pack('>H', len(app1) + 2) + app1 + JPEG[2:]


# Konum örnekleri: IP'ler MaxMind'in herkese açık deneme veritabanındaki adreslerdir (GeoIP2-City-Test.mmdb)
ROUTES = [
    (['from mx.firma.test (mx.firma.test [10.0.0.5]) by mx.ornek.test; x', 'from [192.168.1.20] (unknown [81.2.69.142]) by mx.firma.test; x'], None),
    (['from mail-ed1.google.com (mail-ed1.google.com [216.160.83.56]) by mx.ornek.test; x'], None),
    (['from smtp.ajans.test (smtp.ajans.test [10.1.1.1]) by mx.ornek.test; x'], '89.160.20.112'),
]


def seed(world, n=40):
    """Örnek Türkçe iletiler (yerel deneme için)."""
    now = time.time()
    people = [('Ayşe Yılmaz', 'ayse@ornek.test'), ('Mehmet Demir', 'mehmet@firma.test'), ('Zeynep Kaya', 'zeynep@ajans.test'),
              ('Can Öztürk', 'can@firma.test'), ('Fatura Servisi', 'fatura@saglayici.test')]
    subjects = ['Toplantı notları', 'Teklif dosyası ektedir', 'Fatura {n}', 'Haftalık rapor', 'Proje takvimi güncellendi',
                'Sözleşme taslağı', 'Yarınki sunum hakkında', 'Sipariş onayı']
    inbox = world.boxes['INBOX']
    for i in range(n):
        name, addr = people[i % len(people)]
        subj = subjects[i % len(subjects)].format(n=2400 + i)
        atts = []
        if i % 4 == 1:
            atts.append((f'teklif-{i}.pdf', 'application/pdf', b'%PDF-1.4 ornek ' + str(i).encode() * 200))
        if i % 6 == 2:
            atts.append((f'fotograf-{i}.png', 'image/png', PNG))
        html = f'<p>Merhaba,</p><p><b>{subj}</b> ile ilgili ayrıntılar aşağıda.</p><ul><li>Madde bir</li><li>Madde iki</li></ul><p>İyi çalışmalar,<br>{name}</p>'
        extra = ''
        if i % 10 == 3:
            atts.append((f'saha-{i}.jpg', 'image/jpeg', jpeg_gps(41.0256 + i / 1000, 28.9741 + i / 1000)))
        if i % 10 == 6:
            extra = f'\n\nBuluşma yeri: https://www.google.com/maps/place/Kizilay/@39.92{i:02d}77,32.8541,17z'
        received, origin_ip = ROUTES[i % len(ROUTES)] if i % 2 == 0 else ((), None)
        inbox.add(make(f'{name} <{addr}>', world.user, subj, f'Merhaba,\n\n{subj} ile ilgili ayrıntılar aşağıda.{extra}\n\nİyi çalışmalar,\n{name}',
                       html, now - i * 7200 - 600, atts, msgid=f'<seed-{i}@ornek.test>', received=received, origin_ip=origin_ip),
                  flags=['\\Seen'] if i % 3 else [], date=now - i * 7200 - 600)
    world.boxes['Projeler'].add(make('Zeynep Kaya <zeynep@ajans.test>', world.user, 'Logo çalışması', 'Logo ekte.', None, now - 86400 * 3,
                                     [('logo.png', 'image/png', PNG)], msgid='<seed-p1@ornek.test>'), date=now - 86400 * 3)
    world.boxes['Sent'].add(make(f'Demo <{world.user}>', 'ayse@ornek.test', 'Re: Toplantı notları', 'Teşekkürler, aldım.', None, now - 3600,
                                 msgid='<seed-s1@ornek.test>'), flags=['\\Seen'], date=now - 3600)


def seed_agenda(world):
    """Tarih içeren iletiler: randevu, verilen söz, ödeme / alacak ve takvim daveti (takvim önerileri denemesi). Dönüş: kullanılan günler."""
    now = time.time()
    day = lambda n: time.strftime('%d.%m.%Y', time.localtime(now + n * 86400))     # noqa: E731
    inbox, sent = world.boxes['INBOX'], world.boxes['Sent']
    ics = ('BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nSUMMARY:Ürün tanıtımı\r\nDTSTART:' + time.strftime('%Y%m%dT110000Z', time.gmtime(now + 7 * 86400))
           + '\r\nDTEND:' + time.strftime('%Y%m%dT120000Z', time.gmtime(now + 7 * 86400)) + '\r\nLOCATION:Toplantı salonu\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n')
    items = [
        (inbox, 'Mehmet Demir <mehmet@firma.test>', world.user, 'Proje toplantısı', f"Merhaba,\n\nToplantımızı {day(5)} saat 14:30'da ofiste yapalım.\n\nMehmet", ()),
        (inbox, 'Fatura Servisi <fatura@saglayici.test>', world.user, 'Fatura 9001', f'Fatura tarihi: {day(0)}\nSon ödeme tarihi:\n{day(9)}\nTutar: 12.450,00 TL', ()),
        (inbox, 'Ayşe Yılmaz <ayse@ornek.test>', world.user, 'Haftalık rapor', f'Merhaba,\n\nRaporu {day(4)} tarihine kadar göndereceğim.\n\nAyşe', ()),
        (inbox, 'Zeynep Kaya <zeynep@ajans.test>', world.user, 'Davet: Ürün tanıtımı', 'Davet ektedir.', [('davet.ics', 'text/calendar', ics.encode())]),
        (sent, f'Demo <{world.user}>', 'can@firma.test', 'Teklif hakkında', f'Merhaba Can Bey,\n\nTeklifi {day(6)} tarihine kadar ileteceğim.\n\nDemo', ()),
        (sent, f'Demo <{world.user}>', 'can@firma.test', 'Fatura 77', f'Ekte faturamız yer almaktadır.\nÖdemenizi {day(12)} tarihine kadar bekleriz. Toplam 3.200 USD', ()),
    ]
    for n, (box, frm, to, subj, text, atts) in enumerate(items):
        box.add(make(frm, to, subj, text, None, now - 900 - n * 60, atts, msgid=f'<seed-agenda-{n}@ornek.test>'), flags=['\\Seen'], date=now - 900 - n * 60)


def seed_projects(world):
    """Konu başlığında proje adı geçen yazışmalar (proje adayı denemesi)."""
    now = time.time()
    inbox, sent = world.boxes['INBOX'], world.boxes['Sent']
    items = [
        (inbox, 'Mehmet Demir <mehmet@firma.test>', 'Kule Residence Projesi - keşif notları'), (sent, None, 'Re: Kule Residence Projesi - keşif notları'),
        (inbox, 'Can Öztürk <can@firma.test>', 'Kule Residence Projesi teklif revizyonu'), (inbox, 'Mehmet Demir <mehmet@firma.test>', 'Kule Residence Projesi hakediş'),
        (inbox, 'Zeynep Kaya <zeynep@ajans.test>', '[ATLAS] sprint planı'), (inbox, 'Zeynep Kaya <zeynep@ajans.test>', '[ATLAS] demo hazırlığı'),
        (sent, None, 'ATLAS - bütçe onayı'), (inbox, 'Ayşe Yılmaz <ayse@ornek.test>', 'ATLAS - test sonuçları'),
        (inbox, 'Bülten <newsletter@magaza.test>', '[FIRSAT] dev indirim'), (inbox, 'Bülten <newsletter@magaza.test>', '[FIRSAT] son gün'),
    ]
    for n, (box, frm, subj) in enumerate(items):
        to = world.user if frm else 'mehmet@firma.test, zeynep@ajans.test, ayse@ornek.test, can@firma.test'
        box.add(make(frm or f'Demo <{world.user}>', to, subj, f'{subj} ile ilgili yazışma.', None, now - 5000 - n * 300, msgid=f'<seed-proj-{n}@ornek.test>'),
                flags=['\\Seen'], date=now - 5000 - n * 300)


def rar4(files):
    """Sıkıştırmasız (store) RAR4 arşivi üretir: [(ad, içerik)]. Yalnız sınama için; gerçek rar aracı gerekmez."""
    import struct
    import zlib

    def block(body):
        return struct.pack('<H', zlib.crc32(body) & 0xffff) + body
    out = b'Rar!\x1a\x07\x00' + block(struct.pack('<BHH', 0x73, 0, 13) + b'\0' * 6)
    for name, data in files:
        nm = name.replace('/', '\\').encode()
        out += block(struct.pack('<BHHIIBIIBBHI', 0x74, 0x8000, 32 + len(nm), len(data), len(data), 0, zlib.crc32(data), 0x5a8e0000, 20, 0x30, len(nm), 0x20) + nm) + data
    return out + block(struct.pack('<BHH', 0x7b, 0x4000, 7))


def seed_threads(world):
    """Bir yazışma: gelen ileti, benim yanıtım, karşı yanıt, başkasının yanıtı; ayrıca başlıksız (yalnız konudan) bağlanan bir yanıt."""
    now = time.time()
    inbox, sent = world.boxes['INBOX'], world.boxes['Sent']
    inbox.add(make('Elif Arslan <elif@tedarik.test>', 'demo@ornek.test', 'Depo teslim planı', 'Teslimatı salı günü yapabiliriz.', None, now - 4000, msgid='<depo-1@tedarik.test>'))
    sent.add(make('Demo <demo@ornek.test>', 'elif@tedarik.test', 'Re: Depo teslim planı', 'Salı uygun, saat kaçta?', None, now - 3500, msgid='<depo-2@ornek.test>',
                  reply_to='<depo-1@tedarik.test>'))
    inbox.add(make('Elif Arslan <elif@tedarik.test>', 'demo@ornek.test', 'Re: Depo teslim planı', 'Saat 10:00 gibi.', None, now - 3000, msgid='<depo-3@tedarik.test>',
                   reply_to='<depo-2@ornek.test>', refs='<depo-1@tedarik.test> <depo-2@ornek.test>'))
    inbox.add(make('Burak Şahin <burak@tedarik.test>', 'demo@ornek.test, elif@tedarik.test', 'RE: Depo teslim planı', 'Ben de orada olacağım.', None, now - 2500,
                   msgid='<depo-4@tedarik.test>', reply_to='<depo-3@tedarik.test>', refs='<depo-1@tedarik.test> <depo-2@ornek.test> <depo-3@tedarik.test>'))
    inbox.add(make('Elif Arslan <elif@tedarik.test>', 'demo@ornek.test', 'Ynt: Depo teslim planı', 'Başlıksız yanıt: irsaliye ektedir.', None, now - 2000, msgid='<depo-5@tedarik.test>'))
    inbox.add(make('Yabancı <biri@baska.test>', 'demo@ornek.test', 'Re: Depo teslim planı', 'Aynı konu, ilgisiz kişi.', None, now - 1500, msgid='<depo-x@baska.test>'))


def seed_archives(world):
    """İçinde klasörler olan zip ve rar ekleri (arşiv ön izlemesi denemesi)."""
    import io
    import zipfile
    files = [('proje/okubeni.txt', 'Proje dosyaları bu arşivdedir.\nİkinci satır.'.encode()), ('proje/cizimler/plan.svg', b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
             ('proje/cizimler/logo.png', PNG), ('proje/belgeler/teklif.pdf', b'%PDF-1.4 arsivdeki teklif'), ('notlar.md', b'# Notlar\n- bir\n- iki')]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    world.boxes['INBOX'].add(make('Can Öztürk <can@firma.test>', 'demo@ornek.test', 'Proje arşivi', 'Arşivler ektedir.', None, time.time() - 30,
                                  attachments=[('proje.zip', 'application/zip', buf.getvalue()), ('proje.rar', 'application/vnd.rar', rar4(files)),
                                               ('ozet.html', 'text/html', '<html><body style="font-family:sans-serif"><h1 style="color:#0a7">Proje özeti</h1><p>Sayfa olarak görünen ek.</p>'
                                                '<script>document.title="CALISTI";alert(1)</script><a href="https://example.com">bağlantı</a></body></html>'.encode())], msgid='<arsiv-1@firma.test>'))


def seed_shopping(world):
    """Gerçek alışveriş iletileri ile aynı ve başka firmalardan reklamlar (alışveriş görünümü denemesi)."""
    now = time.time()
    inbox = world.boxes['INBOX']
    items = [
        ('Teknoloji Mağazası <siparis@posta.teknomagaza.com.tr>', 'Siparişiniz alındı', 'Sipariş No: 48213377\nKablosuz kulaklık\nToplam: 1.249,90 TL', ()),
        ('Teknoloji Mağazası <bilgi@teknomagaza.com.tr>', 'Kargonuz yola çıktı', 'Takip numaranız 99120034.', ()),
        ('Teknoloji Mağazası <kampanya@teknomagaza.com.tr>', '%50 indirim! Son gün', 'Toplam 199 TL\'ye varan fırsatlar. Abonelikten çıkmak için tıklayın.', ()),
        ('Bulut Yazılım <billing@bulutyazilim.io>', 'Your receipt from Bulut Yazılım', 'Receipt #2931-4421\nPro plan (yearly)\nAmount paid: $290.00', ()),
        ('Bulut Yazılım <billing@bulutyazilim.io>', 'Lisans anahtarınız', 'Lisans kodu: ABCD-1234-EFGH. Tutar: 499 TL', ()),
        ('Kırtasiye Tedarik <muhasebe@kirtasiyetedarik.com>', 'Aralık faturası', 'Ekte faturamız yer almaktadır.', [('fatura-2026-118.pdf', 'application/pdf', b'%PDF-1.4 fatura')]),
        ('Moda Dünyası <bulten@modadunyasi.com>', 'Sepetinizde ürün unuttunuz', 'Sipariş no 1234567 için toplam 300 TL. Hemen tamamlayın!', ()),
        ('Mega Market <firsat@megamarket.com>', 'Yeni sezon indirimleri başladı', 'Tüm ürünlerde kampanya.', ()),
    ]
    for n, (frm, subj, text, atts) in enumerate(items):
        inbox.add(make(frm, world.user, subj, text, None, now - 9000 - n * 600, atts, msgid=f'<seed-shop-{n}@ornek.test>'), flags=['\\Seen'], date=now - 9000 - n * 600)


def seed_orders(world, base=None):
    """Tekil alışveriş denemesi: aynı siparişin onay + kargo + fatura iletileri, yabancı para birimli alışverişler, aylık faturalar."""
    base = base or time.time() - 20 * 86400
    day = 86400
    items = [
        (0, 'Ev Elektroniği <siparis@evelektronigi.com.tr>', 'Siparişiniz alındı', 'Sipariş No: EV-771203\nRobot süpürge\nAra toplam: 9.800,00 TL\nKargo: 0 TL\nGenel Toplam: 10.499,00 TL', ()),
        (1, 'Ev Elektroniği <kargo@evelektronigi.com.tr>', 'Kargonuz yola çıktı', 'EV-771203 numaralı siparişiniz kargoya verildi. Takip numarası 5521009.', ()),
        (3, 'Ev Elektroniği <fatura@evelektronigi.com.tr>', 'E-faturanız', 'Faturanız ektedir. Fatura no: EVF2026000431', [('efatura-431.pdf', 'application/pdf', b'%PDF-1.4 fatura')]),
        (6, 'Ev Elektroniği <siparis@evelektronigi.com.tr>', 'Siparişiniz alındı', 'Sipariş No: EV-771955\nHEPA filtre seti\nToplam: 649,90 TL', ()),
        (7, 'Ev Elektroniği <kampanya@evelektronigi.com.tr>', 'Süpürgelerde %30 indirim', '4.999 TL yerine 3.499 TL!', ()),
        (2, 'Nordic Audio <orders@nordicaudio.eu>', 'Order confirmation #NA-20418', 'Thanks for your order NA-20418.\nStudio headphones\nSubtotal: 189.00 EUR\nShipping: 10.00 EUR\nTotal: €199.00', ()),
        (5, 'Nordic Audio <orders@nordicaudio.eu>', 'Your order NA-20418 has shipped', 'Tracking: 1Z999AA10123456784', ()),
        (8, 'Devtools Inc <billing@devtools.dev>', 'Your receipt from Devtools Inc', 'Receipt #7731-0092\nTeam plan (yearly)\nAmount paid: $1,188.00', ()),
        (4, 'Uzay Hosting <muhasebe@uzayhosting.net>', 'Hosting faturanız', 'Fatura no: UH-2026-551\nÖdeme tutarı: 45.50 GBP', [('fatura-uh-551.pdf', 'application/pdf', b'%PDF-1.4')]),
    ]
    for n, (d, frm, subj, text, atts) in enumerate(items):
        ts = base + d * day + n
        world.boxes['INBOX'].add(make(frm, world.user, subj, text, None, ts, atts, msgid=f'<seed-order-{n}@ornek.test>'), date=ts)


def serve_links(port=0):
    """Bağlantı ön izlemesi denemeleri için küçük bir site: PDF (indirme başlığıyla), yönlendirme, Türkçe kodlamalı sayfa, hata."""
    import http.server
    import threading

    class Site(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split('?')[0]
            if path == '/git':
                self.send_response(302); self.send_header('Location', '/indir.php?no=118'); self.end_headers()
                return
            if path == '/dongu':
                self.send_response(302); self.send_header('Location', '/dongu'); self.end_headers()
                return
            if path == '/indir.php':
                body, head = b'%PDF-1.4 baglantidaki fatura', [('Content-Type', 'application/octet-stream'), ('Content-Disposition', 'attachment; filename="fatura-118.pdf"')]
            elif path == '/sayfa':
                page = '<html><head><meta charset="iso-8859-9"><title>Sipariş</title><script>alert(1)</script></head><body><h1>Sipariş özeti: ğüşiöç</h1><img src="/logo.png"></body></html>'
                body, head = page.encode('iso-8859-9'), [('Content-Type', 'text/html')]
            elif path == '/logo.png':
                body, head = PNG, [('Content-Type', 'image/png')]
            else:
                self.send_response(404); self.end_headers()
                return
            self.send_response(200)
            for k, v in head:
                self.send_header(k, v)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', port), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1], srv.shutdown


def seed_links(world, port):
    site = f'http://127.0.0.1:{port}'
    world.boxes['INBOX'].add(make('Bulut Muhasebe <fatura@bulutmuhasebe.test>', world.user, 'E-faturanız hazır', f'Faturanız: {site}/git',
                                  f'<p>Merhaba,</p><p>Aralık ayı faturanız hazır. <a href="{site}/git">Faturayı görüntüle</a></p>'
                                  f'<p>Sipariş özeti için <a href="{site}/sayfa">tıklayın</a>. Sorularınız için <a href="mailto:destek@bulutmuhasebe.test">destek@bulutmuhasebe.test</a></p>',
                                  time.time() + 5, msgid='<link-1@bulutmuhasebe.test>'), date=time.time() + 5)


if __name__ == '__main__':
    import os
    import sys
    w = World()
    seed(w)
    seed_agenda(w)
    seed_projects(w)
    seed_shopping(w)
    seed_archives(w)
    seed_threads(w)
    seed_links(w, serve_links(1180)[0])
    seed_orders(w)
    if len(sys.argv) > 1:                                   # python -m tests.fakemail <klasör>: klasördeki dosyalar ek olarak gelir (ön izleme denemesi)
        files = [(n, 'application/octet-stream', open(os.path.join(sys.argv[1], n), 'rb').read()) for n in sorted(os.listdir(sys.argv[1]))]
        w.boxes['INBOX'].add(make('Zeynep Kaya <zeynep@ajans.test>', w.user, 'Örnek dosyalar', 'Dosyalar ekte.', None, time.time(), files,
                                  msgid='<seed-files@ornek.test>'), date=time.time())
    ip, sp, _ = serve(w, 1143, 1025)
    print(f'IMAP 127.0.0.1:{ip}  SMTP 127.0.0.1:{sp}  kullanıcı {w.user} / parola {w.password}', flush=True)
    while True:
        time.sleep(3600)
