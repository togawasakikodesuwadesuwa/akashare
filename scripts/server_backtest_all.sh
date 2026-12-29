#!/usr/bin/env bash
# AKQ 全策略长跑回测（Linux 服务器，可断点续跑）
# 用法：
#   export AKQ_PYTHON=/opt/akq/.venv/bin/python
#   ./scripts/server_backtest_all.sh
# 环境变量见 deploy/akq-backtest.service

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
STRATEGIES="${AKQ_STRATEGIES:-v1,v2,v4,v5,v6}"
INIT_CASH="${AKQ_INIT_CASH:-500000}"
SIGNAL_STEP="${AKQ_SIGNAL_STEP:-5}"
SIGNAL_BATCH_SIZE="${AKQ_SIGNAL_BATCH_SIZE:-20}"
MAX_BATCHES="${AKQ_MAX_BATCHES:-9999}"
PAUSE_SEC="${AKQ_PAUSE_SEC:-2}"
FORCE_REGEN="${AKQ_FORCE_REGEN:-0}"

LOG_DIR="${WORKDIR}/logs"
mkdir -p "$LOG_DIR" reports

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_DIR/server_backtest.log"
}

write_status() {
  local phase="$1"
  local current_strategy="${2:-}"
  local note="${3:-}"
  AKQ_START="$START" AKQ_END="$END" AKQ_STRATEGIES="$STRATEGIES" \
  AKQ_INIT_CASH="$INIT_CASH" AKQ_PHASE="$phase" AKQ_CURRENT_STRATEGY="$current_strategy" \
  AKQ_NOTE="$note" "$AKQ_PYTHON" - <<'PY'
import json
import os
from datetime import datetime
from pathlib import Path

payload = {
    "phase": os.environ.get("AKQ_PHASE", ""),
    "current_strategy": os.environ.get("AKQ_CURRENT_STRATEGY", ""),
    "note": os.environ.get("AKQ_NOTE", ""),
    "start": os.environ["AKQ_START"],
    "end": os.environ["AKQ_END"],
    "strategies": os.environ["AKQ_STRATEGIES"],
    "init_cash": float(os.environ["AKQ_INIT_CASH"]),
    "updated_at": datetime.now().isoformat(timespec="seconds"),
}
Path("reports/server_run_status.json").write_text(
    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
)
PY
}

log "=== AKQ server backtest start ==="
log "WORKDIR=$WORKDIR python=$AKQ_PYTHON"
log "range=$START~$END strategies=$STRATEGIES init_cash=$INIT_CASH force_regen=$FORCE_REGEN"

write_status "starting" "" "server_backtest_all.sh launched"

IFS=',' read -ra STRAT_ARR <<< "$STRATEGIES"
FAIL=0

for sid in "${STRAT_ARR[@]}"; do
  sid="$(echo "$sid" | xargs)"
  [[ -z "$sid" ]] && continue

  log "--- Phase A: signals strategy=$sid ---"
  write_status "signals" "$sid" "generating sig_targets"

  if [[ "$FORCE_REGEN" == "1" || "$FORCE_REGEN" == "true" ]]; then
    "$AKQ_PYTHON" -c "
from akq.backtest.signal_batch import purge_strategy_signals
purge_strategy_signals('${sid}', '${START}', '${END}')
" 2>&1 | tee -a "$LOG_DIR/server_backtest.log" || true
  fi

  set +e
  "$AKQ_PYTHON" -c "
from akq.backtest.signal_batch import run_signal_batches_until_done
cash = float(${INIT_CASH})
run_signal_batches_until_done(
    start='${START}',
    end='${END}',
    strategy_id='${sid}',
    signal_step=${SIGNAL_STEP},
    batch_size=${SIGNAL_BATCH_SIZE},
    max_batches=${MAX_BATCHES},
    pause_sec=${PAUSE_SEC},
    init_cash=cash,
)
" 2>&1 | tee -a "$LOG_DIR/server_backtest.log"
  RC=${PIPESTATUS[0]}
  set -e

  if [[ $RC -ne 0 ]]; then
    log "WARN: strategy $sid signal batch exited $RC"
    FAIL=$RC
    write_status "failed" "$sid" "signal batch exit $RC"
    exit "$RC"
  fi

  "$AKQ_PYTHON" -m jobs.remote_status --start "$START" --end "$END" --strategy "$sid" --brief \
    2>&1 | tee -a "$LOG_DIR/server_backtest.log" || true
done

log "--- Phase B: backtest compare (skip signal gen) ---"
write_status "backtest" "" "running comparison"

set +e
"$AKQ_PYTHON" -m jobs.run_backtest_compare \
  --start "$START" \
  --end "$END" \
  --strategies "$STRATEGIES" \
  --init-cash "$INIT_CASH" \
  --signal-step "$SIGNAL_STEP" \
  --skip-signals \
  2>&1 | tee -a "$LOG_DIR/server_backtest.log"
EXIT_CODE=${PIPESTATUS[0]}
set -e

if [[ $EXIT_CODE -eq 0 ]]; then
  log "=== completed successfully ==="
  write_status "done" "" "all strategies backtested"
  "$AKQ_PYTHON" -m jobs.remote_status --start "$START" --end "$END" 2>&1 | tee -a "$LOG_DIR/server_backtest.log" || true
  exit 0
fi

log "=== backtest failed exit=$EXIT_CODE ==="
write_status "failed" "" "backtest exit $EXIT_CODE"
exit "$EXIT_CODE"
