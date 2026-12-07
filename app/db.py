"""SQLite katmanı: merkez veritabanı (kullanıcılar, oturumlar) ve kullanıcı başına posta veritabanı."""
import sqlite3
import threading
import time

from . import config

CENTRAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, mt_user_id TEXT UNIQUE NOT NULL, email TEXT NOT NULL, name TEXT DEFAULT '',
  created INT NOT NULL, last_seen INT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires INT NOT NULL, created INT NOT NULL);
"""

USER_SCHEMA = """
CREATE TABLE accounts(
  id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT DEFAULT '', provider TEXT DEFAULT 'custom',
  imap_host TEXT, imap_port INT, imap_sec TEXT DEFAULT 'ssl',
  smtp_host TEXT, smtp_port INT, smtp_sec TEXT DEFAULT 'ssl',
  username TEXT, secret BLOB, signature TEXT DEFAULT '', color TEXT DEFAULT '',
  import_since INT, setup_done INT DEFAULT 0, last_sync INT, last_error TEXT DEFAULT '', created INT);
CREATE TABLE rfolders(
  id INTEGER PRIMARY KEY, account_id INT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  path TEXT NOT NULL, name TEXT NOT NULL, delim TEXT DEFAULT '/', role TEXT DEFAULT '',
  selected INT DEFAULT 0, uidvalidity INT, total INT DEFAULT 0, UNIQUE(account_id, path));
CREATE TABLE folders(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, parent_id INT REFERENCES folders(id) ON DELETE CASCADE,
  name TEXT NOT NULL, created INT);
CREATE TABLE messages(
  id INTEGER PRIMARY KEY, account_id INT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  msgkey TEXT NOT NULL, subject TEXT DEFAULT '', from_name TEXT DEFAULT '', from_addr TEXT DEFAULT '',
  to_addrs TEXT DEFAULT '[]', cc_addrs TEXT DEFAULT '[]', bcc_addrs TEXT DEFAULT '[]',
  date INT NOT NULL, size INT DEFAULT 0, seen INT DEFAULT 0, flagged INT DEFAULT 0,
  draft INT DEFAULT 0, outgoing INT DEFAULT 0, deleted INT DEFAULT 0, has_att INT DEFAULT 0,
  snippet TEXT DEFAULT '', body_text TEXT DEFAULT '', body_html TEXT DEFAULT '',
  message_id TEXT DEFAULT '', in_reply_to TEXT DEFAULT '', refs TEXT DEFAULT '',
  folder_id INT REFERENCES folders(id) ON DELETE SET NULL, created INT,
  UNIQUE(account_id, msgkey));
CREATE INDEX messages_date ON messages(date);
CREATE INDEX messages_folder ON messages(folder_id);
CREATE INDEX messages_from ON messages(from_addr);
CREATE TABLE msg_loc(
  message_id INT REFERENCES messages(id) ON DELETE SET NULL,   -- NULL: kullanıcı kalıcı sildi; yeniden indirilmez
  rfolder_id INT NOT NULL REFERENCES rfolders(id) ON DELETE CASCADE,
  uid INT NOT NULL, PRIMARY KEY(rfolder_id, uid));
CREATE INDEX msg_loc_message ON msg_loc(message_id);
CREATE TABLE msg_addr(
  message_id INT NOT NULL REFERENCES messages(id) ON DELETE CASCADE, addr TEXT NOT NULL, kind TEXT NOT NULL);
CREATE INDEX msg_addr_addr ON msg_addr(addr);
CREATE INDEX msg_addr_message ON msg_addr(message_id);
CREATE TABLE blobs(sha TEXT PRIMARY KEY, data BLOB NOT NULL, size INT NOT NULL);
CREATE TABLE attachments(
  id INTEGER PRIMARY KEY, message_id INT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
  filename TEXT DEFAULT '', mime TEXT DEFAULT 'application/octet-stream', size INT DEFAULT 0,
  sha TEXT NOT NULL, cid TEXT DEFAULT '', inline INT DEFAULT 0,
  folder_id INT REFERENCES folders(id) ON DELETE SET NULL);
CREATE INDEX attachments_message ON attachments(message_id);
CREATE INDEX attachments_sha ON attachments(sha);
CREATE TABLE contacts(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT DEFAULT '',
  folder_id INT REFERENCES folders(id) ON DELETE SET NULL, created INT);
CREATE TABLE contact_emails(
  email TEXT PRIMARY KEY, contact_id INT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE);
CREATE TABLE events(
  id INTEGER PRIMARY KEY, message_id INT REFERENCES messages(id) ON DELETE SET NULL,
  title TEXT NOT NULL, note TEXT DEFAULT '', start INT NOT NULL, end INT NOT NULL, all_day INT DEFAULT 0,
  remind_at INT, reminded INT DEFAULT 0, created INT);
