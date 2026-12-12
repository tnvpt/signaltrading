"""Tests for the small-capital futures profile."""

import unittest
from decimal import Decimal as D

from signaltrading.capital_profile import CapitalProfile


class ProfileTests(unittest.TestCase):
    def test_capital_and_budget_conversion(self):
        profile = CapitalProfile(capital_vnd=10_000_000, vnd_per_usdt=D("25000"))
        self.assertEqual(profile.capital_usdt, D("400"))
        self.assertEqual(profile.risk_budget_usdt, D("2.0"))
        self.assertEqual(profile.daily_stop_usdt, D("8"))
        self.assertEqual(profile.max_drawdown_usdt, D("40"))

    def test_default_profile_is_conservative(self):
        profile = CapitalProfile()
        self.assertLess(profile.max_stop_distance, D("0.1"))
        self.assertLess(profile.max_gross_leverage, D(profile.exchange_leverage))
        self.assertGreater(profile.capital_usdt, D("300"))

    def test_position_sized_from_risk(self):
        profile = CapitalProfile(capital_vnd=10_000_000, vnd_per_usdt=D("25000"))
        plan = profile.position_plan("100", "96")
        self.assertTrue(plan["accepted"])
        self.assertEqual(plan["direction"], 1)
        self.assertEqual(plan["notional_usdt"], D("50"))
        self.assertEqual(plan["risk_usdt"], D("2.0"))
        self.assertEqual(plan["margin_usdt"], D("10"))
        self.assertEqual(plan["effective_leverage"], D("0.125"))

    def test_short_direction_and_risk(self):
        profile = CapitalProfile(capital_vnd=10_000_000, vnd_per_usdt=D("25000"))
        plan = profile.position_plan("100", "104")
        self.assertTrue(plan["accepted"])
        self.assertEqual(plan["direction"], -1)
        self.assertEqual(plan["risk_usdt"], D("2.0"))

    def test_gross_cap_limits_notional(self):
        profile = CapitalProfile(capital_vnd=10_000_000, vnd_per_usdt=D("25000"))
        plan = profile.position_plan("100", "99", gross_notional="350")
        self.assertTrue(plan["accepted"])
        self.assertEqual(plan["notional_usdt"], D("50"))
        plan = profile.position_plan("100", "99", gross_notional="399")
        self.assertFalse(plan["accepted"])
        self.assertEqual(plan["reason"], "BELOW_MIN_NOTIONAL")

    def test_min_notional_rejects_tiny_order(self):
        profile = CapitalProfile(capital_vnd=1_000_000, vnd_per_usdt=D("25000"),
                                 min_notional_usdt=D("5"))
        plan = profile.position_plan("100", "95")
        self.assertFalse(plan["accepted"])
        self.assertEqual(plan["reason"], "BELOW_MIN_NOTIONAL")

    def test_stop_too_wide_for_liquidation_is_rejected(self):
        profile = CapitalProfile(capital_vnd=10_000_000, vnd_per_usdt=D("25000"))
        plan = profile.position_plan("100", "80")
        self.assertFalse(plan["accepted"])
        self.assertEqual(plan["reason"], "STOP_TOO_WIDE_FOR_LEVERAGE")
        self.assertLess(plan["liquidation_price"], D("100"))

    def test_risk_checks_block_after_daily_loss_and_drawdown(self):
        profile = CapitalProfile(capital_vnd=10_000_000, vnd_per_usdt=D("25000"))
        self.assertTrue(profile.risk_checks("400", "400", "400")["allow_new_entries"])
        self.assertFalse(profile.risk_checks("390", "400", "400")["allow_new_entries"])
        self.assertFalse(profile.risk_checks("350", "400", "400")["allow_new_entries"])

    def test_invalid_configuration_is_rejected(self):
        for kwargs in ({"capital_vnd": 0},
                       {"risk_per_trade": D("0.03"), "daily_stop": D("0.02")},
                       {"max_positions": 0},
                       {"exchange_leverage": 0},
                       {"max_gross_leverage": D("0")},
                       {"maintenance_margin_rate": D("0.2")},
                       {"stop_to_liquidation_buffer": D("2")},
                       {"min_notional_usdt": D("0")}):
            with self.assertRaises(ValueError):
                CapitalProfile(**kwargs)


if __name__ == "__main__":
    unittest.main()
