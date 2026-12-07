#!/usr/bin/env bash
# Mail Masters sunucu yayını (root). hepgo-mailmasters-deploy.service tarafından çağrılır; elle de çalıştırılabilir.
# Kullanım: deploy.sh <mailmasters-<v>.tar.gz>        (ya da argümansız: $RELEASES/latest işaretçisindeki sürüm)
#
# Akış: sha256 doğrula → /opt/hepgo/mailmasters.new'e aç (yol gezinme reddi) → .venv yoksa oluştur / requirements değiştiyse pip
#       → mevcut kurulumu mailmasters.prev'e yedekle → rsync -a --delete --exclude .venv → chown root:root → .env korunur
#       → systemctl restart hepgo-mailmasters → sağlık (unix soket /api/meta 200) → başarısızsa mailmasters.prev'e geri dön.
# Günlük: /var/log/hepgo-mailmasters-deploy.log. Aynı sürüm zaten kuruluysa (VERSION eşit) çıkar.
set -euo pipefail

RELEASES="${MM_RELEASES:-/opt/hepgo/sshmaster/data/releases/mm}"
APP="${MM_APP:-/opt/hepgo/mailmasters}"
NEW="$APP.new"; PREV="$APP.prev"
ENV_FILE="${MM_ENV:-/opt/hepgo/mailmasters/.env}"
SOCK="${MM_UDS:-/run/hepgo/mailmasters.sock}"
SERVICE="${MM_SERVICE:-hepgo-mailmasters}"
LOG="${MM_DEPLOY_LOG:-/var/log/hepgo-mailmasters-deploy.log}"
PY="${MM_PYTHON:-python3}"
MAX_BYTES=$((95 * 1024 * 1024))

log() { printf '%s [%s] %s\n' "$(date -Is)" "$$" "$*" | tee -a "$LOG" >&2; }
die() { log "HATA: $*"; exit 1; }
[ "$(id -u)" = 0 ] || die "root olarak çalıştırılmalı"
touch "$LOG"

# ---- paket seçimi -------------------------------------------------------------
TAR="${1:-}"
if [ -z "$TAR" ]; then
  [ -f "$RELEASES/latest" ] || die "$RELEASES/latest yok"
  V=$(tr -d '[:space:]' < "$RELEASES/latest")
  [[ "$V" =~ ^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}([.-][0-9A-Za-z.-]{1,20})?$ ]] || die "latest içeriği geçersiz sürüm: '$V'"
  TAR="$RELEASES/$V/mailmasters-$V.tar.gz"
fi
[ -f "$TAR" ] || die "paket yok: $TAR"
case "$(realpath "$TAR")" in "$RELEASES"/*) ;; *) [ -n "${1:-}" ] || die "paket $RELEASES dışında";; esac
V=$(basename "$TAR" .tar.gz); V="${V#mailmasters-}"
[ "$(stat -c %s "$TAR")" -le "$MAX_BYTES" ] || die "paket 95 MB'den büyük"

# ---- sha256 ------------------------------------------------------------------
SHA_FILE="$TAR.sha256"
[ -f "$SHA_FILE" ] || SHA_FILE="$(dirname "$TAR")/sha256"
[ -f "$SHA_FILE" ] || die "sha256 dosyası yok ($TAR.sha256)"
BEKLENEN=$(awk '{print $1}' "$SHA_FILE" | head -1 | tr 'A-F' 'a-f')
GERCEK=$(sha256sum "$TAR" | awk '{print $1}')
[ "$BEKLENEN" = "$GERCEK" ] || die "sha256 uyuşmuyor: beklenen $BEKLENEN, paket $GERCEK"

if [ -f "$APP/VERSION" ] && [ "$(tr -d '[:space:]' < "$APP/VERSION")" = "$V" ]; then
  log "$V zaten kurulu; işlem yok"; exit 0
fi
log "yayın başlıyor: $V ($TAR)"

# ---- aç (güvenli) --------------------------------------------------------------
rm -rf "$NEW"; mkdir -p "$NEW"
# gzip imzası + tehlikeli yollar (mutlak, .., sembolik/sert bağ) reddi; tar'ın kendi korumaları da açık
[ "$(head -c 2 "$TAR" | od -An -tx1 | tr -d ' ')" = "1f8b" ] || die "gzip imzası yok"
if tar -tzf "$TAR" | grep -Eq '(^/|(^|/)\.\.(/|$))'; then die "pakette mutlak ya da .. içeren yol var"; fi
if tar -tvzf "$TAR" | grep -Eq '^[lh]'; then die "pakette sembolik/sert bağ var"; fi
tar -xzf "$TAR" -C "$NEW" --no-same-owner --no-same-permissions --no-overwrite-dir
# tek kök klasör (mailmasters-<v>/) ise içeri in
if [ "$(find "$NEW" -mindepth 1 -maxdepth 1 | wc -l)" = 1 ] && [ -d "$NEW"/* ]; then
  mv "$NEW"/*/ "$NEW.inner" && rm -rf "$NEW" && mv "$NEW.inner" "$NEW"
