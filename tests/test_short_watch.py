from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest

from signaltrading.candles import Candle, CandleGap
from signaltrading.notifications import WatchStore, render_watch
from signaltrading.short_watch import MIN_HISTORY, PROFILE, ShortWatchEngine, five_minute_bars


MINUTE = 60_000


def minute(index, opening="100", high="101", low="99", close="100", volume="1"):
    return Candle("BTCUSDT", "1m", index*MINUTE, (index+1)*MINUTE,
                  *map(D, (opening, high, low, close, volume)))


def pump_history():
    bars = [minute(index, high="100", low="100") for index in range(240)]
    for index in range(240, 255):
        opening, close, high = (("100", "101", "101") if index < 245 else
                                ("101", "102", "102") if index < 250 else
                                ("102", "104", "108"))
        bars.append(minute(index, opening, high, opening, close))
    return bars


def warmed_engine():
    engine = ShortWatchEngine()
    for bar in pump_history():
        engine.consume(bar, bar.close_ms, historical=True)
    return engine


class ShortWatchTests(unittest.TestCase):
    def test_five_minute_bars_use_only_complete_aligned_groups(self):
        bars = [minute(index) for index in range(1, 11)]
        five = five_minute_bars(bars)
        self.assertEqual(len(five), 1)
        self.assertEqual((five[0].open_ms, five[0].close_ms), (5*MINUTE, 10*MINUTE))
        self.assertEqual((five[0].open, five[0].high, five[0].low, five[0].close,
                          five[0].volume), tuple(map(D, ("100", "101", "99", "100", "5"))))

    def test_closed_rejection_emits_non_actionable_short_and_deduplicates(self):
        engine = warmed_engine()
        bar = minute(255, "104", "105", "101.4", "101.5")
        watch = engine.consume(bar, bar.close_ms)
        self.assertIsNotNone(watch)
        self.assertEqual(watch["profile"], PROFILE)
        self.assertEqual(watch["kind"], "WATCH_SHORT_REVERSAL")
        self.assertEqual(watch["pump_close_ms"], 255*MINUTE)
        self.assertEqual(D(watch["pump_pct"]), D(4))
        self.assertEqual(D(watch["reference_high"]), D(108))
        self.assertEqual(watch["score"], 4)
        self.assertFalse(watch["actionable"])
        self.assertEqual(watch["expires_ms"], bar.close_ms+30_000)
        self.assertIsNone(engine.consume(bar, bar.close_ms))
        following = minute(256, "101.5", "103", "100", "100.1")
        self.assertIsNone(engine.consume(following, following.close_ms))
        text = render_watch(watch)
        self.assertIn("Theo dõi SHORT", text)
        self.assertIn("Cao (4/4)", text)
        self.assertIn("https://www.binance.com/en/futures/BTCUSDT", text)

    def test_historical_zero_volume_and_insufficient_history_never_alert(self):
        engine = ShortWatchEngine()
        for bar in pump_history():
            self.assertIsNone(engine.consume(bar, bar.close_ms, historical=True))
        self.assertEqual(len(engine.minutes["BTCUSDT"]), MIN_HISTORY)
        bar = minute(255, "104", "105", "101.4", "101.5")
        self.assertIsNone(engine.consume(bar, bar.close_ms, historical=True))
        self.assertEqual(engine.last_watch, {})
        engine = warmed_engine()
        zero_volume = minute(255, "104", "105", "101.4", "101.5", "0")
        self.assertIsNone(engine.consume(zero_volume, zero_volume.close_ms))
        self.assertIsNone(ShortWatchEngine().consume(bar, bar.close_ms))

    def test_requires_closed_one_minute_candles_and_continuous_history(self):
        engine = ShortWatchEngine()
        first = minute(0)
        with self.assertRaises(ValueError):
            engine.consume(first, first.close_ms-1)
        wrong_interval = Candle("BTCUSDT", "5m", 0, 5*MINUTE,
                                *map(D, ("100", "101", "99", "100", "1")))
        with self.assertRaises(ValueError):
            engine.consume(wrong_interval, wrong_interval.close_ms)
        engine.consume(first, first.close_ms)
        self.assertIsNone(engine.consume(first, first.close_ms))
        with self.assertRaises(CandleGap):
            engine.consume(minute(0, close="100.5"), first.close_ms)
        with self.assertRaises(CandleGap):
            engine.consume(minute(2), 3*MINUTE)

    def test_flat_history_does_not_emit(self):
        engine = ShortWatchEngine()
        for index in range(MIN_HISTORY+10):
            bar = minute(index)
            self.assertIsNone(engine.consume(bar, bar.close_ms))

    def test_reconnect_and_checkpoint_preserve_cooldown(self):
        engine = warmed_engine()
        bar = minute(255, "104", "105", "101.4", "101.5")
        watch = engine.consume(bar, bar.close_ms)
        self.assertIsNotNone(watch)
        cooldown = dict(engine.last_watch)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"watch.sqlite3"
            store = WatchStore(path)
            try:
                store.commit(engine, watch, ("1",))
                self.assertEqual(store.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 1)
            finally:
                store.close()
            store = WatchStore(path)
            try:
                self.assertEqual(store.load().last_watch, cooldown)
            finally:
                store.close()
        engine.reset_series()
        self.assertEqual(engine.minutes, {})
        self.assertEqual(engine.last_watch, cooldown)


if __name__ == "__main__":
    unittest.main()