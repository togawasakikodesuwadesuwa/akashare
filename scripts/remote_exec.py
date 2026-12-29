#!/usr/bin/env python3
"""本机远程入口：一律密钥登录 Host=akq（~/.ssh/id_akq），禁止密码。

用法：
  python scripts/remote_exec.py status
  python scripts/remote_exec.py deploy
  python scripts/remote_exec.py factors
  python scripts/remote_exec.py backtest
  python scripts/remote_exec.py daily
  python scripts/remote_exec.py pull-reports
"""
from __future__ import annotations

import argparse
import os
import tarfile
import tempfile
import time
from pathlib import Path

import paramiko

ROOT = Path(__file__).resolve().parents[1]
REMOTE_HOST = os.environ.get("AKQ_SSH_HOSTNAME", "YOUR_SERVER_HOST")
REMOTE_USER = os.environ.get("AKQ_SSH_USER", "root")
REMOTE_DIR = os.environ.get("AKQ_REMOTE_DIR", "/opt/akq")
KEY_PATH = Path(os.environ.get("AKQ_SSH_KEY", str(Path.home() / ".ssh" / "id_akq")))

EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".cursor",
    "web",
    "logs",
    "reports",
    "remindertool",
}
EXCLUDE_SUFFIX = {".pyc", ".pyo"}


def _connect() -> paramiko.SSHClient:
    if not KEY_PATH.exists():
        raise SystemExit(f"缺少 SSH 私钥：{KEY_PATH}（请先完成密钥注册）")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        REMOTE_HOST,
        username=REMOTE_USER,
        key_filename=str(KEY_PATH),
        look_for_keys=False,
        allow_agent=False,
        timeout=30,
    )
    return client


def run_remote_script(script: str, *, check: bool = True, timeout: int | None = 600) -> str:
    """上传临时脚本再执行，避免 Windows/多行 SSH 兼容问题。"""
    client = _connect()
    remote_path = f"/tmp/akq_remote_{int(time.time())}.sh"
    try:
        sftp = client.open_sftp()
        with sftp.file(remote_path, "w") as f:
            f.write(script.replace("\r\n", "\n"))
        sftp.chmod(remote_path, 0o755)
        sftp.close()
        print(f"$ remote script {remote_path}")
        _, stdout, stderr = client.exec_command(f"bash {remote_path}", timeout=timeout)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
        text = out + (("\n" + err) if err.strip() else "")
        if text.strip():
            print(text[-12000:])
        if check and code != 0:
            raise SystemExit(f"remote failed exit={code}")
        return text
    finally:
        try:
            client.exec_command(f"rm -f {remote_path}")
        except Exception:
            pass
        client.close()


def run_ssh(cmd: str, *, check: bool = True, timeout: int | None = 600) -> str:
    return run_remote_script("#!/bin/bash\n" + cmd, check=check, timeout=timeout)

def _should_skip(rel: Path) -> bool:
    if any(p in EXCLUDE_DIRS for p in rel.parts):
        return True
    if rel.name == ".env":
        return True
    if rel.parts and rel.parts[0] == ".streamlit":
        return False
    if rel.name in (".env.example", ".gitattributes"):
        return False
    if rel.name.startswith("."):
        return True
    if rel.suffix in EXCLUDE_SUFFIX:
        return True
    return False


def build_tarball() -> Path:
    tmp = tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False)
    tmp.close()
    tar_path = Path(tmp.name)
    with tarfile.open(tar_path, "w:gz") as tar:
        for path in ROOT.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if _should_skip(rel):
                continue
            tar.add(path, arcname=str(rel).replace("\\", "/"))
    print(f"tarball: {tar_path} ({tar_path.stat().st_size / 1e6:.1f} MB)")
    return tar_path


