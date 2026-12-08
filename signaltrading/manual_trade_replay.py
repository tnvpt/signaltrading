"""Read-only public candle replay for a user-supplied historical LONG trade."""

import argparse
from datetime import datetime
from decimal import Decimal as D
import json
from pathlib import Path

from .weekly_backtest import MINUTE, cached, get_rows
from .watch import request_json


def evaluate(rows, entered_ms, end_ms, entry, stop, target, quantity, fee=D(".0005")):
    if not 0 < stop < entry < target or quantity <= 0 or fee < 0:
        raise ValueError("Invalid LONG price/quantity/fee")
    expected = entered_ms//MINUTE*MINUTE
    eligible = [row for row in rows if expected <= row[0] < end_ms]
    if not eligible:
        return {"status": "NO_COMPLETED_COVERAGE"}
    partial = None
    last = None
    for row in eligible:
        if row[0] != expected:
            return {"status": "INCOMPLETE_COVERAGE", "missing_open_ms": expected}
        expected += MINUTE
        high, low = D(row[2]), D(row[3])
        hits = [name for name, hit in (("SL", low <= stop), ("TP", high >= target)) if hit]
        if row[0] < entered_ms:
            partial = {"open_ms": row[0], "high": str(high), "low": str(low), "touches": hits}
            if hits:
                return {"status": "AMBIGUOUS_ENTRY_MINUTE", "entry_minute": partial,
                        "reason": "Touch may precede fill; trade/tick data required"}
            continue
        last = row
        if hits:
            if len(hits) == 2:
                return {"status": "AMBIGUOUS_SL_TP_ORDER", "touch_bar_open_ms": row[0]}
            price = stop if hits[0] == "SL" else target
            gross = quantity*(price-entry)
            return {"status": "LEVEL_TOUCHED_NOT_FILL_CONFIRMED", "level": hits[0],
                    "touch_bar_open_ms": row[0], "gross_at_level_usdt": str(gross),
                    "net_at_level_assumed_fees_usdt": str(gross-quantity*fee*(entry+price)),
                    "entry_minute": partial}
    if expected != end_ms:
        return {"status": "INCOMPLETE_COVERAGE", "missing_open_ms": expected}
    if last is None:
        return {"status": "ONLY_PARTIAL_ENTRY_MINUTE", "entry_minute": partial}
    close = D(last[4])
    gross = quantity*(close-entry)
    return {"status": "NEITHER_LEVEL_TOUCHED_THROUGH_COVERAGE", "last_closed_bar_ms": last[0]+MINUTE,
            "last_close": str(close), "gross_mark_to_last_close_usdt": str(gross),
            "net_if_closed_at_last_close_assumed_fees_usdt": str(gross-quantity*fee*(entry+close)),
            "entry_minute": partial}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entered-at", required=True, help="Timezone-aware ISO assumed fill timestamp")
    parser.add_argument("--entry", type=D, required=True)
    parser.add_argument("--stop", type=D, required=True)
    parser.add_argument("--target", type=D, required=True)
    parser.add_argument("--quantity", type=D, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    stamp = datetime.fromisoformat(args.entered_at)
    if stamp.utcoffset() is None:
        parser.error("Explicit timezone required")
    entered = int(stamp.timestamp()*1000)
    now = request_json("/fapi/v1/time")["serverTime"]
    end = now//MINUTE*MINUTE
    if entered >= end:
        parser.error("No complete post-entry minute yet")
    cache = Path("data/manual-trade-cache")
    cache.mkdir(parents=True, exist_ok=True)
    start = entered//MINUTE*MINUTE
    last_rows = get_rows("BTCUSDT", "1m", start, end, cache)
    mark_rows = get_rows("BTCUSDT", "1m", start, end, cache, mark=True)
    funding = cached("/fapi/v1/fundingRate", {"symbol": "BTCUSDT", "startTime": entered,
                                            "endTime": end-1, "limit": 1000}, cache)
    report = {"symbol": "BTCUSDT", "assumed_entry_time": args.entered_at, "entry": str(args.entry),
              "stop": str(args.stop), "target": str(args.target), "quantity": str(args.quantity),
              "observed_server_ms": now, "coverage_end_ms": end,
              "results": {name: evaluate(rows, entered, end, args.entry, args.stop, args.target, args.quantity)
                          for name, rows in (("last_price", last_rows), ("mark_price", mark_rows))},
              "funding_records_in_observation_window": funding,
              "raw_last": last_rows, "raw_mark": mark_rows,
              "limitations": ["Order History timestamp assumed fill time; verify Trade History",
                              "No exchange account access; no actual fill/position result confirmed",
                              "TP/SL assumed active immediately after entry; activation times unknown",
                              "Last/Mark touch scenarios differ; trigger basis unknown",
                              "0.05% fee per side assumed, not actual maker/taker fee",
                              "Market stop/TP execution slippage, liquidation, funding excluded from net estimate",
                              "Mark-price PnL hypothetical; actual market fills execute against traded quotes",
                              "Open/closed real position state cannot be inferred from this replay"]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if not key.startswith("raw_")}, indent=2))


if __name__ == "__main__":
    main()