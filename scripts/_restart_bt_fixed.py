"""Upload fixed backtest script and restart 1.5M no-core-only run."""
from __future__ import annotations

import paramiko
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = str(Path.home() / ".ssh" / "id_akq")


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
    sftp = c.open_sftp()
    sftp.put(
        str(ROOT / "scripts" / "server_backtest_all.sh"),
        "/opt/akq/scripts/server_backtest_all.sh",
    )
    sftp.close()

    script = r"""
set -uo pipefail
cd /opt/akq
sed -i 's/\r$//' scripts/server_backtest_all.sh
chmod +x scripts/server_backtest_all.sh
grep -E 'TRIAL_CORE_ONLY|INIT_CASH' .env
pkill -f 'server_backtest_all.sh' 2>/dev/null || true
pkill -f 'run_signal_batches_until_done' 2>/dev/null || true
pkill -f 'jobs.run_backtest_compare' 2>/dev/null || true
sleep 2
export AKQ_PYTHON=/opt/akq/.venv/bin/python
export AKQ_WORKDIR=/opt/akq
export AKQ_INIT_CASH=1500000
export AKQ_FORCE_REGEN=1
export AKQ_STRATEGIES=v1,v2,v4,v5,v6
nohup env AKQ_PYTHON=$AKQ_PYTHON AKQ_WORKDIR=$AKQ_WORKDIR \
  AKQ_INIT_CASH=$AKQ_INIT_CASH AKQ_FORCE_REGEN=$AKQ_FORCE_REGEN \
  AKQ_STRATEGIES=$AKQ_STRATEGIES \
  bash scripts/server_backtest_all.sh >> logs/server_backtest_150w_nocoreonly.log 2>&1 &
echo RESTARTED_PID=$!
sleep 4
tail -n 20 logs/server_backtest.log
ps aux | grep -E 'server_backtest_all|run_signal' | grep -v grep | head -5
"""
    remote = "/tmp/akq_restart_bt.sh"
    sftp = c.open_sftp()
    with sftp.file(remote, "w") as f:
        f.write(script)
    sftp.chmod(remote, 0o755)
    sftp.close()
    _, stdout, stderr = c.exec_command(f"bash {remote}", timeout=120)
    print(stdout.read().decode("utf-8", errors="replace"))
    err = stderr.read().decode("utf-8", errors="replace")
    if err.strip():
        print("STDERR:", err[-1000:])
    c.close()


if __name__ == "__main__":
    main()
