#!/usr/bin/env bash
# Mail Masters — canlı sunucuda TEK KOMUTLA ilk yayın (root). Yeniden çalıştırmak güvenlidir.
#   curl -fsSL https://raw.githubusercontent.com/goktalay/mailmasters/main/deploy/mailmasters/bootstrap.sh | sudo bash
#
# Adımlar (her biri öncesinde yedek alır, başarısız olursa geri döner ve durur):
#   1) Hesap servisi (mastertool.download) Mail Masters kaydını tanımıyorsa goktalay/hepgo main'den günceller
#      (yalnız sshm/ ve static/ eklenir/güncellenir; hiçbir dosya silinmez, veri ve .env'e dokunulmaz).
#   2) Yayın anahtarı (.env → MAILMASTERS_RELEASE_KEY) yoksa üretir.
#   3) goktalay/mailmasters main'den paketi oluşturup hesap servisine yükler.
#   4) Servisi ve otomatik yayın izleyicisini kurar (install.sh), sağlık denetimi yapar.
#   5) Cloudflare tüneline mailmasters.app kaydını ekler (config doğrulanamazsa eski haline döner).
set -euo pipefail

SSHM="${SSHM_DIR:-/opt/hepgo/sshmaster}"
SSHM_SERVICE="${SSHM_SERVICE:-hepgo-sshmasters}"
SSHM_URL="${SSHM_URL:-http://127.0.0.1:8095}"
HEPGO_REF="${HEPGO_REF:-main}"
MM_REF="${MM_REF:-main}"
SITE=mailmasters.app
WORK=$(mktemp -d /tmp/mm-bootstrap.XXXXXX)
trap 'rm -rf "$WORK"' EXIT

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nHATA: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "root olarak çalıştırın (sudo bash)"
for c in curl tar rsync sha256sum systemctl python3; do command -v "$c" >/dev/null || die "$c kurulu değil"; done
[ -d "$SSHM/sshm" ] && [ -d "$SSHM/static" ] || die "hesap servisi $SSHM altında bulunamadı (SSHM_DIR ile belirtin)"
ENV_FILE="$SSHM/.env"
[ -f "$ENV_FILE" ] || die "$ENV_FILE yok"
DATA=$(grep -E '^SSHM_DATA_DIR=' "$ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '"'"'" || true)
DATA="${DATA:-$SSHM/data}"
REL="$DATA/releases/mm"
[ "$REL" = /opt/hepgo/sshmaster/data/releases/mm ] || die "sürüm klasörü beklenen yerde değil ($REL); systemd birimlerindeki yol elle uyarlanmalı"

api() { curl -sS -m 30 -H 'Host: mastertool.download' "$@"; }
bekle() {   # hesap servisi yanıt verene kadar (en çok 40 sn)
  local i; for i in $(seq 1 40); do
    [ "$(api -o /dev/null -w '%{http_code}' "$SSHM_URL/api/sm/releases/latest" 2>/dev/null || true)" != 000 ] && return 0; sleep 1
  done; return 1
}
taniyor_mu() { [ "$(api -o /dev/null -w '%{http_code}' "$SSHM_URL/api/mm/me" 2>/dev/null || true)" = 401 ]; }

# ---- 1) hesap servisi ----------------------------------------------------------------
bekle || die "hesap servisi $SSHM_URL adresinde yanıt vermiyor; önce onu çalışır hale getirin"
if taniyor_mu; then
  say "1/5 Hesap servisi Mail Masters'ı zaten tanıyor"
else
  say "1/5 Hesap servisi güncelleniyor (goktalay/hepgo@$HEPGO_REF)"
  curl -fsSL "https://codeload.github.com/goktalay/hepgo/tar.gz/$HEPGO_REF" -o "$WORK/hepgo.tgz"
  mkdir "$WORK/hepgo" && tar -xzf "$WORK/hepgo.tgz" -C "$WORK/hepgo" --strip-components=1 --wildcards '*/central/sshmaster_server/sshm/*' '*/central/sshmaster_server/static/*'
  SRC="$WORK/hepgo/central/sshmaster_server"
  grep -q "'mm':" "$SRC/sshm/main.py" || die "indirilen hepgo sürümünde Mail Masters kaydı yok"
  YEDEK="/opt/hepgo/deploy-backups/sshmaster-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$YEDEK" && rsync -a --exclude=__pycache__ "$SSHM/sshm" "$YEDEK/" && rsync -a --exclude='mt/oyunlar' "$SSHM/static" "$YEDEK/"
  echo "    yedek: $YEDEK"
  SAHIP=$(stat -c '%U:%G' "$SSHM/sshm")
  rsync -rlc --exclude=__pycache__ "$SRC/sshm" "$SRC/static" "$SSHM/"
  chown -R "$SAHIP" "$SSHM/sshm" "$SSHM/static"
  systemctl restart "$SSHM_SERVICE"
  if bekle && taniyor_mu; then
    echo "    hesap servisi güncellendi"
  else
    echo "    yeni sürüm ayağa kalkmadı; yedeğe dönülüyor" >&2
    rsync -a "$YEDEK/sshm" "$YEDEK/static" "$SSHM/" && chown -R "$SAHIP" "$SSHM/sshm" "$SSHM/static"
    systemctl restart "$SSHM_SERVICE"; bekle || true
    die "hesap servisi güncellenemedi; eski sürüm geri yüklendi (journalctl -u $SSHM_SERVICE -n 50)"
  fi
fi

# ---- 2) yayın anahtarı ------------------------------------------------------------------
if grep -qE '^MAILMASTERS_RELEASE_KEY=.+' "$ENV_FILE"; then
  say "2/5 Yayın anahtarı zaten tanımlı"
else
  say "2/5 Yayın anahtarı üretiliyor"
  cp -p "$ENV_FILE" "$ENV_FILE.mm-yedek"
  [ -z "$(tail -c1 "$ENV_FILE")" ] || echo >> "$ENV_FILE"
  echo "MAILMASTERS_RELEASE_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> "$ENV_FILE"
  systemctl restart "$SSHM_SERVICE"; bekle || die "hesap servisi anahtar eklendikten sonra yanıt vermiyor ($ENV_FILE.mm-yedek eski hali)"
fi
KEY=$(grep -E '^MAILMASTERS_RELEASE_KEY=' "$ENV_FILE" | tail -1 | cut -d= -f2- | tr -d '"'"'")

# ---- 3) paket ---------------------------------------------------------------------------
say "3/5 Paket hazırlanıyor (goktalay/mailmasters@$MM_REF)"
curl -fsSL "https://codeload.github.com/goktalay/mailmasters/tar.gz/$MM_REF" -o "$WORK/mm.tgz"
mkdir "$WORK/mm" && tar -xzf "$WORK/mm.tgz" -C "$WORK/mm" --strip-components=1
V=$(tr -d '[:space:]' < "$WORK/mm/VERSION")
[[ "$V" =~ ^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$ ]] || die "VERSION geçersiz: $V"
PKG="$WORK/mailmasters-$V.tar.gz"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='UTC 2020-01-01' --exclude='./.github' --exclude='./scripts' --exclude='./tests' \
    --exclude='./.gitignore' -czf "$PKG" -C "$WORK/mm" .
SHA=$(sha256sum "$PKG" | awk '{print $1}')
if [ -f "$REL/$V/mailmasters-$V.tar.gz" ]; then
  echo "    $V sunucuda zaten var"
else
  CODE=$(api -o "$WORK/yanit.json" -w '%{http_code}' -X POST "$SSHM_URL/api/mm/web-releases" -H "X-Release-Key: $KEY" \
    -F "version=$V" -F "package=@$PKG;type=application/gzip;filename=mailmasters-$V.tar.gz" -F "sha256=$SHA")
  case "$CODE" in 200|201|409) echo "    yüklendi: $V (HTTP $CODE)";; *) die "paket yüklenemedi (HTTP $CODE): $(cat "$WORK/yanit.json")";; esac
