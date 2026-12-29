#!/usr/bin/env bash
# 软考报名微信提醒（配合 systemd timer，每天 10:00）
set -uo pipefail

WORKDIR="${AKQ_WORKDIR:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$WORKDIR"

AKQ_PYTHON="${AKQ_PYTHON:-${WORKDIR}/.venv/bin/python}"
if [[ ! -x "$AKQ_PYTHON" ]]; then
  AKQ_PYTHON="$(command -v python3 || command -v python)"
fi

export AKQ_PYTHON
export PYTHONPATH="${WORKDIR}${PYTHONPATH:+:$PYTHONPATH}"

LOG_DIR="${WORKDIR}/logs"
mkdir -p "$LOG_DIR" reports data

echo "[$(date '+%Y-%m-%d %H:%M:%S')] ruankao start" >> "$LOG_DIR/ruankao.log"
set +e
"$AKQ_PYTHON" -m jobs.ruankao_reminder >> "$LOG_DIR/ruankao.log" 2>&1
EXIT_CODE=$?
set -e
echo "[$(date '+%Y-%m-%d %H:%M:%S')] ruankao exit=$EXIT_CODE" >> "$LOG_DIR/ruankao.log"
exit "$EXIT_CODE"
