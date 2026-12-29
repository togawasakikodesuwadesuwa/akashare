import paramiko
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = str(Path.home() / ".ssh" / "id_akq")
REPORT = "backtest_compare_20210104_20260707_20260713_224848"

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
(ROOT / "reports").mkdir(exist_ok=True)
for ext in (".md", ".json"):
    name = REPORT + ext
    sftp.get(f"/opt/akq/reports/{name}", str(ROOT / "reports" / name))
    print("pulled", name)
sftp.close()

py = r'''
from sqlalchemy import text
from akq.db.engine import get_engine
eng = get_engine()
with eng.connect() as conn:
    for sid in ('v1','v2','v4','v5','v6'):
        r = conn.execute(text("""
          SELECT
            COUNT(DISTINCT trade_date) days,
            COUNT(DISTINCT CASE WHEN symbol NOT LIKE 'IDX:%%' AND target_weight > 0 THEN trade_date END) pos_sat_days,
            MAX(CASE WHEN symbol NOT LIKE 'IDX:%%' THEN target_weight ELSE 0 END) max_sat_w,
            COUNT(DISTINCT CASE WHEN symbol LIKE 'IDX:%%' AND target_weight > 0 THEN trade_date END) core_days
          FROM sig_targets WHERE strategy_id=:s
        """), {'s': sid}).fetchone()
        print(sid, dict(r._mapping))
'''
sftp = c.open_sftp()
with sftp.file('/tmp/akq_sat_final.py', 'w') as f:
    f.write(py)
sftp.close()
_, o, e = c.exec_command(
    'cd /opt/akq && PYTHONPATH=/opt/akq /opt/akq/.venv/bin/python /tmp/akq_sat_final.py',
    timeout=60,
)
print(o.read().decode())
print(e.read().decode()[-500:])
c.close()
