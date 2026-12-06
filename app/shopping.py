"""Alışveriş: gerçekten bir şey satın alınan firmalar ve o alışverişlerin iletileri.

Her gelen ileti sunucuda kurallarla puanlanır (dış servis ya da yapay zekâ yok). Firma, en az bir iletisinde satın alma kanıtı
(sipariş onayı, fatura, makbuz, ödeme alındı, lisans, abonelik yenileme…) bulunan gönderen alan adıdır. Reklam iletileri — indirim,
kampanya, "sepetinizde unuttunuz" — kanıt sayılmaz ve firmanın listesinde gösterilmez.
"""
import logging
import re
import threading

from . import db as dbm
from .agenda import _AMOUNT, fold

log = logging.getLogger('mailmasters.shopping')
EVIDENCE = 5                   # bu puan ve üstü: satın alma kanıtı (firma listeye girer)
RELATED = 2                    # kanıtlı firmanın bu puan ve üstündeki iletileri gösterilir (kargo, teslimat bildirimi gibi)
MAX_TEXT = 8000

_FREEMAIL = {'gmail.com', 'googlemail.com', 'hotmail.com', 'outlook.com', 'live.com', 'msn.com', 'yahoo.com', 'icloud.com', 'me.com', 'yandex.com', 'yandex.com.tr',
             'hotmail.com.tr', 'outlook.com.tr', 'yahoo.com.tr', 'mynet.com', 'proton.me', 'protonmail.com', 'aol.com', 'gmx.com', 'mail.com'}
_SECOND = {'com', 'net', 'org', 'gov', 'edu', 'co', 'gen', 'web', 'k12', 'av', 'bel', 'ac', 'biz', 'info', 'name', 'tv'}

_SUBJECT = re.compile(
    r"siparis(iniz|in)?(?![a-z]).{0,30}(alindi|onay|olusturuldu|tamamlandi|hazirlan|kargo|teslim|ozet|detay)|siparis (no|numara)|siparisiniz(?![a-z])|"
    r"order (confirm|#|no\b|number|received|placed|shipped|summary|details)|your .{0,30}order(?![a-z])|thanks? (you )?for your (order|purchase|payment)|"
    r"e-?fatura|e-?arsiv|faturaniz|fatura(si|niz)? (ektedir|bilgi|no\b|numara)|invoice|receipt|makbuz|"
    r"odeme(niz)? .{0,20}(alindi|basari|onay|tamamlan)|payment .{0,20}(received|confirm|success|receipt|processed)|"
    r"satin al(diginiz|ma|im)|purchase|aboneli(k|giniz) .{0,30}(yenilen|baslad|onay|olustur)|subscription .{0,30}(renew|confirm|started|receipt|activated)|"
    r"uyeliginiz .{0,20}(yenilen|baslad)|lisans(iniz)? .{0,20}(anahtar|kod|bilgi|aktif)|license (key|code|purchase)|"
    r"kargoya verildi|kargonuz|has shipped|(?<![a-z])shipped(?![a-z])|teslim edildi|(?<![a-z])delivered(?![a-z])|"
    r"rezervasyon(unuz)? .{0,20}onay|booking confirm|e-?bilet|e-?ticket")
_SUBJECT_WEAK = re.compile(r"(?<![a-z])(fatura|siparis|order|odeme|payment|kargo|teslimat|abonelik|subscription|lisans|license|rezervasyon|booking)")
_NUMBER = re.compile(r"(siparis|order|fatura|invoice|islem|rezervasyon|booking|referans|reference|receipt|makbuz|transaction)\s*"
                     r"(no|numarasi|numaraniz|number|id|kodu|kod|#)\s*[.:#]?\s*#?\s*[a-z0-9][a-z0-9-]{3,}")
_TOTAL = re.compile(r"(?<![a-z])(toplam|genel toplam|tutar|odenen|odeme tutari|total|amount|paid|subtotal|ara toplam|kdv|vat|tax)(?![a-z])")
_FILE = re.compile(r"fatura|invoice|receipt|makbuz|e-?arsiv|dekont|siparis|order")
_AD_SUBJECT = re.compile(
    r"%\s*\d|\d\s*%|indirim|kampanya|firsat|kupon|(?<![a-z])sale(?![a-z])|(?<![a-z])off(?![a-z])|(?<![a-z])deals?(?![a-z])|kacirma|son gun|sepetiniz|sepetinde|unuttu|"
    r"(?<![a-z])cart(?![a-z])|yeni sezon|black friday|cyber monday|ozel teklif|hediye|(?<![a-z])kazan|bedava|ucretsiz kargo|free shipping|sizin icin|onerile|"
    r"begenebilir|kesfet|credits? inside|save \d|\d+\s*tl.{0,12}(indirim|hediye)|yorum yap|degerlendir|geri bildirim|anket|survey|feedback|review your")
_AD_FROM = re.compile(r"kampanya|newsletter|bulten|marketing|promo|firsat|(?<![a-z])news(?![a-z])|deals|offers|pazarlama|duyuru")


