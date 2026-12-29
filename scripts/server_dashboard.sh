#!/usr/bin/env bash
set -euo pipefail
cd /opt/akq
export AKQ_PYTHON="${AKQ_PYTHON:-/opt/akq/.venv/bin/python}"
export PYTHONPATH=/opt/akq
export AKQ_WORKDIR=/opt/akq
mkdir -p logs
PORT="${AKQ_DASHBOARD_PORT:-8501}"
ADDR="${AKQ_DASHBOARD_ADDR:-127.0.0.1}"
# 经 nginx /akq/ 反代时需要 baseUrlPath；直连 127.0.0.1:8501/akq/ 同样可用
BASE_PATH="${AKQ_DASHBOARD_BASE_PATH:-akq}"
exec "$AKQ_PYTHON" -m streamlit run akq/dashboard/app.py \
  --server.port "$PORT" \
  --server.address "$ADDR" \
  --server.baseUrlPath "$BASE_PATH" \
  --server.headless true \
  --browser.gatherUsageStats false \
  --server.enableCORS false \
  --server.enableXsrfProtection true
