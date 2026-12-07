"""Uçtan uca testler: sahte IMAP/SMTP sunucusuna karşı hesap ekleme, içe aktarma, görünümler, gönderme."""
import json
import os
import tempfile
import time
import unittest

_tmp = tempfile.mkdtemp(prefix='mm-test-')
os.environ.update(MM_DATA_DIR=_tmp, MM_DEV_LOGIN='1', MM_ALLOW_PRIVATE_HOSTS='1', MM_SYNC_INTERVAL_S='0', MM_COOKIE_SECURE='0')

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, config, db, fx, imapc, mailparse, preview, security, shopping, store, sync, threads  # noqa: E402
from app.main import app  # noqa: E402
from tests import fakemail  # noqa: E402

H = {'X-MM': '1'}
fx.fetch_day = lambda day: None                 # sınamalar TCMB'ye gitmez; kur gereken sınama kendi bültenini verir


def wait(cond, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Units(unittest.TestCase):
    def test_utf7(self):
        for s in ('INBOX', 'Gönderilmiş Öğeler', 'A&B', 'Çöp/İş', '日本語'):
            self.assertEqual(imapc.utf7_decode(imapc.utf7_encode(s)), s)
        self.assertEqual(imapc.utf7_encode('Özel'), '&ANY-zel')

    def test_parse(self):
        raw = fakemail.make('Ayşe Yılmaz <AYSE@ornek.test>', 'ben@ornek.test', 'Şöyle bir konu', 'düz metin', '<p>zengin <b>metin</b></p>',
                            1700000000, [('rapor.pdf', 'application/pdf', b'%PDF')], inline=('logo1', fakemail.PNG))
        p = mailparse.parse(raw)
        self.assertEqual((p['from_name'], p['from_addr'], p['subject']), ('Ayşe Yılmaz', 'ayse@ornek.test', 'Şöyle bir konu'))
        self.assertEqual(p['date'], 1700000000)
        self.assertEqual(sorted((a['filename'], a['inline']) for a in p['attachments'])[-1], ('rapor.pdf', 0))
        self.assertTrue(any(a['inline'] and a['cid'] == 'logo1' for a in p['attachments']))
        self.assertEqual(mailparse.parse(b'bozuk veri \xff\xfe')['subject'], '')
        self.assertIn('zengin metin', mailparse.html_to_text('<style>x{}</style><p>zengin <b>metin</b></p><script>alert(1)</script>'))

    def test_money(self):
        from app import shopping
        self.assertEqual([shopping.number(x) for x in ('1.249,90', '1,249.90', '290.00', '1.249', '12,5', '1.234.567', '45', '1,188.00')],
                         [1249.9, 1249.9, 290.0, 1249.0, 12.5, 1234567.0, 45.0, 1188.0])
        self.assertEqual(shopping.money('Ara toplam: 100 TL\nKDV: 20 TL\nGenel Toplam: 120,00 TL'), (120.0, 'TRY', 3))
        self.assertEqual(shopping.money('Amount paid: $290.00'), (290.0, 'USD', 3))
        self.assertEqual(shopping.money('Total: €199.00 (shipping 10.00 EUR)'), (199.0, 'EUR', 2))
        self.assertEqual(shopping.money('Ödeme tutarı 45.50 GBP'), (45.5, 'GBP', 3))
        self.assertIsNone(shopping.money('Siparişiniz 3 gün içinde teslim edilir'))
        self.assertEqual(shopping.money('Product ID Price\nGeran-4 2615035 $99.00 PENDING\nStation 2340698 $119.00\nOrlan 2000271 $129.00'), (129.0, 'USD', 0))   # ürün numarası tutar değildir
        self.assertEqual(shopping.money('Müşteri no 48213377 TL hesabınız. Toplam: 85,50 TL'), (85.5, 'TRY', 2))
        self.assertEqual(shopping.money('1.000.000 TL değerinde çekiliş! Ürün 249,90 TL'), (249.9, 'TRY', 0))                                              # etiketsiz dev tutar sayılmaz
        self.assertEqual(shopping.money('Genel toplam: 1.250.000,00 TL'), (1250000.0, 'TRY', 3))
        self.assertEqual(shopping.money('Fiyat 99.00 $ ve 12 €'), (99.0, 'USD', 0))
        self.assertEqual(shopping.money('Ürün\n\n      Toplam   \n\n\t\t   1.249,90\xa0TL'), (1249.9, 'TRY', 2))                   # tablo biçimli ileti
        self.assertEqual(shopping.money('Genel Toplam: 3.480,00\nKDV: 580,00'), (3480.0, 'TRY', 1))                            # para birimi yazılmamış
        self.assertEqual(shopping.money('x ' * 12000 + 'Order total: $59.99'), (59.99, 'USD', 3))                             # uzun iletinin sonundaki toplam
        self.assertEqual(shopping.order_ref('Siparişiniz alındı', 'Sipariş No: 48213377'), '48213377')
        self.assertEqual(shopping.order_ref('Your order NA-20418 has shipped', ''), 'NA-20418')
        self.assertEqual(shopping.order_ref('Siparişiniz hazırlanıyor', 'siparişiniz yarın teslim edilecek'), '')
        t = time.time()                                                     # uzun boşluk dizileri kalıpları kilitlemez
        for hard in ('siparis' + ' \n' * 4000 + 'x', 'order number' + ' ' * 7000 + '#', 'siparis no: \t\n' * 500, '1.' * 3900 + ' tl'):
            shopping.order_ref(hard[:200], hard), shopping.money(hard), shopping.score(hard[:300], hard)
        self.assertLess(time.time() - t, 2)
        self.assertEqual(fx.parse('<Tarih_Date><Currency Kod="USD" CurrencyCode="USD"><Unit>1</Unit><ForexBuying>42.1</ForexBuying><ForexSelling>42.2</ForexSelling></Currency>'
                                  '<Currency Kod="JPY"><Unit>100</Unit><ForexSelling>28.5</ForexSelling></Currency><Currency Kod="XDR"><Unit>1</Unit><ForexSelling></ForexSelling></Currency></Tarih_Date>'),
                         {'USD': 42.2, 'JPY': 0.285})

    def test_migration_resumes(self):
        """Yarıda kalmış bir geçiş (sütunlar eklenmiş, sürüm yazılmamış) yeniden açılışta hata vermeden tamamlanır."""
        import sqlite3
        from app import db
        con = sqlite3.connect(':memory:')
        con.executescript(db.USER_SCHEMA)
        for v in sorted(db.USER_MIGRATIONS):
            db._migrate(con, db.USER_MIGRATIONS[v])
        for v in sorted(db.USER_MIGRATIONS):
            db._migrate(con, db.USER_MIGRATIONS[v])                          # ikinci kez: zaten var olanlar atlanır
        self.assertIn('order_id', [r[1] for r in con.execute('PRAGMA table_info(purchases)')])
        with self.assertRaises(sqlite3.OperationalError):
            db._migrate(con, 'ALTER TABLE olmayan ADD COLUMN x INT;')        # gerçek hatalar yutulmaz

    def test_fts_query(self):
        self.assertEqual(store.fts_query('fatura "2024" OR'), '"fatura"* "2024"* "OR"*')
        self.assertEqual(store.fts_query('  ***  '), '')

    def test_providers(self):
        from app import providers
        self.assertEqual(providers.guess('a@gmail.com')['provider'], 'gmail')
        self.assertEqual(providers.guess('a@sirket.com.tr')['provider'], 'custom')
        g = providers.guess('a@sirket.com.tr', 'gmail')   # kullanıcı seçimi alan adı tahmininin önüne geçer
        self.assertEqual((g['provider'], g['imap_host'], g['smtp_host'], g['detected']), ('gmail', 'imap.gmail.com', 'smtp.gmail.com', 'choice'))
        self.assertEqual(providers.guess('a@gmail.com', 'custom')['imap_host'], 'imap.gmail.com')
        self.assertEqual(providers.from_mx('x', lambda d: ['aspmx.l.google.com', 'alt1.aspmx.l.google.com']), 'gmail')
        self.assertEqual(providers.from_mx('x', lambda d: ['sirket-com-tr.mail.protection.outlook.com']), 'outlook')
        self.assertIsNone(providers.from_mx('x', lambda d: ['mail.sirket.com.tr']))
        self.assertIsNone(providers.from_mx('x', lambda d: 1 / 0))

    def test_preview_conversions(self):
        import io
        import tarfile
        import zipfile

        def zipped(files):
            b = io.BytesIO()
            with zipfile.ZipFile(b, 'w') as z:
                for name, data in files.items():
                    z.writestr(name, data)
            return b.getvalue()
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        docx = zipped({'[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/></Types>',
                       '_rels/.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
                       'word/document.xml': f'<w:document {w}><w:body><w:p><w:r><w:t>Sözleşme </w:t></w:r><w:r><w:t>taslağı</w:t></w:r></w:p><w:p><w:r><w:t>İkinci paragraf</w:t></w:r></w:p></w:body></w:document>'})
        self.assertEqual(preview.office_text(docx, 'docx'), 'Sözleşme taslağı\n\nİkinci paragraf')
        a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        self.assertEqual(preview.office_text(zipped({'ppt/slides/slide2.xml': f'<s {a}><a:p><a:r><a:t>İki</a:t></a:r></a:p></s>',
                                                     'ppt/slides/slide1.xml': f'<s {a}><a:p><a:r><a:t>Bir</a:t></a:r></a:p></s>'}), 'pptx'),
                         '— Slayt 1 —\nBir\n\n— Slayt 2 —\nİki')
        xlsx = zipped({'xl/sharedStrings.xml': '<sst><si><t>Ürün</t></si><si><t>Kalem</t></si></sst>',
                       'xl/worksheets/sheet1.xml': '<worksheet><sheetData><row><c t="s"><v>0</v></c><c><v>12.5</v></c></row><row><c t="s"><v>1</v></c><c><v>3</v></c></row></sheetData></worksheet>'})
        self.assertEqual(preview.office_text(xlsx, 'xlsx'), '— Sayfa 1 —\nÜrün\t12.5\nKalem\t3')
        self.assertIsNone(preview.office_text(b'zip degil', 'docx'))
        z = preview.archive_entries(zipped({'a/b.txt': 'x' * 10, 'c.bin': b'12'}), 'zip')
        self.assertEqual((z['total'], z['entries'][0]), (2, {'n': 0, 'name': 'a/b.txt', 'size': 10, 'dir': False}))
        t = io.BytesIO()
        with tarfile.open(fileobj=t, mode='w:gz') as tar:
            info = tarfile.TarInfo('klasor/not.txt')
            info.size = 3
            tar.addfile(info, io.BytesIO(b'abc'))
        self.assertEqual(preview.archive_entries(t.getvalue(), 'tgz')['entries'], [{'n': 0, 'name': 'klasor/not.txt', 'size': 3, 'dir': False}])
        self.assertIsNone(preview.archive_entries(b'bozuk', 'zip'))
        self.assertEqual(preview.describe(b'Rar!\x1a\x07'), 'RAR arşivi')
        self.assertTrue(preview.hexdump(b'MZ\x90\x00abc').startswith('00000000  4d 5a 90 00 61 62 63'))
        self.assertEqual(preview.strings(b'\x00\x01Merhaba d\xc3\xbcnya\x00\x02kisa\x00'), ['Merhaba dünya'])
        self.assertIsNone(preview.office_pdf('../../etc', b'x', 'docx'))                 # sha yalnız onaltılık olabilir
        if preview.soffice():
            pdf = preview.office_pdf('ab' * 16, docx, 'docx')
            self.assertTrue(pdf and pdf.startswith(b'%PDF-'))
            self.assertEqual(preview.office_pdf('ab' * 16, b'artik onbellekten', 'docx'), pdf)

    def test_seal_and_hosts(self):
        self.assertEqual(security.unseal(security.seal('gizli parola')), 'gizli parola')
        os.environ['MM_ALLOW_PRIVATE_HOSTS'] = '0'
        from app import config
        config.ALLOW_PRIVATE_HOSTS = False
        try:
            for host, port in (('127.0.0.1', 993), ('localhost', 993), ('10.0.0.5', 993), ('169.254.169.254', 993)):
                with self.assertRaises(security.HostError):
                    security.vet_host(host, port, security.IMAP_PORTS)
            with self.assertRaises(security.HostError):
                security.vet_host('imap.gmail.com', 22, security.IMAP_PORTS)
        finally:
            config.ALLOW_PRIVATE_HOSTS = True


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = fakemail.World()
        fakemail.seed(cls.world, 45)
        cls.imap_port, cls.smtp_port, cls.close = fakemail.serve(cls.world)
        cls.c = TestClient(app)
        r = cls.c.post('/api/session/dev', json={'email': 'kullanici@ornek.test'}, headers=H)
        assert r.status_code == 200, r.text
        r = cls.c.post('/api/accounts', headers=H, json=cls.account_body())
        assert r.status_code == 200, r.text
        cls.acc = r.json()['account']['id']
        cls.folders = {f['path']: f for f in r.json()['folders']}
        ids = [f['id'] for f in r.json()['folders'] if f['selected']]
        assert cls.c.post(f'/api/accounts/{cls.acc}/import', headers=H, json={'folder_ids': ids}).status_code == 200
        assert wait(lambda: cls.c.get('/api/jobs').json()['jobs'][str(cls.acc)]['state'] in ('done', 'error'))

    @classmethod
    def account_body(cls, **kw):
        return {'email': 'demo@ornek.test', 'name': 'Demo Kullanıcı', 'password': 'demo', 'imap_host': '127.0.0.1', 'imap_port': cls.imap_port,
                'imap_sec': 'none', 'smtp_host': '127.0.0.1', 'smtp_port': cls.smtp_port, 'smtp_sec': 'none', **kw}

    @classmethod
    def tearDownClass(cls):
        cls.close()

    def resync(self):
        self.c.post(f'/api/accounts/{self.acc}/sync', headers=H)
        self.assertTrue(wait(lambda: self.c.get('/api/jobs').json()['jobs'][str(self.acc)]['state'] in ('done', 'error')))
        self.assertEqual(self.c.get('/api/jobs').json()['jobs'][str(self.acc)]['state'], 'done')

    def test_01_guards(self):
        anon = TestClient(app)
        self.assertEqual(anon.get('/api/messages').status_code, 401)
        self.assertEqual(self.c.post('/api/folders', json={'kind': 'mail', 'name': 'x'}).status_code, 403)     # X-MM başlığı yok
        self.assertEqual(self.c.get('/api/olmayan').status_code, 404)
        self.assertIn("script-src 'self'", self.c.get('/').headers['content-security-policy'])
        self.assertEqual(self.c.post('/api/accounts', headers=H, json=self.account_body()).json()['code'], 'exists')
        r = self.c.post('/api/accounts', headers=H, json=self.account_body(email='baska@ornek.test', username='demo@ornek.test', password='yanlis'))
        self.assertEqual((r.status_code, r.json()['code']), (422, 'auth_failed'))
        for kw in ({'password': 'şifreçö'}, {'username': 'kullanıcı'}):   # ASCII dışı kimlik bilgisi sunucuyu çökertmez
            r = self.c.post('/api/accounts', headers=H, json=self.account_body(email='baska@ornek.test', **kw))
            self.assertEqual((r.status_code, r.json()['code']), (422, 'auth_failed'), r.text)

    def test_02_import(self):
        job = self.c.get('/api/jobs').json()['jobs'][str(self.acc)]
        self.assertEqual((job['state'], job['added'], job['done']), ('done', 47, 47))
        self.assertFalse(self.folders['Spam']['selected'])
        self.assertEqual(self.folders['Projeler/Özel']['name'], 'Özel')
        tree = self.c.get('/api/tree/accounts').json()['accounts'][0]
        inbox = next(f for f in tree['folders'] if f['role'] == 'inbox')
        self.assertEqual((inbox['count'], inbox['unread'], tree['total']), (45, 15, 47))
        r = self.c.get('/api/messages', params={'rfolder': inbox['id'], 'limit': 10}).json()
        self.assertEqual((r['total'], len(r['messages'])), (45, 10))
        self.assertTrue(all(a['date'] >= b['date'] for a, b in zip(r['messages'], r['messages'][1:])))
        self.assertEqual(self.c.get('/api/messages', params={'rfolder': inbox['id'], 'unread': '1'}).json()['total'], 15)
        self.assertEqual(self.c.get('/api/messages', params={'box': 'sent'}).json()['total'], 1)
        self.resync()
        self.assertEqual(self.c.get('/api/jobs').json()['jobs'][str(self.acc)]['added'], 0)

    def test_03_read_and_flags(self):
        m = self.c.get('/api/messages', params={'q': 'teklif', 'att': '1'}).json()['messages'][0]
        full = self.c.get(f'/api/messages/{m["id"]}').json()
        self.assertEqual(full['attachments'][0]['mime'], 'application/pdf')
        self.assertTrue(full['has_html'])
        body = self.c.get(f'/api/messages/{m["id"]}/body')
        self.assertIn("default-src 'none'", body.headers['content-security-policy'])
        self.assertIn('sandbox', body.headers['content-security-policy'])
        self.assertIn('Madde bir', body.text)
        dl = self.c.get(f'/api/attachments/{full["attachments"][0]["id"]}/download')
        self.assertTrue(dl.content.startswith(b'%PDF'))
        self.assertIn('attachment', dl.headers['content-disposition'])
        unread = self.c.get('/api/messages', params={'unread': '1'}).json()['messages'][0]
        self.assertEqual(self.c.patch('/api/messages', headers=H, json={'ids': [unread['id']], 'seen': True, 'flagged': True}).status_code, 200)
        sync._pool.submit(lambda: None).result()
        uid_seen = lambda: any({'\\Seen', '\\Flagged'} <= x['flags'] and b'seed-' in x['raw'] for x in self.world.boxes['INBOX'].msgs)
        self.assertTrue(wait(uid_seen))
        self.assertEqual(self.c.get('/api/messages', params={'box': 'flagged'}).json()['total'], 1)

    def test_04_server_flag_change_and_new_mail(self):
        box = self.world.boxes['INBOX']
        target = next(x for x in box.msgs if '\\Seen' not in x['flags'])
        target['flags'].add('\\Seen')
        box.add(fakemail.make('Yeni Kişi <yeni@baska.test>', 'demo@ornek.test', 'Taze ileti zürafa', 'Eşsiz sözcük: kelebekxyz', None, time.time(),
                              msgid='<taze-1@baska.test>'))
        before = self.c.get('/api/messages', params={'unread': '1'}).json()['total']
        self.resync()
        self.assertEqual(self.c.get('/api/messages', params={'unread': '1'}).json()['total'], before)      # biri okundu, biri yeni geldi
        hit = self.c.get('/api/search', params={'q': 'kelebekxyz'}).json()
        self.assertEqual((hit['total'], hit['messages'][0]['subject']), (1, 'Taze ileti zürafa'))
        self.assertEqual(self.c.get('/api/search', params={'q': 'zurafa'}).json()['total'], 1)           # aksansız arama

    def test_04b_oversize_is_not_retried(self):
        from app import config
        self.world.boxes['INBOX'].add(fakemail.make('Büyük <buyuk@baska.test>', 'demo@ornek.test', 'Sınırı aşan ileti', 'x' * 5000, None, time.time(),
                                                    msgid='<buyuk-1@baska.test>'))
        limit, config.MAX_MESSAGE_BYTES = config.MAX_MESSAGE_BYTES, 2000
        try:
            self.resync()
            job = self.c.get('/api/jobs').json()['jobs'][str(self.acc)]
            self.assertEqual((job['total'], job['done'], job.get('skipped')), (1, 1, 1))
            self.resync()                                                                                # ikinci kez bekleyen görünmemeli
            self.assertEqual(self.c.get('/api/jobs').json()['jobs'][str(self.acc)]['total'], 0)
            self.assertEqual(self.c.get('/api/search', params={'q': 'Sınırı aşan'}).json()['total'], 0)
        finally:
            config.MAX_MESSAGE_BYTES = limit
        self.assertEqual(limit, 0)                                                                       # varsayılan: sınır yok
        # eski sınır yüzünden atlanmış ileti, sınır kalkınca kendiliğinden yeniden indirilir
        from app import db
        con = db.user_db(self.uid())
        con.execute("DELETE FROM settings WHERE key LIKE 'big_retry_%'")
        con.commit()
        con.close()
        old, config.OLD_MESSAGE_LIMIT = config.OLD_MESSAGE_LIMIT, 2000
        try:
            self.resync()
        finally:
            config.OLD_MESSAGE_LIMIT = old
        self.assertEqual(self.c.get('/api/search', params={'q': 'Sınırı aşan'}).json()['total'], 1)

    def test_04e_broken_message_does_not_block_sync(self):
        """İşlenemeyen tek ileti diğerlerini ve sonraki eşitlemeleri durdurmaz; üç denemeden sonra atlanır."""
        from app import store, sync
        box = self.world.boxes['INBOX']
        box.add(fakemail.make('Bozuk <bozuk@baska.test>', 'demo@ornek.test', 'Bozuk ileti', 'x', None, time.time(), msgid='<bozuk-1@baska.test>'))
        box.add(fakemail.make('Sağlam <saglam@baska.test>', 'demo@ornek.test', 'Sağlam komşu ileti', 'y', None, time.time(), msgid='<saglam-1@baska.test>'))
        real = store.add_message

        def picky(con, account_id, raw, **kw):
            if b'bozuk-1@baska.test' in raw:
                raise ValueError('bozuk')
            return real(con, account_id, raw, **kw)
        store.add_message = picky
        try:
            job = lambda: self.c.get('/api/jobs').json()['jobs'][str(self.acc)]   # noqa: E731
            self.resync()
            self.assertEqual((job()['state'], job()['total'], job()['done']), ('done', 2, 2))
            self.assertEqual(self.c.get('/api/search', params={'q': 'Sağlam komşu'}).json()['total'], 1)   # komşusu indi
            for n in range(sync.FAIL_LIMIT - 1):
                self.resync()
                self.assertEqual(job()['total'], 1)                                                         # yeniden denenir
            self.assertEqual(job().get('skipped'), 1)
            self.resync()
            self.assertEqual(job()['total'], 0)                                                             # artık bekleyen görünmez
        finally:
            store.add_message = real

    def test_04c_unread_for_extension(self):
        r = self.c.get('/api/unread')
        self.assertEqual(r.json(), {'unread': self.c.get('/api/messages', params={'unread': '1'}).json()['total']})   # yalnız sayı
        self.assertEqual(TestClient(app).get('/api/unread').status_code, 401)
        manifest = json.load(open('extension/chrome/manifest.json', encoding='utf-8'))
        self.assertEqual(manifest['version'], self.c.get('/api/meta').json()['version'])
        self.assertEqual(sorted(manifest['permissions']), ['alarms', 'storage'])                                      # ileti / sekme içeriğine erişim yok

    def test_04d_background_sync_without_session(self):
        """Kullanıcı bağlı değilken de iletiler alınır: dönemsel tur istek ya da oturum gerektirmez."""
        from app import sync
        self.world.boxes['INBOX'].add(fakemail.make('Gece <gece@baska.test>', 'demo@ornek.test', 'Kimse yokken gelen', 'Eşsiz: baykusxyz', None, time.time(),
                                                    msgid='<gece-1@baska.test>'))
        self.assertEqual(sync.sync_all_once(), 1)
        self.assertTrue(wait(lambda: sync.job_state(self.uid(), self.acc)['state'] == 'done'))
        self.assertEqual(self.c.get('/api/search', params={'q': 'baykusxyz'}).json()['total'], 1)

    def test_05_own_folders(self):
        a = self.c.post('/api/folders', headers=H, json={'kind': 'mail', 'name': 'Müşteriler'}).json()['id']
        b = self.c.post('/api/folders', headers=H, json={'kind': 'mail', 'name': 'Önemli', 'parent_id': a}).json()['id']
        self.assertEqual(self.c.patch(f'/api/folders/{a}', headers=H, json={'parent_id': b}).json()['code'], 'cycle')
        ids = [m['id'] for m in self.c.get('/api/messages', params={'addr': 'mehmet@firma.test'}).json()['messages']]
        self.assertEqual(len(ids), 9)
        self.c.patch('/api/messages', headers=H, json={'ids': ids, 'folder_id': b})
        t = self.c.get('/api/tree/folders', params={'kind': 'mail'}).json()
        self.assertEqual(next(f for f in t['folders'] if f['id'] == b)['count'], 9)
        self.assertEqual(self.c.get('/api/messages', params={'folder': b}).json()['total'], 9)
        self.assertEqual(self.c.get('/api/messages', params={'folder': 'none'}).json()['total'], t['none']['count'])
        self.c.delete(f'/api/folders/{a}', headers=H)
        self.assertEqual(self.c.get('/api/tree/folders', params={'kind': 'mail'}).json()['folders'], [])
        self.assertEqual(self.c.get('/api/messages', params={'addr': 'mehmet@firma.test'}).json()['total'], 9)     # iletiler silinmez

    def test_06_contacts(self):
        addrs = self.c.get('/api/addresses').json()['addresses']
        self.assertEqual(addrs[0]['count'], 10)
        self.assertNotIn('demo@ornek.test', [x['email'] for x in addrs])
        g = self.c.post('/api/folders', headers=H, json={'kind': 'contact', 'name': 'İş'}).json()['id']
        cid = self.c.post('/api/contacts', headers=H, json={'name': 'Firma Ekibi', 'folder_id': g, 'emails': ['mehmet@firma.test']}).json()['id']
        self.c.patch(f'/api/contacts/{cid}', headers=H, json={'add_email': 'CAN@firma.test'})
        con = self.c.get('/api/contacts').json()['contacts'][0]
        self.assertEqual((con['count'], len(con['emails'])), (18, 2))
        self.assertEqual(self.c.get('/api/messages', params={'contact': cid}).json()['total'], 18)
        self.assertNotIn('can@firma.test', [x['email'] for x in self.c.get('/api/addresses').json()['addresses']])
        self.assertEqual(self.c.get('/api/search', params={'q': 'firma ekibi'}).json()['contacts'][0]['id'], cid)

    def test_07_files(self):
        files = self.c.get('/api/attachments').json()
        self.assertEqual(files['total'], 11 + 8 + 1 + 5)                      # pdf + png + logo + konumlu fotoğraflar
        f = self.c.post('/api/folders', headers=H, json={'kind': 'file', 'name': 'Teklifler'}).json()['id']
        pdfs = [x['id'] for x in self.c.get('/api/attachments', params={'type': 'application/pdf'}).json()['files']]
        self.c.patch('/api/attachments', headers=H, json={'ids': pdfs, 'folder_id': f})
        self.assertEqual(self.c.get('/api/attachments', params={'folder': f}).json()['total'], 11)
        self.assertEqual(self.c.get('/api/attachments', params={'folder': 'none'}).json()['total'], 9 + 5)
        self.assertEqual(self.c.get('/api/tree/folders', params={'kind': 'file'}).json()['folders'][0]['count'], 11)

    def test_07a_preview(self):
        files = self.c.get('/api/attachments', params={'limit': 300}).json()['files']
        pdf = next(f for f in files if f['filename'].endswith('.pdf'))
        r = self.c.get(f"/api/attachments/{pdf['id']}/download", params={'inline': 1})
        self.assertEqual(r.headers['content-type'], 'application/pdf')
        self.assertTrue(r.headers['content-disposition'].startswith('inline'))
        self.assertNotIn('sandbox', r.headers['content-security-policy'])
        r = self.c.get(f"/api/attachments/{pdf['id']}/download")
        self.assertTrue(r.headers['content-disposition'].startswith('attachment'))
        self.assertIn('sandbox', r.headers['content-security-policy'])
        self.assertEqual(self.c.get(f"/api/attachments/{pdf['id']}/text").status_code, 415)
        self.assertEqual(self.c.get('/api/attachments/999999/text').status_code, 404)
        raw = self.c.get(f"/api/attachments/{pdf['id']}/raw").json()
        self.assertEqual((raw['kind'], raw['hex'][:24]), ('PDF belgesi', '00000000  25 50 44 46 2d'))
        self.assertEqual(self.c.get(f"/api/attachments/{pdf['id']}/entries").status_code, 415)
        self.assertEqual(self.c.get(f"/api/attachments/{pdf['id']}/pdf").status_code, 415)
        self.assertNotIn('unsafe-eval', self.c.get('/').headers['content-security-policy'])            # kod üretme izni yalnız 3B çekirdeği çerçevesinde
        self.assertIn("'unsafe-eval'", self.c.get('/static/js/occt-worker.js').headers['content-security-policy'])

    def test_07b_sorting(self):
        def col(path, key, field, **q):
            return [x[field] for x in self.c.get(path, params={'sort': key, 'limit': 200, **q}).json()[path.rsplit('/', 1)[1] if path != '/api/attachments' else 'files']]
        subj = col('/api/messages', 'subject', 'subject')
        self.assertEqual(subj, sorted(subj, key=str.lower))
        self.assertEqual(col('/api/messages', 'subject', 'subject', dir='desc')[0].lower(), max(s.lower() for s in subj))
        dates = col('/api/messages', 'date', 'date')
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(col('/api/messages', 'date', 'date', dir='asc'), sorted(dates))
        self.assertEqual(col('/api/messages', 'x; DROP TABLE messages', 'date'), dates)       # bilinmeyen sütun: varsayılan sıra
        sizes = col('/api/attachments', 'size', 'size')
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        names = col('/api/attachments', 'name', 'filename', dir='asc')
        self.assertEqual(names, sorted(names, key=str.lower))
        addrs = col('/api/addresses', 'addr', 'email')
        self.assertEqual(addrs, sorted(addrs))
        self.assertEqual(col('/api/addresses', 'addr', 'email', dir='desc'), addrs[::-1])

    def test_07bb_sizes_and_status(self):
        r = self.c.get('/api/messages', params={'limit': 200}).json()
        self.assertGreater(r['size'], 0)
        self.assertGreaterEqual(r['size'], sum(m['size'] for m in r['messages']))           # toplam, sayfadaki iletilerden küçük olamaz
        self.assertTrue(all(m['size'] > 0 for m in r['messages']))
        accs = self.c.get('/api/tree/accounts').json()['accounts']
        self.assertEqual(sum(a['size'] for a in accs), r['size'])
        self.assertTrue(any(f['size'] > 0 for a in accs for f in a['folders']))
        t = self.c.get('/api/tree/folders', params={'kind': 'mail'}).json()
        self.assertEqual(t['all']['size'], r['size'])
        self.assertEqual(t['all']['size'], t['none']['size'] + sum(f['size'] for f in t['folders']))
        files = self.c.get('/api/attachments', params={'limit': 300}).json()
        self.assertEqual(files['size'], sum(f['size'] for f in files['files']))
        self.assertEqual(self.c.get('/api/tree/folders', params={'kind': 'file'}).json()['all']['size'], files['size'])
        addrs = self.c.get('/api/addresses', params={'sort': 'size'}).json()['addresses']
        self.assertEqual([x['size'] for x in addrs], sorted((x['size'] for x in addrs), reverse=True))
        self.assertTrue(all(x['size'] > 0 and x['count'] > 0 for x in addrs))
        st = self.c.get('/api/status').json()
        self.assertEqual(st['version'], self.c.get('/api/meta').json()['version'])
        box = st['mailbox']
        self.assertGreater(box['db'], 0)
        self.assertGreater(box['quota'], box['db'])
        self.assertGreaterEqual(box['messages'], r['total'])
        self.assertEqual(box['files'], files['total'])
        self.assertEqual(len(st['series']['cpu']), len(st['series']['t']))
        self.assertGreaterEqual(len(st['series']['t']), 1)
        self.assertGreater(st['memory']['total'], 0)
        self.assertNotIn('hostname', json.dumps(st))
        anon = TestClient(app)
        self.assertEqual(anon.get('/api/status').status_code, 401)

    def test_07bc_map(self):
        from unittest import mock
        from app import db, geo
        cities = {'81.2.69.142': ('London', 51.5142, -0.0931), '216.160.83.56': ('Milton', 47.2513, -122.3149), '89.160.20.112': ('Linköping', 58.4167, 15.6167)}
        look = lambda ip: {'lat': cities[ip][1], 'lon': cities[ip][2], 'city': cities[ip][0], 'country': ''} if ip in cities else None  # noqa: E731
        r = self.c.get('/api/map').json()                        # IP veritabanı yokken: yalnız fotoğraf ve bağlantı noktaları
        self.assertFalse(r['geoip']['ready'])
        self.assertEqual({p['kind'] for p in r['points']}, {'photo', 'link'})
        photos = [p for p in r['points'] if p['kind'] == 'photo']
        self.assertEqual(len(photos), 5)
        self.assertTrue(all(41.0 < p['lat'] < 41.1 and 28.9 < p['lon'] < 29.1 and p['attachment_id'] and p['taken'] for p in photos))
        links = [p for p in r['points'] if p['kind'] == 'link']
        self.assertEqual(len(links), 4)
        self.assertTrue(all(39.92 < p['lat'] < 39.93 and p['lon'] == 32.8541 for p in links))
        self.assertEqual(r['pending'], {'content': 0, 'headers': 0})          # yeni indirilen iletiler içe aktarılırken taranır
        with mock.patch.object(geo, 'lookup', look), mock.patch.object(geo, 'geoip_info', lambda: {'ready': True, 'built': 1}):
            ips = [p for p in self.c.get('/api/map').json()['points'] if p['kind'] == 'ip']
        self.assertEqual({(p['label'], p['quality']) for p in ips}, {('London', 'sender'), ('Milton', 'provider'), ('Linköping', 'sender')})
        self.assertEqual(len(ips), r['with_ip'])
        self.assertGreaterEqual(len(ips), 20)
        # geriye dönük tarama: sonuçları sil, yeniden taransın (IP için yalnız başlıklar sunucudan okunur)
        con = db.user_db(self.uid())
        before = con.execute("SELECT id, origin_ip, origin_kind FROM messages ORDER BY id").fetchall()
        con.execute('UPDATE messages SET origin_ip=NULL, origin_kind=\'\', geo_scan=0')
        con.execute('DELETE FROM places')
        con.commit()
        self.assertEqual(self.c.get('/api/map').json()['points'], [])
        self.assertEqual(self.c.post('/api/map/scan', headers=H).json()['job']['state'], 'running')
        self.assertTrue(wait(lambda: self.c.get('/api/map').json()['job']['state'] == 'done'))
        after = con.execute("SELECT id, origin_ip, origin_kind FROM messages ORDER BY id").fetchall()
        con.close()
        self.assertEqual([tuple(x) for x in after if x[1]], [tuple(x) for x in before if x[1]])
        again = self.c.get('/api/map').json()
        self.assertEqual(again['pending'], {'content': 0, 'headers': 0})
        self.assertEqual(sorted((p['kind'], p['lat'], p['lon']) for p in again['points']), sorted((p['kind'], p['lat'], p['lon']) for p in r['points']))
        self.assertEqual(self.c.post('/api/map/scan').status_code, 403)

    def test_geo_extractors(self):
        from app import geo
        self.assertEqual(geo.exif_gps(fakemail.jpeg_gps(-33.8688, -70.65))[:2], (-33.8688, -70.65))
        self.assertIsNone(geo.exif_gps(fakemail.JPEG))
        self.assertIsNone(geo.exif_gps(b'\xff\xd8\xff\xe1\x00\x10Exif\x00\x00MM\x00*\xff\xff\xff\xff'))    # bozuk EXIF çökertmez
        got = geo.links('fiyat 12.50, 30.25; sürüm 1.2345.6; yer 41.008240, 28.978359', '<a href="https://www.openstreetmap.org/?mlat=38.4237&amp;mlon=27.1428">x</a> '
                        'https://yandex.com.tr/maps/?ll=32.859741,39.933363&z=12 https://maps.google.com/?q=0.0,0.0 https://maps.google.com/?q=95.1234,10.1234')
        self.assertEqual([(a, b) for a, b, _ in got], [(38.4237, 27.1428), (39.933363, 32.859741), (41.00824, 28.978359)])
        mk = lambda rec, ip=None: geo.origin(fakemail.make('a@b.c', 'd@e.f', 's', 't', received=rec, origin_ip=ip))  # noqa: E731
        self.assertEqual(mk(['from a (a [10.0.0.1]) by b; x', 'from [192.168.1.2] (x [81.2.69.142]) by a; x']), ('81.2.69.142', 'sender'))
        self.assertEqual(mk(['from mail.google.com (mail.google.com [216.160.83.56]) by b; x']), ('216.160.83.56', 'provider'))
        self.assertEqual(mk(['from a (a [10.0.0.1]) by b; x']), ('', ''))                     # yalnız iç ağ adresi: konum yok
        self.assertEqual(mk(['from a (a [216.160.83.56]) by b; x'], '89.160.20.112'), ('89.160.20.112', 'sender'))
        self.assertIsNone(geo.lookup('81.2.69.142'))                                         # veritabanı yokken

    def test_07c_ai(self):
        from types import SimpleNamespace as NS
        ask = lambda q, conv='t1': [json.loads(x) for x in self.c.post('/api/ai/ask', headers=H, json={'question': q, 'conv': conv, 'tz': 180}).text.splitlines()]  # noqa: E731
        self.assertEqual(self.c.get('/api/ai').json(), {'key': None, 'enabled': False, 'model': 'claude-opus-5-5'})
        self.assertEqual(self.c.post('/api/ai/ask', headers=H, json={'question': 'x', 'conv': 't1'}).status_code, 409)       # kapalıyken çalışmaz
        self.assertEqual(self.c.put('/api/ai', headers=H, json={'key': 'parola123'}).status_code, 422)
        st = self.c.put('/api/ai', headers=H, json={'key': 'sk-ant-test-0000', 'enabled': True}).json()
        self.assertEqual((st['key'], st['enabled']), ('own', True))
        seen = []

        def fake(api_key, messages, on_text):                    # 1. tur: arama, 2. tur: okuma, 3. tur: yanıt
            seen.append((api_key, json.loads(json.dumps(messages, default=lambda o: o.__dict__))))
            last = messages[-1]['content']
            if isinstance(last, str):
                return NS(stop_reason='tool_use', content=[NS(type='tool_use', id='tu1', name='search_messages', input={'query': 'teklif', 'has_attachment': True})])
            if last[0]['tool_use_id'] == 'tu1':
                found = json.loads(last[0]['content'])
                self.assertGreater(found['total_matches'], 0)
                fake.mid = found['messages'][0]['id']
                return NS(stop_reason='tool_use', content=[NS(type='tool_use', id='tu2', name='read_message', input={'id': fake.mid}),
                                                           NS(type='tool_use', id='tu3', name='read_message', input={'id': 987654})])
            self.assertIn('body', json.loads(last[0]['content']))
            self.assertTrue(last[1]['is_error'])                  # olmayan ileti: hata modele döner, istek çökmez
            for part in ('Teklif ', f'şu iletide [#{fake.mid}] ve uydurma [#987654].'):
                on_text(part)
            return NS(stop_reason='end_turn', content=[NS(type='text', text='...')])
        real, ai.call_model = ai.call_model, fake
        try:
            ev = ask('teklif dosyası hangi iletideydi?')
            self.assertEqual([e['type'] for e in ev], ['status', 'status', 'status', 'text', 'text', 'done'])
            self.assertEqual([x['id'] for x in ev[-1]['sources']], [fake.mid])         # yalnız gerçekten var olan iletiler kaynak olur
            self.assertEqual(seen[0][0], 'sk-ant-test-0000')
            self.assertIn('teklif dosyası', seen[0][1][0]['content'])
            n = len(seen)
            ask('peki tarihi?')
            self.assertEqual(len(seen[n][1]), 7)                                       # önceki tur aynen geçmişte: soru, 2 araç turu, yanıt, yeni soru

            def boom(api_key, messages, on_text):
                raise ai.anthropic.APIConnectionError(request=None)
            ai.call_model = boom
            ev = ask('hata?', 't2')
            self.assertEqual(ev[-1]['type'], 'error')
            self.assertEqual(ai._convs[(self.uid(), 't2')]['messages'], [])            # yarım tur geçmişe yazılmaz
        finally:
            ai.call_model = real
        other = TestClient(app)
        other.post('/api/session/dev', headers=H, json={'email': 'baska@ornek.test'})
        self.assertEqual(other.get('/api/ai').json()['key'], None)                     # anahtar kullanıcıya özeldir
        self.assertEqual(self.c.put('/api/ai', headers=H, json={'enabled': False, 'key': ''}).json()['key'], None)
        self.assertFalse(any(k[0] == self.uid() for k in ai._convs))

    def uid(self):
        from app import db
        con = db.central()
        try:
            return con.execute('SELECT id FROM users WHERE email=?', (self.c.get('/api/me').json()['user']['email'],)).fetchone()['id']
        finally:
            con.close()

    def test_08_calendar(self):
        m = self.c.get('/api/messages', params={'limit': 1}).json()['messages'][0]
        now = int(time.time())
        e = self.c.post('/api/events', headers=H, json={'title': 'Sunum provası', 'start': now + 3600, 'end': now + 7200, 'message_id': m['id'],
                                                         'remind_at': now - 5}).json()['id']
        self.assertEqual(len(self.c.get('/api/events', params={'start': now, 'end': now + 86400}).json()['events']), 1)
        self.assertEqual(self.c.get('/api/events', params={'start': now + 86400, 'end': now + 2 * 86400}).json()['events'], [])
        self.assertEqual(self.c.get('/api/events/due').json()['events'][0]['id'], e)
        self.c.patch(f'/api/events/{e}', headers=H, json={'reminded': True})
        self.assertEqual(self.c.get('/api/events/due').json()['events'], [])
        self.assertEqual(self.c.get(f'/api/messages/{m["id"]}').json()['events'][0]['title'], 'Sunum provası')

    def test_08b_agenda(self):
        """Randevu, söz ve ödeme tarihleri iletilerden kendiliğinden takvime yerleşir."""
        fakemail.seed_agenda(self.world)
        self.resync()
        now = int(time.time())
        ev = [e for e in self.c.get('/api/events', params={'start': now, 'end': now + 30 * 86400}).json()['events'] if e['auto']]
        got = sorted((e['kind'], e['title'], e['all_day']) for e in ev)
        self.assertEqual(got, sorted([
            ('meeting', 'Randevu: Proje toplantısı', 0), ('meeting', 'Randevu: Ürün tanıtımı', 0), ('payment', 'Ödeme 12.450,00 TL: Fatura 9001', 1),
            ('payment', 'Alacak 3.200 USD: Fatura 77', 1), ('promise', 'Söz (Ayşe Yılmaz): Haftalık rapor', 1), ('promise', 'Verdiğiniz söz: Teklif hakkında', 1)]))
        meet = next(e for e in ev if e['title'] == 'Randevu: Proje toplantısı')
        self.assertEqual(time.strftime('%H:%M', time.gmtime(meet['start'] + 3 * 3600)), '14:30')         # İstanbul saatiyle
        self.assertIn('saat 14:30', meet['note'])
        self.assertTrue(meet['message_id'])
        state = self.c.get('/api/agenda').json()
        self.assertEqual((state['pending'], state['counts']), (0, {'meeting': 2, 'payment': 2, 'promise': 2}))
        # düzenlenen etkinlik onaylanmış sayılır ve yeniden taramada korunur; silinen öneri taranmış iletiden geri gelmez
        self.c.patch(f'/api/events/{meet["id"]}', headers=H, json={'title': 'Proje toplantısı (onaylı)'})
        gone = next(e for e in ev if e['kind'] == 'payment' and e['title'].startswith('Ödeme'))
        self.c.delete(f'/api/events/{gone["id"]}', headers=H)
        self.resync()
        self.assertEqual(self.c.get('/api/agenda').json()['counts'], {'meeting': 1, 'payment': 1, 'promise': 2})
        self.assertEqual(self.c.post('/api/agenda/scan', headers=H, json={'tz': 'Europe/Istanbul', 'reset': True}).status_code, 200)
        self.assertTrue(wait(lambda: self.c.get('/api/agenda').json()['job']['state'] == 'done'))
        titles = [e['title'] for e in self.c.get('/api/events', params={'start': now, 'end': now + 30 * 86400}).json()['events']]
        self.assertIn('Proje toplantısı (onaylı)', titles)
        self.assertNotIn('Randevu: Proje toplantısı', titles)                                           # aynı iletinin onaylısı varken yinelenmez
        self.assertIn('Ödeme 12.450,00 TL: Fatura 9001', titles)                                         # baştan taramada geri gelir

    def test_08c_projects(self):
        """Aday projeler yalnız düğmeyle taranır; aday projeye çevrilir, iletiler projeye eklenip çıkarılır."""
        fakemail.seed_projects(self.world)
        self.resync()
        self.assertEqual(self.c.get('/api/projects').json()['candidates'], [])                           # tarama istenmeden aday çıkmaz
        self.assertEqual(self.c.post('/api/projects/candidates/scan', headers=H).status_code, 200)
        self.assertTrue(wait(lambda: self.c.get('/api/projects').json()['job']['state'] == 'done'))
        cands = {x['name']: x for x in self.c.get('/api/projects').json()['candidates']}
        self.assertEqual((cands['Kule Residence']['count'], cands['Kule Residence']['threads']), (4, 3))
        self.assertEqual(cands['ATLAS']['count'], 4)
        self.assertNotIn('FIRSAT', cands)                                                                # bülten gönderenleri aday üretmez
        self.assertFalse({'Residence', 'Kule', 'Fatura', 'Toplantı'} & set(cands), sorted(cands))
        self.assertEqual(self.c.get('/api/messages', params={'candidate': cands['ATLAS']['id']}).json()['total'], 4)
        pid = self.c.post('/api/projects', headers=H, json={'name': 'Kule Residence', 'candidate_id': cands['Kule Residence']['id']}).json()['id']
        self.assertEqual(self.c.post('/api/projects', headers=H, json={'name': 'kule residence'}).status_code, 409)
        self.c.delete(f"/api/projects/candidates/{cands['ATLAS']['id']}", headers=H)
        self.c.post('/api/projects/candidates/scan', headers=H)
        self.assertTrue(wait(lambda: self.c.get('/api/projects').json()['job']['state'] == 'done'))
        again = [x['name'] for x in self.c.get('/api/projects').json()['candidates']]
        self.assertFalse({'ATLAS', 'Kule Residence'} & set(again), again)                                # reddedilen ve projeye dönüşen yeniden önerilmez
        msgs = self.c.get('/api/messages', params={'project': pid}).json()
        self.assertEqual(msgs['total'], 4)
        other = self.c.get('/api/search', params={'q': 'ATLAS'}).json()['messages'][0]['id']
        self.c.post(f'/api/projects/{pid}/messages', headers=H, json={'ids': [other]})
        self.assertEqual(self.c.get(f'/api/messages/{other}').json()['projects'], [{'id': pid, 'name': 'Kule Residence'}])
        p = self.c.get('/api/projects').json()['projects'][0]
        self.assertEqual((p['name'], p['count']), ('Kule Residence', 5))
        self.c.post(f'/api/projects/{pid}/messages', headers=H, json={'ids': [other], 'remove': True})
        self.c.patch(f'/api/projects/{pid}', headers=H, json={'name': 'Kule'})
        self.assertEqual([(x['name'], x['count']) for x in self.c.get('/api/projects').json()['projects']], [('Kule', 4)])
        self.c.delete(f'/api/projects/{pid}', headers=H)
        self.assertEqual(self.c.get('/api/projects').json()['projects'], [])
        self.assertEqual(self.c.get('/api/search', params={'q': 'hakediş'}).json()['total'], 1)          # proje silinince iletiler durur

    def test_08e_ai_projects_and_shopping(self):
        """AI açıkken proje adlarını ve gerçek alışveriş firmalarını Claude seçer; dışarı yalnız konu başlıkları / firma özeti gider, hata olursa kurallara dönülür."""
        from app import aijson
        self.assertFalse(self.c.get('/api/projects').json()['ai'])
        self.assertEqual(self.c.post('/api/shopping/scan', headers=H, json={'ai': True}).status_code, 409)     # AI kapalıyken doğrulama istenemez
        self.c.put('/api/ai', headers=H, json={'key': 'sk-ant-test-0000', 'enabled': True})
        sent, real = [], aijson.ask_json

        def fake(api_key, system, user, schema, max_tokens=16000):
            sent.append(user)
            if 'projects' in schema['properties']:
                return {'projects': [{'name': 'Kule Residence Şantiyesi', 'keywords': ['Kule Residence']}, {'name': 'Uydurma', 'keywords': ['hiçbir konuda geçmeyen']},
                                     {'name': 'Genel', 'keywords': ['ab']}]}
            return {'vendors': [{'vendor': 'teknomagaza.com.tr', 'purchased': True, 'name': 'Tekno Mağaza', 'category': 'ürün'},
                                {'vendor': 'bulutyazilim.io', 'purchased': False, 'name': 'Bulut', 'category': 'diğer'},
                                {'vendor': 'bilinmeyen.example', 'purchased': True, 'name': 'X', 'category': 'ürün'}]}
        aijson.ask_json = fake
        try:
            self.assertTrue(self.c.get('/api/projects').json()['ai'])
            self.c.post('/api/projects/candidates/scan', headers=H)
            self.assertTrue(wait(lambda: self.c.get('/api/projects').json()['job']['state'] == 'done'))
            d = self.c.get('/api/projects').json()
            self.assertEqual(d['job']['mode'], 'ai')
            self.assertEqual([(x['name'], x['count'], x['threads']) for x in d['candidates']], [('Kule Residence Şantiyesi', 4, 3)])   # eşleşmeyen adaylar düşer
            self.assertIn('Kule Residence', sent[0])
            self.assertNotIn('@', sent[0])                                                                 # adres gitmez
            self.assertNotIn('FIRSAT', sent[0])                                                            # bülten konuları gitmez
            self.c.post('/api/shopping/scan', headers=H, json={'ai': True})
            self.assertTrue(wait(lambda: self.c.get('/api/shopping').json()['job']['state'] == 'done'))
            d = self.c.get('/api/shopping').json()
            self.assertNotIn('ai_error', d['job'])
            got = {v['vendor']: (v['name'], v['category'], v['by']) for v in d['vendors']}
            self.assertEqual(got, {'teknomagaza.com.tr': ('Tekno Mağaza', 'ürün', 'ai'), 'kirtasiyetedarik.com': ('Kırtasiye Tedarik', '', 'rules')})
            self.assertEqual(d['ai_checked'], 2)                                                           # sorulmayan firma yazılmaz
            self.assertNotIn('@', sent[-1])
            self.assertEqual(self.c.get('/api/messages', params={'shop': '1'}).json()['total'], 3)

            def broken(*a, **kw):
                raise aijson.AiError('Claude hizmetine ulaşılamadı.')
            aijson.ask_json = broken
            self.c.post('/api/projects/candidates/scan', headers=H)
            self.assertTrue(wait(lambda: self.c.get('/api/projects').json()['job']['state'] == 'done'))
            d = self.c.get('/api/projects').json()
            self.assertEqual((d['job']['mode'], d['job']['ai_error']), ('rules', 'Claude hizmetine ulaşılamadı.'))
            self.assertEqual([x['name'] for x in d['candidates']], ['Kule Residence'])                     # kuralların verdiği ad (ATLAS 08c'de reddedildi)
        finally:
            aijson.ask_json = real
            self.c.put('/api/ai', headers=H, json={'enabled': False})

    def test_08f_translate(self):
        """Çeviri yalnız AI açıkken ve istenince yapılır; yalnız o iletinin / dosyanın içeriği gider, sonuç saklanır."""
        from app import aijson
        mid = self.c.get('/api/search', params={'q': 'hakediş'}).json()['messages'][0]['id']
        files = self.c.get('/api/attachments').json()['files']
        self.assertEqual(self.c.post('/api/translate', headers=H, json={'message_id': mid}).status_code, 409)        # AI kapalı
        self.c.put('/api/ai', headers=H, json={'key': 'sk-ant-test-0000', 'enabled': True})
        sent, real = [], aijson.ask_json

        def fake(api_key, system, user, schema, max_tokens=16000):
            sent.append((system, user))
            out = {'source_language': 'Turkish', 'text': 'Translated body'}
            return dict(out, subject='Translated subject') if 'subject' in schema['properties'] else out
        aijson.ask_json = fake
        try:
            r = self.c.post('/api/translate', headers=H, json={'message_id': mid, 'lang': 'en'}).json()
            self.assertEqual((r['subject'], r['text'], r['source'], r['cached']), ('Translated subject', 'Translated body', 'Turkish', False))
            self.assertIn('into English', sent[0][0])
            self.assertIn('hakediş', sent[0][1].lower())
            self.assertNotIn('@', sent[0][1].split('<body>')[0])                                               # adresler gitmez
            self.assertTrue(self.c.post('/api/translate', headers=H, json={'message_id': mid, 'lang': 'en'}).json()['cached'])
            self.assertEqual(len(sent), 1)                                                                     # kayıtlı çeviri için dışarı çıkılmaz
            self.c.post('/api/translate', headers=H, json={'message_id': mid, 'lang': 'en', 'again': True})
            self.assertEqual(len(sent), 2)
            self.assertEqual(self.c.post('/api/translate', headers=H, json={'message_id': mid, 'lang': 'xx'}).status_code, 422)
            kinds = {}
            for f in files:
                res = self.c.post('/api/translate', headers=H, json={'attachment_id': f['id'], 'lang': 'tr'})
                kinds[f['filename'].rsplit('.', 1)[-1].lower()] = res.status_code
                if res.status_code == 200:
                    self.assertEqual(res.json()['text'], 'Translated body')
            self.assertIn(200, kinds.values(), kinds)
            self.assertTrue(set(kinds.values()) <= {200, 415}, kinds)
            blocks = [u[0]['type'] for _, u in sent if isinstance(u, list)]
            self.assertTrue(set(blocks) <= {'document', 'image'}, blocks)

            def broken(*a, **kw):
                raise aijson.AiError('Claude hizmetine ulaşılamadı.')
            aijson.ask_json = broken
            res = self.c.post('/api/translate', headers=H, json={'message_id': mid, 'lang': 'de'})
            self.assertEqual((res.status_code, res.json()['message']), (502, 'Claude hizmetine ulaşılamadı.'))
        finally:
            aijson.ask_json = real
            self.c.put('/api/ai', headers=H, json={'enabled': False})

    def test_08g_archives(self):
        """Zip ve rar eklerinin içindeki klasör yapısı listelenir; içindeki dosya eklerle aynı kurallarla ön izlenir (diske açılmaz, SVG çalışmaz)."""
        from app import preview
        fakemail.seed_archives(self.world)
        self.resync()
        files = {f['filename']: f['id'] for f in self.c.get('/api/attachments', params={'q': 'proje.'}).json()['files']}
        self.assertEqual(set(files), {'proje.zip', 'proje.rar'})
        kinds = ['proje.zip'] + (['proje.rar'] if preview.libarchive else [])
        for name in kinds:
            aid = files[name]
            d = self.c.get(f'/api/attachments/{aid}/entries').json()
            names = {e['name'].rstrip('/'): e for e in d['entries'] if not e['dir']}
            self.assertEqual(set(names), {'proje/okubeni.txt', 'proje/cizimler/plan.svg', 'proje/cizimler/logo.png', 'proje/belgeler/teklif.pdf', 'notlar.md'}, name)
            base = f'/api/attachments/{aid}/entry'
            self.assertIn('İkinci satır', self.c.get(f"{base}/{names['proje/okubeni.txt']['n']}/text").json()['text'])
            svg = self.c.get(f"{base}/{names['proje/cizimler/plan.svg']['n']}/download", params={'inline': 1})
            self.assertTrue(svg.headers['content-type'].startswith('application/octet-stream') or 'sandbox' in svg.headers['content-security-policy'], svg.headers)
            self.assertIn('<script>', self.c.get(f"{base}/{names['proje/cizimler/plan.svg']['n']}/text").json()['text'])      # yalnız kaynak metni
            png = self.c.get(f"{base}/{names['proje/cizimler/logo.png']['n']}/download", params={'inline': 1})
            self.assertEqual((png.headers['content-type'], png.content), ('image/png', fakemail.PNG))
            pdf = self.c.get(f"{base}/{names['proje/belgeler/teklif.pdf']['n']}/download", params={'inline': 1})
            self.assertEqual(pdf.headers['content-type'], 'application/pdf')
            down = self.c.get(f"{base}/{names['notlar.md']['n']}/download")
            self.assertIn('attachment', down.headers['content-disposition'])
            self.assertEqual(self.c.get(f'{base}/999/download').status_code, 404)
        if not preview.libarchive:
            self.assertEqual(self.c.get(f"/api/attachments/{files['proje.rar']}/entries").status_code, 415)

    def test_08h_html_attachment_as_page(self):
        """HTML eki sayfa olarak gösterilir ama yalıtılmıştır: betik ve form çalışmaz, ayrı kökendedir; indirme hâlâ dosya olarak iner."""
        page = '<html><body><h1>Teklif sayfası</h1><script>alert(1)</script><form action="https://kotu.test"><input name="p"></form></body></html>'
        self.world.boxes['INBOX'].add(fakemail.make('Web <web@baska.test>', 'demo@ornek.test', 'Sayfa eki', 'ektedir', None, time.time(),
                                                    attachments=[('sayfa.html', 'text/html', page.encode())], msgid='<sayfa-1@baska.test>'))
        self.resync()
        aid = self.c.get('/api/attachments', params={'q': 'sayfa.html'}).json()['files'][0]['id']
        r = self.c.get(f'/api/attachments/{aid}/page')
        csp = r.headers['content-security-policy']
        self.assertTrue(r.headers['content-type'].startswith('text/html'))
        self.assertIn('Teklif sayfası', r.text)
        self.assertIn("default-src 'none'", csp)
        self.assertIn("form-action 'none'", csp)
        self.assertRegex(csp, r'sandbox allow-popups allow-popups-to-escape-sandbox$')                       # allow-scripts / allow-same-origin / allow-forms yok
        self.assertNotIn('script-src', csp)
        self.assertNotIn('http', self.c.get(f'/api/attachments/{aid}/page', params={'images': 0}).headers['content-security-policy'])
        down = self.c.get(f'/api/attachments/{aid}/download', params={'inline': 1})
        self.assertFalse(down.headers['content-type'].startswith('text/html'))                               # doğrudan adres sayfa olarak açılmaz
        other = self.c.get('/api/attachments', params={'q': 'proje.zip'}).json()['files'][0]['id']
        self.assertEqual(self.c.get(f'/api/attachments/{other}/page').status_code, 415)

    def test_08l_html_only_order(self):
        """Düz metin kısmı boş / anlamsız olan mağaza iletisi: sipariş ve tutar HTML kısmından okunur."""
        html = ('<html><body><table><tr><td>Sipariş No</td><td>MG-880123</td></tr><tr><td>Ürün</td><td>Kahve makinesi</td></tr>'
                '<tr><td>Ara toplam</td><td>4.100,00 TL</td></tr><tr><td><b>Genel Toplam</b></td><td><b>4.350,00&nbsp;TL</b></td></tr></table></body></html>')
        self.world.boxes['INBOX'].add(fakemail.make('Mutfak Gereçleri <no-reply@mutfakgerecleri.com.tr>', 'demo@ornek.test', 'Siparişiniz alındı',
                                                    'Bu iletiyi görüntüleyemiyorsanız tarayıcıda açın.', html, time.time(), msgid='<html-order-1@mutfak.test>'))
        self.resync()
        wait(lambda: self.c.get('/api/shopping').json()['job']['state'] != 'running')
        self.c.post('/api/shopping/scan', headers=H, json={})
        self.assertTrue(wait(lambda: self.c.get('/api/shopping/orders', params={'vendor': 'mutfakgerecleri.com.tr'}).json()['orders']))
        o = self.c.get('/api/shopping/orders', params={'vendor': 'mutfakgerecleri.com.tr'}).json()['orders'][0]
        self.assertEqual((o['ref'], o['amount'], o['cur'], o['tl']), ('MG-880123', 4350.0, 'TRY', 4350.0))

    def test_08k_orders(self):
        """Sipariş + kargo + fatura tek alışveriştir; yabancı para o günkü kurla TL'ye çevrilir, tatilde son bültenin kuru kullanılır."""
        import datetime
        base = datetime.datetime(2026, 11, 7, 12, tzinfo=fx.TR).timestamp()               # cumartesi: 7 Kasım 2026
        fakemail.seed_orders(self.world, base)
        self.resync()
        asked = []

        def bulletin(day):
            asked.append(day.isoformat())
            return None if day.weekday() >= 5 else {'USD': 42.0 + day.day / 100, 'EUR': 49.0 + day.day / 100, 'JPY': 0.28}
        real, fx.fetch_day = fx.fetch_day, bulletin
        try:
            wait(lambda: self.c.get('/api/shopping').json()['job']['state'] != 'running')
            self.c.post('/api/shopping/scan', headers=H, json={})
            self.assertTrue(wait(lambda: self.c.get('/api/shopping').json()['job']['state'] == 'done'))
        finally:
            fx.fetch_day = real
        vs = {v['vendor']: v for v in self.c.get('/api/shopping').json()['vendors']}
        ev = vs['evelektronigi.com.tr']
        self.assertEqual((ev['orders'], ev['total_tl'], ev['no_rate']), (2, 11148.9, 0))
        orders = self.c.get('/api/shopping/orders', params={'vendor': 'evelektronigi.com.tr'}).json()['orders']
        self.assertEqual([(o['ref'], o['n'], o['kinds'], o['amount'], o['cur'], o['tl']) for o in orders],
                         [('EV-771955', 1, ['order'], 649.9, 'TRY', 649.9), ('EV-771203', 3, ['order', 'ship', 'invoice'], 10499.0, 'TRY', 10499.0)])
        mails = self.c.get('/api/messages', params={'order': orders[1]['id']}).json()['messages']
        self.assertEqual(sorted(m['subject'] for m in mails), ['E-faturanız', 'Kargonuz yola çıktı', 'Siparişiniz alındı'])     # reklam iletisi yok
        na = self.c.get('/api/shopping/orders', params={'vendor': 'nordicaudio.eu'}).json()['orders']
        self.assertEqual(len(na), 1)
        self.assertEqual((na[0]['n'], na[0]['amount'], na[0]['cur'], na[0]['rate'], na[0]['rate_day'], na[0]['tl']), (2, 199.0, 'EUR', 49.09, '2026-11-09', 9768.91))
        dv = self.c.get('/api/shopping/orders', params={'vendor': 'devtools.dev'}).json()['orders'][0]                       # 15 Kasım pazar → cuma bülteni
        self.assertEqual((dv['amount'], dv['cur'], dv['rate'], dv['rate_day'], dv['tl']), (1188.0, 'USD', 42.13, '2026-11-13', 50050.44))
        self.assertIn('2026-11-14', asked)
        uh = vs['uzayhosting.net']                                                                                            # bültende olmayan para birimi: TL'ye çevrilmez
        self.assertEqual((uh['orders'], uh['total_tl'], uh['no_rate']), (1, 0, 1))
        self.assertEqual(len(self.c.get('/api/shopping/orders').json()['orders']), sum(v['orders'] for v in vs.values()))
        # TCMB'ye ulaşılamazsa Avrupa Merkez Bankası kuru kullanılır ve kaynağı belirtilir; o da yoksa alışveriş özgün tutarıyla kalır, hata bildirilir.
        con = db.user_db(1)
        con.execute('DELETE FROM fx')
        con.commit()

        def down(day):
            raise fx.FxError('bağlantı zaman aşımı')
        real = fx.fetch_day, fx.fetch_ecb
        fx.fetch_day, fx.fetch_ecb = down, lambda day: ({'USD': 41.5, 'EUR': 48.5, 'GBP': 55.0}, '2026-11-13')
        try:
            built = shopping.build_orders(con)
            self.assertEqual((built['fx_error'], built['fx_fallback']), ('', True))
            got = {o['vendor']: (o['rate'], o['rate_day'], o['tl']) for o in shopping.orders(con) if o['cur'] not in ('TRY', '')}
            self.assertEqual(got['devtools.dev'], (41.5, '2026-11-13 AMB', 49302.0))
            self.assertEqual(got['uzayhosting.net'], (55.0, '2026-11-13 AMB', 2502.5))
            con.execute('DELETE FROM fx')
            con.commit()
            fx.fetch_ecb = down
            built = shopping.build_orders(con)
            self.assertIn('TCMB', built['fx_error'])
            self.assertIn('AMB', built['fx_error'])
            self.assertEqual({o['tl'] for o in shopping.orders(con) if o['cur'] not in ('TRY', '')}, {None})
            self.assertEqual(len(shopping.orders(con, 'evelektronigi.com.tr')), 2)                                           # TL alışverişler etkilenmez
        finally:
            fx.fetch_day, fx.fetch_ecb = real
            con.execute('DELETE FROM fx')
            con.commit()
            fx.fetch_day = bulletin
            shopping.build_orders(con)
            fx.fetch_day = real[0]
            con.close()
        fx.fetch_day = bulletin                                                                                               # elle düzeltme: tutar ve para birimi değişir, kur yine o günün kuru
        try:
            oid = na[0]['id']
            self.assertEqual(self.c.post(f'/api/shopping/orders/{oid}/amount', headers=H, json={'amount': 'x'}).status_code, 422)
            self.c.post(f'/api/shopping/orders/{oid}/amount', headers=H, json={'amount': 100, 'cur': 'usd'})
            o = self.c.get('/api/shopping/orders', params={'vendor': 'nordicaudio.eu'}).json()['orders'][0]
            self.assertEqual((o['amount'], o['cur'], o['rate'], o['tl'], o['fixed']), (100.0, 'USD', 42.09, 4209.0, 1))
            self.c.post(f'/api/shopping/orders/{oid}/amount', headers=H, json={'amount': None})
            o = self.c.get('/api/shopping/orders', params={'vendor': 'nordicaudio.eu'}).json()['orders'][0]
            self.assertEqual((o['amount'], o['tl']), (None, None))
            self.c.post(f'/api/shopping/orders/{oid}/amount', headers=H, json={'reset': True})
            o = self.c.get('/api/shopping/orders', params={'vendor': 'nordicaudio.eu'}).json()['orders'][0]
            self.assertEqual((o['amount'], o['cur'], o['tl'], o['fixed']), (199.0, 'EUR', 9768.91, 0))
        finally:
            fx.fetch_day = real[0]
        n = len(asked)
        self.c.post('/api/shopping/hidden', headers=H, json={'vendor': 'devtools.dev'})                                       # yeniden kurulur, kur yeniden sorulmaz
        self.assertEqual(len(asked), n)
        self.assertEqual(self.c.get('/api/shopping/orders', params={'vendor': 'devtools.dev'}).json()['orders'], [])
        self.c.post('/api/shopping/hidden', headers=H, json={'vendor': 'devtools.dev', 'hide': False})
        self.assertEqual(self.c.get('/api/shopping/orders', params={'vendor': 'devtools.dev'}).json()['orders'][0]['tl'], 50050.44)

    def test_08j_link_preview(self):
        """İletideki bağlantı sunucudan getirilip ön izlenir: yönlendirme izlenir, tür ve ad bulunur, sayfa yalıtılır; iç ağ adresleri reddedilir."""
        port, stop = fakemail.serve_links()
        self.addCleanup(stop)
        site = f'http://127.0.0.1:{port}'
        self.assertEqual(self.c.post('/api/links/open', json={'url': site + '/git'}).status_code, 403)                     # X-MM başlığı yok
        r = self.c.post('/api/links/open', headers=H, json={'url': site + '/git'}).json()
        self.assertEqual((r['filename'], r['mime'], r['final']), ('fatura-118.pdf', 'application/pdf', site + '/indir.php?no=118'))
        self.assertTrue(r['id'].startswith('L'))
        down = self.c.get(f"/api/attachments/{r['id']}/download", params={'inline': 1})
        self.assertEqual((down.headers['content-type'], down.content), ('application/pdf', b'%PDF-1.4 baglantidaki fatura'))
        other = TestClient(app)                                                                                             # başka kullanıcı bu ön izlemeyi göremez
        other.post('/api/session/dev', json={'email': 'baskasi@ornek.test'}, headers=H)
        self.assertEqual(other.get(f"/api/attachments/{r['id']}/download").status_code, 404)
        p = self.c.post('/api/links/open', headers=H, json={'url': site + '/sayfa'}).json()
        self.assertEqual((p['mime'], p['filename']), ('text/html', 'sayfa.html'))
        page = self.c.get(f"/api/attachments/{p['id']}/page")
        csp = page.headers['content-security-policy']
        self.assertIn('Sipariş özeti: ğüşiöç', page.text)                                                                   # iso-8859-9 → UTF-8
        self.assertTrue(page.text.startswith(f'<base href="{site}/sayfa" target="_blank">'))
        self.assertNotIn('script-src', csp)
        self.assertNotIn('allow-scripts', csp)
        for bad, code in (('/yok', 'link_status'), ('/dongu', 'link_redirects')):
            self.assertEqual(self.c.post('/api/links/open', headers=H, json={'url': site + bad}).json()['code'], code)
        for bad in ('file:///etc/passwd', 'javascript:alert(1)', 'http://', 'ftp://ornek.test/a'):
            self.assertEqual(self.c.post('/api/links/open', headers=H, json={'url': bad}).json()['code'], 'link_bad_url')
        config.ALLOW_PRIVATE_HOSTS = False                                                                                  # canlıdaki gibi: iç ağ ve yerel adres yok
        try:
            for bad in (site + '/git', 'http://localhost/', 'http://169.254.169.254/latest/meta-data/', 'http://[::1]/', 'http://10.0.0.5/'):
                res = self.c.post('/api/links/open', headers=H, json={'url': bad})
                self.assertEqual(res.status_code, 400, bad)
                self.assertIn(res.json()['code'], ('link_blocked', 'link_bad_url'), bad)
        finally:
            config.ALLOW_PRIVATE_HOSTS = True
        # İleti gövdesi: im verilince yalnız bizim betiğimiz çalışabilir; verilmezse hiç betik yok.
        mid = self.c.get('/api/messages', params={'q': 'Sayfa eki'}).json()['messages'][0]['id']
        plain = self.c.get(f'/api/messages/{mid}/body').headers['content-security-policy']
        self.assertNotIn('script', plain)
        tok = 'a' * 32
        b = self.c.get(f'/api/messages/{mid}/body', params={'t': tok})
        csp = b.headers['content-security-policy']
        nonce = csp.split("script-src 'nonce-")[1].split("'")[0]
        self.assertIn(f'<script nonce="{nonce}">', b.text)
        self.assertIn(f"T='{tok}'", b.text)
        self.assertNotIn('unsafe-inline\' ', csp.split('script-src')[1].split(';')[0])
        self.assertTrue(csp.endswith('allow-scripts'))
        self.assertNotIn('allow-same-origin', csp)
        self.assertNotIn('script', self.c.get(f'/api/messages/{mid}/body', params={'t': '"><script>x'}).headers['content-security-policy'])

    def test_08i_threads(self):
        """Yanıt zinciri tek yazışmadır: gruplu listede tek satır, okuyucuda bütün iletiler; ilgisiz kişinin aynı konulu iletisi karışmaz."""
        fakemail.seed_threads(self.world)
        self.resync()
        flat = self.c.get('/api/messages', params={'limit': 200}).json()
        first = self.c.get('/api/messages', params={'limit': 200, 'threads': 1}).json()                         # eski iletiler arka planda bağlanır; liste beklemez
        self.assertEqual(first['total'], flat['total'])
        con = db.user_db(1)
        self.assertTrue(wait(lambda: threads.ready(con)))
        con.close()
        g = self.c.get('/api/messages', params={'limit': 200, 'threads': 1}).json()
        self.assertEqual(sum(len(m.get('thread_ids', [m['id']])) for m in g['messages']), flat['total'])       # her ileti tam bir satırda
        self.assertLess(g['total'], flat['total'])
        row = next(m for m in g['messages'] if m['subject'] == 'Ynt: Depo teslim planı')                    # en yeni iletisiyle temsil edilir
        self.assertEqual((row['thread_n'], len(row['thread_ids']), row['thread_out'], row['thread_unread']), (5, 5, 1, 5))
        self.assertEqual(sorted(row['thread_who']), ['Burak Şahin', 'Elif Arslan'])
        th = self.c.get(f"/api/messages/{row['id']}/thread").json()['messages']
        self.assertEqual([m['snippet'][:12] for m in th], ['Teslimatı sa', 'Salı uygun, ', 'Saat 10:00 g', 'Ben de orada', 'Başlıksız ya'])
        other = next(m for m in g['messages'] if m['snippet'].startswith('Aynı konu'))
        self.assertNotIn('thread_ids', other)                                                               # ortak muhatap yok: ayrı kalır
        inbox = self.c.get('/api/messages', params={'limit': 200, 'threads': 1, 'rfolder': next(f for f in self.c.get('/api/tree/accounts').json()['accounts'][0]['folders'] if f['role'] == 'inbox')['id']}).json()
        r2 = next(m for m in inbox['messages'] if m['id'] == row['id'])
        self.assertEqual((r2['thread_n'], len(r2['thread_ids'])), (5, 4))                                   # gelen kutusunda 4'ü görünür, yazışma 5 ileti
        self.assertNotIn('thread_ids', self.c.get('/api/messages', params={'threads': 1, 'q': 'Depo'}).json()['messages'][0])   # aramada gruplanmaz
        self.c.patch('/api/messages', headers=H, json={'ids': row['thread_ids'], 'deleted': True})
        self.assertFalse([m for m in self.c.get('/api/messages', params={'limit': 200, 'threads': 1}).json()['messages'] if m['id'] == row['id']])
        trash = self.c.get('/api/messages', params={'box': 'trash', 'threads': 1, 'limit': 200}).json()['messages']
        self.assertEqual(next(m for m in trash if m['id'] == row['id'])['thread_n'], 5)
        self.c.patch('/api/messages', headers=H, json={'ids': row['thread_ids'], 'deleted': False})

    def test_08d_shopping(self):
        """Yalnız gerçekten alışveriş yapılan firmalar listelenir; reklamlar ne firma üretir ne de firmanın iletilerinde görünür."""
        files = self.c.get('/api/attachments').json()['total']
        fakemail.seed_shopping(self.world)
        self.resync()
        d = self.c.get('/api/shopping').json()
        self.assertEqual(d['pending'], 0)                                                                # yeni iletiler gelirken taranır
        self.assertTrue(wait(lambda: self.c.get('/api/shopping').json()['job']['state'] == 'done'))      # tekil alışverişler arka planda kurulur
        d = self.c.get('/api/shopping').json()
        got = {v['vendor']: (v['name'], v['count'], v['orders']) for v in d['vendors']}
        self.assertEqual(got, {'teknomagaza.com.tr': ('Teknoloji Mağazası', 2, 2), 'bulutyazilim.io': ('Bulut Yazılım', 2, 1),      # örnekte kargo iletisi siparişten önce tarihli
                               'kirtasiyetedarik.com': ('Kırtasiye Tedarik', 1, 1)})
        subjects = [m['subject'] for m in self.c.get('/api/messages', params={'vendor': 'teknomagaza.com.tr'}).json()['messages']]
        self.assertEqual(sorted(subjects), ['Kargonuz yola çıktı', 'Siparişiniz alındı'])                # aynı firmanın reklamı yok
        self.assertEqual(self.c.get('/api/messages', params={'shop': '1'}).json()['total'], 5)
        self.c.post('/api/shopping/hidden', headers=H, json={'vendor': 'bulutyazilim.io'})
        d = self.c.get('/api/shopping').json()
        self.assertEqual((len(d['vendors']), d['hidden']), (2, ['bulutyazilim.io']))
        self.assertEqual(self.c.get('/api/messages', params={'shop': '1'}).json()['total'], 3)
        self.c.post('/api/shopping/hidden', headers=H, json={'hide': False})
        self.c.post('/api/shopping/scan', headers=H, json={'reset': True})
        self.assertTrue(wait(lambda: self.c.get('/api/shopping').json()['job']['state'] == 'done'))
        self.assertEqual(len(self.c.get('/api/shopping').json()['vendors']), 3)
        self.assertEqual(self.c.get('/api/attachments').json()['total'], files + 1)

    def test_agenda_extractor(self):
        import datetime as dt
        from zoneinfo import ZoneInfo
        from app import agenda
        z = ZoneInfo('Europe/Istanbul')
        when = int(dt.datetime(2026, 12, 1, 10, 0, tzinfo=z).timestamp())                                # salı
        run = lambda s, t, **kw: [(e['kind'], dt.datetime.fromtimestamp(e['start'], z).strftime('%d.%m %H:%M'))   # noqa: E731
                                  for e in agenda.extract(s, t, when, tz=z, **kw)]
        self.assertEqual(run('Plan', "12 Aralık'ta toplantı yapalım, raporu da 10 Aralık'a kadar göndereceğim."), [('meeting', '12.12 00:00'), ('promise', '10.12 00:00')])
        self.assertEqual(run('Re: Görüşme', 'Haftaya salı 10:00 uygun mu?\n\n> 5 Aralık 2026 toplantı'), [('meeting', '08.12 10:00')])
        self.assertEqual(run('Teklif', 'Teklifi cuma gününe kadar göndereceğim.'), [('promise', '04.12 00:00')])
        self.assertEqual(run('Meeting', "Let's meet on December 9 at 3 pm for the project meeting."), [('meeting', '09.12 15:00')])
        self.assertEqual(run('Ekstre', 'Hesap kesim tarihi 05.12.2026, son ödeme tarihi 15.12.2026.', from_addr='noreply@banka.test'), [('payment', '15.12 00:00')])
        for subject, text in [('Kampanya', "Büyük indirim 15 Aralık'a kadar! Toplantı odası fırsatları. Abonelikten çıkmak için tıklayın"),
                              ('Bilgi', '12.03.2026 tarihli yazınız alındı. Sürüm 14.2.1 yayınlandı.'), ('Sipariş', 'Siparişiniz 3 Aralık tarihinde kargoya verildi.'),
                              ('Toplantı', 'Geçen toplantı 20 Kasım 2026 günü yapılmıştı.')]:
            self.assertEqual(run(subject, text), [], subject)

    def test_09_send_and_drafts(self):
        payload = {'account_id': self.acc, 'to': ['Ayşe Yılmaz <ayse@ornek.test>'], 'cc': [], 'bcc': ['gizli@ornek.test'],
                   'subject': 'Deneme gönderimi', 'html': '<p>Merhaba <b>dünya</b></p>'}
        sent_before = len(self.world.boxes['Sent'].msgs)
        d = self.c.post('/api/drafts', headers=H, data={'payload': json.dumps(payload)}).json()['id']
        self.assertEqual(self.c.get('/api/messages', params={'box': 'drafts'}).json()['total'], 1)
        self.assertIn('<b>dünya</b>', self.c.get(f'/api/messages/{d}').json()['body_html'])
        payload['draft_id'] = d
        r = self.c.post('/api/send', headers=H, data={'payload': json.dumps(payload)}, files=[('files', ('not.txt', b'ek icerigi', 'text/plain'))])
        self.assertEqual(r.status_code, 200, r.text)
        frm, rcpt, raw = self.world.sent[-1]
        self.assertEqual((frm, sorted(rcpt)), ('demo@ornek.test', ['ayse@ornek.test', 'gizli@ornek.test']))
        self.assertNotIn(b'gizli@ornek.test', raw)
        self.assertIn(b'not.txt', raw)
        self.assertEqual(self.c.get('/api/messages', params={'box': 'drafts'}).json()['total'], 0)
        self.assertTrue(wait(lambda: len(self.world.boxes['Sent'].msgs) == sent_before + 1))
        self.assertTrue(wait(lambda: self.c.get('/api/jobs').json()['jobs'][str(self.acc)]['state'] == 'done'))
        sent = self.c.get('/api/messages', params={'box': 'sent', 'q': 'gönderimi'}).json()
        self.assertEqual(sent['total'], 1)                                    # Gönderilenler'den gelen kopya ikinci kez eklenmez
        self.assertEqual(self.c.get(f'/api/messages/{sent["messages"][0]["id"]}').json()['bcc'], [['', 'gizli@ornek.test']])
        bad = self.c.post('/api/send', headers=H, data={'payload': json.dumps({**payload, 'to': ['bozuk adres'], 'bcc': []})})
        self.assertEqual(bad.json()['code'], 'bad_recipient')

    def test_10_trash(self):
        ids = [m['id'] for m in self.c.get('/api/messages', params={'addr': 'fatura@saglayici.test'}).json()['messages']]
        total = self.c.get('/api/messages').json()['total']
        self.c.patch('/api/messages', headers=H, json={'ids': ids, 'deleted': True})
        self.assertEqual(self.c.get('/api/messages').json()['total'], total - len(ids))
        self.assertEqual(self.c.get('/api/messages', params={'box': 'trash'}).json()['total'], len(ids))
        self.assertEqual(self.c.post('/api/messages/purge', headers=H, json={'all': True}).json()['deleted'], len(ids))
        self.assertEqual(self.c.get('/api/search', params={'q': 'saglayici'}).json()['total'], 0)
        self.resync()
        self.assertEqual(self.c.get('/api/messages', params={'addr': 'fatura@saglayici.test'}).json()['total'], 0)

    def test_11_isolation_and_delete(self):
        other = TestClient(app)
        other.post('/api/session/dev', json={'email': 'ikinci@ornek.test'}, headers=H)
        self.assertEqual(other.get('/api/messages').json()['total'], 0)
        self.assertEqual(other.get(f'/api/messages/{1}').status_code, 404)
        self.assertEqual(self.c.delete(f'/api/accounts/{self.acc}', headers=H).status_code, 200)
        self.assertEqual(self.c.get('/api/messages').json()['total'], 0)
        self.assertEqual(self.c.get('/api/attachments').json()['total'], 0)
        self.assertEqual(self.c.delete('/api/session', headers=H).status_code, 200)
        self.assertEqual(self.c.get('/api/me').status_code, 401)


if __name__ == '__main__':
    unittest.main()
