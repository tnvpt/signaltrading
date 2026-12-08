"""Opt-in experimental M5/M1 WATCH_ONLY scanner. Never places orders."""

import argparse
import asyncio
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import time

from .candles import CandleGap, rest_candle
from .m1_pullback import Config, MINUTE, Pullback, rounded
from .m1_risk import Costs, size, unit_plan
from .notifications import WatchStore, deliver_one, telegram_config
from .watch import active_perpetuals, request_json


class AlertStore(WatchStore):
    def put(self, signal, text, chats=()):
        with self.db:
            previous = self.db.execute("SELECT 1 FROM observations WHERE id=?", (signal["setup_id"],)).fetchone()
            if previous:
                return False
            self.db.execute("INSERT INTO observations VALUES (?,?)",
                            (signal["setup_id"], json.dumps(signal, default=str)))
            for chat in chats:
                if self.db.execute("SELECT 1 FROM disabled_destinations WHERE chat=?", (chat,)).fetchone():
                    continue
                pending = self.db.execute("SELECT count(*) FROM outbox WHERE status IN ('PENDING','RETRY_WAIT','IN_FLIGHT')").fetchone()[0]
                self.db.execute("INSERT OR IGNORE INTO outbox(observation_id,chat,text,deadline,status) VALUES(?,?,?,?,?)",
                                (signal["setup_id"], chat, text, signal["expires_ms"],
                                 "PENDING" if pending < 100 else "DELIVERY_DROPPED"))
        return True


def instrument(contract):
    filters = {item["filterType"]: item for item in contract["filters"]}
    lot = filters.get("MARKET_LOT_SIZE", filters.get("LOT_SIZE"))
    if not lot or D(lot["stepSize"]) <= 0:
        lot = filters["LOT_SIZE"]
    result = {"tick": D(filters["PRICE_FILTER"]["tickSize"]),
              "step": D(lot["stepSize"]), "minimum": D(lot["minQty"]),
              "max_quantity": D(lot["maxQty"]),
              "min_notional": D(filters["MIN_NOTIONAL"].get("notional", "0"))}
    if any(not v.is_finite() or v <= 0 for v in result.values()):
        raise ValueError("Missing/invalid instrument filters")
    return result


def universe(metadata, tickers, limit=12, symbols=None):
    contracts = active_perpetuals(metadata)
    eligible = {s: c for s, c in contracts.items() if c.get("underlyingType") == "COIN"
                and s.isascii() and s.isalnum()}
    if symbols:
        if not set(symbols) <= eligible.keys():
            raise ValueError("Inactive or non-coin perpetual requested")
        selected = tuple(dict.fromkeys(symbols))
    else:
        scores = {}
        for row in tickers:
            if row.get("symbol") in eligible:
                volume = D(row["quoteVolume"])
                if volume.is_finite() and volume >= 10_000_000:
                    scores[row["symbol"]] = volume
        selected = tuple(sorted(scores, key=lambda s: (-scores[s], s))[:limit])
    if not selected:
        raise ValueError("No eligible liquid instruments")
    return {s: instrument(eligible[s]) for s in selected}


