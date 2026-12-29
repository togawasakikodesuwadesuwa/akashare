#!/bin/bash
set -uo pipefail
cd /opt/akq
export AKQ_PYTHON=/opt/akq/.venv/bin/python
export PYTHONPATH=/opt/akq
export AKQ_INIT_CASH=1500000
export AKQ_TRIAL_CORE_ONLY=0
mkdir -p logs reports
pkill -f 'jobs.run_factor_ic' 2>/dev/null || true
sleep 1
: > logs/research_factor_ic.log
nohup "$AKQ_PYTHON" -m jobs.run_factor_ic --start 20210104 --end 20260707 --forward 5 --step 5 >> logs/research_factor_ic.log 2>&1 &
echo IC_PID=$!
sleep 3
tail -n 40 logs/research_factor_ic.log || true
ps aux | grep run_factor_ic | grep -v grep || true
