"""Describe frozen simulation ledgers; never optimizes parameters or places orders."""

import argparse
from collections import defaultdict
from decimal import Decimal as D
import json
from pathlib import Path


def summarize(trades):
    pnls = [D(t["pnl_vnd"]) for t in trades]
    positive = sum((p for p in pnls if p > 0), D(0))
    negative = -sum((p for p in pnls if p < 0), D(0))
    components = all("modeled_exposure" in t and "fees_per_unit" in t for t in trades)
    result = {"trades": len(trades), "wins": sum(p > 0 for p in pnls),
              "net_vnd": str(sum(pnls, D(0))),
              "profit_factor": str(positive/negative) if negative else None,
              "mean_net_r_excludes_funding": str(sum((D(t["net_r"]) for t in trades), D(0))/len(trades)) if trades else None,
              "component_coverage": components and bool(trades)}
    if components and trades:
        fee = sum((D(t["modeled_exposure"])*D(t["fees_per_unit"]) for t in trades), D(0))
        slip = sum((D(t["modeled_exposure"])*D(t["slippage_drag_per_unit"]) for t in trades), D(0))
        funding = sum((D(t["funding_vnd"]) for t in trades), D(0))
        gross = sum((D(t["modeled_exposure"])*D(t["gross_after_slippage_per_unit"]) for t in trades), D(0))
        residual = sum(pnls, D(0))-(gross-fee+funding)
        result.update(fees_vnd=str(fee), slippage_drag_vnd=str(slip), funding_vnd=str(funding),
                      gross_after_slippage_vnd=str(gross), reconciliation_residual_vnd=str(residual),
                      reconciled=abs(residual) < D(".000001"))
    return result


def diagnose(reports):
    groups = defaultdict(list)
    for report in reports:
        for scenario, result in report["results"].items():
            for trade in result["ledger"]:
                prefix = report["variant"], scenario
                for dimension, value in (("all", "all"), ("side", trade["side"]),
                                         ("exit", trade["reason"]), ("symbol", report["symbol"])):
                    groups[prefix+(dimension, value)].append(trade)
    return {"status": "DESCRIPTIVE_DEVELOPMENT_ONLY", "independent_symbol_accounts": True,
            "limitations": ["Pooled PnL is not one funded portfolio return",
                            "Stop exit is not proof of false breakout or stop hunting",
                            "Slippage drag uses actual modeled path, not a zero-cost counterfactual strategy",
                            "No confidence interval or out-of-sample qualification"],
            "groups": {"/".join(key): summarize(value) for key, value in sorted(groups.items())}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve() in {p.resolve() for p in args.input}:
        parser.error("Cannot overwrite source")
    reports = []
    for path in args.input:
        reports.extend(json.loads(path.read_text()))
    result = diagnose(reports)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    for key, value in result["groups"].items():
        if "/all/" in key or "/side/" in key or "/exit/" in key:
            print(key, value)


if __name__ == "__main__":
    main()