"""Arka plan işleri: içe aktarma / eşitleme, bayrakların sunucuya yazılması, Gönderilenler'e ekleme."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import config, security, store
from . import db as dbm
from .imapc import Imap, ImapError

log = logging.getLogger('mailmasters.sync')
BATCH = 20
BIG = 8 * 1024 * 1024         # bundan büyük iletiler tek tek indirilir (bellek)
JOBS = {}                      # (user_id, account_id) -> durum sözlüğü
_locks = {}
_guard = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='mm-bg')
_stop = threading.Event()


def _lock(key):
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def job_state(user_id, account_id):
    return dict(JOBS.get((user_id, account_id)) or {'state': 'idle'})


def refresh_folders(con, account_id, imap):
    """Sunucudaki klasör listesini rfolders tablosuna işler; yeni klasörler seçili gelmez."""
    seen = set()
    for f in imap.folders():
        seen.add(f['path'])
        con.execute('INSERT INTO rfolders(account_id,path,name,delim,role) VALUES(?,?,?,?,?) '
                    'ON CONFLICT(account_id,path) DO UPDATE SET name=excluded.name, delim=excluded.delim, role=excluded.role',
                    (account_id, f['path'], f['name'], f['delim'], f['role']))
    return seen


def start(user_id, account_id):
    """Hesap için eşitleme işini başlatır; zaten çalışıyorsa dokunmaz."""
    key = (user_id, account_id)
    lock = _lock(key)
    if not lock.acquire(blocking=False):
        return False
    JOBS[key] = {'state': 'running', 'folder': '', 'done': 0, 'total': 0, 'added': 0, 'error': '', 'started': dbm.now()}

    def work():
        try:
            run(user_id, account_id, JOBS[key])
        finally:
            lock.release()
    threading.Thread(target=work, daemon=True, name=f'mm-sync-{user_id}-{account_id}').start()
    return True


def run(user_id, account_id, job):
    con = dbm.user_db(user_id)
    try:
        acc = con.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
        if not acc:
            job.update(state='error', error='not_found')
            return
        with Imap(acc, security.unseal(acc['secret'])) as imap:
            refresh_folders(con, account_id, imap)
            con.commit()
            folders = con.execute('SELECT * FROM rfolders WHERE account_id=? AND selected=1 ORDER BY (role=?) DESC, path', (account_id, 'inbox')).fetchall()
            plan = []
            job['scan_total'] = len(folders)
            for n, f in enumerate(folders):
                job['scan_done'] = n
                try:
                    st = imap.status(f['path'])
                    imap.select(f['path'])
                    if f['uidvalidity'] and st['uidvalidity'] and f['uidvalidity'] != st['uidvalidity']:
                        con.execute('DELETE FROM msg_loc WHERE rfolder_id=?', (f['id'],))
                    con.execute('UPDATE rfolders SET uidvalidity=?, total=? WHERE id=?', (st['uidvalidity'] or f['uidvalidity'], st['messages'], f['id']))
                    con.commit()
                    _retry_oversize(con, imap, f)
                    have = {r['uid'] for r in con.execute('SELECT uid FROM msg_loc WHERE rfolder_id=?', (f['id'],))}
                    server = imap.uids(acc['import_since'])
                    missing = sorted((u for u in server if u not in have), reverse=True)
                    plan.append((f, missing, sorted(have & set(server), reverse=True)[:300]))
                    job['total'] += len(missing)
                except ImapError as e:
                    log.warning('klasör atlandı %s: %s %s', f['path'], e.code, e.detail)
            for f, missing, known in plan:
                job['folder'] = f['name']
                imap.select(f['path'])
                _refresh_flags(con, imap, f, known)
                for i in range(0, len(missing), BATCH):
                    if _stop.is_set():
                        return
                    if not con.execute('SELECT 1 FROM accounts WHERE id=?', (account_id,)).fetchone():
                        job.update(state='error', error='not_found')
                        return
                    _fetch_batch(con, imap, account_id, f, missing[i:i + BATCH], job)
                    con.commit()
                    if (dbm.user_dir(user_id) / 'mail.db').stat().st_size > config.QUOTA_MB * 1024 * 1024:
                        raise ImapError('quota_exceeded')
        con.execute("UPDATE accounts SET last_sync=?, last_error='' WHERE id=?", (dbm.now(), account_id))
        con.commit()
        job.update(state='done', folder='')
    except ImapError as e:
        log.warning('eşitleme hatası u%s a%s: %s %s', user_id, account_id, e.code, e.detail)
        _fail(con, account_id, job, e.code)
    except Exception:
        log.exception('eşitleme çöktü u%s a%s', user_id, account_id)
        _fail(con, account_id, job, 'internal')
    finally:
        con.close()


def _fail(con, account_id, job, code):
    job.update(state='error', error=code)
    try:
        con.rollback()
        con.execute('UPDATE accounts SET last_error=? WHERE id=?', (code, account_id))
        con.commit()
    except Exception:
        pass


def _refresh_flags(con, imap, f, uids):
    """Sunucuda okundu/yıldız durumu değişmiş son iletileri yerelde günceller."""
    for uid, m in imap.meta(uids).items():
        con.execute('UPDATE messages SET seen=?, flagged=? WHERE id=(SELECT message_id FROM msg_loc WHERE rfolder_id=? AND uid=?) AND (seen!=? OR flagged!=?)',
                    (m['seen'], m['flagged'], f['id'], uid, m['seen'], m['flagged']))
    con.commit()


def _retry_oversize(con, imap, f):
    """Eski boyut sınırı yüzünden atlanmış iletileri yeniden indirilecek duruma getirir (klasör başına bir kez).

    Atlanan ile kullanıcının kalıcı sildiği ileti aynı boş kayıtla tutulur; ayrım sunucudaki boyuttan yapılır: eski sınırın
    üstündeki ileti hiç indirilmemiştir, dolayısıyla silinmiş de olamaz."""
    key = f'big_retry_{f["id"]}'
    if con.execute('SELECT 1 FROM settings WHERE key=?', (key,)).fetchone():
        return
    empty = [r['uid'] for r in con.execute('SELECT uid FROM msg_loc WHERE rfolder_id=? AND message_id IS NULL', (f['id'],))]
    for i in range(0, len(empty), 500):
        for uid, m in imap.meta(empty[i:i + 500]).items():
            if m['size'] > config.OLD_MESSAGE_LIMIT:
                con.execute('DELETE FROM msg_loc WHERE rfolder_id=? AND uid=? AND message_id IS NULL', (f['id'], uid))
    con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,'1')", (key,))
    con.commit()


FAIL_LIMIT = 3      # bir ileti bu kadar eşitlemede alınamaz / işlenemezse atlanır


def _strike(con, f, uid, why):
    """Tek iletiye özgü hata: sayaç artar; sınırı aşınca ileti boş kayıtla işaretlenip bir daha denenmez. True: atlandı."""
    key = f'sync_fail_{f["id"]}_{uid}'
    n = int((con.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone() or ['0'])[0]) + 1
    if n >= FAIL_LIMIT:
        con.execute('DELETE FROM settings WHERE key=?', (key,))
        con.execute('INSERT OR IGNORE INTO msg_loc(message_id,rfolder_id,uid) VALUES(NULL,?,?)', (f['id'], uid))
    else:
        con.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (key, str(n)))
    con.commit()
    log.warning('ileti alınamadı (%s/%s) %s uid %s: %s', n, FAIL_LIMIT, f['path'], uid, why)
    return n >= FAIL_LIMIT


def _fetch_batch(con, imap, account_id, f, uids, job):
    meta = imap.meta(uids)
    limit = config.MAX_MESSAGE_BYTES
    wanted = [u for u in uids if u in meta and (not limit or meta[u]['size'] <= limit)]
    small = [u for u in wanted if meta[u]['size'] <= BIG]
    singles = [u for u in wanted if meta[u]['size'] > BIG]
    try:
        bodies = imap.bodies(small)
    except ImapError:                  # toplu istek başarısız: tek tek denenir, sorunlu ileti diğerlerini kilitlemesin
        bodies, singles = {}, wanted
    failed = {}
    for u in singles:
        try:
            bodies.update(imap.bodies([u]))
        except ImapError as e:
            imap.select(f['path'])     # bağlantı koptuysa burada hata verir ve eşitleme durur; ayaktaysa sorun bu iletidedir
            failed[u] = e.detail or e.code
    for uid in uids:
        raw = bodies.get(uid)
        if uid in failed:
            if _strike(con, f, uid, failed[uid]):
                job['skipped'] = job.get('skipped', 0) + 1
        elif raw is not None:
            m = meta[uid]
            con.execute('SAVEPOINT msg')
            try:
                mid, new = store.add_message(con, account_id, raw, seen=m['seen'], flagged=m['flagged'], fallback_date=m['internaldate'],
                                             outgoing=int(f['role'] == 'sent'))
                con.execute('INSERT OR REPLACE INTO msg_loc(message_id,rfolder_id,uid) VALUES(?,?,?)', (mid, f['id'], uid))
                con.execute('RELEASE msg')
                job['added'] += int(new)
            except Exception as e:     # bozuk ileti: diğerlerini ve sonraki eşitlemeleri durdurmasın
                con.execute('ROLLBACK TO msg')
                con.execute('RELEASE msg')
                log.exception('ileti işlenemedi a%s %s uid %s', account_id, f['path'], uid)
                if _strike(con, f, uid, type(e).__name__):
                    job['skipped'] = job.get('skipped', 0) + 1
        else:
            # Sınırı aşan ya da sunucunun gövdesini vermediği ileti: konumu boş kayıtla işaretlenir. Yoksa her eşitlemede yeniden
            # "bekleyen" sayılır ve ilerleme kutusu hiç kapanmaz ("0 / 2 ileti").
            size = meta[uid]['size'] if uid in meta else 0
            log.warning('ileti atlandı a%s %s uid %s (%s bayt)', account_id, f['path'], uid, size)
            con.execute('INSERT OR IGNORE INTO msg_loc(message_id,rfolder_id,uid) VALUES(NULL,?,?)', (f['id'], uid))
            job['skipped'] = job.get('skipped', 0) + 1
        job['done'] += 1


def push_flag(user_id, message_ids, flag, on):
    """Okundu / yıldız değişikliğini IMAP sunucusuna arka planda yazar."""
    def work():
        con = dbm.user_db(user_id)
        try:
            marks = ','.join('?' * len(message_ids))
            rows = con.execute(f'SELECT l.uid, r.path, r.account_id FROM msg_loc l JOIN rfolders r ON r.id=l.rfolder_id WHERE l.message_id IN ({marks})',
                               message_ids).fetchall()
            by_account = {}
            for r in rows:
                by_account.setdefault(r['account_id'], []).append(r)
            for account_id, items in by_account.items():
                acc = con.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
                try:
                    with Imap(acc, security.unseal(acc['secret'])) as imap:
                        for r in items:
                            imap.set_flag(r['path'], r['uid'], flag, on)
                except ImapError as e:
                    log.warning('bayrak yazılamadı a%s: %s', account_id, e.code)
        except Exception:
            log.exception('bayrak işi çöktü')
        finally:
            con.close()
    if message_ids:
        _pool.submit(work)


def append_sent(user_id, account_id, raw):
    """Gönderilen iletiyi sunucunun Gönderilenler klasörüne ekler, ardından eşitler."""
    def work():
        con = dbm.user_db(user_id)
        try:
            acc = con.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
            sent = con.execute("SELECT path FROM rfolders WHERE account_id=? AND role='sent' ORDER BY selected DESC LIMIT 1", (account_id,)).fetchone()
            if acc and sent:
                with Imap(acc, security.unseal(acc['secret'])) as imap:
                    imap.append(sent['path'], raw)
        except ImapError as e:
            log.warning('Gönderilenler\'e eklenemedi a%s: %s', account_id, e.code)
        except Exception:
            log.exception('Gönderilenler işi çöktü')
        finally:
            con.close()
        start(user_id, account_id)
    _pool.submit(work)


MAX_PARALLEL = 4               # aynı anda en çok bu kadar hesap arka planda eşitlenir


def sync_all_once():
    """Bütün kullanıcıların bütün hesaplarını eşitler; kimsenin oturumunun açık olması gerekmez. Dönüş: başlatılan iş sayısı.

    Her hesap kendi iş parçacığında çalışır: büyük bir kutunun ilk indirmesi ya da yanıt vermeyen bir sunucu diğer hesapları bekletmez."""
    started = 0
    for user_id in dbm.all_user_ids():
        try:
            con = dbm.user_db(user_id)
            try:
                ids = [r['id'] for r in con.execute('SELECT id FROM accounts WHERE setup_done=1')]
            finally:
                con.close()
        except Exception:
            log.exception('hesaplar okunamadı u%s', user_id)
            continue
        for account_id in ids:
            while not _stop.is_set() and sum(1 for j in list(JOBS.values()) if j.get('state') == 'running') >= MAX_PARALLEL:
                time.sleep(0.5)
            if _stop.is_set():
                return started
            started += int(start(user_id, account_id))
    return started


def _periodic():
    while not _stop.wait(config.SYNC_INTERVAL_S):
        try:
            sync_all_once()
        except Exception:                                        # döngü hiçbir hatada ölmesin; bir sonraki turda yeniden denenir
            log.exception('dönemsel eşitleme turu yarıda kaldı')


def start_periodic():
    _stop.clear()
    if config.SYNC_INTERVAL_S > 0:
        threading.Thread(target=_periodic, daemon=True, name='mm-periodic').start()


def stop():
    _stop.set()
