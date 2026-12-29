"""Pull 1.5M report and analyze satellite coverage."""
from __future__ import annotations

import paramiko
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = str(Path.home() / ".ssh" / "id_akq")
REPORT = "backtest_compare_20210104_20260707_20260713_221719"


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
    local_reports = ROOT / "reports"
    local_reports.mkdir(exist_ok=True)
    for ext in (".md", ".json"):
        name = REPORT + ext
        sftp.get(f"/opt/akq/reports/{name}", str(local_reports / name))
        print("pulled", name)
    sftp.close()

    remote_py = r"""
from pathlib import Path
import re
from sqlalchemy import text
from akq.db.engine import get_engine

text_log = Path('logs/app.log').read_text(encoding='utf-8', errors='replace') if Path('logs/app.log').exists() else ''
idx = text_log.rfind('init_cash=1500000')
chunk = text_log[idx:] if idx >= 0 else text_log[-200000:]
print('count_buy_fail', chunk.count('买不起'))
print('count_core_only', chunk.count('仅保留核心 ETF'))
print('count_lot_try', chunk.count('尝试按整手约束配置卫星'))
print('count_skip_some', len(re.findall(r'已跳过 \d+ 只买不起', chunk)))
print('--- sample capital lines ---')
lines = [ln for ln in chunk.splitlines() if ('资金约束' in ln or '买不起' in ln or '整手约束' in ln)]
for ln in lines[-25:]:
    print(ln)

eng = get_engine()
q_total = text('SELECT COUNT(DISTINCT trade_date) FROM sig_targets WHERE strategy_id=:s')
q_stock = text("SELECT COUNT(DISTINCT trade_date) FROM sig_targets WHERE strategy_id=:s AND symbol NOT LIKE 'IDX:%%'")
q_core = text('''
SELECT COUNT(*) FROM (
  SELECT trade_date FROM sig_targets WHERE strategy_id=:s
  GROUP BY trade_date
  HAVING SUM(CASE WHEN symbol LIKE 'IDX:%%' THEN 1 ELSE 0 END) > 0
     AND SUM(CASE WHEN symbol NOT LIKE 'IDX:%%' THEN 1 ELSE 0 END) = 0
) t
''')
with eng.connect() as conn:
    for sid in ('v5', 'v6'):
        total = conn.execute(q_total, {'s': sid}).scalar()
        with_stock = conn.execute(q_stock, {'s': sid}).scalar()
        core_only = conn.execute(q_core, {'s': sid}).scalar()
        print(f'{sid}: days={total}, with_satellite={with_stock}, core_only_days={core_only}')
"""
    remote_path = "/tmp/akq_analyze_150w.py"
    sftp = c.open_sftp()
    with sftp.file(remote_path, "w") as f:
        f.write(remote_py)
    sftp.close()
    _, stdout, stderr = c.exec_command(
        f"cd /opt/akq && /opt/akq/.venv/bin/python {remote_path}",
        timeout=120,
    )
    print(stdout.read().decode("utf-8", errors="replace"))
    err = stderr.read().decode("utf-8", errors="replace")
    if err.strip():
        print("STDERR:", err[-2000:])
    c.close()


if __name__ == "__main__":
    main()
