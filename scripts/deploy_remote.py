#!/usr/bin/env python3
"""Deploy code to remote /opt/akq via ssh Host=akq (key only).

Usage:
  python scripts/deploy_remote.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# 复用 remote_exec.deploy，避免密码路径
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from remote_exec import cmd_deploy  # noqa: E402


def main() -> None:
    cmd_deploy()
    print("deploy done.")


if __name__ == "__main__":
    main()
