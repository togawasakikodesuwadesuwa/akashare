#!/bin/bash
set -uo pipefail
cd /opt/akq
export AKQ_PYTHON=/opt/akq/.venv/bin/python
export PYTHONPATH=/opt/akq
export AKQ_WORKDIR=/opt/akq
export AKQ_INIT_CASH=1500000
export AKQ_FORCE_REGEN=1
export AKQ_STRATEGIES=v7,v7f,v8
export AKQ_TRIAL_CORE_ONLY=0
export AKQ_START=20210104
export AKQ_END=20260707
mkdir -p logs reports
chmod +x scripts/server_backtest_all.sh || true
sed -i 's/\r$//' scripts/server_backtest_all.sh || true
systemctl stop akq-factors 2>/dev/null || true
systemctl stop akq-backtest 2>/dev/null || true
pkill -f 'server_backtest_all.sh' 2>/dev/null || true
pkill -f 'jobs.run_backtest_compare' 2>/dev/null || true
sleep 2
nohup env AKQ_PYTHON="$AKQ_PYTHON" AKQ_WORKDIR="$AKQ_WORKDIR" \
  AKQ_INIT_CASH="$AKQ_INIT_CASH" AKQ_FORCE_REGEN="$AKQ_FORCE_REGEN" \
  AKQ_STRATEGIES="$AKQ_STRATEGIES" AKQ_START="$AKQ_START" AKQ_END="$AKQ_END" \
  AKQ_TRIAL_CORE_ONLY=0 \
  bash scripts/server_backtest_all.sh >> logs/server_backtest_v7.log 2>&1 &
echo BACKTEST_PID=$!
sleep 3
tail -n 40 logs/server_backtest_v7.log || true
ps aux | grep -E 'server_backtest|run_signal|run_backtest' | grep -v grep || true