def cmd_deploy() -> None:
    tar_path = build_tarball()
    remote_tar = f"/tmp/akq_deploy_{int(time.time())}.tar.gz"
    client = _connect()
    try:
        sftp = client.open_sftp()
        for d in (REMOTE_DIR, f"{REMOTE_DIR}/logs", f"{REMOTE_DIR}/reports"):
            try:
                sftp.stat(d)
            except OSError:
                sftp.mkdir(d)
        print(f"uploading -> {remote_tar}")
        sftp.put(str(tar_path), remote_tar)
        sftp.close()

        setup = f"""
set -euo pipefail
cd {REMOTE_DIR}
tar -xzf {remote_tar}
find scripts deploy -type f \\( -name '*.sh' -o -name '*.service' -o -name '*.timer' \\) -exec sed -i 's/\\r$//' {{}} + 2>/dev/null || true
chmod +x scripts/server_backtest_all.sh scripts/server_factor_batch.sh scripts/server_daily.sh scripts/server_intraday.sh scripts/server_dashboard.sh scripts/server_setup_dashboard.sh scripts/server_ruankao.sh 2>/dev/null || true
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv || python -m venv .venv
fi
.venv/bin/pip install -U pip wheel -q
.venv/bin/pip install -r requirements.txt -q
export AKQ_PYTHON={REMOTE_DIR}/.venv/bin/python
export PYTHONPATH={REMOTE_DIR}
$AKQ_PYTHON -m jobs.init_db || true
$AKQ_PYTHON -m jobs.remote_status --brief || true
cp -f deploy/akq-factors.service /etc/systemd/system/akq-factors.service
cp -f deploy/akq-backtest.service /etc/systemd/system/akq-backtest.service
cp -f deploy/akq-daily.service /etc/systemd/system/akq-daily.service
cp -f deploy/akq-daily.timer /etc/systemd/system/akq-daily.timer
cp -f deploy/akq-intraday.service /etc/systemd/system/akq-intraday.service
cp -f deploy/akq-intraday.timer /etc/systemd/system/akq-intraday.timer
cp -f deploy/akq-ruankao.service /etc/systemd/system/akq-ruankao.service
cp -f deploy/akq-ruankao.timer /etc/systemd/system/akq-ruankao.timer
cp -f deploy/akq-dashboard.service /etc/systemd/system/akq-dashboard.service
systemctl daemon-reload
systemctl enable --now akq-daily.timer
systemctl enable --now akq-intraday.timer
systemctl enable --now akq-ruankao.timer
bash scripts/server_setup_dashboard.sh || true
systemctl --no-pager status akq-daily.timer | head -15 || true
systemctl --no-pager status akq-intraday.timer | head -15 || true
systemctl --no-pager status akq-ruankao.timer | head -15 || true
systemctl --no-pager status akq-dashboard.service | head -15 || true
rm -f {remote_tar}
echo DEPLOY_OK
"""
        _, stdout, stderr = client.exec_command(setup, timeout=1800, get_pty=True)
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
        print((out + err)[-12000:])
        if code != 0:
            raise SystemExit(f"deploy failed exit={code}")
    finally:
        client.close()
        tar_path.unlink(missing_ok=True)


def cmd_factors() -> None:
    run_ssh(
        f"""
set -uo pipefail
cd {REMOTE_DIR}
export AKQ_PYTHON={REMOTE_DIR}/.venv/bin/python
export AKQ_WORKDIR={REMOTE_DIR}
chmod +x scripts/server_factor_batch.sh || true
sed -i 's/\\r$//' scripts/server_factor_batch.sh || true
systemctl stop akq-factors 2>/dev/null || true
pkill -f 'jobs.run_factors_batch' 2>/dev/null || true
pkill -f 'server_factor_batch.sh' 2>/dev/null || true
sleep 2
cp -f deploy/akq-factors.service /etc/systemd/system/akq-factors.service
systemctl daemon-reload
systemctl reset-failed akq-factors 2>/dev/null || true
systemctl start akq-factors
sleep 3
systemctl --no-pager status akq-factors | head -25 || true
tail -n 25 logs/server_factors.log 2>/dev/null || tail -n 25 logs/systemd-factors.log 2>/dev/null || true
""",
        timeout=180,
    )


def cmd_backtest() -> None:
    init_cash = os.environ.get("AKQ_INIT_CASH", "500000")
    force_regen = os.environ.get("AKQ_FORCE_REGEN", "0")
    strategies = os.environ.get("AKQ_STRATEGIES", "v1,v2,v4,v5,v6")
    run_ssh(
        f"""
set -uo pipefail
cd {REMOTE_DIR}
export AKQ_PYTHON={REMOTE_DIR}/.venv/bin/python
export AKQ_WORKDIR={REMOTE_DIR}
export AKQ_INIT_CASH={init_cash}
export AKQ_FORCE_REGEN={force_regen}
export AKQ_STRATEGIES={strategies}
chmod +x scripts/server_backtest_all.sh || true
sed -i 's/\\r$//' scripts/server_backtest_all.sh || true
# 避免与因子任务抢满 CPU：回测期间暂停因子，结束后由用户/脚本再开
systemctl stop akq-factors 2>/dev/null || true
systemctl stop akq-backtest 2>/dev/null || true
pkill -f 'server_backtest_all.sh' 2>/dev/null || true
pkill -f 'jobs.run_backtest_compare' 2>/dev/null || true
pkill -f 'jobs.run_factors_batch' 2>/dev/null || true
sleep 2
nohup env AKQ_PYTHON=$AKQ_PYTHON AKQ_WORKDIR=$AKQ_WORKDIR \\
  AKQ_INIT_CASH=$AKQ_INIT_CASH AKQ_FORCE_REGEN=$AKQ_FORCE_REGEN \\
  AKQ_STRATEGIES=$AKQ_STRATEGIES \\
  bash scripts/server_backtest_all.sh >> logs/server_backtest_150w.log 2>&1 &
echo BACKTEST_PID=$!
echo INIT_CASH=$AKQ_INIT_CASH FORCE_REGEN=$AKQ_FORCE_REGEN
sleep 3
tail -n 30 logs/server_backtest_150w.log || true
ps aux | grep -E 'server_backtest|run_signal|run_backtest' | grep -v grep || true
""",
        timeout=180,
    )


