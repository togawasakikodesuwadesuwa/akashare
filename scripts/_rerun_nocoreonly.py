"""Disable TRIAL_CORE_ONLY on server and start 1.5M force-regen backtest."""
from __future__ import annotations

import paramiko
from pathlib import Path

KEY = str(Path.home() / ".ssh" / "id_akq")
REMOTE = "/opt/akq"


def main() -> None:
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(
        "YOUR_SERVER_HOST",
        username="root",
        key_filename=KEY,
        look_for_keys=False,
        allow_agent=False,
        timeout=30,
    )
    script = r"""
set -uo pipefail
cd /opt/akq

# 1) patch .env
python3 <<'PY'
from pathlib import Path
p = Path('.env')
text = p.read_text(encoding='utf-8')
lines = []
found = False
for line in text.splitlines():
    if line.startswith('AKQ_TRIAL_CORE_ONLY='):
        lines.append('AKQ_TRIAL_CORE_ONLY=0')
        found = True
    elif line.startswith('AKQ_INIT_CASH='):
        lines.append('AKQ_INIT_CASH=1500000')
    else:
        lines.append(line)
if not found:
    lines.append('AKQ_TRIAL_CORE_ONLY=0')
p.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print('patched .env:')
for line in p.read_text(encoding='utf-8').splitlines():
    if 'TRIAL' in line or 'INIT_CASH' in line:
        print(line)
PY

# 2) stop competing jobs
systemctl stop akq-factors 2>/dev/null || true
systemctl stop akq-backtest 2>/dev/null || true
pkill -f 'server_backtest_all.sh' 2>/dev/null || true
pkill -f 'jobs.run_backtest_compare' 2>/dev/null || true
pkill -f 'jobs.run_factors_batch' 2>/dev/null || true
pkill -f 'run_signal_batches_until_done' 2>/dev/null || true
sleep 2

# 3) start backtest with force regen
export AKQ_PYTHON=/opt/akq/.venv/bin/python
export AKQ_WORKDIR=/opt/akq
export AKQ_INIT_CASH=1500000
export AKQ_FORCE_REGEN=1
export AKQ_STRATEGIES=v1,v2,v4,v5,v6
chmod +x scripts/server_backtest_all.sh
sed -i 's/\r$//' scripts/server_backtest_all.sh
nohup env AKQ_PYTHON=$AKQ_PYTHON AKQ_WORKDIR=$AKQ_WORKDIR \
  AKQ_INIT_CASH=$AKQ_INIT_CASH AKQ_FORCE_REGEN=$AKQ_FORCE_REGEN \
  AKQ_STRATEGIES=$AKQ_STRATEGIES \
  bash scripts/server_backtest_all.sh >> logs/server_backtest_150w_nocoreonly.log 2>&1 &
echo BACKTEST_PID=$!
sleep 4
tail -n 25 logs/server_backtest.log
ps aux | grep -E 'server_backtest_all|run_signal' | grep -v grep | head -6
"""
    remote = "/tmp/akq_rerun_nocoreonly.sh"
    sftp = c.open_sftp()
    with sftp.file(remote, "w") as f:
        f.write(script.replace("\r\n", "\n"))
    sftp.chmod(remote, 0o755)
    sftp.close()
    _, stdout, stderr = c.exec_command(f"bash {remote}", timeout=120)
    print(stdout.read().decode("utf-8", errors="replace"))
    err = stderr.read().decode("utf-8", errors="replace")
    if err.strip():
        print("STDERR:", err[-1500:])
    c.close()


if __name__ == "__main__":
    main()