fi
[ -f "$NEW/VERSION" ] || die "pakette VERSION yok"
[ "$(tr -d '[:space:]' < "$NEW/VERSION")" = "$V" ] || die "VERSION ($(cat "$NEW/VERSION")) dosya adıyla ($V) uyuşmuyor"
[ -f "$NEW/requirements.txt" ] && [ -f "$NEW/run-mailmasters.sh" ] || die "pakette requirements.txt / run-mailmasters.sh yok"

# ---- sanal ortam ---------------------------------------------------------------
mkdir -p "$APP"
if [ ! -x "$APP/.venv/bin/python" ]; then
  log ".venv oluşturuluyor"
  "$PY" -m venv "$APP/.venv"
  "$APP/.venv/bin/pip" install -q --upgrade pip >>"$LOG" 2>&1
fi
REQ_HASH=$(sha256sum "$NEW/requirements.txt" | awk '{print $1}')
if [ ! -f "$APP/.venv/.requirements.sha256" ] || [ "$(cat "$APP/.venv/.requirements.sha256")" != "$REQ_HASH" ]; then
  log "pip install -r requirements.txt"
  "$APP/.venv/bin/pip" install -q -r "$NEW/requirements.txt" >>"$LOG" 2>&1 || die "pip install başarısız (bkz. $LOG)"
  echo "$REQ_HASH" > "$APP/.venv/.requirements.sha256"
fi

# ---- yedek + senkron -------------------------------------------------------------
ONCEKI_V=$(cat "$APP/VERSION" 2>/dev/null | tr -d '[:space:]' || true)
if [ -f "$APP/VERSION" ]; then
  rm -rf "$PREV"; mkdir -p "$PREV"
  rsync -ac --delete --exclude .venv --exclude .env "$APP/" "$PREV/"
fi
rsync -ac --delete --exclude .venv --exclude .env "$NEW/" "$APP/"   # -c: paket mtime sabit (2020), boyut aynıysa rsync atlardı
chown -R root:root "$APP"
chmod -R u+rwX,go+rX,go-w "$APP"; chmod 755 "$APP/run-mailmasters.sh" "$APP/deploy/mailmasters/deploy.sh" 2>/dev/null || true
[ -f "$ENV_FILE" ] && chown root:hepgo "$ENV_FILE" && chmod 640 "$ENV_FILE"
rm -rf "$NEW"

# ---- belge dönüştürücü (Office ön izlemesi) -----------------------------------------------
# docx / xlsx / pptx ekleri sunucuda PDF'e çevrilir (dosya dışarı gönderilmez). LibreOffice yoksa bir kez kurulmaya çalışılır;
# kurulamazsa yayın bozulmaz, bu dosyalar düz metin olarak ön izlenir. Atlamak için: MM_SKIP_OFFICE=1
office_kur() {
  [ "${MM_SKIP_OFFICE:-0}" = 1 ] && return 0
  command -v soffice >/dev/null 2>&1 || command -v libreoffice >/dev/null 2>&1 && return 0
  command -v apt-get >/dev/null 2>&1 || { log "LibreOffice yok ve apt-get bulunamadı; Office ön izlemesi düz metinle çalışacak"; return 0; }
  log "LibreOffice kuruluyor (Office ön izlemesi; birkaç dakika sürebilir)"
  export DEBIAN_FRONTEND=noninteractive
  timeout 300 apt-get update -q >>"$LOG" 2>&1 || true
  timeout 1200 apt-get install -y -q --no-install-recommends libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui fonts-dejavu fonts-liberation >>"$LOG" 2>&1 \
    || timeout 1200 apt-get install -y -q --no-install-recommends libreoffice-writer libreoffice-calc libreoffice-impress fonts-dejavu fonts-liberation >>"$LOG" 2>&1 \
    || { log "UYARI: LibreOffice kurulamadı (bkz. $LOG); Office ön izlemesi düz metinle çalışacak"; return 0; }
  log "LibreOffice kuruldu"
}