def cmd_daily() -> None:
    run_ssh(
        f"""
set -uo pipefail
cd {REMOTE_DIR}
chmod +x scripts/server_daily.sh || true
sed -i 's/\\r$//' scripts/server_daily.sh deploy/akq-daily.service deploy/akq-daily.timer || true
cp -f deploy/akq-daily.service /etc/systemd/system/akq-daily.service
cp -f deploy/akq-daily.timer /etc/systemd/system/akq-daily.timer
systemctl daemon-reload
systemctl enable --now akq-daily.timer
# 立即跑一轮（不等到 16:30）
systemctl start akq-daily.service
sleep 2
systemctl --no-pager status akq-daily.timer | head -20 || true
systemctl --no-pager status akq-daily.service | head -20 || true
tail -n 30 logs/daily.log 2>/dev/null || tail -n 30 logs/systemd-daily.log 2>/dev/null || true
""",
        timeout=180,
    )


def cmd_status() -> None:
    run_ssh(
        f"""
cd {REMOTE_DIR}
export AKQ_PYTHON={REMOTE_DIR}/.venv/bin/python
export PYTHONPATH={REMOTE_DIR}
echo '=== timers ==='
systemctl --no-pager list-timers akq-daily.timer akq-intraday.timer akq-ruankao.timer 2>/dev/null | head -12 || true
echo '=== factor progress ==='
python3 - <<'PY'
from pathlib import Path
import json
p = Path('reports/factor_batch_progress.json')
if not p.exists():
    print('missing')
else:
    d = json.loads(p.read_text(encoding='utf-8'))
    print({{k: d.get(k) for k in ('existing_count','expected_dates','remaining_count','status','last_completed','updated_at')}})
PY
echo '=== pipeline_state ==='
python3 - <<'PY'
from pathlib import Path
import json
p = Path('reports/pipeline_state.json')
print(p.read_text(encoding='utf-8')[:500] if p.exists() else 'missing')
PY
echo '=== processes ==='
ps aux | grep -E 'run_factors_batch|server_factor|server_backtest|run_backtest' | grep -v grep || echo none
echo '=== systemd akq-factors ==='
systemctl is-active akq-factors 2>/dev/null || echo inactive
echo '=== systemd akq-daily.timer ==='
systemctl is-active akq-daily.timer 2>/dev/null || echo inactive
systemctl list-timers akq-daily.timer --no-pager 2>/dev/null || true
echo '=== systemd akq-ruankao.timer ==='
systemctl is-active akq-ruankao.timer 2>/dev/null || echo inactive
systemctl list-timers akq-ruankao.timer --no-pager 2>/dev/null || true
tail -n 8 logs/ruankao.log 2>/dev/null || echo 'no ruankao.log'
echo '=== daily log (tail) ==='
tail -n 15 logs/daily.log 2>/dev/null || echo 'no daily.log'
echo '=== remote_status ==='
$AKQ_PYTHON -m jobs.remote_status --brief || true
tail -n 10 logs/server_factors.log 2>/dev/null || true
""",
        check=False,
        timeout=120,
    )


def cmd_pull_reports() -> None:
    local_reports = ROOT / "reports"
    local_reports.mkdir(parents=True, exist_ok=True)
    client = _connect()
    try:
        sftp = client.open_sftp()
        remote_reports = f"{REMOTE_DIR}/reports"
        names = sftp.listdir(remote_reports)
        wanted_prefixes = (
            "pipeline_state",
            "factor_batch_progress",
            "server_run_status",
            "signal_batch_progress",
            "backtest_compare_",
            "core_compare_",
            "gate_compare_",
            "factor_ic_",
            "gate_",
            "bt_",
            "data_quality_",
        )
        wanted_suffixes = (".json", ".md", ".csv")
        pulled = 0
        for name in names:
            if not any(name.startswith(p) for p in wanted_prefixes):
                continue
            if not name.endswith(wanted_suffixes):
                continue
            remote = f"{remote_reports}/{name}"
            local = local_reports / name
            sftp.get(remote, str(local))
            pulled += 1
        sftp.close()
        print(f"pulled {pulled} files -> {local_reports}")
    finally:
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="AKQ remote exec via SSH key id_akq")
    parser.add_argument(
        "action",
        choices=["deploy", "factors", "backtest", "daily", "status", "pull-reports"],
    )
    args = parser.parse_args()
    {
        "deploy": cmd_deploy,
        "factors": cmd_factors,
        "backtest": cmd_backtest,
        "daily": cmd_daily,
        "status": cmd_status,
        "pull-reports": cmd_pull_reports,
    }[args.action]()


if __name__ == "__main__":
    main()
