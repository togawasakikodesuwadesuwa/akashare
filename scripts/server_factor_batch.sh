#!/usr/bin/env bash
# AKQ 因子批量预计算（Linux 服务器，可断点续跑）
# 用法：
#   export AKQ_PYTHON=/opt/akq/.venv/bin/python
#   ./scripts/server_factor_batch.sh

set -uo pipefail

WORKDIR="${AKQ_WORKDIR:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$WORKDIR"

AKQ_PYTHON="${AKQ_PYTHON:-${WORKDIR}/.venv/bin/python}"
if [[ ! -x "$AKQ_PYTHON" ]]; then
  AKQ_PYTHON="$(command -v python3 || command -v python)"
fi

export AKQ_PYTHON
export PYTHONPATH="${WORKDIR}${PYTHONPATH:+:$PYTHONPATH}"

START="${AKQ_START:-20210104}"
END="${AKQ_END:-20260707}"
BATCH_SIZE="${AKQ_FACTOR_BATCH_SIZE:-5}"
MAX_BATCHES="${AKQ_MAX_BATCHES:-9999}"
MIN_ROWS="${AKQ_FACTOR_MIN_ROWS:-4000}"

LOG_DIR="${WORKDIR}/logs"
mkdir -p "$LOG_DIR" reports

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_DIR/server_factors.log"
}

log "=== AKQ factor batch start ==="
log "range=$START~$END batch_size=$BATCH_SIZE max_batches=$MAX_BATCHES"

set +e
"$AKQ_PYTHON" -m jobs.run_factors_batch \
  --start "$START" \
  --end "$END" \
  --batch-size "$BATCH_SIZE" \
  --min-rows "$MIN_ROWS" \
  --loop \
  --max-batches "$MAX_BATCHES" \
  2>&1 | tee -a "$LOG_DIR/server_factors.log"
EXIT_CODE=${PIPESTATUS[0]}
set -e

if [[ $EXIT_CODE -eq 0 ]]; then
  log "=== factor batch completed ==="
  exit 0
fi

log "=== factor batch failed exit=$EXIT_CODE ==="
exit "$EXIT_CODE"
