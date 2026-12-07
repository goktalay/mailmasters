"""Döviz kurları: TCMB'nin günlük gösterge kurları (döviz satış), alışverişleri o günkü kurdan TL'ye çevirmek için.

TCMB'ye yalnız tarih sorulur; kullanıcıya ait hiçbir veri gönderilmez. Kurlar kullanıcı veritabanında saklanır, aynı gün bir daha sorulmaz.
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
        r = httpx.get(URL.format(day, day), timeout=8, headers={'User-Agent': 'MailMasters/1.0'})
    except httpx.HTTPError as e:
        raise FxError(str(e))
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise FxError(f'HTTP {r.status_code}')
    return parse(r.text) or None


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
    for back in range(BACK + 1):
        d = day - timedelta(days=back)
        try:
            got = fetch_day(d)
        except FxError as e:
            log.warning('kur alınamadı (%s): %s', d, e)
            state['down'] = True
            return None
        if got:
            state['mem'][key] = (got, d.isoformat())
            if back == 0 or day < datetime.now(TR).date():          # bugünün bülteni henüz çıkmadıysa dünkü kur kalıcı yazılmaz
                con.executemany('INSERT OR REPLACE INTO fx(day,cur,rate,src) VALUES(?,?,?,?)', [(key, c, v, d.isoformat()) for c, v in got.items()])
            return (got[cur], d.isoformat()) if cur in got else None
    state['mem'][key] = ({}, '')
    return None
