#!/usr/bin/env bash
# Cron-friendly media offload check (run on VPS).
# Usage:
#   OPS_TOKEN=... APP_URL=http://127.0.0.1:8000 ./scripts/check_media_status.sh
# Exit 0 = ok, 1 = warning, 2 = critical / unreachable

set -euo pipefail
APP_URL="${APP_URL:-http://127.0.0.1:8000}"
OPS_TOKEN="${OPS_TOKEN:?set OPS_TOKEN}"

json=$(curl -fsS -H "X-Ops-Token: ${OPS_TOKEN}" "${APP_URL}/api/ops/media-status") || {
  echo "CRITICAL: cannot reach ${APP_URL}/api/ops/media-status"
  exit 2
}

status=$(echo "$json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status','unknown'))")
echo "$json" | python3 -m json.tool

case "$status" in
  ok) exit 0 ;;
  warning) exit 1 ;;
  *) exit 2 ;;
esac
