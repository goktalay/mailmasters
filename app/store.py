"""Kullanıcı veritabanındaki ileti işlemleri: ekleme, silme, arama dizini."""
import hashlib
import json
import re

from . import db as dbm
from . import agenda, geo, shopping, threads
from .mailparse import parse

_TOKEN = re.compile(r'[\w@.\-]+', re.U)


def fts_query(q):
    tokens = [t.strip('.-') for t in _TOKEN.findall(q or '')][:8]
    return ' '.join('"' + t.replace('"', '') + '"*' for t in tokens if t)


def find_message(con, account_id, msgkey):
    r = con.execute('SELECT id FROM messages WHERE account_id=? AND msgkey=?', (account_id, msgkey)).fetchone()
    return r['id'] if r else None


def add_message(con, account_id, raw, *, seen=0, flagged=0, draft=0, outgoing=0, fallback_date=None, bcc=None):
    """Ham iletiyi ayrıştırıp yazar. Aynı ileti (Message-ID) hesapta varsa onu döndürür. Dönüş: (id, yeni_mi)."""
    p = parse(raw, fallback_date)
    existing = find_message(con, account_id, p['msgkey'])
    if existing:
        return existing, False
    files = [a for a in p['attachments'] if not a['inline']]
    bcc = bcc if bcc is not None else p['bcc']
    cur = con.execute(
        'INSERT INTO messages(account_id,msgkey,subject,from_name,from_addr,to_addrs,cc_addrs,bcc_addrs,date,size,seen,flagged,draft,outgoing,'
        'has_att,snippet,body_text,body_html,message_id,in_reply_to,refs,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (account_id, p['msgkey'], p['subject'], p['from_name'], p['from_addr'], json.dumps(p['to']), json.dumps(p['cc']), json.dumps(bcc),
         p['date'], p['size'], seen, flagged, draft, outgoing, int(bool(files)), p['snippet'], p['text'], p['html'],
         p['message_id'], p['in_reply_to'], p['refs'], dbm.now()))
    mid = cur.lastrowid
    addrs = set()
    if p['from_addr']:
        addrs.add((p['from_addr'], 'f'))
    for kind, lst in (('t', p['to']), ('c', p['cc']), ('c', bcc)):
        for _, a in lst:
            addrs.add((a, kind))
    con.executemany('INSERT INTO msg_addr(message_id,addr,kind) VALUES(?,?,?)', [(mid, a, k) for a, k in addrs])
    for a in p['attachments']:
        sha = hashlib.sha256(a['data']).hexdigest()
        con.execute('INSERT OR IGNORE INTO blobs(sha,data,size) VALUES(?,?,?)', (sha, a['data'], len(a['data'])))
        con.execute('INSERT INTO attachments(message_id,filename,mime,size,sha,cid,inline) VALUES(?,?,?,?,?,?,?)',
                    (mid, a['filename'][:255], a['mime'], len(a['data']), sha, a['cid'], a['inline']))
    ip, ip_kind = ('', '') if outgoing or draft else geo.origin(raw)
    con.execute('UPDATE messages SET origin_ip=?, origin_kind=? WHERE id=?', (ip, ip_kind, mid))
    threads.assign(con, mid)
    geo.scan_message(con, mid, p['text'], p['html'])
    agenda.scan_message(con, mid)
    shopping.scan_message(con, mid)
    recipients = ' '.join(f'{n} {a}' for n, a in p['to'] + p['cc'] + bcc)
    con.execute('INSERT INTO msg_fts(rowid,subject,sender,recipients,body,files) VALUES(?,?,?,?,?,?)',
                (mid, p['subject'], f"{p['from_name']} {p['from_addr']}", recipients, p['text'][:200_000], ' '.join(a['filename'] for a in files)))
    return mid, True


def delete_messages(con, ids):
    if not ids:
        return
    marks = ','.join('?' * len(ids))
    con.execute(f'DELETE FROM msg_fts WHERE rowid IN ({marks})', ids)
    con.execute(f'DELETE FROM events WHERE auto=1 AND message_id IN ({marks})', ids)
    con.execute(f"DELETE FROM translations WHERE (kind='m' AND ref IN ({marks})) OR (kind='a' AND ref IN (SELECT id FROM attachments WHERE message_id IN ({marks})))", list(ids) * 2)
    con.execute(f'DELETE FROM messages WHERE id IN ({marks})', ids)
    gc_blobs(con)


def delete_account(con, account_id):
    con.execute('DELETE FROM msg_fts WHERE rowid IN (SELECT id FROM messages WHERE account_id=?)', (account_id,))
    con.execute('DELETE FROM accounts WHERE id=?', (account_id,))
    gc_blobs(con)


def gc_blobs(con):
    con.execute('DELETE FROM blobs WHERE sha NOT IN (SELECT sha FROM attachments)')
