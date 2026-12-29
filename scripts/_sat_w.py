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
py = r'''
from sqlalchemy import text
from akq.db.engine import get_engine
eng = get_engine()
with eng.connect() as conn:
    for sid in ('v5','v6'):
        r = conn.execute(text("""
          SELECT
            COUNT(DISTINCT trade_date) days,
            SUM(CASE WHEN symbol NOT LIKE 'IDX:%%' AND target_weight > 0 THEN 1 ELSE 0 END) pos_sat_rows,
            COUNT(DISTINCT CASE WHEN symbol NOT LIKE 'IDX:%%' AND target_weight > 0 THEN trade_date END) pos_sat_days,
            MAX(CASE WHEN symbol NOT LIKE 'IDX:%%' THEN target_weight ELSE 0 END) max_sat_w
          FROM sig_targets WHERE strategy_id=:s
        """), {'s': sid}).fetchone()
        print(sid, dict(r._mapping))
'''
sftp = c.open_sftp()
with sftp.file('/tmp/akq_sat_w.py', 'w') as f:
    f.write(py)
sftp.close()
_, o, e = c.exec_command(
    'cd /opt/akq && PYTHONPATH=/opt/akq /opt/akq/.venv/bin/python /tmp/akq_sat_w.py',
    timeout=60,
)
print(o.read().decode())
print(e.read().decode()[-800:])
c.close()
