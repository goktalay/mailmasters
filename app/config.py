"""Mail Masters ayarları (ortam değişkenleri; PROD'da /opt/hepgo/mailmasters/.env systemd EnvironmentFile ile gelir)."""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE / 'static'
VERSION = (BASE / 'VERSION').read_text().strip() if (BASE / 'VERSION').exists() else '0.0.0'
DATA_DIR = Path(os.environ.get('MM_DATA_DIR', '/tmp/mailmasters-data'))

# Hesap servisi (mastertool.download): tarayıcı genel adrese gider, sunucu belirteci iç adresten doğrular
MT_URL = os.environ.get('MM_MT_URL', 'https://mastertool.download').rstrip('/')
MT_INTERNAL = os.environ.get('MM_MT_INTERNAL', 'http://127.0.0.1:8095').rstrip('/')
MT_APP = 'mm'

PUBLIC_ORIGIN = os.environ.get('MM_PUBLIC_ORIGIN', 'https://mailmasters.app').rstrip('/')
COOKIE_SECURE = os.environ.get('MM_COOKIE_SECURE', '1') == '1'
SESSION_DAYS = 30
COOKIE = 'mm_session'

# Yalnız geliştirme/test: Mastertool olmadan e-postayla oturum açma ve özel ağdaki posta sunucularına bağlanma
DEV_LOGIN = os.environ.get('MM_DEV_LOGIN', '0') == '1'
ALLOW_PRIVATE_HOSTS = os.environ.get('MM_ALLOW_PRIVATE_HOSTS', '0') == '1'

SYNC_INTERVAL_S = int(os.environ.get('MM_SYNC_INTERVAL_S', '300'))   # 0: arka plan eşitlemesi kapalı
QUOTA_MB = int(os.environ.get('MM_QUOTA_MB', '10240'))               # kullanıcı başına veritabanı sınırı
MAX_MESSAGE_BYTES = int(os.environ.get('MM_MAX_MESSAGE_MB', '0')) * 1024 * 1024   # 0: sınır yok, her boyutta ileti indirilir
OLD_MESSAGE_LIMIT = 50 * 1024 * 1024                                 # 0.5.0'a kadar geçerli sınır (atlanmışların yeniden alınması için)
MAX_SEND_BYTES = 25 * 1024 * 1024
MAX_BODY_CHARS = 2_000_000
NET_TIMEOUT_S = 30

# Harita: IP konum veritabanı (MMDB; deploy.sh DB-IP City Lite indirir) ve harita karolarının adresi
GEOIP_DB = Path(os.environ.get('MM_GEOIP_DB', str(DATA_DIR / 'geoip' / 'city.mmdb')))
TZ = os.environ.get('MM_TZ', 'Europe/Istanbul').strip()          # kullanıcının saat dilimi bilinmiyorsa (takvim önerileri)
MAP_TILES = os.environ.get('MM_MAP_TILES', 'https://tile.openstreetmap.org/{z}/{x}/{y}.png').strip()
MAP_ATTRIBUTION = os.environ.get('MM_MAP_ATTRIBUTION', '© OpenStreetMap katkıcıları').strip()

# AI (Claude): sunucu anahtarı yoksa her kullanıcı kendi Anthropic API anahtarını AI ayarlarından girer
AI_KEY = os.environ.get('MM_ANTHROPIC_API_KEY', '').strip()
AI_MODEL = os.environ.get('MM_AI_MODEL', 'claude-opus-5-5').strip()
