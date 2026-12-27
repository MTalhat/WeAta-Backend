#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Building frontend..."
cd "$ROOT/frontend"
npm run build

echo "Starting CampusBrain on http://0.0.0.0:8000 (local Qwen4 expected at http://127.0.0.1:8081/v1)"
LOCAL_IP=$(ip -4 -o addr show scope global | awk '{print $4}' | cut -d/ -f1 | head -n1 || echo "localhost")
echo "  Laptop: http://localhost:8000"
echo "  Phones (same Wi-Fi): http://${LOCAL_IP}:8000"

cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/uvicorn" main:app --host 0.0.0.0 --port 8000
