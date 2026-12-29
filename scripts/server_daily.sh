#!/usr/bin/env bash
# AKQ 日频：增量取数 + 生成信号（Linux 服务器，配合 systemd timer）
# 用法：
#   export AKQ_PYTHON=/opt/akq/.venv/bin/python
#   ./scripts/server_daily.sh

set -uo pipefail

WORKDIR="${AKQ_WORKDIR:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$WORKDIR"

AKQ_PYTHON="${AKQ_PYTHON:-${WORKDIR}/.venv/bin/python}"
if [[ ! -x "$AKQ_PYTHON" ]]; then
  AKQ_PYTHON="$(command -v python3 || command -v python)"
fi

export AKQ_PYTHON
export PYTHONPATH="${WORKDIR}${PYTHONPATH:+:$PYTHONPATH}"

STRATEGY="${AKQ_DAILY_STRATEGY:-v6}"
DAYS="${AKQ_DAILY_DAYS:-30}"
DATE="${AKQ_DAILY_DATE:-$(date '+%Y%m%d')}"

LOG_DIR="${WORKDIR}/logs"
mkdir -p "$LOG_DIR" reports

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_DIR/daily.log"
}

log "=== AKQ daily start strategy=$STRATEGY days=$DAYS date=$DATE ==="

set +e
"$AKQ_PYTHON" -m jobs.daily \
  --strategy "$STRATEGY" \
  --days "$DAYS" \
  --date "$DATE" \
  2>&1 | tee -a "$LOG_DIR/daily.log"
EXIT_CODE=${PIPESTATUS[0]}
set -e

if [[ $EXIT_CODE -eq 0 ]]; then
  log "=== AKQ daily completed ==="
  exit 0
fi

log "=== AKQ daily failed exit=$EXIT_CODE ==="
exit "$EXIT_CODE"
