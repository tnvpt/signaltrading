"""Read-only independent arithmetic/provenance verification of M1 study artifact."""

from collections import Counter
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    filename = ROOT/"data/m1-pullback-study-01.json"
    report = json.loads(filename.read_text())
    for item in report["manifest"]:
        path = Path(item["path"])
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], str(path)
    for key, result in report["results"].items():
        equity = D(result["initial_equity"])
        previous_exit = -1
        for trade in result["ledger"]:
            q, entry, exit_price = (D(trade[name]) for name in ("quantity", "entry", "exit"))
            d, fee = trade["direction"], D(report["costs"]["fee"])*int(key[-1])
            expected = q*(d*(exit_price-entry)-fee*(entry+exit_price)+D(trade["unit_funding_pnl"]))
            assert abs(expected-D(trade["pnl_usdt"])) < D(".00000000001"), key
            assert trade["entry_ms"] >= trade["decision_ms"]+60000
            assert trade["decision_ms"] > previous_exit
            assert D(trade["equity_before"]) == equity
            equity += D(trade["pnl_usdt"])
            assert equity == D(trade["equity_after"])
            previous_exit = trade["exit_ms"]
        assert equity == D(result["final_equity"])
        assert equity-D(result["initial_equity"]) == D(result["net_pnl_usdt"])
    print("VERIFIED source/data hashes; independent fill/fee/funding arithmetic; delayed fills; serial equity")
    funnels = {}
    for key, values in report["funnels"].items():
        _, period, mode = key.split("/")
        funnels.setdefault((period, mode), Counter()).update(values)
    for key, values in funnels.items():
        print("FUNNEL", "/".join(key), dict(values))
    print("No live qualification. Result is reproducible OHLC feasibility on reused data.")


if __name__ == "__main__":
    main()