CREATE INDEX events_start ON events(start);
CREATE VIRTUAL TABLE msg_fts USING fts5(subject, sender, recipients, body, files, tokenize='unicode61 remove_diacritics 2');
"""
USER_MIGRATIONS = {                                        # sürüm → o sürüme getiren betik
    2: 'CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value BLOB);',
    3: """
ALTER TABLE messages ADD COLUMN origin_ip TEXT;             -- NULL: henüz bakılmadı; '': bulunamadı
ALTER TABLE messages ADD COLUMN origin_kind TEXT DEFAULT ''; -- 'sender' | 'provider'
ALTER TABLE messages ADD COLUMN geo_scan INT DEFAULT 0;      -- metin ve fotoğraflar konum için tarandı
CREATE TABLE places(
  id INTEGER PRIMARY KEY, message_id INT NOT NULL REFERENCES messages(id) ON DELETE CASCADE, kind TEXT NOT NULL,
  lat REAL NOT NULL, lon REAL NOT NULL, label TEXT DEFAULT '', attachment_id INT, taken INT);
CREATE INDEX places_message ON places(message_id);
CREATE INDEX messages_origin ON messages(origin_ip);
""",
    4: """
ALTER TABLE events ADD COLUMN auto INT DEFAULT 0;           -- 1: iletiden kendiliğinden bulundu (kullanıcı düzenleyince 0)
ALTER TABLE events ADD COLUMN kind TEXT DEFAULT '';          -- 'meeting' | 'payment' | 'promise'
ALTER TABLE messages ADD COLUMN agenda_scan INT DEFAULT 0;   -- ileti takvim önerileri için tarandı
CREATE INDEX events_message ON events(message_id);
""",
    5: """
CREATE TABLE projects(id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT DEFAULT '', created INT);
CREATE TABLE project_messages(
  project_id INT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, message_id INT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
  PRIMARY KEY(project_id, message_id));
CREATE INDEX project_messages_message ON project_messages(message_id);
CREATE TABLE project_candidates(                             -- konu başlıklarından bulunan aday adlar; dismissed=1: kullanıcı reddetti, yeniden önerilmez
  id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, n INT DEFAULT 0, threads INT DEFAULT 0, people INT DEFAULT 0,
  first INT, last INT, score REAL DEFAULT 0, mids TEXT DEFAULT '[]', samples TEXT DEFAULT '[]', dismissed INT DEFAULT 0, created INT);
""",
    6: """
ALTER TABLE messages ADD COLUMN shop_scan INT DEFAULT 0;     -- ileti alışveriş için puanlandı
CREATE TABLE purchases(                                      -- alışverişle ilgili iletiler; score >= 5: satın alma kanıtı
  message_id INT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE, vendor TEXT NOT NULL, score INT NOT NULL);
CREATE INDEX purchases_vendor ON purchases(vendor);
CREATE TABLE shop_hidden(vendor TEXT PRIMARY KEY);            -- kullanıcının "alışveriş değil" dediği firmalar
""",
    7: """
CREATE TABLE shop_ai(vendor TEXT PRIMARY KEY, purchased INT NOT NULL, name TEXT DEFAULT '', category TEXT DEFAULT '', at INT);   -- yapay zekâ kararı
""",
    8: """
CREATE TABLE translations(kind TEXT NOT NULL, ref INT NOT NULL, lang TEXT NOT NULL, subject TEXT DEFAULT '', text TEXT NOT NULL, source TEXT DEFAULT '',
  truncated INT DEFAULT 0, at INT, PRIMARY KEY(kind, ref, lang));   -- kind: 'm' ileti, 'a' ek
""",
    9: """
ALTER TABLE messages ADD COLUMN thread_id INT;                 -- yazışma: aynı zincirdeki iletiler aynı değeri taşır (app/threads.py)
ALTER TABLE messages ADD COLUMN thread_subj TEXT DEFAULT '';   -- "Re:" ön eki atılmış, küçük harfli konu
ALTER TABLE messages ADD COLUMN thread_re INT DEFAULT 0;
UPDATE messages SET thread_id=id;
CREATE INDEX messages_thread ON messages(thread_id);
CREATE INDEX messages_tsubj ON messages(account_id, thread_subj);
CREATE TABLE msg_refs(ref TEXT NOT NULL, message_id INT NOT NULL REFERENCES messages(id) ON DELETE CASCADE);
CREATE INDEX msg_refs_ref ON msg_refs(ref);
CREATE INDEX msg_refs_msg ON msg_refs(message_id);
""",
    10: """
