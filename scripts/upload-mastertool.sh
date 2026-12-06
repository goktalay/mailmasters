#!/usr/bin/env bash
# Mail Masters web paketini mastertool.download hesap servisine yükler.
# Kullanım: upload-mastertool.sh <sürüm> <mailmasters-<sürüm>.tar.gz>
# Anahtar MAILMASTERS_RELEASE_KEY ortam değişkeninden okunur (GitHub secret); tanımlı değilse uyarı verip çıkar.
#
# Tek istek (paket ≤ 90 MB — Cloudflare tek istekte 100 MB kabul eder):
#   POST /api/mm/web-releases   multipart: version, package (tar.gz), sha256   → {ok, version, sha256, size}
# Büyük paket (isteğe bağlı parçalı uç; sunucuda varsa):
#   POST /api/mm/web-releases/<sürüm>/part   multipart: file, part, parts, sha256 (son parçada doğrulanır)
# Hatalar: 409 exists (aynı sürüm), 422 invalid_version / not_gzip / version_mismatch / bad_sha256 / too_large, 403.
set -euo pipefail

VERSION="${1:?sürüm}"
PKG="${2:?paket}"
VERSION="${VERSION#v}"
[ -f "$PKG" ] || { echo "::error::Paket yok: $PKG"; exit 1; }

API="${MT_API:-https://mastertool.download}/api/mm/web-releases"
PART_BYTES="${MT_PART_BYTES:-90000000}"     # test için küçültülebilir

if [ -z "${MAILMASTERS_RELEASE_KEY:-}" ]; then
  echo "::warning::MAILMASTERS_RELEASE_KEY tanımlı değil; mastertool.download'a yükleme atlandı."
  exit 0
fi

SHA=$(sha256sum "$PKG" | awk '{print $1}')
SIZE=$(stat -c %s "$PKG")
echo "Paket: $PKG ($SIZE bayt), sürüm $VERSION, sha256 $SHA"

if [ "$SIZE" -le "$PART_BYTES" ]; then
  CODE=$(curl -sS -o response.json -w '%{http_code}' -X POST "$API" -H "X-Release-Key: $MAILMASTERS_RELEASE_KEY" \
    -F "version=$VERSION" -F "package=@$PKG;type=application/gzip;filename=mailmasters-$VERSION.tar.gz" -F "sha256=$SHA")
  echo "  HTTP $CODE $(cat response.json)" >&2
else
  # Parçalı: part 0..parts-1 sırayla; ara parça {ok, received}; son parça {ok, version, sha256, size}
  DIR=$(mktemp -d ./.mm-parts.XXXXXX); trap 'rm -rf "$DIR" response.json' EXIT
  split -b "$PART_BYTES" -d -a 3 "$PKG" "$DIR/part."
  PARTS=( "$DIR"/part.* ); TOTAL=${#PARTS[@]}; I=0; CODE=""
  for P in "${PARTS[@]}"; do
    CODE=$(curl -sS -o response.json -w '%{http_code}' -X POST "$API/$VERSION/part" -H "X-Release-Key: $MAILMASTERS_RELEASE_KEY" \
      -F "file=@$P;filename=mailmasters-$VERSION.tar.gz" -F "part=$I" -F "parts=$TOTAL" -F "sha256=$SHA")
    echo "  parça $((I + 1))/$TOTAL → HTTP $CODE $(cat response.json)" >&2
    case "$CODE" in 200|201) ;; *) break ;; esac
    I=$((I + 1))
  done
fi
rm -f response.json

case "$CODE" in
  200|201) echo "mastertool.download: Mail Masters $VERSION yüklendi; sunucu hepgo-mailmasters-deploy ile yayımlar." ;;
  409) echo "::notice::mastertool.download'da $VERSION zaten var (409); atlandı." ;;
  *) echo "::error::Yükleme başarısız (HTTP $CODE)."; exit 1 ;;
esac
