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

# Only says whether a key is set. Never print the key itself.
if [ -n "${OPENROUTER_API_KEY:-}" ]; then
  LLM_STATUS="OpenRouter key set"
else
  LLM_STATUS="OFF, OPENROUTER_API_KEY is not set (see README.md)"
fi

echo ""
echo "============================================================"
echo "  CampusBrain / WeAta Live Hackathon Server"
echo "------------------------------------------------------------"
echo "  Laptop URL         : http://localhost:8000"
echo "  Phone LAN URL      : http://${LOCAL_IP}:8000"
echo "  Printable QR Sheet : http://${LOCAL_IP}:8000/api/qr-sheet"
echo "  Swagger Docs       : http://localhost:8000/docs"
echo "  AI                 : ${LLM_STATUS}"
echo "============================================================"
echo ""

cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/uvicorn" main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips="*"