ALTER TABLE purchases ADD COLUMN order_id INT;                 -- tekil alışveriş (orders.id); sipariş, kargo ve fatura iletileri aynı değeri taşır
ALTER TABLE purchases ADD COLUMN ref TEXT DEFAULT '';          -- iletideki sipariş numarası
ALTER TABLE purchases ADD COLUMN kind TEXT DEFAULT '';         -- order | ship | invoice | other
ALTER TABLE purchases ADD COLUMN amount REAL;                  -- iletide bulunan tutar ve para birimi (ISO)
ALTER TABLE purchases ADD COLUMN cur TEXT DEFAULT '';
ALTER TABLE purchases ADD COLUMN ascore INT DEFAULT 0;         -- tutarın güveni: 3 genel toplam, 2 toplam, 0 etiketsiz, -1 ara toplam / vergi / kargo
CREATE INDEX purchases_order ON purchases(order_id);
CREATE TABLE orders(                                           -- iletilerden türetilir, her taramada yeniden kurulur (app/shopping.py); id: ilk iletinin kimliği
  id INTEGER PRIMARY KEY, vendor TEXT NOT NULL, ref TEXT DEFAULT '', title TEXT DEFAULT '', date INT, last INT, n INT DEFAULT 0, kinds TEXT DEFAULT '',
  amount REAL, cur TEXT DEFAULT '', rate REAL, rate_day TEXT DEFAULT '', tl REAL);
CREATE INDEX orders_vendor ON orders(vendor);
CREATE TABLE fx(day TEXT NOT NULL, cur TEXT NOT NULL, rate REAL NOT NULL, src TEXT NOT NULL, PRIMARY KEY(day, cur));   -- TCMB kuru; src: bültenin günü
UPDATE messages SET shop_scan=0 WHERE id IN (SELECT message_id FROM purchases);    -- sipariş numarası ve tutar için yeniden taranır
""",
    11: """
UPDATE messages SET shop_scan=0;      -- alışveriş taraması artık iletinin HTML kısmına da bakıyor: bütün iletiler bir kez yeniden taranır
""",
    12: """
CREATE INDEX IF NOT EXISTS messages_msgid ON messages(message_id);     -- yazışma bağı her iletide Message-ID arar; dizinsiz bütün tablo taranıyordu
DELETE FROM settings WHERE key='threads_built';                        -- yarım kalmış olabilecek kurulum arka planda, adım adım tamamlanır
""",
    13: """
CREATE TABLE IF NOT EXISTS order_fix(id INTEGER PRIMARY KEY, amount REAL, cur TEXT DEFAULT '');   -- kullanıcının düzelttiği alışveriş tutarı (amount NULL: yok say)
UPDATE messages SET shop_scan=0 WHERE id IN (SELECT message_id FROM purchases);                  -- tutar okuma düzeltildi: alışveriş iletileri yeniden okunur
""",
}
USER_VERSION = 13

_init_lock = threading.Lock()
_ready = set()


def _connect(path):
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)   # istek başına bağlantı; kurulum ve kapanış ayrı iş parçacığında olabilir
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA synchronous=NORMAL')
    return con


def _migrate(con, script):
    """Geçiş adımını tümce tümce uygular. Yarıda kalmış bir geçişin yinelenen tümceleri (sütun / tablo / dizin zaten var) atlanır."""
    lines = [ln.split('--')[0] for ln in script.splitlines()]
    for stmt in ' '.join(lines).split(';'):
        if not stmt.strip():
            continue
        try:
            con.execute(stmt)
        except sqlite3.OperationalError as e:
            if 'duplicate column name' not in str(e) and 'already exists' not in str(e):
                raise
    con.commit()


def central():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = config.DATA_DIR / 'central.db'
    con = _connect(path)
    if path not in _ready:
        with _init_lock:
            con.executescript(CENTRAL_SCHEMA)
            _ready.add(path)
    return con


def user_dir(user_id):
    return config.DATA_DIR / 'users' / str(int(user_id))


def user_db(user_id):
    d = user_dir(user_id)
    path = d / 'mail.db'
    if path not in _ready:
        with _init_lock:
            d.mkdir(parents=True, exist_ok=True)
            con = _connect(path)
            have = con.execute('PRAGMA user_version').fetchone()[0]
            if have < 1:
                con.executescript(USER_SCHEMA)
            for v in sorted(USER_MIGRATIONS):
                if have < v:
                    _migrate(con, USER_MIGRATIONS[v])
                    con.execute(f'PRAGMA user_version={v}')            # her adım kendi sürümünü yazar: yarıda kalan geçiş baştan başlamaz
                    con.commit()
            con.close()
            _ready.add(path)
    return _connect(path)


def all_user_ids():
    root = config.DATA_DIR / 'users'
    if not root.exists():
        return []
    return sorted(int(p.name) for p in root.iterdir() if p.name.isdigit() and (p / 'mail.db').exists())


def now():
    return int(time.time())
