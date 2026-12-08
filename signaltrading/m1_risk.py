"""Decimal research sizing; no exchange orders or liquidation certification."""

from dataclasses import dataclass
from decimal import Decimal as D

from .m1_pullback import rounded


@dataclass(frozen=True)
class Costs:
    fee: D = D(".0005")
    slip: D = D(".0005")
    funding_reserve: D = D(".001")

    def __post_init__(self):
        if any(not isinstance(v, D) or not v.is_finite() or not D(0) <= v < D(".1")
               for v in (self.fee, self.slip, self.funding_reserve)):
            raise ValueError("Explicit finite cost fractions required")


def unit_plan(signal, reference, costs=None):
    costs = costs or Costs()
    d, stop, target = signal["direction"], D(signal["stop"]), D(signal["target"])
    if d not in (1, -1) or not all(v.is_finite() and v > 0 for v in (reference, stop, target)):
        raise ValueError("Invalid side/prices")
    entry = reference * (1 + d * costs.slip)
    stop_fill = stop * (1 - d * costs.slip)
    target_fill = target * (1 - d * costs.slip)
    if d * (entry - stop) <= 0 or d * (target - entry) <= 0:
        return None, "INVALID_BARRIERS"
    risk = d * (entry - stop_fill) + costs.fee * (entry + stop_fill) + costs.funding_reserve * entry
    reward = d * (target_fill - entry) - costs.fee * (entry + target_fill) - costs.funding_reserve * entry
    transaction_cost = abs(entry - reference) + abs(stop_fill - stop) + costs.fee * (entry + stop_fill)
    if transaction_cost > D(".25") * abs(reference - stop):
        return None, "COST_TOO_HIGH"
    if reward / risk < D("1.5"):
        return None, "NET_RR_TOO_LOW"
    return {"entry": entry, "stop": stop, "target": target, "unit_risk": risk,
            "unit_reward": reward, "net_rr": reward / risk}, None


def size(plan, equity, step, minimum, min_notional, *, risk_fraction=D(".01"), leverage=3):
    values = (equity, step, minimum, min_notional, risk_fraction)
    if (any(not isinstance(v, D) or not v.is_finite() or v <= 0 for v in values)
            or risk_fraction > D(".01") or type(leverage) is not int or not 1 <= leverage <= 5):
        raise ValueError("Invalid sizing; risk <=1%, leverage <=5 required")
    budget = equity * risk_fraction
    # Both caps independent of requested leverage; reserve margin and execution fees.
    quantity = min(budget / plan["unit_risk"], 2 * equity / plan["entry"],
                   D(".8") * equity * leverage / plan["entry"])
    quantity = rounded(quantity, step)
    if quantity < minimum or quantity * plan["entry"] < min_notional:
        return None, "MINIMUM_SIZE"
    return {"quantity": quantity, "risk_budget": budget,
            "stressed_loss": quantity * plan["unit_risk"],
            "target_net_assumption": quantity * plan["unit_reward"],
            "notional": quantity * plan["entry"],
            "margin": quantity * plan["entry"] / leverage, "leverage": leverage,
            "liquidation_check": "UNKNOWN", "execution_eligible": False}, None