fi
[ -f "$REL/latest" ] || die "$REL/latest oluşmadı"

# ---- 4) kurulum ---------------------------------------------------------------------------
say "4/5 Mail Masters kuruluyor"
bash "$WORK/mm/deploy/mailmasters/install.sh" >/dev/null || die "kurulum başarısız (bkz. /var/log/hepgo-mailmasters-deploy.log)"
curl -fsS -m 5 --unix-socket /run/hepgo/mailmasters.sock http://x/api/meta >/dev/null || die "Mail Masters servisi yanıt vermiyor (journalctl -u hepgo-mailmasters -n 50)"
echo "    hepgo-mailmasters çalışıyor: sürüm $(cat /opt/hepgo/mailmasters/VERSION)"

# ---- 5) Cloudflare tüneli -----------------------------------------------------------------
say "5/5 Cloudflare tüneli"
CF=""
for f in /etc/cloudflared/config.yml /etc/cloudflared/config.yaml /root/.cloudflared/config.yml /home/*/.cloudflared/config.yml; do [ -f "$f" ] && { CF="$f"; break; }; done
TUNEL_TAMAM=0
if [ -z "$CF" ]; then
  echo "    cloudflared config.yml bulunamadı (tünel panelden yönetiliyor olabilir)."
elif grep -q "hostname: $SITE" "$CF"; then
  echo "    $SITE tünelde zaten tanımlı ($CF)"; TUNEL_TAMAM=1
elif ! grep -qE '^\s*-\s*service:\s*http_status:404' "$CF"; then
  echo "    $CF beklenen biçimde değil; elle eklenmeli."
else
  cp -p "$CF" "$CF.mm-yedek"
  python3 - "$CF" "$SITE" <<'PY'
import re, sys
yol, site = sys.argv[1], sys.argv[2]
satirlar = open(yol, encoding='utf-8').read().split('\n')
i = max(n for n, s in enumerate(satirlar) if re.match(r'^\s*-\s*service:\s*http_status:404', s))
g = re.match(r'^(\s*)-', satirlar[i]).group(1)
ek = [f'{g}- hostname: {site}', f'{g}  service: unix:/run/hepgo/mailmasters.sock',
      f'{g}- hostname: www.{site}', f'{g}  service: unix:/run/hepgo/mailmasters.sock']
open(yol, 'w', encoding='utf-8').write('\n'.join(satirlar[:i] + ek + satirlar[i:]))
PY
  if cloudflared tunnel --config "$CF" ingress validate >/dev/null 2>&1 && systemctl restart cloudflared && sleep 3 && systemctl is-active -q cloudflared; then
    echo "    $SITE tünele eklendi ($CF; yedek $CF.mm-yedek)"; TUNEL_TAMAM=1
  else
    cp -p "$CF.mm-yedek" "$CF"; systemctl restart cloudflared || true
    echo "    tünel ayarı doğrulanamadı; eski haline döndürüldü. Elle eklenmeli."
  fi
fi
DNS_TAMAM=0
if [ "$TUNEL_TAMAM" = 1 ]; then
  TUNEL=$(grep -E '^\s*tunnel:' "$CF" | head -1 | awk '{print $2}' | tr -d '"'"'" || true)
  if [ -n "$TUNEL" ] && cloudflared tunnel route dns "$TUNEL" "$SITE" >/dev/null 2>&1; then
    cloudflared tunnel route dns "$TUNEL" "www.$SITE" >/dev/null 2>&1 || true
    echo "    DNS kayıtları oluşturuldu"; DNS_TAMAM=1
  fi
fi

say "TAMAM — Mail Masters $V sunucuda çalışıyor."
[ "$TUNEL_TAMAM" = 1 ] || echo "KALAN: cloudflared ingress'e /opt/hepgo/mailmasters/deploy/mailmasters/cloudflared-ingress.yml içeriğini ekleyin."
[ "$DNS_TAMAM" = 1 ] || echo "KALAN: Cloudflare panelinde $SITE için CNAME @ ve www → <tünel-id>.cfargotunnel.com (Proxied) ekleyin (zaten varsa gerekmez)."
echo "Sonraki sürümlerin kendiliğinden yayımlanması için GitHub'da goktalay/mailmasters › Settings › Secrets › Actions altına"
echo "MAILMASTERS_RELEASE_KEY adıyla şu değeri ekleyin:  $KEY"
