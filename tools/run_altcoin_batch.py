"""Fixed five-symbol exploratory paper study; stops on any download/run failure."""

import json
from pathlib import Path
import subprocess
import sys

from signaltrading.watch import request_json


def main():
    root = Path(__file__).resolve().parents[1]
    end = request_json("/fapi/v1/time")["serverTime"]//60000*60000
    symbols = ("SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT")
    summary = {"status": "IN_PROGRESS", "end_ms": end, "symbols": list(symbols),
               "note": "Fixed illustrative universe, not all-market or profit-selected; independent accounts",
               "results": {}}
    destination = root/"data/altcoin-batch-summary.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(summary, indent=2))
    for symbol in symbols:
        weekly = root/f"data/{symbol.lower()}-batch-weekly.json"
        short = root/f"data/{symbol.lower()}-batch-short.json"
        for module, arguments in (
                ("signaltrading.weekly_backtest", ["--symbol", symbol, "--end-ms", str(end), "--output", str(weekly)]),
                ("signaltrading.post_pump_short", ["--source", str(weekly), "--output", str(short)])):
            log = root/f"data/{symbol.lower()}-{module.rsplit('.', 1)[-1]}-result.txt"
            with log.open("w") as handle:
                result = subprocess.run([sys.executable, "-B", "-m", module, *arguments],
                                        cwd=root, stdout=handle, stderr=subprocess.STDOUT)
            if result.returncode:
                summary.update(status="STOPPED_ON_ERROR", failed_symbol=symbol, error_log=str(log))
                destination.write_text(json.dumps(summary, indent=2))
                raise SystemExit(result.returncode)
        baseline = json.loads(weekly.read_text())
        reversal = json.loads(short.read_text())[0]
        summary["results"][symbol] = {
            "start_utc": baseline["start_utc"], "end_utc": baseline["end_utc"],
            "coverage": baseline["coverage"],
            "baseline_candidates": len(baseline["candidates"]),
            "short_candidates": len(reversal["candidates"]),
            "baseline": {key: {k: v for k, v in value.items() if k != "ledger"}
                         for key, value in baseline["results"].items()},
            "post_pump_short": {key: {k: v for k, v in value.items() if k != "ledger"}
                                for key, value in reversal["results"].items()}}
        destination.write_text(json.dumps(summary, indent=2))
        print(symbol, "complete", flush=True)
    summary["status"] = "COMPLETED_RESEARCH_ONLY"
    destination.write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()