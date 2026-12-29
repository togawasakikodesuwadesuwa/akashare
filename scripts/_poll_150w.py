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
echo '=== status ==='
cat reports/server_run_status.json 2>/dev/null || echo missing
echo
echo '=== signals ==='
python3 <<'PY'
import json
from pathlib import Path
for sid in ['v1','v2','v4','v5','v6']:
    p = Path(f'reports/signal_batch_progress_{sid}.json')
    if not p.exists():
        print(sid, 'missing')
        continue
    d = json.loads(p.read_text(encoding='utf-8'))
    print(sid, d.get('status'), f"{d.get('existing_count')}/{d.get('expected_dates')}", 'rem', d.get('remaining_count'), 'last', d.get('last_completed'))
PY
echo
echo '=== latest reports ==='
ls -lt reports/backtest_compare_*.md 2>/dev/null | head -5
echo
echo '=== processes ==='
ps aux | grep -E 'server_backtest_all|run_signal_batches|run_backtest_compare' | grep -v grep | head -8 || echo none
echo
echo '=== tail ==='
tail -n 25 logs/server_backtest.log
"""
_, stdout, _ = c.exec_command(cmd, timeout=90)
print(stdout.read().decode("utf-8", errors="replace"))
c.close()