def render(signal):
    def stamp(ms):
        return datetime.fromtimestamp(ms/1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    paper = signal["paper"]
    return (f"WATCH_ONLY / EXPERIMENTAL · {signal['symbol']} · {signal['side'].upper()}\n"
            f"M5 structure / M1 {signal['pattern']} / {signal['mode']}\n"
            f"Chưa chứng minh lợi thế; KHÔNG phải lệnh giao dịch.\n"
            f"Xác nhận: {stamp(signal['decision_ms'])}\n"
            f"Hết hạn: {stamp(signal['expires_ms'])}\n"
            f"Tham chiếu: {signal['trigger']} | Snapshot: {signal['snapshot_price']}\n"
            f"SL: {signal['stop']} | TP: {signal['target']} | Net R mô hình: {D(signal['net_rr']):.2f}\n"
            f"Khối lượng mô phỏng: {paper['quantity']} | Rủi ro: {paper['stressed_loss']:.4f} USDT\n"
            f"Mô phỏng isolated {paper['leverage']}x; thanh lý/depth CHƯA XÁC MINH\n"
            f"Mỗi cảnh báo độc lập; chưa kiểm tra tổng rủi ro các vị thế đang mở.\n"
            f"Bỏ qua nếu giá vượt biên {signal['min_price']}..{signal['max_price']}, "
            f"SL đã chạm, hết hạn hoặc dữ liệu trễ. Không theo dõi tài khoản.\n"
            f"https://www.binance.com/en/futures/{signal['symbol']}\n"
            f"ID {signal['setup_id'][:16]}")


def preview(signal, quote, metadata, now_ms, equity, costs=None):
    if not signal["decision_ms"] <= now_ms < signal["expires_ms"]:
        return None, "EXPIRED"
    when = quote.get("time")
    if type(when) is not int or not 0 <= now_ms - when <= 3000:
        return None, "STALE_QUOTE"
    bid, ask = D(quote["bidPrice"]), D(quote["askPrice"])
    if not bid.is_finite() or not ask.is_finite() or not 0 < bid <= ask:
        return None, "INVALID_QUOTE"
    if (ask-bid)/((ask+bid)/2) > D(".0005"):
        return None, "WIDE_SPREAD"
    if quote.get("symbol") != signal["symbol"]:
        return None, "WRONG_SYMBOL"
    d = signal["direction"]
    reference = ask if d == 1 else bid
    trigger, atr = D(signal["trigger"]), D(signal["atr"])
    drift = min(D(".1")*atr, D(".001")*trigger)
    if abs(reference-trigger) > drift:
        return None, "PRICE_MOVED"
    if D(quote["askQty"] if d == 1 else quote["bidQty"]) <= 0:
        return None, "NO_TOP_LIQUIDITY"
    plan, reason = unit_plan(signal, reference, costs)
    if reason:
        return None, reason
    paper, reason = size(plan, equity, metadata["step"], metadata["minimum"], metadata["min_notional"])
    if reason:
        return None, reason
    if (paper["quantity"] > metadata["max_quantity"]
            or paper["quantity"] > D(quote["askQty"] if d == 1 else quote["bidQty"])):
        return None, "INSUFFICIENT_TOP_LIQUIDITY"
    return {**signal, "snapshot_price": str(reference), "snapshot_ms": when,
            "min_price": str(rounded(trigger-drift, metadata["tick"], up=True)),
            "max_price": str(rounded(trigger+drift, metadata["tick"])),
            "net_rr": str(plan["net_rr"]), "paper": paper,
            "costs_assumed": {"fee_per_side": str((costs or Costs()).fee),
                              "slippage_per_side": str((costs or Costs()).slip)},
            "status": "WATCH_ONLY", "execution_eligible": False}, None


class Scanner:
    def __init__(self, instruments, mode="break"):
        self.instruments = instruments
        self.mode = mode
        self.warm_boundary = {}
        self.engines = {}

    def update(self, symbol, bars, boundary, *, startup=False):
        if not bars or bars[-1].close_ms != boundary:
            self.engines.pop(symbol, None)
            self.warm_boundary.pop(symbol, None)
            raise CandleGap("Tail does not reach last closed minute")
        engine = self.engines.get(symbol)
        if engine is None:
            engine = self.engines[symbol] = Pullback(self.instruments[symbol]["tick"], Config(mode=self.mode))
            startup = True
        found = None
        try:
            for bar in bars:
                if engine.history and bar.open_ms < engine.history[-1].open_ms:
                    continue
                if (engine.history and bar.open_ms == engine.history[-1].open_ms
                        and bar != engine.history[-1]):
                    raise CandleGap("CLOSED_BAR_CONFLICT:"+json.dumps({
                        "previous": engine.history[-1].record(), "incoming": bar.record()}, sort_keys=True))
                result = engine.consume(bar)
                if not startup and result and result["decision_ms"] == boundary:
                    found = result
        except (CandleGap, ValueError):
            self.engines.pop(symbol, None)
            self.warm_boundary.pop(symbol, None)
            raise
        if startup:
            engine.setup = None  # Never revive a setup partially built during REST warmup.
            self.warm_boundary[symbol] = boundary
        if found and found["detection_ms"] < self.warm_boundary.get(symbol, boundary):
            return None
        return found


def scan_cycle(scanner, store, output, equity, chats=(), *, fetch=request_json):
    sent = time.time_ns()//1_000_000
    server = fetch("/fapi/v1/time")["serverTime"]
    received = time.time_ns()//1_000_000
    if type(server) is not int or received-sent > 2000:
        raise ValueError("Uncertain exchange clock")
    offset = server-(sent+received)//2
    if abs(offset) > 5000:
        raise ValueError("Exchange/local clock skew exceeds 5s")
    boundary = server//MINUTE*MINUTE
    statuses = []
    for symbol in scanner.instruments:
        try:
            rows = fetch("/fapi/v1/klines", {"symbol": symbol, "interval": "1m", "limit": 350, "endTime": boundary-1})
            bars = [rest_candle(symbol, "1m", row) for row in rows]
            signal = scanner.update(symbol, bars, boundary)
            engine = scanner.engines[symbol]
            status = {"symbol": symbol, "boundary": boundary, "bars": len(bars),
                      "context": engine.context.trend(engine.config.warmup),
                      "setup_state": engine.setup["state"] if engine.setup else None,
                      "status": "WARM_OR_NO_SIGNAL"}
            if signal:
                quote = fetch("/fapi/v1/ticker/bookTicker", {"symbol": symbol})
                now = time.time_ns()//1_000_000+offset
                ready, reason = preview(signal, quote, scanner.instruments[symbol], now, equity)
                if ready:
                    text = render(ready)
                    if store.put(ready, text, chats):
                        with output.open("a", encoding="utf-8") as handle:
                            handle.write(json.dumps(ready, default=str)+"\n")
                        print(text, flush=True)
                    status["status"] = "WATCH_ONLY"
                else:
                    status["status"] = reason
            statuses.append(status)
        except CandleGap as exc:
            statuses.append({"symbol": symbol, "status": "DATA_INVALID", "reason": str(exc)})
        time.sleep(.15)
    return statuses


async def monitor(args):
    if args.telegram and not args.experimental_watch:
        raise ValueError("Only explicitly authorized experimental WATCH_ONLY delivery is supported; use --experimental-watch")
    token, chats = telegram_config(env_file=args.env_file) if args.telegram else (None, ())
    metadata = await asyncio.to_thread(request_json, "/fapi/v1/exchangeInfo")
    tickers = await asyncio.to_thread(request_json, "/fapi/v1/ticker/24hr") if not args.symbols else []
    instruments = universe(metadata, tickers, args.top, args.symbols)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output/"sessions.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"started_ms": time.time_ns()//1_000_000,
                    "mode": args.mode, "config_hash": Config(mode=args.mode).digest,
                    "symbols": instruments, "paper_equity": args.equity,
                    "telegram_enabled": bool(chats), "orders_enabled": False}, default=str)+"\n")
    store = AlertStore(args.output/"watch.sqlite3")
    # No old pending signal is valid after fresh warmup/reconnect.
    store.expire(time.time_ns()//1_000_000, unhealthy=True)
    scanner = Scanner(instruments, args.mode)
    started, cycles = time.monotonic(), 0
    try:
        while True:
            cycle = time.monotonic()
            try:
                statuses = scan_cycle(scanner, store, args.output/"signals.jsonl", args.equity, chats)
            except Exception:
                scanner.engines.clear()
                store.expire(time.time_ns()//1_000_000, unhealthy=True)
                raise  # No region/rate-limit bypass or blind retry.
            print(json.dumps({"type": "scan_status", "symbols": statuses, "orders_enabled": False}), flush=True)
            with (args.output/"status.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"observed_ms": time.time_ns()//1_000_000, "symbols": statuses})+"\n")
            if token:
                if any(row["status"] == "DATA_INVALID" for row in statuses):
                    store.expire(time.time_ns()//1_000_000, unhealthy=True)
                for _ in range(100):
                    if await deliver_one(store, token, chats) is None:
                        break
                    await asyncio.sleep(1.1)
            cycles += 1
            if args.once or (args.duration and time.monotonic()-started >= args.duration):
                break
            # Poll soon after exchange minute boundary; no synthetic subminute timing claim.
            elapsed = time.monotonic()-cycle
            delay = 60-time.time()%60+1.5
            await asyncio.sleep(max(1.0, delay if elapsed < 60 else 1.0))
    finally:
        store.close()
    print(json.dumps({"type": "scan_complete", "cycles": cycles, "orders_enabled": False}), flush=True)
    return cycles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", nargs="+")
    parser.add_argument("--top", type=int, default=12)
    parser.add_argument("--mode", choices=("break", "retest"), default="break")
    parser.add_argument("--equity", type=D, default=D(128), help="Paper equity only, not actual account")
    parser.add_argument("--output", type=Path, default=Path("data/m1-watch"))
    parser.add_argument("--duration", type=int, default=120)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--telegram", action="store_true")
    parser.add_argument("--experimental-watch", action="store_true")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    if (not 1 <= args.top <= 20 or args.duration < 0 or not args.equity.is_finite()
            or args.equity <= 0 or args.symbols and len(args.symbols) > 20):
        parser.error("Invalid bounded scanner configuration")
    try:
        asyncio.run(monitor(args))
    except (ValueError, OSError) as exc:
        # Telegram transport sanitizes its own errors; never print secrets/config.
        parser.exit(2, f"Scanner stopped: {type(exc).__name__}\n")


if __name__ == "__main__":
    main()