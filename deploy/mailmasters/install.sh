#!/usr/bin/env bash
# Mail Masters ilk kurulum (root, tek sefer). Paket mastertool.download'a yüklendikten sonra sunucuda çalıştırılır:
#   V=$(cat /opt/hepgo/sshmaster/data/releases/mm/latest); rm -rf /tmp/mm-kur; mkdir /tmp/mm-kur
#   tar -xzf /opt/hepgo/sshmaster/data/releases/mm/$V/mailmasters-$V.tar.gz -C /tmp/mm-kur && bash /tmp/mm-kur/deploy/mailmasters/install.sh
# Yaptıkları: veri klasörü, systemd birimleri (servis + otomatik yayın izleyicisi), ilk yayın. Sonraki sürümler kendiliğinden kurulur.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştırın"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA=/opt/hepgo/mailmasters-data
install -d -o hepgo -g hepgo -m 750 "$DATA"
cp "$HERE"/hepgo-mailmasters.service "$HERE"/hepgo-mailmasters-deploy.service "$HERE"/hepgo-mailmasters-deploy.path /etc/systemd/system/
systemctl daemon-reload
systemctl enable hepgo-mailmasters.service
systemctl enable --now hepgo-mailmasters-deploy.path
bash "$HERE/deploy.sh"
echo
echo "Kurulum tamam. Kalan tek adım: cloudflared config.yml 'ingress' listesine $HERE/cloudflared-ingress.yml içeriğini ekleyip"
echo "'systemctl restart cloudflared' çalıştırmak ve Cloudflare'de mailmasters.app CNAME kaydını tünele yönlendirmek."
