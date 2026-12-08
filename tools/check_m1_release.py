"""Capture reliable subprocess exit codes independently of PowerShell integration."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def main():
    cases = (
        ("unit", ["-m", "unittest", "discover", "-s", str(ROOT/"tests"), "-v"], 0),
        ("study_verification", [str(ROOT/"tools/verify_m1_study.py")], 0),
        ("telegram_gate", ["-m", "signaltrading.m1_watch", "--telegram", "--once"], 2),
        ("compile", ["-m", "py_compile", *[str(ROOT/"signaltrading"/name) for name in
                     ("m1_pullback.py", "m1_risk.py", "m1_backtest.py", "m1_watch.py")]], 0),
    )
    results = []
    for name, command, expected in cases:
        process = subprocess.run([sys.executable, *command], cwd=ROOT, capture_output=True,
                                 text=True, timeout=120)
        output = process.stdout+process.stderr
        (ROOT/f"data/m1-checked-{name}-result.txt").write_text(output)
        results.append({"case": name, "exit_code": process.returncode,
                        "expected": expected, "passed": process.returncode == expected})
        print(name, process.returncode, "expected", expected, flush=True)
    (ROOT/"data/m1-release-check-result.txt").write_text(json.dumps(results, indent=2))
    raise SystemExit(0 if all(row["passed"] for row in results) else 1)


if __name__ == "__main__":
    main()