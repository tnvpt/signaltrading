"""Run two preregistered exploratory entry variants offline; no parameter search."""
from pathlib import Path
import subprocess
import sys


root = Path(__file__).resolve().parents[1]
sources = [str(root/f"data/{s}-batch-weekly.json") for s in ("solusdt", "xrpusdt", "dogeusdt", "adausdt", "linkusdt")]
sources.append(str(root/"data/btc-trend-source.json"))
if __name__ == "__main__":
    for mode in ("123-break", "123-retest"):
        with (root/f"data/{mode}-result.txt").open("w") as log:
            subprocess.run([sys.executable, "-B", "-m", "signaltrading.trend_feasibility",
                            "--variant", mode, "--source", *sources, "--ticks",
                            str(root/"data/trend-tick-assumptions.json"), "--output",
                            str(root/f"data/{mode}-01.json")], cwd=root, stdout=log,
                           stderr=subprocess.STDOUT, check=True)