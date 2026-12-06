"""Takvim önerileri: iletilerdeki randevu, verilen söz ve ödeme / alacak tarihlerini bulup takvime yerleştirir.

Metin sunucuda kurallarla taranır (yapay zekâ ya da dış servis yok; ileti dışarı gönderilmez). Bulunan her etkinlik iletiye bağlıdır,
auto=1 ile işaretlenir ve alıntıladığı cümleyi not olarak taşır; kullanıcı düzenlerse onaylanmış (auto=0) sayılır.
"""
import datetime as dt
import logging
import re
import threading
from zoneinfo import ZoneInfo

from . import config
from . import db as dbm

log = logging.getLogger('mailmasters.agenda')
MAX_PER_MESSAGE = 3
MAX_TEXT = 20_000
KINDS = ('meeting', 'payment', 'promise')

_FOLD = str.maketrans('İIıŞşĞğÜüÖöÇç’`´‘', "iiissgguuoocc''''")


def fold(s):
    """Küçük harf, Türkçe harfler ASCII karşılığına; uzunluk korunur."""
    return (s or '').translate(_FOLD).lower()


# ---- tarih ve saat kalıpları -------------------------------------------------------------------------------------------------------

_TR_MONTHS = {'ocak': 1, 'subat': 2, 'mart': 3, 'nisan': 4, 'mayis': 5, 'haziran': 6, 'temmuz': 7, 'agustos': 8, 'eylul': 9, 'ekim': 10, 'kasim': 11, 'aralik': 12}
_EN_MONTHS = {'january': 1, 'february': 2, 'march': 3, 'april': 4, 'may': 5, 'june': 6, 'july': 7, 'august': 8, 'september': 9, 'october': 10,
              'november': 11, 'december': 12, 'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'jun': 6, 'jul': 7, 'aug': 8, 'sep': 9, 'sept': 9, 'oct': 10, 'nov': 11, 'dec': 12}
_MONTHS = {**_EN_MONTHS, **_TR_MONTHS}
_alt = lambda names: '|'.join(sorted(names, key=len, reverse=True))          # noqa: E731
_SUFFIX = r"(?:'?(?:t[ae]|d[ae]|[ae]|y[ae]|[iu]n|nin|nun|dan|den|tan|ten))?"
_D_ISO = re.compile(r'(?<![\d-])(20\d\d)-(\d{1,2})-(\d{1,2})(?![\d-])')
_D_NUM = re.compile(r'(?<![\d.,/-])(\d{1,2})[./-](\d{1,2})[./-](20\d\d|\d\d)(?![\d/-])')
_D_DM = re.compile(rf'(?<![\d.,:])(\d{{1,2}})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?({_alt(_MONTHS)}){_SUFFIX}(?![a-z])\.?(?:,?\s+(20\d\d))?')
_D_MD = re.compile(rf'(?<![a-z])({_alt(_EN_MONTHS)})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:.])(?:,?\s+(20\d\d))?')
_DAYS = {'pazartesi': 0, 'sali': 1, 'carsamba': 2, 'persembe': 3, 'cuma': 4, 'cumartesi': 5, 'pazar': 6,
         'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3, 'friday': 4, 'saturday': 5, 'sunday': 6}
_D_WD = re.compile(rf'(?<![a-z])(?:(haftaya|onumuzdeki|gelecek|bu|next|this|on)\s+)?({_alt(_DAYS)})(\s+gun[a-z]*)?(?![a-z])')
_D_REL = re.compile(r"(?<![a-z])(bugun|yarin|obur gun|today|tomorrow|ay sonu[a-z]*|end of (?:the )?month|haftaya|next week)(?![a-z])")
_T_SAAT = re.compile(r"saat[a-z]*\s*:?\s*([01]?\d|2[0-3])(?:[.:]([0-5]\d))?(?!\d)")
_T_COLON = re.compile(r'(?<![\d.,:/])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])')
_T_DOT = re.compile(r"(?<![\d.,])([01]?\d|2[0-3])\.([0-5]\d)(?='[dt][ea](?![a-z]))")
_T_AMPM = re.compile(r'(?<![\d.,:])(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?m\.?(?![a-z])')
_NUMBER = r'(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)'
_CUR = r'(tl|try|usd|eur|euro|dolar|₺|\$|€)'
_AMOUNT = re.compile(rf'(?<![\w.,]){_NUMBER}\s*{_CUR}(?![a-z])|(?<![a-z]){_CUR}\s*{_NUMBER}(?![\d.,]*\d)')
_CUR_NAME = {'tl': 'TL', 'try': 'TL', '₺': 'TL', 'usd': 'USD', '$': 'USD', 'dolar': 'USD', 'eur': 'EUR', 'euro': 'EUR', '€': 'EUR'}

# ---- anlam kalıpları (katlanmış metinde) --------------------------------------------------------------------------------------------

_MEET = re.compile(r'(?<![a-z])(toplanti|randevu|gorusme|goruselim|bulusma|bulusalim|ziyaret|mulakat|webinar|seminer|sunum|demo|konferans|davetlisiniz|'
                   r'meeting|appointment|interview|conference|workshop|zoom|google meet)')
_PAY_STRONG = re.compile(r'(?<![a-z])(son odeme|vade|odeme tarih|odeme gunu|odenmesi|odemeniz|odemenizi|taksit|tahsil|due date|due on|payment due|amount due|pay by|due by)')
_PAY_BULK = re.compile(r'(?<![a-z])(son odeme|vade tarih|odeme tarih|due date|payment due|amount due)')
_PAY = re.compile(r'(?<![a-z])(odeme|fatura|borc|havale|eft|invoice|payment|alacagimiz|alacak tutar|alacak bakiye)')
_PAY_NOT = re.compile(r'(?<![a-z])(fatura tarih|duzenleme tarih|duzenlenme tarih|islem tarih|siparis tarih|kesim tarih|invoice date|issue date|order date)')
_PROMISE = re.compile(r"[a-z]{3,}(?:ecegi|acagi)[mz](?![a-z])|(?<![a-z])(teslim ed|teslim tarih|teslimat|soz veri|taahhut|termin|son tarih|son gun|deadline|en gec|"
                      r"no later than|will (?:send|deliver|get back|share|finish|complete|provide)|i promise|we promise)|"
                      r"(?<![a-z])kadar(?![a-z]).{0,40}(?<![a-z])(gonder|ilet|tamamla|teslim|hazir|bitir)")
_BULK_TEXT = re.compile(r'unsubscribe|abonelikten|listeden cik|e-bulten|bulten aboneli|email preferences|e-postalari almak istemiyorsaniz|bu e-postayi almak istemiyorsaniz')
_BULK_FROM = re.compile(r'no-?reply|do-?not-?reply|newsletter|mailer|bulten|kampanya|marketing|notification|bildirim|duyuru')
_QUOTE = re.compile(r"^(-{2,}\s*(original message|orijinal (ileti|mesaj)|forwarded message|iletilen (ileti|mesaj))|on .{5,90} wrote:?$|"
                    r".{5,90} tarihinde .{0,90} yazdi:?$|(from|gonderen|kimden)\s*:\s*\S+)")
_SENT = re.compile(r'(?<=[.!?])\s+(?=[A-ZÇĞİÖŞÜ])')
_REPLY = re.compile(r'^\s*((re|fw|fwd|ynt|yan|ilt|cvp)\s*:\s*)+', re.I)


def _units(text):
    """Alıntılanmış eski yazışma dışındaki satır / cümleler."""
    out = []
    for line in (text or '')[:MAX_TEXT].splitlines():
        s = line.strip()
        if s.startswith('>'):
            continue
        if _QUOTE.match(fold(s)):
            break
        if not s:
            out.append('')
            continue
        out.extend(p.strip() for p in _SENT.split(s) if p.strip())
    return out[:500]


def _date(y, m, d):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def _near(base, m, d):
    """Yılı yazılmamış gün / ay: ileti tarihine en yakın gelecek."""
    c = _date(base.year, m, d)
    if c and c < base - dt.timedelta(days=60):
        c = _date(base.year + 1, m, d)
    return c


def dates(u, base):
    """Katlanmış cümledeki tarihler: [(tarih, başlangıç, bitiş)] ve tarihleri boşlukla örtülmüş metin."""
    found, masked = [], u

    def take(m, day):
        nonlocal masked
        if day:
            found.append((day, m.start(), m.end()))
        masked = masked[:m.start()] + ' ' * (m.end() - m.start()) + masked[m.end():]

    for m in _D_ISO.finditer(masked):
        take(m, _date(int(m[1]), int(m[2]), int(m[3])))
    for m in _D_NUM.finditer(masked):
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
        if mo > 12 >= d:
            d, mo = mo, d
        take(m, _date(y + 2000 if y < 100 else y, mo, d))
    for m in _D_DM.finditer(masked):
        d, mo = int(m[1]), _MONTHS[m[2]]
        take(m, _date(int(m[3]), mo, d) if m[3] else _near(base, mo, d))
    for m in _D_MD.finditer(masked):
        d, mo = int(m[2]), _EN_MONTHS[m[1]]
        take(m, _date(int(m[3]), mo, d) if m[3] else _near(base, mo, d))
    for m in _D_WD.finditer(masked):
        mod, name, gun = m[1], m[2], m[3]
        if name == 'pazar' and not (mod or gun):                 # "pazar" tek başına çarşı / pazar da olabilir
            continue
        wd = _DAYS[name]
        if mod == 'haftaya':
            day = base + dt.timedelta(days=7 - base.weekday() + wd)
        else:
            day = base + dt.timedelta(days=((wd - base.weekday()) % 7) or 7)
        take(m, day)
    for m in _D_REL.finditer(masked):
        w = m[1]
        if w in ('bugun', 'today'):
            day = base
        elif w in ('yarin', 'tomorrow'):
            day = base + dt.timedelta(days=1)
        elif w == 'obur gun':
            day = base + dt.timedelta(days=2)
        elif w in ('haftaya', 'next week'):
            day = base + dt.timedelta(days=7)
        else:                                                    # ay sonu
            day = (base.replace(day=1) + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        take(m, day)
    return sorted(found, key=lambda x: x[1]), masked


def clock(masked, after=0):
    """Tarihleri örtülmüş cümledeki saat: (saat, dakika) ya da None. Tarihten sonra gelen saat yeğlenir."""
    best = None
    for rx in (_T_SAAT, _T_COLON, _T_DOT, _T_AMPM):
        for m in rx.finditer(masked):
            h, mi = int(m[1]), int(m[2] or 0)
            if rx is _T_AMPM:
                h = h % 12 + (12 if m[3] == 'p' else 0)
            rank = (0 if m.start() >= after else 1, abs(m.start() - after))
            if best is None or rank < best[0]:
                best = (rank, (h, mi))
        if best:
            break
    return best[1] if best else None


def amount(u):
    m = _AMOUNT.search(u)
    if not m:
        return ''
    num, cur = (m[1], m[2]) if m[1] else (m[4], m[3])
    return f'{num} {_CUR_NAME.get(cur, cur.upper())}'


def _tz(name):
    for n in (name, config.TZ):
        try:
            if n:
                return ZoneInfo(n)
        except Exception:
            continue
    return dt.timezone(dt.timedelta(hours=3))


def _title(kind, subject, who, outgoing, money=''):
    subject = _REPLY.sub('', subject or '').strip() or '(konu yok)'
    if kind == 'meeting':
        head = 'Randevu'
    elif kind == 'payment':
        head = ('Alacak' if outgoing else 'Ödeme') + (f' {money}' if money else '')
    else:
        head = 'Verdiğiniz söz' if outgoing else (f'Söz ({who})' if who else 'Söz')
    return f'{head}: {subject}'[:200]


_CLAUSE = re.compile(r'[,;]\s+|\s(?:ve|and|ancak|fakat|but)\s')


def _classify(ctx, hm, bulk, subj):
    meet, pay, prom = _MEET.search(ctx), _PAY.search(ctx) or _PAY_STRONG.search(ctx), _PROMISE.search(ctx)
    pay_ok = bool(pay) and (bool(_PAY_STRONG.search(ctx)) or not _PAY_NOT.search(ctx))
    if bulk:
        return 'payment' if _PAY_BULK.search(ctx) else None
    if meet and (hm or not pay_ok):
        return 'meeting'
    if pay_ok:
        return 'payment'
    if prom:
        return 'promise'
    if hm and _MEET.search(subj):
        return 'meeting'
    if _PAY_STRONG.search(subj) and not _PAY_NOT.search(ctx):
        return 'payment'
    return None


def extract(subject, text, when, *, outgoing=False, who='', from_addr='', tz=None):
    """İletiden takvim önerileri: [{'kind', 'start', 'end', 'all_day', 'title', 'note'}]."""
    zone = tz if isinstance(tz, dt.tzinfo) else _tz(tz)
    base = dt.datetime.fromtimestamp(when, zone).date()
    units = _units(text)
    folded = [fold(u) for u in units]
    bulk = bool(_BULK_FROM.search(fold(from_addr).split('@')[0]) or _BULK_TEXT.search(fold(text or '')[:MAX_TEXT * 2]))
    subj = fold(subject)
    out, seen = [], set()
    for i, u in enumerate(folded):
        if not u or len(out) >= MAX_PER_MESSAGE:
            continue
        found, masked = dates(u, base)
        if not found:
            continue
        prev = folded[i - 1] if i and folded[i - 1] and len(folded[i - 1]) <= 80 else ''   # "Son ödeme tarihi:" gibi üst satırdaki etiket
        off = len(prev) + 1
        whole = f'{prev} {u}'
        for day, at, end in found:
            if day < base or day > base + dt.timedelta(days=730):
                continue
            hm = clock(masked, end)
            # önce tarihin kendi yan cümlesi ("kesim tarihi 05.12, son ödeme tarihi 15.12" ayrışsın); tek tarih varsa bütün cümle
            cuts = [m.end() for m in _CLAUSE.finditer(whole)]
            lo = max([c for c in cuts if c <= off + at], default=0)
            hi = min([c for c in cuts if c > off + end], default=len(whole))
            ctx = whole[lo:hi]
            kind = _classify(ctx, hm, bulk, subj)
            if not kind and len(found) == 1:
                ctx = whole
                kind = _classify(ctx, hm, bulk, subj)
            if not kind or (kind, day) in seen:
                continue
            seen.add((kind, day))
            money = ''
            if kind == 'payment':                                # tutar: önce tarihin yanında, sonra komşu satırlarda
                money = next((a for a in map(amount, [ctx, whole] + folded[i + 1:i + 4] + folded[max(0, i - 2):i]) if a), '')
            timed = bool(hm) and kind != 'payment'
            start = dt.datetime.combine(day, dt.time(*hm) if timed else dt.time(0), zone)
            ts = int(start.timestamp())
            out.append({'kind': kind, 'start': ts, 'end': ts + 3600 if timed else ts, 'all_day': int(not timed),
                        'title': _title(kind, subject, who, outgoing, money), 'note': '“' + units[i][:300] + '”'})
            if len(out) >= MAX_PER_MESSAGE:
                break
    return out


# ---- takvim daveti ekleri (.ics) ---------------------------------------------------------------------------------------------------

_ICS_DT = re.compile(r'^(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z)?)?$')


def _ics_time(params, value, zone):
    m = _ICS_DT.match(value.strip())
    if not m:
        return None
    y, mo, d = int(m[1]), int(m[2]), int(m[3])
    try:
        if not m[4]:
            return int(dt.datetime(y, mo, d, tzinfo=zone).timestamp()), 1
        z = dt.timezone.utc if m[7] else zone
        tzid = re.search(r'TZID=([^;:]+)', params, re.I)
        if tzid and not m[7]:
            try:
                z = ZoneInfo(tzid[1].strip('"'))
            except Exception:
                z = zone
        return int(dt.datetime(y, mo, d, int(m[4]), int(m[5]), tzinfo=z).timestamp()), 0
    except ValueError:
        return None


def ics_events(data, zone):
    """text/calendar ekindeki etkinlikler (yinelenenlerin yalnız ilki). İptal bildirimleri atlanır."""
    try:
        text = data.decode('utf-8', 'replace')
    except AttributeError:
        text = str(data)
    text = re.sub(r'\r?\n[ \t]', '', text)
    if re.search(r'^METHOD:\s*CANCEL', text, re.M | re.I):
        return []
    out = []
    for block in re.findall(r'BEGIN:VEVENT(.*?)END:VEVENT', text, re.S | re.I)[:MAX_PER_MESSAGE]:
        props = {}
        for line in block.splitlines():
            m = re.match(r'([A-Za-z-]+)((?:;[^:]*)?):(.*)$', line.strip())
            if m and m[1].upper() not in props:
                props[m[1].upper()] = (m[2], m[3])
        if 'DTSTART' not in props:
            continue
        start = _ics_time(*props['DTSTART'], zone)
        if not start:
            continue
        end = _ics_time(*props['DTEND'], zone) if 'DTEND' in props else None
        clean = lambda v: re.sub(r'\\([,;\\])', r'\1', v.replace('\\n', ' ').replace('\\N', ' ')).strip()   # noqa: E731
        ts, all_day = start
        out.append({'kind': 'meeting', 'start': ts, 'end': max(ts, end[0] - (1 if all_day else 0)) if end else (ts if all_day else ts + 3600), 'all_day': all_day,
                    'summary': clean(props.get('SUMMARY', ('', ''))[1]), 'note': clean(props.get('LOCATION', ('', ''))[1])[:300]})
    return out


# ---- ileti taraması ----------------------------------------------------------------------------------------------------------------

def user_zone(con):
    r = con.execute("SELECT value FROM settings WHERE key='tz'").fetchone()
    name = r['value'] if r else ''
    return _tz(name.decode('utf-8', 'replace') if isinstance(name, bytes) else name)


def set_zone(con, name):
    name = str(name or '')[:64]
    try:
        ZoneInfo(name)
    except Exception:
        return False
    con.execute("INSERT INTO settings(key,value) VALUES('tz',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (name,))
    return True


def scan_message(con, mid, zone=None):
    """İletiyi tarayıp bulduklarını events tablosuna auto=1 ile yazar. Dönüş: eklenen etkinlik sayısı."""
    m = con.execute('SELECT subject, body_text, date, outgoing, draft, from_name, from_addr FROM messages WHERE id=?', (mid,)).fetchone()
    if not m:
        return 0
    zone = zone or user_zone(con)
    con.execute('DELETE FROM events WHERE message_id=? AND auto=1', (mid,))
    items = []
    if not m['draft']:
        for a in con.execute("SELECT b.data FROM attachments a JOIN blobs b ON b.sha=a.sha WHERE a.message_id=? AND a.size<300000 AND "
                             "(a.mime='text/calendar' OR lower(a.filename) LIKE '%.ics') LIMIT 2", (mid,)):
            for e in ics_events(bytes(a['data']), zone):
                e['title'] = f"Randevu: {e.pop('summary') or _REPLY.sub('', m['subject'] or '').strip() or '(konu yok)'}"[:200]
                items.append(e)
        found = extract(m['subject'], m['body_text'], m['date'], outgoing=bool(m['outgoing']), who=m['from_name'] or m['from_addr'],
                        from_addr=m['from_addr'], tz=zone)
        items += [e for e in found if not (items and e['kind'] == 'meeting')]      # davet eki varsa metindeki aynı randevu yinelenmesin
    added = 0
    for e in items[:MAX_PER_MESSAGE]:
        day = e['start'] - e['start'] % 86400
        if con.execute('SELECT 1 FROM events WHERE (message_id=? AND auto=0 AND start>=? AND start<?) OR (auto=1 AND kind=? AND start=? AND title=?)',
                       (mid, day - 86400, day + 2 * 86400, e['kind'], e['start'], e['title'])).fetchone():
            continue                                                               # kullanıcının kendi eklediği ya da hatırlatma iletisinin yinelediği
        con.execute('INSERT INTO events(message_id,title,note,start,end,all_day,remind_at,created,auto,kind) VALUES(?,?,?,?,?,?,NULL,?,1,?)',
                    (mid, e['title'], e['note'], e['start'], e['end'], e['all_day'], dbm.now(), e['kind']))
        added += 1
    con.execute('UPDATE messages SET agenda_scan=1 WHERE id=?', (mid,))
    return added


# ---- eski iletilerin geriye dönük taranması ----------------------------------------------------------------------------------------

JOBS = {}
_guard = threading.Lock()


def job_state(user_id):
    return dict(JOBS.get(user_id) or {'state': 'idle'})


def pending(con):
    return con.execute('SELECT COUNT(*) FROM messages WHERE agenda_scan=0').fetchone()[0]


def counts(con):
    out = dict.fromkeys(KINDS, 0)
    for r in con.execute("SELECT e.kind, COUNT(*) n FROM events e LEFT JOIN messages m ON m.id=e.message_id WHERE e.auto=1 AND COALESCE(m.deleted,0)=0 GROUP BY e.kind"):
        if r['kind'] in out:
            out[r['kind']] = r['n']
    return out


def start(user_id, reset=False):
    with _guard:
        if (JOBS.get(user_id) or {}).get('state') == 'running':
            return False
        job = JOBS[user_id] = {'state': 'running', 'done': 0, 'total': 0, 'found': 0}
    threading.Thread(target=_run, args=(user_id, job, reset), name=f'mm-agenda-{user_id}', daemon=True).start()
    return True


def _run(user_id, job, reset):
    con = dbm.user_db(user_id)
    try:
        if reset:
            con.execute('DELETE FROM events WHERE auto=1')
            con.execute('UPDATE messages SET agenda_scan=0')
            con.commit()
        zone = user_zone(con)
        job['total'] = pending(con)
        while True:
            rows = con.execute('SELECT id FROM messages WHERE agenda_scan=0 ORDER BY date LIMIT 200').fetchall()   # eskiden yeniye: hatırlatmalar ilk iletiye bağlanır
            if not rows:
                break
            for r in rows:
                job['found'] += scan_message(con, r['id'], zone)
                job['done'] += 1
            con.commit()
        job['state'] = 'done'
    except Exception:
        log.exception('takvim taraması çöktü u%s', user_id)
        job['state'] = 'error'
    finally:
        con.close()
