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
    for sid in ('v1','v2','v5','v6'):
        r = conn.execute(text("""
          SELECT
            COUNT(DISTINCT CASE WHEN symbol NOT LIKE 'IDX:%%' AND target_weight > 0 THEN trade_date END) pos_sat_days,
            MAX(CASE WHEN symbol NOT LIKE 'IDX:%%' THEN target_weight ELSE 0 END) max_sat_w,
            COUNT(DISTINCT CASE WHEN symbol LIKE 'IDX:%%' AND target_weight > 0 THEN trade_date END) core_days
          FROM sig_targets WHERE strategy_id=:s
        """), {'s': sid}).fetchone()
        print(sid, dict(r._mapping))
# recent capital log after 22:29 restart
from pathlib import Path
log = Path('logs/app.log').read_text(encoding='utf-8', errors='replace')
idx = log.rfind('22:29:12')
chunk = log[idx:] if idx>=0 else log[-50000:]
print('lot_try', chunk.count('尝试按整手约束配置卫星'))
print('core_only', chunk.count('仅保留核心 ETF'))
print('skip', chunk.count('买不起'))
for ln in [l for l in chunk.splitlines() if '资金模式' in l or '资金约束' in l][-8:]:
    print(ln[-200:])
'''
sftp = c.open_sftp()
with sftp.file('/tmp/akq_sat2.py', 'w') as f:
    f.write(py)
sftp.close()
_, o, e = c.exec_command('cd /opt/akq && PYTHONPATH=/opt/akq /opt/akq/.venv/bin/python /tmp/akq_sat2.py', timeout=60)
print(o.read().decode())
print(e.read().decode()[-800:])
c.close()
