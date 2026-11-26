#!/usr/bin/env python3
"""Run the preserved regression suite and the live-swap business drills."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(command: list[str]) -> int:
    print("+ " + " ".join(command), flush=True)
    return subprocess.call(command, cwd=ROOT)


def main() -> int:
    python = sys.executable
    results = [
        run([python, "-B", str(ROOT / "check_project.py")]),
        run([python, "-B", "-m", "unittest", "-v", "live_swap_scenarios"]),
    ]
    failed = [code for code in results if code != 0]
    print(f"DELIVERY VERIFY result={'PASS' if not failed else 'FAIL'} "
          f"regression_rc={results[0]} live_swap_rc={results[1]}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
