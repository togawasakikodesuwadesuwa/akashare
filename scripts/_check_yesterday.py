import paramiko
from pathlib import Path

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(
    "YOUR_SERVER_HOST",
    username="root",
    key_filename=str(Path.home() / ".ssh" / "id_akq"),
    look_for_keys=False,
    allow_agent=False,
    timeout=30,
)
cmd = r"""
cd /opt/akq
echo '=== env ==='
grep -E 'TRIAL|INIT_CASH' .env
echo
echo '=== systemd ==='
systemctl is-active akq-factors 2>/dev/null || echo factors:inactive
systemctl is-active akq-backtest 2>/dev/null || echo backtest:inactive
echo
echo '=== processes ==='
ps aux | grep -E 'run_factors_batch|server_factor|server_backtest|run_backtest|run_signal' | grep -v grep || echo none
echo
echo '=== factor progress ==='
python3 - <<'PY'
import json
from pathlib import Path
p=Path('reports/factor_batch_progress.json')
if p.exists():
    d=json.loads(p.read_text(encoding='utf-8'))
    print({k:d.get(k) for k in ('existing_count','expected_dates','remaining_count','status','last_completed','updated_at')})
else:
    print('missing')
PY
echo
echo '=== pipeline_state ==='
python3 - <<'PY'
import json
from pathlib import Path
p=Path('reports/pipeline_state.json')
print(p.read_text(encoding='utf-8')[:600] if p.exists() else 'missing')
PY
echo
echo '=== server_run_status ==='
cat reports/server_run_status.json 2>/dev/null || echo missing
echo
echo '=== signal progress ==='
python3 - <<'PY'
import json
from pathlib import Path
for sid in ['v1','v2','v4','v5','v6']:
    p=Path(f'reports/signal_batch_progress_{sid}.json')
    if not p.exists():
        print(sid,'missing'); continue
    d=json.loads(p.read_text(encoding='utf-8'))
    print(sid, d.get('status'), f"{d.get('existing_count')}/{d.get('expected_dates')}", 'rem', d.get('remaining_count'), 'last', d.get('last_completed'))
PY
echo
echo '=== latest backtest reports ==='
ls -lt reports/backtest_compare_*.md 2>/dev/null | head -5
echo
echo '=== tail backtest log ==='
tail -n 20 logs/server_backtest.log 2>/dev/null || true
echo
echo '=== tail factors log ==='
tail -n 10 logs/server_factors.log 2>/dev/null || true
"""
_, stdout, _ = c.exec_command(cmd, timeout=90)
print(stdout.read().decode("utf-8", errors="replace"))
c.close()
