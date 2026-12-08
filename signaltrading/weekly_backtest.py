"""Public Binance data, as-of daily gainer selection and serial 20x paper account."""

import argparse
from datetime import datetime, timezone
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError

from .candles import CandleGap, rest_candle
from .momentum_research import Lifecycle, MINUTE
from .watch import active_perpetuals, request_json


DAY = 86_400_000


class RateLimited(RuntimeError):
    """Stop the experiment; never bypass exchange limits."""


def cached(path, params, cache):
    key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
    filename = cache / (key + ".json")
    if filename.exists():
        return json.loads(filename.read_text())
    time.sleep(1)
    try:
        value = request_json(path, params)
    except HTTPError as exc:
        if exc.code in (418, 429):
            raise RateLimited(f"Binance HTTP {exc.code}; stop and respect Retry-After={exc.headers.get('Retry-After', 'unspecified')}") from exc
        raise
    filename.write_text(json.dumps(value), encoding="utf-8")
    return value


def get_rows(symbol, interval, start, end, cache, *, mark=False):
    rows, cursor = [], start
    duration = {"1m": MINUTE, "1d": DAY}[interval]
    path = "/fapi/v1/markPriceKlines" if mark else "/fapi/v1/klines"
    while cursor < end:
        batch = cached(path, {"symbol": symbol, "interval": interval,
                              "startTime": cursor, "endTime": end-1, "limit": 1000}, cache)
        if not batch:
            break
        if batch[0][0] < cursor or batch[-1][0] < cursor:
            raise ValueError("Non-advancing historical response")
        rows.extend(batch)
        cursor = batch[-1][0] + duration
    return rows


def select_days(daily, start, end, top=5, minimum=D("10")):
    """At each UTC midnight, rank ONLY the preceding completed UTC day."""
    selection = {}
    for day in range(start, end, DAY):
        ranked = []
        for symbol, rows in daily.items():
            previous = next((row for row in rows if row[0] == day-DAY), None)
            if previous and D(previous[1]) > 0:
                gain = 100 * (D(previous[4])/D(previous[1])-1)
                if gain >= minimum:
                    ranked.append((gain, symbol))
        selection[day] = [{"symbol": symbol, "prior_day_gain_pct": str(gain)}
                          for gain, symbol in sorted(ranked, key=lambda item: (-item[0], item[1]))[:top]]
    return selection


def context(bars, index, minutes):
    """Last two complete UTC-aligned aggregates available at decision, no future."""
    end = bars[index].close_ms // (minutes*MINUTE) * (minutes*MINUTE)
    lookup = {bar.open_ms: bar for bar in bars[max(0, index-3*minutes):index+1]}
    closes = []
    for boundary in (end-minutes*MINUTE, end):
        group = [lookup.get(opened) for opened in range(boundary-minutes*MINUTE, boundary, MINUTE)]
        if any(item is None for item in group):
            return "UNKNOWN"
        closes.append(group[-1].close)
    return "UP" if closes[1] > closes[0] else "DOWN" if closes[1] < closes[0] else "FLAT"


def opportunities(groups, selection, start, end):
    eligible = {day: {item["symbol"] for item in items} for day, items in selection.items()}
    output, audit, gaps = [], [], 0
    for symbol, bars in sorted(groups.items()):
        engine = Lifecycle()
        for i, bar in enumerate(bars):
            try:
                found = engine.consume(bar, bar.close_ms)
            except CandleGap:
                gaps += 1
                if bar.volume > 0:
                    engine.consume(bar, bar.close_ms)
                continue
            for signal in found:
                detected = next(row["bar_close_ms"] for row in reversed(engine.audit)
                                if row["event_id"] == signal["event_id"] and row["to"] == "DETECTED")
                day = signal["decision_ms"] // DAY * DAY
                detection_day = detected // DAY * DAY
                if (start <= detected <= signal["decision_ms"] < end
                        and symbol in eligible.get(day, set())
                        and symbol in eligible.get(detection_day, set())):
                    signal.update(context_5m=context(bars, i, 5), context_15m=context(bars, i, 15),
                                  detection_ms=detected)
                    output.append((bars, i, signal))
        audit.extend(engine.audit)
    return sorted(output, key=lambda item: (item[2]["decision_ms"], item[2]["symbol"], item[2]["side"])), audit, gaps


