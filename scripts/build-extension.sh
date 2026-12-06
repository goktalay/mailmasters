#!/usr/bin/env bash
# Chrome eklentisini paketler: extension/chrome → static/ext/mailmasters-chrome.zip (site kullanıcı menüsünden indirilir).
# Eklenti sürümü VERSION dosyasından alınır. Çıktı yinelenebilir olsun diye dosya zamanları sabitlenir.
set -euo pipefail
cd "$(dirname "$0")/.."
V=$(tr -d '[:space:]' < VERSION)
sed -i -E "s/^(  \"version\": )\"[^\"]*\"/\\1\"$V\"/" extension/chrome/manifest.json
mkdir -p static/ext
rm -f static/ext/mailmasters-chrome.zip
find extension/chrome -exec touch -d '2026-01-01 00:00:00 UTC' {} +
(cd extension/chrome && find . -type f | LC_ALL=C sort | zip -q -X -@ ../../static/ext/mailmasters-chrome.zip)
echo "static/ext/mailmasters-chrome.zip ($V)"
