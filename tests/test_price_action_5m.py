import unittest

from signaltrading.price_action import Bar
from signaltrading.price_action_5m import DAY, hourly_trend, margin_account, select_universes


class UniverseTests(unittest.TestCase):
    def test_selection_uses_previous_day_only(self):
        daily = {"AUSDT": [[0, "1", "1", "1", "2", "0", 0, "60000000"], [DAY, "1", "1", "1", "9", "0", 0, "1"]],
                 "BUSDT": [[0, "1", "1", "1", "1.1", "0", 0, "90000000"]]}
        chosen = select_universes(daily, DAY, 2 * DAY)[DAY]
        self.assertEqual(chosen["top_volume"], ["BUSDT", "AUSDT"])
        self.assertEqual(chosen["top_gainers"], ["AUSDT", "BUSDT"])


class AccountTests(unittest.TestCase):
    def test_liquidation_when_adverse_move_beats_margin(self):
        trade = {"entry_ms": 0, "exit_ms": 1, "risk_pct": 0.03, "mae_pct": 0.03, "net_r": -1.0, "symbol": "X"}
        safe = margin_account([trade], 5)
        liquidated = margin_account([trade], 50)
        self.assertEqual((safe["liquidations"], safe["final_equity"]), (0, 9850.0))
        self.assertEqual(liquidated["liquidations"], 1)
        self.assertEqual(liquidated["final_equity"], 10_000 - 1000 - 0.005 * 50_000)


class HourlyTrendTests(unittest.TestCase):
    def test_no_trend_before_first_hour_closes(self):
        bars = [Bar(i * 300_000, 1, 1, 1, 1, 1) for i in range(24)]
        self.assertEqual(hourly_trend(bars)[:11], [0] * 11)


if __name__ == "__main__":
    unittest.main()