def vendor_of(addr):
    """Gönderenin firması: kayıtlı alan adı (posta.magaza.com.tr → magaza.com.tr). Kişisel posta sağlayıcılarında adresin kendisi."""
    addr = (addr or '').strip().lower()
    domain = addr.rsplit('@', 1)[-1]
    if not domain or '.' not in domain:
        return ''
    if domain in _FREEMAIL:
        return addr
    labels = domain.split('.')
    n = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND else 2
    return '.'.join(labels[-n:])


def score(subject, text, files=(), from_addr=''):
    """İletinin satın alma puanı: >= EVIDENCE kanıt, >= RELATED alışverişle ilgili, < 0 reklam."""
    s, t = fold(subject), fold((text or '')[:MAX_TEXT])
    points = 0
    if _SUBJECT.search(s):
        points += 3
    elif _SUBJECT_WEAK.search(s):
        points += 1
    if _NUMBER.search(t) or _NUMBER.search(s):
        points += 2
    if _TOTAL.search(t) and _AMOUNT.search(t):
        points += 2
    if any(_FILE.search(fold(f)) for f in files):
        points += 4
    if _AD_SUBJECT.search(s):
        points -= 4
    if _AD_FROM.search(fold(from_addr).split('@')[0]):
        points -= 3
    return points


def scan_message(con, mid):
    m = con.execute('SELECT subject, body_text, from_addr, outgoing, draft FROM messages WHERE id=?', (mid,)).fetchone()
    if not m:
        return 0
    con.execute('DELETE FROM purchases WHERE message_id=?', (mid,))
    found = 0
    vendor = vendor_of(m['from_addr'])
    if vendor and not m['outgoing'] and not m['draft']:
        files = [r['filename'] for r in con.execute('SELECT filename FROM attachments WHERE message_id=? AND inline=0', (mid,))]
        pts = score(m['subject'], m['body_text'], files, m['from_addr'])
        if pts >= RELATED:
            con.execute('INSERT INTO purchases(message_id,vendor,score) VALUES(?,?,?)', (mid, vendor, pts))
            found = int(pts >= EVIDENCE)
    con.execute('UPDATE messages SET shop_scan=1 WHERE id=?', (mid,))
    return found


VENDORS = (f'SELECT vendor FROM purchases WHERE vendor NOT IN (SELECT vendor FROM shop_hidden) GROUP BY vendor HAVING MAX(score)>={EVIDENCE}')


def vendors(con):
    """Alışveriş yapılan firmalar: [{'vendor', 'name', 'count', 'unread', 'size', 'last', 'orders'}], son alışverişe göre."""
    out = {}
    for r in con.execute(
            f'SELECT p.vendor, m.from_name, COUNT(*) n, SUM(m.seen=0) unread, SUM(m.size) size, MAX(m.date) last, SUM(p.score>={EVIDENCE}) orders '
            f'FROM purchases p JOIN messages m ON m.id=p.message_id WHERE m.deleted=0 AND p.vendor IN ({VENDORS}) GROUP BY p.vendor, m.from_name ORDER BY n DESC'):
        v = out.setdefault(r['vendor'], {'vendor': r['vendor'], 'name': '', 'count': 0, 'unread': 0, 'size': 0, 'last': 0, 'orders': 0})
        if not v['name'] and (r['from_name'] or '').strip():
            v['name'] = r['from_name'].strip()                   # en çok kullanılan gönderen adı
        v['count'] += r['n']
        v['unread'] += r['unread'] or 0
        v['size'] += r['size'] or 0
        v['orders'] += r['orders'] or 0
        v['last'] = max(v['last'], r['last'] or 0)
    for v in out.values():
        v['name'] = v['name'] or v['vendor'].split('@')[-1].split('.')[0].capitalize()
    return sorted(out.values(), key=lambda v: -v['last'])


# ---- eski iletilerin geriye dönük taranması ----------------------------------------------------------------------------------------

JOBS = {}
_guard = threading.Lock()


def job_state(user_id):
    return dict(JOBS.get(user_id) or {'state': 'idle'})


def pending(con):
    return con.execute('SELECT COUNT(*) FROM messages WHERE shop_scan=0').fetchone()[0]


def start(user_id, reset=False):
    with _guard:
        if (JOBS.get(user_id) or {}).get('state') == 'running':
            return False
        job = JOBS[user_id] = {'state': 'running', 'done': 0, 'total': 0, 'found': 0}
    threading.Thread(target=_run, args=(user_id, job, reset), name=f'mm-shop-{user_id}', daemon=True).start()
    return True


def _run(user_id, job, reset):
    con = dbm.user_db(user_id)
    try:
        if reset:
            con.execute('DELETE FROM purchases')
            con.execute('UPDATE messages SET shop_scan=0')
            con.commit()
        job['total'] = pending(con)
        while True:
            rows = con.execute('SELECT id FROM messages WHERE shop_scan=0 LIMIT 300').fetchall()
            if not rows:
                break
            for r in rows:
                job['found'] += scan_message(con, r['id'])
                job['done'] += 1
            con.commit()
        job['state'] = 'done'
    except Exception:
        log.exception('alışveriş taraması çöktü u%s', user_id)
        job['state'] = 'error'
    finally:
        con.close()
