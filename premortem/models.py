import math
from typing import Any

import fastjsonschema

CATEGORIES = ("Startup", "College project", "Research proposal", "SaaS product",
              "Mobile application", "Physical product", "Local business",
              "Social-impact project", "Internal company initiative", "Custom project")
STAGES = ("Idea", "Research", "Prototype", "Pilot", "Launched", "Scaling")
CURRENCIES = ("INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD", "JPY", "AED")
FINANCIAL_FIELDS = {
    "budget": "Total available budget", "burn": "Monthly expenses", "revenue": "Expected monthly revenue",
    "price": "Price per customer", "customers": "Expected monthly customers", "cac": "Acquisition cost per customer",
    "conversion": "Conversion rate (0–1)", "team_size": "Team size", "launch_delay": "Launch delay (months)",
    "churn": "Monthly churn (0–1)", "market_size": "Reachable market", "supplier_cost": "Monthly service costs",
    "development_time": "Development time (months)", "competitor_price": "Competitor price",
    "regulatory_delay": "Regulatory delay (months)",
}
STEPS = (
    ("Basics", {"description": "Short summary"}),
    ("Problem & solution", {"problem": "Problem being solved", "solution": "Proposed solution"}),
    ("Market", {"users": "Target users", "market": "Location or market", "alternatives": "Existing alternatives", "competitors": "Competitors"}),
    ("Business model", {"pricing": "Pricing model"}),
    ("Team & delivery", {"timeline": "Timeline", "team": "Team members", "skills": "Team skills"}),
    ("Technology", {"technology": "Technology", "services": "External services and APIs", "dependencies": "Operational dependencies"}),
    ("Financials", {}),
    ("Legal & operations", {"legal": "Legal or regulatory concerns", "operations": "Operational factors"}),
    ("Assumptions", {"known_risks": "Known risks", "assumptions": "Core assumptions", "notes": "Additional notes"}),
    ("Documents", {}),
    ("Review", {}),
)
DETAILS = {key: label for _, fields in STEPS for key, label in fields.items()}
REQUIRED = ("description", "problem", "solution", "users")
ANCHORS = REQUIRED + ("market", "pricing", "team", "timeline", "technology", "dependencies", "legal", "assumptions")


class Invalid(ValueError):
    pass


def string(limit: int, minimum: int = 0) -> dict:
    return {"type": "string", "maxLength": limit, "minLength": minimum}


def number(low: float, high: float, kind: str = "number") -> dict:
    return {"type": kind, "minimum": low, "maximum": high}


def array(items: dict, maximum: int, minimum: int = 0) -> dict:
    return {"type": "array", "items": items, "maxItems": maximum, "minItems": minimum}


def obj(fields: dict, required: tuple[str, ...] | None = None) -> dict:
    return {"type": "object", "properties": fields, "additionalProperties": False,
            "required": list(fields if required is None else required)}


def maximum(key: str) -> float:
    if key in {"conversion", "churn"}:
        return 1
    if key in {"launch_delay", "development_time", "regulatory_delay"}:
        return 120
    if key in {"customers", "market_size", "team_size"}:
        return 1e9
    return 1e12


FINANCIAL_SCHEMA = obj({k: number(0, maximum(k)) for k in FINANCIAL_FIELDS}, ())
PROJECT_SCHEMA = obj({
    "title": string(120, 1), "category": {"enum": CATEGORIES}, "stage": {"enum": STAGES},
    "currency": {"enum": CURRENCIES},
    "details": obj({k: string(4000) for k in DETAILS}, ()), "financials": FINANCIAL_SCHEMA,
})
RISK_SCHEMA = obj({
    "title": string(140, 1), "description": string(650, 1),
    "likelihood": number(1, 5, "integer"), "impact": number(1, 5, "integer"),
    "detectability": number(1, 5, "integer"),
    "time_horizon": {"enum": ["immediate", "short", "medium", "long"]},
    "confidence": number(0, 1), "supporting_assumption_ids": array(string(36, 1), 8, 1),
    "evidence_type": {"enum": ["user_input", "calculation", "model_inference"]},
    "mitigation": string(500, 1), "validation_test": string(500, 1),
    "estimated_cost": {"anyOf": [{"type": "null"}, obj({
        "min": number(0, 1e12), "max": number(0, 1e12), "currency": {"enum": CURRENCIES},
    })]},
})
OPINION_SCHEMA = obj({
    "summary": string(800, 1), "risks": array(RISK_SCHEMA, 5),
    "strengths": array(string(400, 1), 5), "unknowns": array(string(400, 1), 5),
    "questions": array(string(400, 1), 5), "agent_confidence": number(0, 1),
})
REVIEW_SCHEMA = obj({key: array(string(400, 1), 8) for key in ("agreements", "disagreements", "unsupported", "questions")})
STRATEGY_SCHEMA = obj({
    "verdict": string(800, 1), "seven_days": array(string(500, 1), 7, 1),
    "thirty_days": array(string(500, 1), 10, 1), "revised_strategy": string(1000, 1),
})
RUN_SCHEMA = obj({"seed": number(0, 2147483647, "integer"), "iterations": number(100, 10000, "integer")})


def validator(schema: dict):
    check = fastjsonschema.compile(schema, use_default=False, detailed_exceptions=False)

    def validate(value: Any) -> Any:
        def finite(item: Any) -> None:
            if isinstance(item, float) and not math.isfinite(item):
                raise Invalid("Numbers must be finite.")
            if isinstance(item, list):
                for child in item:
                    finite(child)
            if isinstance(item, dict):
                for child in item.values():
                    finite(child)
        try:
            finite(value)
            return check(value)
        except (fastjsonschema.JsonSchemaException, RecursionError) as error:
            raise Invalid("Input does not match the expected fields or limits.") from error
    return validate


project_check = validator(PROJECT_SCHEMA)
financial_check = validator(FINANCIAL_SCHEMA)
run_check = validator(RUN_SCHEMA)


def blank() -> dict:
    return {"title": "Untitled project", "category": CATEGORIES[0], "stage": STAGES[0],
            "currency": "INR", "details": {}, "financials": {}}


def clean_project(value: Any) -> dict:
    project = project_check(value)
    title = project["title"].strip()
    if not title:
        raise Invalid("Enter a project name.")
    return {**project, "title": title, "details": {
        key: value.strip() for key, value in project["details"].items() if value.strip()
    }}
