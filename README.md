# Mail Masters

Tüm e-posta hesaplarınızı tek yerde toplayan web uygulaması — [mailmasters.app](https://mailmasters.app).
Mastertool ailesinin bir üyesidir; üyelik ve giriş [mastertool.download](https://mastertool.download) hesabıyla yapılır.

## Özellikler

- **Her sağlayıcı**: Gmail, Outlook, Yahoo, iCloud, Yandex ve IMAP/SMTP destekleyen tüm sunucular
- **İçe aktarma sihirbazı**: hesap eklenince tüm klasörler ve iletiler indirilir, sonrasında kendiliğinden eşitlenir
- **Hesaplar görünümü**: her adresin altında sağlayıcıdaki klasörler ağaç şeklinde
- **Klasörler görünümü**: sağlayıcıdan bağımsız, iç içe kendi klasörleriniz; iletiler taşınabilir
- **Projeler görünümü**: kendi projeleriniz; iletiler sürükleyerek ya da "Projeye ekle" ile bağlanır (bir ileti birden çok projede olabilir).
  "Proje adaylarını tara" düğmesi bütün konu başlıklarından yinelenen proje adlarını aday olarak listeler (`app/projects.py`). AI kapalıyken sunucuda kurallarla; AI açıksa adları Claude seçer (yalnız konu başlıkları gönderilir).
- **Alışveriş görünümü**: sipariş onayı, fatura, makbuz, ödeme ya da lisans iletisi gönderen firmalar ve o iletiler; indirim / kampanya
  iletileri firma üretmez ve gösterilmez (`app/shopping.py`; sunucuda, kurallarla puanlanır). AI açıksa "Yapay zekâ ile doğrula" düğmesi
  firma listesini Claude'a doğrulatır (yalnız alan adı, gönderen adı ve firma başına en çok 5 konu başlığı gönderilir; `app/aijson.py`).
- **Çeviri**: ileti okuyucusunda ve dosya ön izlemesinde (metin, Office, PDF, görsel) "Çevir" düğmesi; Claude ile yapılır, yalnız çevrilen
  iletinin / dosyanın içeriği gönderilir, sonuç hesapta saklanır (`app/translate.py`).
- **Sağ tık ve klavye**: ileti, dosya, klasör, kişi, proje, aday ve etkinliklerde sağ tık menüsü; ileti listesinde kısayollar (Del sormadan
  çöpe taşır, ↑/↓, R/A/F, S, U; tam liste `?` ile). Silinen iletinin yerine sıradaki açılır.
- **Arşiv ön izlemesi**: zip, rar, 7z, tar ve benzeri eklerde solda klasör ağacı, ortada dosyalar, sağda seçilen dosyanın ön izlemesi. Dosyalar
  sunucuda bellekte açılır, diske yazılmaz (`app/preview.py`; rar / 7z için sistemdeki libarchive kullanılır).
- **HTML ekleri**: sayfa olarak gösterilir; yalıtılmış çerçevede açılır, betikler ve formlar çalışmaz, oturuma erişemez. "Kaynağı göster" düz metni verir.
- **Yazışmalar**: bir ileti ve ona yazılan yanıtlar listede tek satırdır; okuyucuda yazışmanın bütün iletileri sırayla görünür
  (`app/threads.py`; liste başlığındaki düğmeyle kapatılabilir, aramada kapalıdır).
- **Kişiler görünümü**: rehber, gruplar, birden çok adresi tek kişiye bağlama, iletileri kişiye göre görme
- **Dosyalar görünümü**: tüm ekler tek listede, kendi dosya klasörlerinize taşınabilir
- **Takvim**: gün / hafta / ay / yıl; iletiyi takvime koyma ve uyarı kurma
- **Takvim önerileri**: iletilerdeki randevu / toplantı, verilen söz ve ödeme / alacak tarihleri (ayrıca .ics davetleri) kendiliğinden takvime
  yerleşir; kurallarla sunucuda taranır, ileti dışarı gönderilmez (`app/agenda.py`). Öneriler kesik çizgilidir: düzenlenen onaylanır, silinen geri gelmez.
- **Chrome eklentisi** (`extension/chrome`): araç çubuğunda okunmamış ileti sayısı, tıklayınca Mail Masters; yalnız `/api/unread` okunur.
  Kullanıcı menüsünden indirilir (`scripts/build-extension.sh` paketler).
- **Harita**: iletinin gönderildiği IP'nin şehri, ileti içindeki harita bağlantıları / koordinatlar ve ekli fotoğrafların GPS konumu
  harita üzerinde; konumlar sunucuda çıkarılır (`app/geo.py`), IP yerel DB-IP City Lite dosyasından bulunur, dışarıya yalnız harita
  karosu isteği gider (`MM_MAP_TILES`). IP konumu şehir düzeyinde ve yaklaşıktır.
- **Arama**: iletiler, kişiler, dosyalar ve takvimde tek kutudan arama (Türkçe harf duyarsız)
- Okunmuş/okunmamış, yıldız, ekli ve tarih süzgeçleri; ileti yazma, yanıtlama, iletme, taslak, imza
- Koyu/açık tema, telefon düzeni
- **Her türe ön izleme**: görsel, PDF, ses, video, metin; Office belgeleri (docx, xlsx, pptx, odt…) sunucudaki LibreOffice ile PDF'e çevrilir
  (dosya dışarı gönderilmez; LibreOffice yoksa düz metin); STEP / IGES / BREP / STL / OBJ / PLY / glTF / 3MF modelleri three.js ile döndürülür;
  zip / tar arşivlerinin içeriği listelenir; tanınmayan dosyanın ilk baytları gösterilir (`app/preview.py`, `static/js/preview*.js`).
- **Paneller**: yan panel, ileti listesi ve dosya ön izlemesi sürüklenerek boyutlanır (çift tık: varsayılan), yan panel ve okuma paneli kapatılabilir.
  Klasörlerde, listelerde ve seçimlerde ileti sayısının yanında toplam boyut görünür.
- **Durum çubuğu**: sunucu yanıt süresi, eşitleme, depolama / kota, işlemci ve bellek; üzerine gelince son 10 dakikanın grafiği açılır
  (`app/status.py`, `static/js/statusbar.js`; yalnız oturum açmış kullanıcıya, makine adı / IP verilmez).
- **AI**: tüm iletiler hakkında düz dille soru sorulur; Claude iletilerde arar, okur ve kaynak göstererek yanıtlar (`app/ai.py`).
  Kullanıcı açmadan çalışmaz, yalnız okur, sohbetler diske yazılmaz. Anahtar: sunucuda `MM_ANTHROPIC_API_KEY` (herkes için)
  ya da her kullanıcının AI ayarlarından girdiği kendi Anthropic API anahtarı; model `MM_AI_MODEL` (varsayılan `claude-opus-5-5`).

## Mimari

- Python 3.12, FastAPI + uvicorn; arayüz derlemesiz ES modülleri (`static/`)
- Her kullanıcının verisi kendi SQLite dosyasında (`MM_DATA_DIR/users/<id>/mail.db`, FTS5 arama)
- Posta parolaları şifreli saklanır; ileti gövdeleri yalıtılmış çerçevede gösterilir, uzak görseller varsayılan olarak gösterilir (kullanıcı menüsünden engellenebilir)
- Silme işlemleri yalnız Mail Masters'ta geçerlidir; sağlayıcıdaki asıl iletilere dokunulmaz

## Geliştirme

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -t . -v
```

Yerelde denemek için (sahte posta sunucusu: `demo@ornek.test` / `demo`, IMAP 1143, SMTP 1025):

```bash
.venv/bin/python -m tests.fakemail &
MM_DEV_LOGIN=1 MM_ALLOW_PRIVATE_HOSTS=1 MM_COOKIE_SECURE=0 ./run-mailmasters.sh
```

## Yayın

`v1.2.3` biçiminde etiket gönderilince `release.yml` testleri çalıştırır, paketi oluşturur ve
mastertool.download'a yükler (depo secret'ı: `MAILMASTERS_RELEASE_KEY`). Sunucu yeni paketi görünce
`deploy/mailmasters/deploy.sh` ile kendiliğinden yayımlar; sağlık denetimi geçmezse önceki sürüme döner.
İlk kurulum (sunucuda tek komut): `deploy/mailmasters/bootstrap.sh`.
