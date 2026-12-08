"""Run or summarize M1 research in the foreground; no implicit network/watch jobs."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signaltrading.m1_backtest import run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "start", "status", "summary"))
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=ROOT / "data/m1-pullback-recovered-01.json")
    parser.add_argument("--symbols", nargs="+")
    args = parser.parse_args()
    if args.action in ("run", "start"):
        dataset = json.loads((args.cache / "dataset.json").read_text())
        symbols = tuple(args.symbols or dataset["symbols"])
        run(args.cache, args.report, symbols=symbols)
    elif args.action == "status":
        print(json.dumps({"report": str(args.report), "exists": args.report.exists(),
                          "background_jobs_started": False, "orders_enabled": False}))
    else:
        report = json.loads(args.report.read_text())
        print(json.dumps({"execution_eligible": report["execution_eligible"],
                          "results": {k: {a: b for a, b in v.items() if a != "ledger"}
                                      for k, v in report["results"].items()}}, indent=2))


if __name__ == "__main__":
    main()