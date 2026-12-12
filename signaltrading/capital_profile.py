"""Small-capital risk profile for Binance USDⓈ-M futures.

The profile converts a VND account to USDT, caps risk per trade, rejects trades
that cannot be sized above the exchange minimum, and checks that a structural
stop is far enough inside the isolated-liquidation distance. It is a planning
and validation tool, not a guarantee that a position is safe.

All monetary math uses Decimal. Exchange rules (minimum notional, maintenance
margin tiers, fee tiers) change; the defaults are conservative research
assumptions and must be re-checked before live use.
"""

from dataclasses import dataclass
from decimal import Decimal as D, InvalidOperation


def _decimal(value, name):
    try:
        result = D(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True)
class CapitalProfile:
    """Account-level limits for a small futures account."""

    capital_vnd: int = 10_000_000
    vnd_per_usdt: D = D("26300")
    risk_per_trade: D = D("0.005")       # 0.5% of equity at the stop
    daily_stop: D = D("0.02")            # stop new entries after -2% on the day
    max_drawdown: D = D("0.10")          # stop new entries after -10% from peak
    max_positions: int = 2
    exchange_leverage: int = 5           # isolated margin setting on the exchange
    max_gross_leverage: D = D("1.0")     # notional / equity across all positions
    maintenance_margin_rate: D = D("0.004")
    stop_to_liquidation_buffer: D = D("0.5")
    min_notional_usdt: D = D("5")
    taker_fee: D = D("0.0005")
    slippage: D = D("0.0005")

    def __post_init__(self):
        if type(self.capital_vnd) is not int or self.capital_vnd <= 0:
            raise ValueError("capital_vnd must be a positive integer")
        if not self.vnd_per_usdt.is_finite() or self.vnd_per_usdt <= 0:
            raise ValueError("vnd_per_usdt must be positive")
        if not D("0") < self.risk_per_trade <= self.daily_stop <= self.max_drawdown:
            raise ValueError("risk_per_trade <= daily_stop <= max_drawdown required")
        if type(self.max_positions) is not int or self.max_positions < 1:
            raise ValueError("max_positions must be a positive integer")
        if type(self.exchange_leverage) is not int or self.exchange_leverage < 1:
            raise ValueError("exchange_leverage must be a positive integer")
        if not D("0") < self.max_gross_leverage <= self.exchange_leverage:
            raise ValueError("max_gross_leverage must be in (0, exchange_leverage]")
        if not D("0") <= self.maintenance_margin_rate < D("0.1"):
            raise ValueError("maintenance_margin_rate must be in [0, 0.1)")
        if not D("0") < self.stop_to_liquidation_buffer <= 1:
            raise ValueError("stop_to_liquidation_buffer must be in (0, 1]")
        if self.min_notional_usdt <= 0:
            raise ValueError("min_notional_usdt must be positive")
        if self.taker_fee < 0 or self.slippage < 0:
            raise ValueError("fees and slippage must be non-negative")

    @property
    def capital_usdt(self):
        return self.capital_vnd / self.vnd_per_usdt

    @property
    def risk_budget_usdt(self):
        return self.capital_usdt * self.risk_per_trade

    @property
    def daily_stop_usdt(self):
        return self.capital_usdt * self.daily_stop

    @property
    def max_drawdown_usdt(self):
        return self.capital_usdt * self.max_drawdown

    @property
    def liquidation_distance(self):
        """Approximate isolated-liquidation distance as a fraction of entry."""
        return D(1) / D(self.exchange_leverage) - self.maintenance_margin_rate

    @property
    def max_stop_distance(self):
        """Largest structural stop considered safe against liquidation."""
        return self.liquidation_distance * self.stop_to_liquidation_buffer

    def position_plan(self, entry, stop, equity_usdt=None, gross_notional=0):
        """Size one position from risk and return the safety checks.

        ``equity_usdt`` defaults to the profile's initial capital. ``gross_notional``
        is the notional of positions already open, so the portfolio gross cap is
        enforced at entry time.
        """
        entry = _decimal(entry, "entry")
        stop = _decimal(stop, "stop")
        equity = (_decimal(equity_usdt, "equity_usdt")
                  if equity_usdt is not None else self.capital_usdt)
        gross = _decimal(gross_notional, "gross_notional")
        if entry <= 0 or stop <= 0:
            raise ValueError("entry and stop must be positive")
        if entry == stop:
            raise ValueError("entry and stop must differ")
        if equity <= 0:
            raise ValueError("equity_usdt must be positive")
        if gross < 0:
            raise ValueError("gross_notional must be non-negative")

        direction = 1 if stop < entry else -1
        stop_distance = abs(entry - stop) / entry
        plan = {
            "direction": direction,
            "entry": entry,
            "stop": stop,
            "stop_distance_pct": stop_distance * 100,
            "equity_usdt": equity,
            "requested_notional_usdt": D(0),
            "notional_usdt": D(0),
            "margin_usdt": D(0),
            "effective_leverage": D(0),
            "risk_usdt": D(0),
            "round_trip_cost_usdt": D(0),
            "liquidation_price": (entry * (1 - self.liquidation_distance)
                                  if direction == 1 else
                                  entry * (1 + self.liquidation_distance)),
            "accepted": False,
            "reason": "",
        }
        if stop_distance > self.max_stop_distance:
            plan["reason"] = "STOP_TOO_WIDE_FOR_LEVERAGE"
            return plan

        risk_notional = equity * self.risk_per_trade / stop_distance
        available = equity * self.max_gross_leverage - gross
        notional = min(risk_notional, available)
        plan["requested_notional_usdt"] = risk_notional
        if notional < self.min_notional_usdt:
            plan["reason"] = "BELOW_MIN_NOTIONAL"
            return plan

        plan.update({
            "notional_usdt": notional,
            "margin_usdt": notional / D(self.exchange_leverage),
            "effective_leverage": notional / equity,
            "risk_usdt": notional * stop_distance,
            "round_trip_cost_usdt": notional * 2 * (self.taker_fee + self.slippage),
            "accepted": True,
            "reason": "OK",
        })
        return plan

    def risk_checks(self, equity_usdt, day_start_equity, peak_equity):
        """Return the daily-loss and drawdown allowances for new entries."""
        equity = _decimal(equity_usdt, "equity_usdt")
        day_start = _decimal(day_start_equity, "day_start_equity")
        peak = _decimal(peak_equity, "peak_equity")
        if min(equity, day_start, peak) <= 0:
            raise ValueError("equity values must be positive")
        daily_loss = (day_start - equity) / day_start
        drawdown = (peak - equity) / peak
        return {
            "daily_loss_pct": daily_loss * 100,
            "drawdown_pct": drawdown * 100,
            "daily_stop_hit": daily_loss >= self.daily_stop,
            "max_drawdown_hit": drawdown >= self.max_drawdown,
            "allow_new_entries": (daily_loss < self.daily_stop
                                  and drawdown < self.max_drawdown),
        }

    def summary(self):
        return {
            "capital_vnd": self.capital_vnd,
            "vnd_per_usdt": str(self.vnd_per_usdt),
            "capital_usdt": str(self.capital_usdt),
            "risk_per_trade": str(self.risk_per_trade),
            "risk_budget_usdt": str(self.risk_budget_usdt),
            "daily_stop": str(self.daily_stop),
            "max_drawdown": str(self.max_drawdown),
            "max_positions": self.max_positions,
            "exchange_leverage": self.exchange_leverage,
            "max_gross_leverage": str(self.max_gross_leverage),
            "liquidation_distance_pct": str(self.liquidation_distance * 100),
            "max_stop_distance_pct": str(self.max_stop_distance * 100),
            "min_notional_usdt": str(self.min_notional_usdt),
            "taker_fee": str(self.taker_fee),
            "slippage": str(self.slippage),
        }
