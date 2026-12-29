#!/usr/bin/env bash
# AKQ 盘中告警：限价/止损 + 急涨跌（配合 systemd timer，约每 15 分钟）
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
mkdir -p "$LOG_DIR" reports

echo "[$(date '+%Y-%m-%d %H:%M:%S')] intraday start" >> "$LOG_DIR/intraday.log"
set +e
"$AKQ_PYTHON" -m jobs.intraday_alerts >> "$LOG_DIR/intraday.log" 2>&1
EXIT_CODE=$?
set -e
echo "[$(date '+%Y-%m-%d %H:%M:%S')] intraday exit=$EXIT_CODE" >> "$LOG_DIR/intraday.log"
exit "$EXIT_CODE"
