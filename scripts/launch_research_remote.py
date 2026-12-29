#!/usr/bin/env python3
"""Launch research jobs on akq server."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.remote_exec import run_ssh  # noqa: E402


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "all"
    cmds = {
        "gate": "sed -i 's/\\r$//' /opt/akq/scripts/server_research_gate.sh && chmod +x /opt/akq/scripts/server_research_gate.sh && bash /opt/akq/scripts/server_research_gate.sh",
        "ic": "sed -i 's/\\r$//' /opt/akq/scripts/server_research_ic.sh && chmod +x /opt/akq/scripts/server_research_ic.sh && bash /opt/akq/scripts/server_research_ic.sh",
        "backtest": "sed -i 's/\\r$//' /opt/akq/scripts/server_research_backtest_v7.sh && chmod +x /opt/akq/scripts/server_research_backtest_v7.sh && bash /opt/akq/scripts/server_research_backtest_v7.sh",
        "backtest_v8": "sed -i 's/\\r$//' /opt/akq/scripts/server_research_backtest_v8.sh && chmod +x /opt/akq/scripts/server_research_backtest_v8.sh && bash /opt/akq/scripts/server_research_backtest_v8.sh",
        "status": "tail -n 40 /opt/akq/logs/research_gate_ic.log 2>/dev/null; echo ---; tail -n 40 /opt/akq/logs/research_factor_ic.log 2>/dev/null; echo ---; tail -n 40 /opt/akq/logs/server_backtest_v7.log 2>/dev/null; echo ---; tail -n 20 /opt/akq/logs/server_backtest_v8.log 2>/dev/null; echo ---; ps aux | grep -E 'run_gate_compare|run_factor_ic|server_backtest|run_backtest_compare|run_signal' | grep -v grep || true; ls -lt /opt/akq/reports/gate_compare_* /opt/akq/reports/factor_ic_*.md /opt/akq/reports/backtest_compare_* 2>/dev/null | head -20",
    }
    if action == "all":
        for key in ("gate", "ic", "backtest"):
            print(f"===== {key} =====")
            print(run_ssh(cmds[key], timeout=90))
        return
    if action not in cmds:
        raise SystemExit(f"usage: {sys.argv[0]} [all|gate|ic|backtest|backtest_v8|status]")
    print(run_ssh(cmds[action], timeout=120 if action != "status" else 60, check=action != "status"))


if __name__ == "__main__":
    main()
