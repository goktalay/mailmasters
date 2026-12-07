"""Yazışma (thread) gruplaması: bir ileti ile ona yazılan yanıtlar tek yazışma sayılır.

Bağ önce başlıklardan kurulur (References / In-Reply-To ↔ Message-ID; iletiler hangi sırayla gelirse gelsin). Başlık bağı yoksa
ihtiyatlı bir yedek kullanılır: aynı hesapta, 90 gün içinde, "Re:/Ynt:" ön eki dışında aynı konu ve en az bir ortak muhatap.
Taslaklar gruplanmaz. Her şey sunucuda, kullanıcının kendi veritabanında yapılır.
"""
import re

_ID = re.compile(r'<[^<>\s]+>')
_PREFIX = re.compile(r'^\s*(?:(?:re|ynt|yan[ıi]t|cvp|fw|fwd|ilt|i̇lt|aw|wg|sv|tr|rv|res)\s*(?:\[\d+\])?\s*[:：]\s*)+', re.I)
WINDOW = 90 * 86400
MAX_REFS = 40


def norm_subject(subject):
    """(karşılaştırma anahtarı, yanıt / iletme ön eki var mı)"""
    s = subject or ''
    rest = _PREFIX.sub('', s)
    return re.sub(r'\s+', ' ', rest).strip().casefold(), rest != s


def _ids(*headers):
    out = []
    for h in headers:
        for i in _ID.findall(h or ''):
            if i not in out:
                out.append(i)
    return out[-MAX_REFS:]


def assign(con, mid):
    """İletiyi yazışmasına bağlar; gerekiyorsa ayrı duran yazışmaları birleştirir. Dönüş: thread_id."""
    m = con.execute('SELECT account_id, subject, message_id, in_reply_to, refs, date, draft FROM messages WHERE id=?', (mid,)).fetchone()
    if not m:
        return None
    key, is_re = norm_subject(m['subject'])
    if m['draft']:
        con.execute('UPDATE messages SET thread_id=id, thread_subj=?, thread_re=? WHERE id=?', (key, int(is_re), mid))
        return mid
    refs = [r for r in _ids(m['refs'], m['in_reply_to']) if r != m['message_id']]
    con.execute('DELETE FROM msg_refs WHERE message_id=?', (mid,))
    con.executemany('INSERT INTO msg_refs(ref,message_id) VALUES(?,?)', [(r, mid) for r in refs])
    tids = set()
    if refs:                                             # yanıtladığım iletiler
        marks = ','.join('?' * len(refs))
        tids |= {r[0] for r in con.execute(f'SELECT thread_id FROM messages WHERE message_id IN ({marks}) AND id!=? AND draft=0', refs + [mid])}
    keys = refs + ([m['message_id']] if m['message_id'] else [])
    if keys:                                             # beni yanıtlayanlar ve aynı iletiye yanıt veren kardeşler (asıl ileti henüz gelmemiş olabilir)
        marks = ','.join('?' * len(keys))
        tids |= {r[0] for r in con.execute(
            f'SELECT x.thread_id FROM msg_refs r JOIN messages x ON x.id=r.message_id WHERE r.ref IN ({marks}) AND x.id!=? AND x.draft=0', keys + [mid])}
    tids.discard(None)
    if not tids and len(key) >= 4:                       # başlık bağı yok: konu + ortak muhatap
        own = {r[0] for r in con.execute('SELECT lower(email) FROM accounts')}
        mine = {r[0] for r in con.execute('SELECT addr FROM msg_addr WHERE message_id=?', (mid,))} - own
        if mine:
            rows = con.execute(
                'SELECT id, thread_id FROM messages WHERE account_id=? AND thread_subj=? AND id!=? AND draft=0 AND date BETWEEN ? AND ?'
                + ('' if is_re else ' AND thread_re=1') + ' ORDER BY date DESC LIMIT 20',
                (m['account_id'], key, mid, m['date'] - WINDOW, m['date'] + WINDOW)).fetchall()
            marks = ','.join('?' * len(mine))
            for r in rows:
                if con.execute(f'SELECT 1 FROM msg_addr WHERE message_id=? AND addr IN ({marks}) LIMIT 1', [r['id']] + list(mine)).fetchone():
                    tids.add(r['thread_id'] or r['id'])
                    break
    tid = min(tids) if tids else mid
    con.execute('UPDATE messages SET thread_id=?, thread_subj=?, thread_re=? WHERE id=?', (tid, key, int(is_re), mid))
    others = [t for t in tids if t != tid]
    if others:
        con.execute(f"UPDATE messages SET thread_id=? WHERE thread_id IN ({','.join('?' * len(others))})", [tid] + others)
    return tid


def ensure(con):
    """Gruplama eklenmeden önce indirilmiş iletileri bir kez yazışmalara bağlar (eskiden yeniye)."""
    if con.execute("SELECT 1 FROM settings WHERE key='threads_built'").fetchone():
        return
    for r in con.execute('SELECT id FROM messages ORDER BY date, id').fetchall():
        assign(con, r['id'])
    con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('threads_built','1')")
    con.commit()
