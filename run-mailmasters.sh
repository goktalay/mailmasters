#!/usr/bin/env bash
# Mail Masters sunucusu (app.main:app). MM_UDS tanımlıysa Unix soketi (yalnız cloudflared tüneli erişir); yoksa http://0.0.0.0:${MM_PORT:-8650}.
# Ortam (.env ya da systemd): MM_DATA_DIR, MM_MT_URL, MM_MT_INTERNAL, MM_PUBLIC_ORIGIN, MM_SECRET_KEY (yoksa DATA_DIR/secret.key üretilir).
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/uvicorn ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }   # PROD: deploy.sh kurar
if [ -n "${MM_UDS:-}" ]; then
  mkdir -p "$(dirname "$MM_UDS")"
  rm -f "$MM_UDS"
  exec .venv/bin/uvicorn app.main:app --uds "$MM_UDS" --proxy-headers --forwarded-allow-ips '*' --no-server-header --timeout-graceful-shutdown 5
fi
exec .venv/bin/uvicorn app.main:app --host "${MM_HOST:-0.0.0.0}" --port "${MM_PORT:-8650}" --no-server-header --timeout-graceful-shutdown 5
