"""Verify a completed VWAP report, its manifests and real-candle prefix invariance."""

import argparse
from collections import Counter
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path

from signaltrading.session_vwap_research import (
    DAY, aggregate_minutes, candidates, features, load_source, metrics,
)


def main():
    if not __debug__:
        raise RuntimeError("Verification assertions require Python without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source", type=Path, nargs="+", required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    assert report["status"] == "INSUFFICIENT_EVIDENCE"
    assert report["execution_eligible"] is False
    root = Path(__file__).resolve().parents[1]
    assert hashlib.sha256((root/"signaltrading/session_vwap_research.py").read_bytes()).hexdigest() == report["code_sha256"]
    for path, info in report["input_manifest"].items():
        raw = Path(path).read_bytes()
        assert len(raw) == info["bytes"]
        assert hashlib.sha256(raw).hexdigest() == info["sha256"]
    prefix_checks = ledger_rows = formula_checks = 0
    for source in args.source:
        symbol, start, end, minutes, _ = load_source(source, args.cache, {})
        result = report["symbols"][symbol]
        assert (start, end) == (result["start_ms"], result["end_ms"])
        bars = aggregate_minutes(minutes)
        full = features(bars)
        all_signals = candidates(bars, full)
        for index in (len(bars)//3, 2*len(bars)//3, len(bars)-12):
            day = bars[index].open_ms//DAY
            session = [b for b in bars[:index+1] if b.open_ms//DAY == day]
            assert session[0].open_ms % DAY == 0
            weight = sum(b.volume for b in session)
            mean = sum((b.high+b.low+b.close)/3*b.volume for b in session)/weight
            variance = sum(b.volume*((b.high+b.low+b.close)/3-mean)**2 for b in session)/weight
            scale = max(D(1), abs(mean))
            assert abs(full[index]["vwap"]-mean) < scale*D("1e-20")
            assert abs(full[index]["sigma"]-variance.sqrt()) < scale*D("1e-20")
            formula_checks += 1
        for length in (len(bars)//3, 2*len(bars)//3, len(bars)-12):
            partial = features(bars[:length])
            assert partial == full[:length]
            expected = [s for s in all_signals if s["decision_ms"] <= bars[length-1].close_ms]
            assert candidates(bars[:length], partial) == expected
            prefix_checks += 1
        assert len(result["results"]) == 24
        rejected = Counter()
        for key, scenario in result["results"].items():
            period = key.split("/")[0]
            partition = ("development_seen", "validation_seen", "test_seen_not_untouched").index(period)
            left, right = result["split_boundaries_ms"][partition:partition+2]
            rejected.update(scenario["rejected"])
            busy = -1
            for trade in scenario["ledger"]:
                ledger_rows += 1
                decision, entry, exit_ = trade["decision_ms"], trade["entry_ms"], trade["exit_ms"]
                assert decision > busy and entry >= decision+60_000
                assert entry < exit_ <= end
                assert left <= decision < entry < exit_ <= right
                assert (decision-1)//DAY == (exit_-1)//DAY
                assert trade["execution_eligible"] is False
                assert D(trade["modeled_stop_risk_usdt"]) <= 10
                assert D(trade["quantity"])*D(trade["entry"]) <= D("1000.000000000000000001")
                pnl = (D(trade["price_pnl_after_slippage_usdt"])-D(trade["fees_usdt"])
                       +D(trade["funding_usdt"]))
                assert abs(D(trade["pnl_usdt"])-pnl) < D("1e-20")
                busy = exit_
        print(symbol, "range", start, end, "splits", result["split_boundaries_ms"],
              "rejections_across_variants", dict(rejected))
    fields = ("pnl_usdt", "net_r", "price_pnl_after_slippage_usdt", "fees_usdt", "funding_usdt")
    for key, scenario in report["combined"].items():
        trades = [{**t, **{field: D(t[field]) for field in fields}}
                  for result in report["symbols"].values() for t in result["results"][key]["ledger"]]
        checked = metrics(trades)
        for field in ("trades", "wins", "pnl_usdt", "mean_usdt", "profit_factor"):
            expected, actual = scenario["metrics"][field], checked[field]
            if actual is None:
                assert expected is None
            else:
                assert abs(D(expected)-D(actual)) < D("1e-20")
    print("VERIFIED", len(report["input_manifest"]), "input hashes;", prefix_checks,
          "real-data prefix checks;", formula_checks, "independent VWAP/sigma checks;",
          ledger_rows, "ledger rows; 24 aggregate scenarios")
    print("Verification checks correctness of this model, NOT profitability or live fills.")


if __name__ == "__main__":
    main()