def trade_path(bars, index, signal, marks, funding, end, fee, slip):
    """Return net notional return; conservative 4% mark adverse forced-close proxy."""
    first, last = index+2, index+31
    if last >= len(bars) or bars[last].close_ms > end:
        return None, "INCOMPLETE_HORIZON"
    window = bars[index:last+1]
    if any(a.close_ms != b.open_ms for a, b in zip(window, window[1:])):
        return None, "DATA_GAP"
    if any(bar.open_ms not in marks for bar in bars[first:last+1]):
        return None, "MARK_GAP"
    direction = D(1) if signal["side"] == "long" else D(-1)
    stop = D(signal["stop"])
    waiting = bars[index+1]
    if (waiting.low <= stop if direction == 1 else waiting.high >= stop):
        return None, "STOP_BEFORE_ENTRY"
    entry = bars[first].open * (1+direction*slip)
    distance = direction*(entry-stop)
    if direction*(entry-D(signal["trigger"])) > D(signal["trigger"])*D(".003"):
        return None, "CHASE"
    if not entry*D(".003") <= distance < entry*D(".04"):
        return None, "STOP_DISTANCE_OR_MARGIN"
    target = entry + direction*2*distance
    forced = entry*(1-direction*D(".04"))
    for bar in bars[first:last+1]:
        mark = marks[bar.open_ms]
        margin_hit = D(mark[3]) <= forced if direction == 1 else D(mark[2]) >= forced
        stopped = bar.low <= stop if direction == 1 else bar.high >= stop
        targeted = bar.high >= target if direction == 1 else bar.low <= target
        if margin_hit:
            raw = min(forced, bar.open) if direction == 1 else max(forced, bar.open)
            reason = "forced_close_proxy"
            break
        if stopped:
            raw = min(stop, bar.open) if direction == 1 else max(stop, bar.open)
            reason = "stop"
            break
        if targeted:
            raw, reason = target, "target"
            break
    else:
        raw, reason = bar.close, "timeout"
    exit_price = raw*(1-direction*slip)
    # Funding at same exit candle boundary is charged conservatively: intrabar exit unknown.
    funding_return = sum((-direction*D(row["fundingRate"])*D(row["markPrice"])/entry
                          for row in funding
                          if bars[first].open_ms <= row["fundingTime"] <= bar.close_ms), D(0))
    net = direction*(exit_price-entry)/entry-fee*(1+exit_price/entry)+funding_return
    return {**signal, "entry_ms": bars[first].open_ms, "exit_ms": bar.close_ms,
            "entry": str(entry), "exit": str(exit_price), "stop": str(stop),
            "target": str(target), "net_notional_return": str(net),
            "funding_notional_return": str(funding_return), "reason": reason}, None


