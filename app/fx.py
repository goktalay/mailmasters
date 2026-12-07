"""Döviz kurları: TCMB'nin günlük gösterge kurları (döviz satış), alışverişleri o günkü kurdan TL'ye çevirmek için.

TCMB'ye ulaşılamazsa (yurt dışındaki sunucuları engelleyebiliyor) Avrupa Merkez Bankası'nın gösterge kurları kullanılır (frankfurter.dev üzerinden)
ve kurun kaynağı ayrıca belirtilir. Her iki kaynağa da yalnız tarih sorulur; kullanıcıya ait hiçbir veri gönderilmez. Kurlar kullanıcı veritabanında saklanır, aynı gün bir daha sorulmaz.
Hafta sonu ve tatillerde bülten yoktur: o gün için en son yayımlanan bülten kullanılır ve hangi günün kuru olduğu ayrıca tutulur.
"""
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx

log = logging.getLogger('mailmasters.fx')
URL = 'https://www.tcmb.gov.tr/kurlar/{:%Y%m}/{:%d%m%Y}.xml'
TR = timezone(timedelta(hours=3))
BACK = 10                       # en çok bu kadar gün geriye bakılır (uzun bayram tatilleri)
_CUR = re.compile(r'<Currency\b[^>]*\bKod="([A-Z]{3})"[^>]*>(.*?)</Currency>', re.S)
_UNIT = re.compile(r'<Unit>\s*(\d+)\s*</Unit>')
_SELL = re.compile(r'<ForexSelling>\s*([\d.]+)\s*</ForexSelling>')


class FxError(Exception):
    pass


def parse(xml):
    """TCMB bülteni → {'USD': 42.1234, …} (1 birim yabancı paranın TL karşılığı)"""
    out = {}
    for code, body in _CUR.findall(xml or ''):
        unit, sell = _UNIT.search(body), _SELL.search(body)
        if sell:
            try:
                out[code] = float(sell.group(1)) / max(1, int(unit.group(1)) if unit else 1)
            except ValueError:
                pass
    return out


def fetch_day(day):
    """O günün bülteni; bülten yoksa (tatil) None. Ağ hatasında FxError."""
    try:
        r = httpx.get(URL.format(day, day), timeout=5, headers={'User-Agent': 'MailMasters/1.0'})
    except httpx.HTTPError as e:
        raise FxError(str(e))
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise FxError(f'HTTP {r.status_code}')
    return parse(r.text) or None


ECB = ('https://api.frankfurter.dev/v1/{}?base=EUR', 'https://api.frankfurter.app/{}?from=EUR')


def fetch_ecb(day):
    """Avrupa Merkez Bankası kurları → ({'USD': TL karşılığı, …}, bültenin günü). Tatilde kaynak son iş gününü kendisi verir. Hata: FxError."""
    last = 'yanıt yok'
    for url in ECB:
        try:
            r = httpx.get(url.format(day.isoformat()), timeout=6, follow_redirects=True, headers={'User-Agent': 'MailMasters/1.0'})
            if r.status_code != 200:
                last = f'HTTP {r.status_code}'
                continue
            data = r.json()
            rates = {str(k): float(v) for k, v in (data.get('rates') or {}).items()}
            lira = rates.get('TRY')
            if not lira:
                last = 'TRY kuru yok'
                continue
            out = {c: lira / v for c, v in rates.items() if v > 0 and c != 'TRY'}
            out['EUR'] = lira
            return out, str(data.get('date') or day.isoformat())[:10]
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as e:
            last = str(e) or type(e).__name__
    raise FxError(last)


def day_of(ts):
    return datetime.fromtimestamp(ts or 0, TR).date()


def rate(con, ts, cur, state, fetch=True):
    """(kur, kurun ait olduğu gün 'YYYY-AA-GG') ya da None. state: bir derleme boyunca paylaşılan sözlük (ağ kesikse yeniden denenmez)."""
    day = day_of(ts)
    key = day.isoformat()
    if key in state.setdefault('mem', {}):
        got = state['mem'][key]
        return (got[0][cur], got[1]) if cur in got[0] else None
    rows = con.execute('SELECT cur, rate, src FROM fx WHERE day=?', (key,)).fetchall()
    if rows:
        state['mem'][key] = ({r['cur']: r['rate'] for r in rows}, rows[0]['src'])
        return rate(con, ts, cur, state, fetch)
    if not fetch or state.get('down') or day > datetime.now(TR).date():
        return None
    today = datetime.now(TR).date()

    def keep(got, src, final):
        state['mem'][key] = (got, src)
        if final:
            con.executemany('INSERT OR REPLACE INTO fx(day,cur,rate,src) VALUES(?,?,?,?)', [(key, c, v, src) for c, v in got.items()])
        return (got[cur], src) if cur in got else None

    if not state.get('tcmb_down'):
        for back in range(BACK + 1):
            d = day - timedelta(days=back)
            try:
                got = fetch_day(d)
            except FxError as e:
                log.warning('TCMB kuru alınamadı (%s): %s; Avrupa Merkez Bankası kuru denenecek', d, e)
                state['tcmb_down'] = True
                state['why'] = f'TCMB: {e}'
                break
            if got:
                return keep(got, d.isoformat(), back == 0 or day < today)     # bugünün bülteni henüz çıkmadıysa dünkü kur kalıcı yazılmaz
        else:
            state['mem'][key] = ({}, '')
            return None
    try:
        got, src = fetch_ecb(day)
    except FxError as e:
        log.warning('Avrupa Merkez Bankası kuru alınamadı (%s): %s', day, e)
        state['down'] = True
        state['why'] = (state.get('why', '') + f' · AMB: {e}').strip(' ·')
        return None
    return keep(got, src + ' AMB', day < today)
