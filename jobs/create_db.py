"""一次性建库脚本（无库名连接后 CREATE DATABASE）。"""
from __future__ import annotations

import pymysql

from akq.config import get_settings


def main() -> None:
    s = get_settings()
    print(f"连接 {s.mysql_host}:{s.mysql_port}，准备创建库 {s.mysql_db!r} ...")
    conn = pymysql.connect(
        host=s.mysql_host,
        port=s.mysql_port,
        user=s.mysql_user,
        password=s.mysql_password,
        charset=s.mysql_charset,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{s.mysql_db}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()
    finally:
        conn.close()
    print(f"库 {s.mysql_db} 已就绪。")


if __name__ == "__main__":
    main()