def account(opps, marks, funding, start, end, *, aligned=False, cost=1):
    equity = initial = D("10000000")
    peak, drawdown, busy = equity, D(0), -1
    ledger, rejected = [], {}
    for bars, index, signal in opps:
        reason = None
        if signal["decision_ms"] <= busy:
            reason = "ACCOUNT_OCCUPIED"
        expected = "UP" if signal["side"] == "long" else "DOWN"
        if aligned and (signal["context_5m"] != expected or signal["context_15m"] != expected):
            reason = "CONTEXT_NOT_ALIGNED"
        if equity <= 0:
            reason = "BANKRUPT"
        if reason:
            rejected[reason] = rejected.get(reason, 0)+1
            continue
        trade, reason = trade_path(bars, index, signal, marks[signal["symbol"]],
                                  funding[signal["symbol"]], end, D(".0005")*cost, D(".001")*cost)
        if reason:
            rejected[reason] = rejected.get(reason, 0)+1
            continue
        margin = equity/4
        notional = margin*20
        modeled = notional*D(trade["net_notional_return"])
        # Isolated collateral cap is a simplification; fees/funding are not reconstructed exactly.
        pnl = max(-margin, modeled)
        trade.update(equity_before_vnd=str(equity), margin_vnd=str(margin), notional_vnd=str(notional),
                     pnl_vnd=str(pnl), uncapped_pnl_vnd=str(modeled))
        equity += pnl
        trade["equity_after_vnd"] = str(equity)
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak-equity)/peak)
        busy = trade["exit_ms"]
        ledger.append(trade)
    wins = sum(D(trade["pnl_vnd"]) > 0 for trade in ledger)
    win_rate = D(wins)/len(ledger) if ledger else None
    return {"initial_vnd": str(initial), "final_vnd": str(equity), "net_vnd": str(equity-initial),
            "trades": len(ledger), "wins": wins, "win_rate": str(win_rate) if win_rate is not None else None,
            "max_closed_equity_drawdown_pct": str(100*drawdown),
            "requested_70pct_and_profit_observed": bool(win_rate is not None and win_rate > D(".7") and equity > initial),
            "rejected": rejected, "ledger": ledger}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/weekly-momentum-backtest.json"))
    parser.add_argument("--cache", type=Path, default=Path("data/binance-weekly-cache"))
    parser.add_argument("--end-ms", type=int, help="Exclusive UTC minute boundary for reproducible reruns")
    parser.add_argument("--symbol", help="Single-symbol case study, bypasses market ranking")
    args = parser.parse_args()
    if args.symbol and (not args.symbol.isascii() or not args.symbol.isalnum()
                        or args.symbol != args.symbol.upper() or not args.symbol.endswith("USDT")):
        parser.error("Expected uppercase ASCII USDT symbol")
    args.cache.mkdir(parents=True, exist_ok=True)
    now = request_json("/fapi/v1/time")["serverTime"]
    end = args.end_ms if args.end_ms is not None else now//MINUTE*MINUTE
    if end <= 0 or end % MINUTE or end > now//MINUTE*MINUTE:
        parser.error("end-ms must be a completed UTC minute boundary")
    start = end-7*DAY
    # Include the partial first day and as-of ranking for that day; no future day rankings.
    selection_start = start//DAY*DAY
    metadata = request_json("/fapi/v1/exchangeInfo")
    contracts = active_perpetuals(metadata)
    if args.symbol:
        # Explicit case study only; do not add equities to the crypto ranking universe.
        for item in metadata["symbols"]:
            if (item.get("symbol") == args.symbol and item.get("status") == "TRADING"
                    and item.get("contractType") == "TRADIFI_PERPETUAL"
                    and item.get("quoteAsset") == item.get("marginAsset") == "USDT"):
                contracts[args.symbol] = item
    if args.symbol and args.symbol not in contracts:
        parser.error("Symbol is not an active USDT perpetual")
    symbols = sorted(symbol for symbol, item in contracts.items()
                     if item.get("underlyingType") == "COIN" and symbol not in ("BTCUSDT", "ETHUSDT")
                     and item.get("onboardDate", now) <= selection_start-DAY)
    errors, daily = {}, {}
    if args.symbol:
        symbols = []
    def daily_fetch(symbol):
        try:
            return symbol, get_rows(symbol, "1d", selection_start-DAY, end, args.cache), None
        except RateLimited:
            raise
        except Exception as exc:
            return symbol, [], f"{type(exc).__name__}: {exc}"
    try:
        for symbol in symbols:
            symbol, rows, error = daily_fetch(symbol)
            if error:
                errors[symbol] = error
            else:
                daily[symbol] = rows
    except RateLimited as exc:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"status": "RATE_LIMITED", "reason": str(exc)}, indent=2))
        raise
    if errors:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"status": "INCOMPLETE_UNIVERSE", "errors": errors}, indent=2))
        raise RuntimeError("Universe fetch incomplete; refusing biased ranking. See report.")
    selection = ({day: [{"symbol": args.symbol, "selection": "USER_SELECTED_CASE_STUDY"}]
                  for day in range(selection_start, end, DAY)} if args.symbol
                 else select_days(daily, selection_start, end))
    selected = sorted({item["symbol"] for values in selection.values() for item in values})
    groups, marks, funding, coverage = {}, {}, {}, {}
    for symbol in selected:
        rows = get_rows(symbol, "1m", start-120*MINUTE, end, args.cache)
        groups[symbol] = [rest_candle(symbol, "1m", row) for row in rows]
        mark_rows = get_rows(symbol, "1m", start, end, args.cache, mark=True)
        marks[symbol] = {row[0]: row for row in mark_rows}
        funding[symbol] = cached("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": start,
                                                        "endTime": end-1, "limit": 1000}, args.cache)
        coverage[symbol] = {"candles": len(rows), "mark_candles": len(mark_rows)}
        coverage[symbol]["zero_volume_candles"] = sum(bar.volume == 0 for bar in groups[symbol])
        coverage[symbol]["missing_minute_boundaries"] = sum(
            a.close_ms != b.open_ms for a, b in zip(groups[symbol], groups[symbol][1:]))
        print(f"Loaded {symbol}: {len(rows)} candles", flush=True)
    opps, audit, gaps = opportunities(groups, selection, start, end)
    split = start+5*DAY
    results = {}
    for aligned in (False, True):
        for cost in (1, 2):
            for period, left, right in (("full", start, end), ("development", start, split),
                                        ("holdout", split, end)):
                subset = [item for item in opps if left <= item[2]["detection_ms"] <= item[2]["decision_ms"] < right]
                results[f"{'aligned_5m_15m' if aligned else 'baseline'}/cost_{cost}x/{period}"] = account(
                    subset, marks, funding, left, right, aligned=aligned, cost=cost)
    manifest = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(args.cache.glob("*.json"))}
    report = {"profile": "weekly-lifecycle-account-1", "status": "RESEARCH_ONLY_INSUFFICIENT_EVIDENCE",
              "server_time_ms": now, "start_ms": start, "end_ms": end,
              "start_utc": datetime.fromtimestamp(start/1000, timezone.utc).isoformat(),
              "end_utc": datetime.fromtimestamp(end/1000, timezone.utc).isoformat(),
              "selection": selection, "coverage": coverage, "data_gaps": gaps,
              "selection_mode": "user_selected_case_study" if args.symbol else "prior_day_top5",
              "instrument_metadata": {symbol: {key: contracts[symbol].get(key) for key in
                                       ("contractType", "underlyingType", "quoteAsset", "marginAsset")}
                                      for symbol in selected},
              "audit": audit, "candidates": [item[2] for item in opps], "results": results,
              "dataset_sha256": manifest,
              "limitations": ["Currently active contracts only: survivorship bias",
                              ("User-selected symbol; selection bias, not an independent market-wide test"
                               if args.symbol else "Top5 preceding UTC day >=10%; not rolling intraday all-market ranking"),
                              "1m execution, prior closed 5m/15m directional context; not three execution timeframes",
                              "Isolated proxy 4% adverse mark forced close, NOT Binance liquidation engine",
                              "25% current equity margin, 20x; serial one-position account",
                              "Constant VND/USDT rate; no conversion fees or interest",
                              "OHLC stop-first; no actual quotes, tick/lot rounding or partial fills",
                              "Funding includes full exit candle boundary; intrabar time unknown",
                              "Drawdown is closed equity, excludes intratrade unrealized losses",
                              "Final two days held out; not guaranteed untouched by prior human research",
                              "No optimization to force >70%; small samples cannot validate win-rate stability"]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"start": report["start_utc"], "end": report["end_utc"],
                      "symbols": selected, "candidates": len(opps), "results": {
                          key: {k: v for k, v in value.items() if k != "ledger"}
                          for key, value in results.items()}}, indent=2))


if __name__ == "__main__":
    main()