# ---- libarchive (RAR / 7z / CAB / ISO ön izlemesi) ---------------------------------------------
# Çoğu sistemde zaten kuruludur; yoksa kurulmaya çalışılır. Kurulamazsa yalnız zip ve tar arşivleri ön izlenir.
arsiv_kur() {
  ldconfig -p 2>/dev/null | grep -q 'libarchive\.so' && return 0
  command -v apt-get >/dev/null 2>&1 || { log "libarchive yok; RAR / 7z ön izlemesi kapalı"; return 0; }
  export DEBIAN_FRONTEND=noninteractive
  timeout 300 apt-get install -y -q --no-install-recommends libarchive13t64 >>"$LOG" 2>&1 || timeout 300 apt-get install -y -q --no-install-recommends libarchive13 >>"$LOG" 2>&1 \
    || { log "UYARI: libarchive kurulamadı (bkz. $LOG); RAR / 7z ön izlemesi kapalı"; return 0; }
  systemctl restart "$SERVICE" || true      # kitaplık süreç açılırken yüklenir
  log "libarchive kuruldu (RAR / 7z ön izlemesi)"
}

# ---- IP konum veritabanı (Harita görünümü) ---------------------------------------------------
# İletinin gönderildiği IP'nin şehri sunucuda, yerel dosyadan bulunur (IP dışarı sorulmaz). DB-IP City Lite (CC BY 4.0) ayda bir
# yenilenir; indirilemezse yayın bozulmaz, haritada yalnız ileti ve fotoğraf konumları görünür. Atlamak için: MM_SKIP_GEOIP=1
geoip_kur() {
  [ "${MM_SKIP_GEOIP:-0}" = 1 ] && return 0
  local data hedef tmp ay url
  data=$(grep -E '^MM_DATA_DIR=' "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'"'" || true)
  data="${data:-${MM_DATA_DIR:-/opt/hepgo/mailmasters-data}}"
  hedef="${MM_GEOIP_DB:-$data/geoip/city.mmdb}"
  if [ -s "$hedef" ] && [ -z "$(find "$hedef" -mtime +40 2>/dev/null)" ]; then return 0; fi
  mkdir -p "$(dirname "$hedef")"; tmp="$hedef.new"
  for ay in "$(date +%Y-%m)" "$(date -d "$(date +%Y-%m-15) -1 month" +%Y-%m)"; do
    url="https://download.db-ip.com/free/dbip-city-lite-$ay.mmdb.gz"
    if curl -fsSL --max-time 600 "$url" 2>>"$LOG" | gunzip -c > "$tmp" 2>>"$LOG" \
       && [ "$(stat -c %s "$tmp")" -gt 10000000 ] && grep -qa 'MaxMind.com' "$tmp"; then
      chmod 644 "$tmp"; mv -f "$tmp" "$hedef"; chmod 755 "$(dirname "$hedef")"
      log "IP konum veritabanı kuruldu ($ay, $(du -h "$hedef" | cut -f1))"; return 0
    fi
    rm -f "$tmp"
  done
  log "UYARI: IP konum veritabanı indirilemedi (bkz. $LOG); haritada gönderim konumu gösterilmeyecek"
}

# ---- yeniden başlat + sağlık --------------------------------------------------------
saglik() {
  local i
  for i in $(seq 1 30); do
    sleep 1
    if curl -fsS --max-time 3 --unix-socket "$SOCK" http://x/api/meta >/dev/null 2>&1; then return 0; fi
  done
  return 1
}
systemctl restart "$SERVICE" || true
if saglik; then
  log "TAMAM: $V yayında (önceki: ${ONCEKI_V:-yok})"
  arsiv_kur || true
  geoip_kur || true
  office_kur || true
  exit 0
fi

# ---- geri dönüş ----------------------------------------------------------------------
log "sağlık denetimi başarısız; journal:"; journalctl -u "$SERVICE" -n 30 --no-pager >>"$LOG" 2>&1 || true
if [ -d "$PREV" ] && [ -f "$PREV/VERSION" ]; then
  rsync -ac --delete --exclude .venv --exclude .env "$PREV/" "$APP/"
  chown -R root:root "$APP"
  systemctl restart "$SERVICE" || true
  if saglik; then log "GERİ DÖNÜLDÜ: $ONCEKI_V tekrar yayında ($V başarısız)"; else log "GERİ DÖNÜŞ DE BAŞARISIZ: servis ayakta değil, elle müdahale gerekir"; fi
else
  log "önceki sürüm yok; $V başarısız durumda bırakıldı"
fi
exit 1
