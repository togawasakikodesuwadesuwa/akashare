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
    rows = conn.execute(text("""
      SELECT trade_date,
             SUM(CASE WHEN symbol LIKE 'IDX:%%' THEN 1 ELSE 0 END) n_idx,
             SUM(CASE WHEN symbol NOT LIKE 'IDX:%%' THEN 1 ELSE 0 END) n_stk
      FROM sig_targets WHERE strategy_id='v6'
      GROUP BY trade_date
      HAVING SUM(CASE WHEN symbol NOT LIKE 'IDX:%%' THEN 1 ELSE 0 END) > 0
      ORDER BY trade_date
    """)).fetchall()
    print('v6_satellite_days', len(rows))
    for r in rows:
        print(r)
    rows2 = conn.execute(text("""
      SELECT trade_date, symbol, target_weight, reason
      FROM sig_targets WHERE strategy_id='v6' AND symbol NOT LIKE 'IDX:%%'
      ORDER BY trade_date LIMIT 30
    """)).fetchall()
    print('sample_stocks')
    for r in rows2:
        print(r[0], r[1], float(r[2]), str(r[3])[:100])
'''
sftp = c.open_sftp()
with sftp.file('/tmp/akq_sat_check.py', 'w') as f:
    f.write(py)
sftp.close()
_, o, e = c.exec_command(
    'cd /opt/akq && PYTHONPATH=/opt/akq /opt/akq/.venv/bin/python /tmp/akq_sat_check.py; '
    'grep -E "TRIAL|INIT_CASH" /opt/akq/.env',
    timeout=60,
)
print(o.read().decode('utf-8', errors='replace'))
print(e.read().decode('utf-8', errors='replace')[-1500:])
c.close()
