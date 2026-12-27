#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Building frontend..."
cd "$ROOT/frontend"
npm run build

LOCAL_IP=$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1 || true)
if [ -z "${LOCAL_IP}" ]; then
  LOCAL_IP="localhost"
fi

LLM_HEALTH_URL="http://127.0.0.1:8081/health"
if curl -sf --max-time 2 "${LLM_HEALTH_URL}" >/dev/null 2>&1; then
  LLM_STATUS="ONLINE (${LLM_HEALTH_URL})"
else
  LLM_STATUS="OFFLINE / UNREACHABLE (${LLM_HEALTH_URL})"
fi

echo ""
echo "============================================================"
echo "  CampusBrain / WeAta Live Hackathon Server"
echo "------------------------------------------------------------"
echo "  Laptop URL         : http://localhost:8000"
echo "  Phone LAN URL      : http://${LOCAL_IP}:8000"
echo "  Printable QR Sheet : http://${LOCAL_IP}:8000/api/qr-sheet"
echo "  Swagger Docs       : http://localhost:8000/docs"
echo "  Local LLM (Qwen4)  : ${LLM_STATUS}"
echo "============================================================"
echo ""

cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/uvicorn" main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips="*"
