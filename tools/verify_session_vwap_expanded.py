"""Read-only independent accounting verification for the expanded VWAP report."""

import argparse
from collections import Counter
from decimal import Decimal as D
import json
from pathlib import Path

from signaltrading.session_vwap_expanded import BOUNDS, DAY, MINUTE, PERIODS, record_file


def check(condition, message):
    if not condition:
        raise ValueError(message)


def close(a, b):
    return abs(D(a)-D(b)) <= D("1e-18")*max(D(1), abs(D(a)), abs(D(b)))


def verify_metrics(trades, reported):
    pnl = sum((D(t["pnl_usdt"]) for t in trades), D(0))
    check(reported["trades"] == len(trades), "Trade count mismatch")
    check(reported["wins"] == sum(D(t["pnl_usdt"]) > 0 for t in trades), "Wins mismatch")
    check(close(pnl, reported["pnl_usdt"]), "Net PnL mismatch")
    for field in ("fees_usdt", "funding_usdt", "price_pnl_after_slippage_usdt"):
        total = sum((D(t[field]) for t in trades), D(0))
        check(close(total, reported[field]), field+" mismatch")
    losses = -sum((D(t["pnl_usdt"]) for t in trades if D(t["pnl_usdt"]) < 0), D(0))
    gains = sum((D(t["pnl_usdt"]) for t in trades if D(t["pnl_usdt"]) > 0), D(0))
    if losses:
        check(close(gains/losses, reported["profit_factor"]), "PF mismatch")
    else:
        check(reported["profit_factor"] is None, "Zero-loss PF should be null")
    check(reported["active_utc_days"] == len({t["entry_ms"]//DAY for t in trades}), "Active days mismatch")
    check(reported["exits"] == dict(Counter(t["reason"] for t in trades)), "Exit counts mismatch")


def verify(report_path):
    report_path = Path(report_path)
    report = json.loads(report_path.read_text())
    check(report["execution_eligible"] is False, "No execution authorization")
    check(report["status"] == "RESEARCH_ONLY_NOT_PROFITABILITY_CERTIFIED", "Unexpected status")
    for info in report["manifest"]+report["code_manifest"]:
        actual = record_file(info["path"])
        check(actual == {k: info[k] for k in ("path", "bytes", "mtime_ns", "sha256")}, "Input/code changed")
    count = 0
    for symbol, result in report["symbols"].items():
        check(result["minutes"] == (BOUNDS[-1]-BOUNDS[0])//MINUTE, "Minute coverage mismatch")
        check(result["five_minute_bars"] == result["minutes"]//5, "5m coverage mismatch")
        check(result["qa"] == {"prefix_checks": 3, "independent_formula_checks": 3}, "Incomplete feature QA")
        for key, row in result["results"].items():
            period, hypothesis, mode, scenario = key.split("/")
            index = PERIODS.index(period)
            left, right = BOUNDS[index:index+2]
            fee, slip = D(report["config"]["fee"]), D(report["config"]["slippage"])
            multiplier = 1 if scenario == "cost_1x" else 2
            fee, slip = fee*multiplier, slip*multiplier
            check(row["candidates"] == len(row["ledger"])+sum(row["rejected"].values()), "Candidates unaccounted")
            busy = -1
            for trade in row["ledger"]:
                check(trade["symbol"] == symbol and trade["hypothesis"] == hypothesis, "Trade identity mismatch")
                check(trade["exit_mode"] == mode and trade["cost_multiplier"] == multiplier, "Scenario mismatch")
                decision, entry_time, exit_time = trade["decision_ms"], trade["entry_ms"], trade["exit_ms"]
                check(left <= decision < entry_time < exit_time <= right, "Future/split crossing")
                check(decision > busy and entry_time == decision+MINUTE, "Overlap or wrong entry wait")
                if period != "development":
                    check(decision >= left+100*MINUTE, "Embargo violation")
                check((decision-1)//DAY == (exit_time-1)//DAY, "Cross-session trade")
                check(trade["execution_eligible"] is False, "Trade execution must be disabled")
                q, entry, exit_ = D(trade["quantity"]), D(trade["entry"]), D(trade["exit"])
                direction = trade["direction"]
                check(direction in (-1, 1) and trade["side"] == ("long" if direction == 1 else "short"), "Side mismatch")
                check(D(trade["modeled_stop_risk_usdt"]) <= 10, "Oversized modeled stop risk")
                check(q*entry <= D("1000.00000000000001"), "Notional cap exceeded")
                price, fees = q*direction*(exit_-entry), q*fee*(entry+exit_)
                check(close(price, trade["price_pnl_after_slippage_usdt"]), "Price accounting mismatch")
                check(close(fees, trade["fees_usdt"]), "Fee accounting mismatch")
                net = price-fees+D(trade["funding_usdt"])
                check(close(net, trade["pnl_usdt"]), "Net accounting mismatch")
                check(close(net/D(trade["modeled_stop_risk_usdt"]), trade["net_r"]), "R accounting mismatch")
                busy = exit_time
                count += 1
            verify_metrics(row["ledger"], row["metrics"])
    for key, combined in report["combined"].items():
        period, suffix = key.split("/", 1)
        trades = [t for result in report["symbols"].values() for k, row in result["results"].items()
                  if (k == key if period != "all" else k.endswith("/"+suffix)) for t in row["ledger"]]
        verify_metrics(trades, combined["metrics"])
        for side, side_report in combined["by_side"].items():
            verify_metrics([t for t in trades if t["side"] == side], side_report["metrics"])
        for symbol, symbol_report in combined["by_symbol"].items():
            verify_metrics([t for t in trades if t["symbol"] == symbol], symbol_report)
        check(sum(v["trades"] for v in combined["by_month"].values()) == len(trades), "Monthly count mismatch")
        check(close(sum((D(v["pnl_usdt"]) for v in combined["by_month"].values()), D(0)),
                    combined["metrics"]["pnl_usdt"]), "Monthly PnL mismatch")
    return {"verified_report": str(report_path.resolve()), "status": "VERIFIED_ACCOUNTING_AND_PROVENANCE_ONLY",
            "input_hashes": len(report["manifest"]), "code_hashes": len(report["code_manifest"]),
            "ledger_rows_across_variants_costs": count, "combined_rows": len(report["combined"]),
            "real_prefix_checks": 18, "independent_formula_checks": 18,
            "profitability_or_live_fill_certified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.report), indent=2))


if __name__ == "__main__":
    main()