"""Versioned scenario estimates. Monetary amounts use the project's currency."""
from dataclasses import asdict, dataclass, replace
from random import Random

VERSION = "cashflow-1"
HORIZON = 18


@dataclass(frozen=True)
class Inputs:
    budget: float = 0
    burn: float = 0
    revenue: float = 0
    price: float = 0
    conversion: float = 0
    customers: float = 0
    cac: float = 0
    team_size: float = 0
    launch_delay: float = 0
    churn: float = 0
    market_size: float = 0
    supplier_cost: float = 0
    development_time: float = 0
    competitor_price: float = 0
    regulatory_delay: float = 0


def cashflow(inputs: Inputs, demand: float = 1, costs: float = 1) -> dict:
    cash = inputs.budget
    runway = HORIZON
    break_even = None
    customers = 0.0
    chart = [round(cash, 2)]
    delay = inputs.launch_delay + inputs.development_time + inputs.regulatory_delay
    for month in range(1, HORIZON + 1):
        acquired = 0.0
        sales = 0.0
        if month > delay:
            if inputs.market_size and inputs.price:
                acquired = min(max(0, inputs.market_size - customers), inputs.market_size * inputs.conversion / 12 * demand)
                customers = customers * (1 - inputs.churn) + acquired
                sales = customers * inputs.price
                if inputs.competitor_price and inputs.competitor_price < inputs.price:
                    sales *= max(.25, inputs.competitor_price / inputs.price)
            else:
                acquired = inputs.customers * (1 - inputs.churn) * demand
                sales = (inputs.revenue or inputs.customers * inputs.price) * demand
        monthly_cost = (inputs.burn + inputs.supplier_cost + acquired * inputs.cac) * costs
        net = sales - monthly_cost
        cash += net
        chart.append(round(cash, 2))
        if cash < 0 and runway == HORIZON:
            runway = month - 1
        if break_even is None and sales > 0 and net >= 0:
            break_even = month
    return {"runway": runway, "break_even": break_even, "cash": chart}


def stress(inputs: Inputs) -> dict[str, tuple[Inputs, float, float]]:
    return {
        "Budget cut by 30%": (replace(inputs, budget=inputs.budget * .7), 1, 1),
        "Launch slips three months": (replace(inputs, launch_delay=inputs.launch_delay + 3), 1, 1),
        "Conversion at 25% of plan": (inputs, .25, 1),
        "Key teammate leaves": (replace(inputs, team_size=max(0, inputs.team_size - 1), launch_delay=inputs.launch_delay + 2), .85, 1.1),
        "Provider outage": (replace(inputs, launch_delay=inputs.launch_delay + 1), .8, 1.2),
        "Competitor discounts 40%": (replace(inputs, competitor_price=(inputs.competitor_price or inputs.price) * .6), .75, 1),
        "Acquisition cost doubles": (replace(inputs, cac=inputs.cac * 2), 1, 1),
        "Operating costs rise 25%": (replace(inputs, burn=inputs.burn * 1.25), 1, 1),
        "Regulatory delay": (replace(inputs, regulatory_delay=inputs.regulatory_delay + 3), 1, 1),
        "Security or privacy incident": (replace(inputs, budget=max(0, inputs.budget - inputs.burn)), .7, 1.15),
    }


def priority(risk: dict, completeness: float) -> float:
    urgency = {"immediate": 1.25, "short": 1.1, "medium": 1, "long": .85}
    return round(risk["likelihood"] * risk["impact"] * (1 + (risk["detectability"] - 1) / 8)
                 * urgency[risk["time_horizon"]] * (.6 + .4 * risk["confidence"])
                 * (.75 + .25 * completeness), 2)


def simulate(inputs: Inputs, risks: list[dict], completeness: float, seed: int, iterations: int, *,
             coverage: float = 1, supplied: set[str] | None = None) -> dict:
    if not 100 <= iterations <= 10000:
        raise ValueError("Use 100 to 10,000 iterations.")
    rng = Random(seed)
    samples = sorted(cashflow(inputs, rng.triangular(.45, 1.4, 1), rng.triangular(.85, 1.5, 1))["runway"]
                     for _ in range(iterations))
    low, median, high = (samples[int((iterations - 1) * percentile)] for percentile in (.1, .5, .9))
    baseline = cashflow(inputs)
    shocks = {name: cashflow(*parameters) for name, parameters in stress(inputs).items()}
    prioritized = sorted((priority(r, completeness) for r in risks), reverse=True)
    risk_penalty = min(50, sum(prioritized[:5]) / 3)
    modeled = (inputs.budget > 0 if supplied is None else "budget" in supplied) and inputs.burn + inputs.supplier_cost > 0
    financial = (median / HORIZON * .7 + min(s["runway"] for s in shocks.values()) / HORIZON * .3) if modeled else .5
    score = max(0, min(100, round(40 + 60 * financial - risk_penalty - 15 * (1 - completeness))))
    uncertainty = round(6 + 12 * (1 - coverage) + 20 * (1 - completeness) + ((high - low) / 2 if modeled else 9))
    thresholds = [(80, "Proceed"), (60, "Validate"), (45, "Pivot"), (25, "Pause"), (0, "Stop")]
    return {"version": VERSION, "inputs": asdict(inputs), "seed": seed, "iterations": iterations,
            "score": score, "coverage": coverage, "range": [max(0, score - uncertainty), min(100, score + uncertainty)],
            "recommendation": next(label for minimum, label in thresholds if score >= minimum),
            "completeness": round(completeness * 100), "completeness_fraction": completeness,
            "supplied": sorted(supplied) if supplied is not None else None, "financial_modeled": modeled,
            "runway_range": [low, high] if modeled else None, "baseline": baseline, "stress": shocks,
            "best": cashflow(inputs, 1.4, .85), "worst": cashflow(inputs, .45, 1.5),
            "sensitivity": sorted(({"variable": name, "runway_delta": result["runway"] - baseline["runway"]}
                                   for name, result in shocks.items()), key=lambda row: row["runway_delta"])}
