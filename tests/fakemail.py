"""Testler ve yerel geliştirme için küçük sahte IMAP + SMTP sunucusu (şifresiz, yalnız 127.0.0.1).
Elle çalıştırma: python -m tests.fakemail  →  IMAP 127.0.0.1:1143, SMTP 127.0.0.1:1025, kullanıcı demo@ornek.test / parola 'demo'."""
import re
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


def make(frm, to, subject, text, html=None, date=None, attachments=(), msgid=None, inline=None):
    m = EmailMessage()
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
                    if 'BODY.PEEK[]' in a[1]:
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
        inbox.add(make(f'{name} <{addr}>', world.user, subj, f'Merhaba,\n\n{subj} ile ilgili ayrıntılar aşağıda.\n\nİyi çalışmalar,\n{name}',
                       html, now - i * 7200 - 600, atts, msgid=f'<seed-{i}@ornek.test>'),
                  flags=['\\Seen'] if i % 3 else [], date=now - i * 7200 - 600)
    world.boxes['Projeler'].add(make('Zeynep Kaya <zeynep@ajans.test>', world.user, 'Logo çalışması', 'Logo ekte.', None, now - 86400 * 3,
                                     [('logo.png', 'image/png', PNG)], msgid='<seed-p1@ornek.test>'), date=now - 86400 * 3)
    world.boxes['Sent'].add(make(f'Demo <{world.user}>', 'ayse@ornek.test', 'Re: Toplantı notları', 'Teşekkürler, aldım.', None, now - 3600,
                                 msgid='<seed-s1@ornek.test>'), flags=['\\Seen'], date=now - 3600)


if __name__ == '__main__':
    import os
    import sys
    w = World()
    seed(w)
    if len(sys.argv) > 1:                                   # python -m tests.fakemail <klasör>: klasördeki dosyalar ek olarak gelir (ön izleme denemesi)
        files = [(n, 'application/octet-stream', open(os.path.join(sys.argv[1], n), 'rb').read()) for n in sorted(os.listdir(sys.argv[1]))]
        w.boxes['INBOX'].add(make('Zeynep Kaya <zeynep@ajans.test>', w.user, 'Örnek dosyalar', 'Dosyalar ekte.', None, time.time(), files,
                                  msgid='<seed-files@ornek.test>'), date=time.time())
    ip, sp, _ = serve(w, 1143, 1025)
    print(f'IMAP 127.0.0.1:{ip}  SMTP 127.0.0.1:{sp}  kullanıcı {w.user} / parola {w.password}', flush=True)
    while True:
        time.sleep(3600)
