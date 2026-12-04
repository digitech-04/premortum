"""A bounded pipeline with frozen evidence references and explicit handoffs."""
import asyncio
import re
from uuid import NAMESPACE_URL, uuid5

from .engine import Inputs, priority, simulate
from .models import ANCHORS, DETAILS, FINANCIAL_FIELDS, OPINION_SCHEMA, REVIEW_SCHEMA, STRATEGY_SCHEMA, Invalid
from .providers import Provider, ProviderFailure


def evidence_id(key: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"premortem:evidence:{key}"))


class IntakeAnalyst:
    def run(self, snapshot: dict) -> list[dict]:
        project = snapshot["project"]
        entries = [(key, label, project["details"].get(key)) for key, label in DETAILS.items()]
        entries += [(key, label, project["financials"].get(key)) for key, label in FINANCIAL_FIELDS.items()]
        entries += [(f"doc:{doc['id']}", doc["name"], doc["content"][:2500]) for doc in snapshot["documents"]]
        return [{"id": evidence_id(key), "key": key, "label": label, "value": value,
                 "type": "unknown" if value is None else "document_excerpt" if key.startswith("doc:") else "user_input"}
                for key, label, value in entries]


class Analyst:
    def __init__(self, role: str, focus: str, keys: tuple[str, ...], risk: str, concern: str, test: str, impact: int):
        self.role, self.focus, self.keys = role, focus, keys
        self.risk, self.concern, self.test, self.impact = risk, concern, test, impact

    async def run(self, provider: Provider, context: dict):
        evidence = context["evidence"]
        index = {entry["id"]: entry for entry in evidence}
        relevant = [entry for entry in evidence if entry["key"] in self.keys]
        missing = [entry["label"] for entry in relevant if entry["type"] == "unknown"]

        def fixture() -> dict:
            confidence = .38 if missing else .65
            return {
                "summary": self.concern, "strengths": [f"Information supplied for {row['label'].lower()}." for row in relevant
                                                      if row["type"] == "user_input"][:2],
                "unknowns": missing[:5], "questions": [self.test], "agent_confidence": confidence,
                "risks": [{"title": self.risk, "description": self.concern, "likelihood": 4 if missing else 3,
                           "impact": self.impact, "detectability": 3, "time_horizon": "short",
                           "confidence": confidence, "supporting_assumption_ids": [row["id"] for row in relevant],
                           "evidence_type": "model_inference", "mitigation": self.test, "validation_test": self.test,
                           "estimated_cost": None}],
            }

        def verify(opinion: dict) -> None:
            for risk in opinion["risks"]:
                ids = risk["supporting_assumption_ids"]
                cost = risk["estimated_cost"]
                if not set(ids) <= index.keys() or len(set(ids)) != len(ids):
                    raise Invalid("Risk uses an invalid evidence reference.")
                if cost is not None and (cost["min"] > cost["max"] or cost["currency"] != context["currency"]):
                    raise Invalid("Invalid mitigation cost.")
                if risk["evidence_type"] != "model_inference":
                    raise Invalid("Specialist conclusions are model inferences.")

        return await provider.complete(self.role, self.focus, context, OPINION_SCHEMA, fixture, verify)


ANALYSTS = (
    Analyst("Customer", "Evaluate demand, adoption, usability, trust, affordability and retention.",
            ("users", "problem", "pricing", "alternatives"), "Interest may not turn into usage",
            "A clear problem statement still needs observed behavior and willingness to switch.",
            "Interview five target users about their last attempt to solve the problem, then measure prototype completion.", 5),
    Analyst("Competitor", "Review alternatives, differentiation, copying, switching costs and price pressure.",
            ("competitors", "alternatives", "pricing"), "Existing alternatives absorb demand",
            "Users may prefer a familiar workaround even if a new solution offers more features.",
            "Compare three real alternatives against the prototype on price, setup time and the primary user task.", 4),
    Analyst("Finance", "Review runway, cash flow, unit economics, pricing and cost overruns.",
            ("budget", "burn", "revenue", "price", "cac"), "Cash runs low before demand stabilizes",
            "The budget depends on how quickly customers pay and whether recurring costs stay within plan.",
            "Build a monthly cash ledger and confirm the largest variable cost with a quote or pilot invoice.", 5),
    Analyst("Technical", "Review architecture, security, data, integrations, scale, vendors and maintenance.",
            ("technology", "services", "dependencies"), "A dependency blocks the critical path",
            "An integration can meet the feature requirements and still fall short on reliability or maintainability.",
            "Implement the riskiest integration first and record behavior under downtime, bad inputs and realistic load.", 4),
    Analyst("Execution", "Review skills, owners, delivery sequencing, scope and operations.",
            ("team", "timeline", "skills", "operations"), "Delivery slips when responsibility is unclear",
            "A single unowned milestone can move the launch date and extend the period of spending before revenue.",
            "Assign a named owner and acceptance criteria to each milestone, then estimate the critical path.", 4),
    Analyst("Legal and ethics", "Spot privacy, consent, IP, accessibility, bias and consumer risks. Issue spotting, not legal advice.",
            ("legal", "market", "users", "technology"), "Privacy and consent checks slip until launch",
            "The project needs a documented review of data use, accessibility and applicable requirements. Issue spotting, not legal advice.",
            "Map collected data, access and retention, then review consent, IP and accessibility with the relevant owner.", 4),
    Analyst("Red team", "Find overlooked assumptions and plausible adverse combinations. Keep this at project-risk level.",
            ("assumptions", "known_risks", "dependencies", "budget"), "Several small setbacks compound",
            "A delayed launch, higher costs and weak early adoption can occur together and consume contingency.",
            "Set explicit pause triggers for spending, schedule slip and adoption before committing the next budget tranche.", 5),
)


class DebateModerator:
    async def run(self, provider: Provider, findings: list[dict], risks: list[dict]):
        def fixture() -> dict:
            return {
                "agreements": ["Finance and Red team both flag cash exposure when early demand is uncertain."],
                "disagreements": [
                    "Customer would prioritize verifying willingness to switch. Finance prioritizes cash evidence before another spending commitment."
                ],
                "unsupported": ["Competitor intentions and customer demand have not been externally verified."],
                "questions": [item["validation_test"] for item in risks[:3]],
            }
        return await provider.complete("Debate moderator", "Identify agreement, disagreement, duplicates, unsupported claims and open questions.",
                                       {"findings": findings, "risks": risks}, REVIEW_SCHEMA, fixture)


class SynthesisAnalyst:
    async def run(self, provider: Provider, project: dict, risks: list[dict], review: dict, result: dict):
        def fixture() -> dict:
            return {"verdict": f"{result['recommendation']} before the next major commitment. Test the highest-priority assumptions first.",
                    "seven_days": [item["validation_test"] for item in risks[:4]] or ["Complete the missing project evidence."],
                    "thirty_days": [item["mitigation"] for item in risks[:5]] or ["Run a bounded pilot after collecting evidence."],
                    "revised_strategy": "Start with a narrow pilot, measure adoption and monthly cash use, then fund the next milestone only when its validation criteria are met."}
        summary = {"score": result["score"], "recommendation": result["recommendation"],
                   "runway_range_months": result["runway_range"], "risk_ids": [risk["id"] for risk in risks]}
        return await provider.complete("Synthesis", "Write the verdict, seven-day and thirty-day plans, and a revised strategy. Preserve the calculated recommendation.",
                                       {"project": project["title"], "currency": project["currency"], "risks": risks,
                                        "review": review, "calculations": summary}, STRATEGY_SCHEMA, fixture)


def deduplicate(findings: list[dict], completeness: float) -> list[dict]:
    grouped: dict[str, dict] = {}
    for finding in findings:
        for risk in finding["risks"]:
            key = re.sub(r"[^a-z0-9]+", " ", risk["title"].casefold()).strip() or risk["title"].casefold()
            candidate = {**risk, "id": evidence_id(f"risk:{key}"), "category": finding["agent"],
                         "agents": [finding["agent"]], "priority": priority(risk, completeness)}
            previous = grouped.get(key)
            if previous:
                best = candidate if candidate["priority"] > previous["priority"] else previous
                grouped[key] = {**best, "agents": sorted(set(previous["agents"] + candidate["agents"])),
                                "supporting_assumption_ids": sorted(set(previous["supporting_assumption_ids"]
                                                                        + candidate["supporting_assumption_ids"]))}
            else:
                grouped[key] = candidate
    return sorted(grouped.values(), key=lambda risk: (-risk["priority"], risk["title"]))


async def analyze(snapshot: dict, seed: int, iterations: int, provider: Provider, progress) -> dict:
    progress("Preparing assumptions")
    project = snapshot["project"]
    evidence = IntakeAnalyst().run(snapshot)
    completeness = sum(item["type"] != "unknown" for item in evidence if item["key"] in ANCHORS + ("budget", "burn", "revenue")) / (len(ANCHORS) + 3)
    inputs = project["financials"]
    contradictions = []
    if all(key in inputs for key in ("customers", "price", "revenue")):
        implied = inputs["customers"] * inputs["price"]
        if abs(implied - inputs["revenue"]) > max(1, inputs["revenue"] * .2):
            contradictions.append("Expected customer count × price differs from expected monthly revenue by more than 20%. Check the period and discounts.")
    context = {"type": project["category"], "stage": project["stage"], "currency": project["currency"],
               "contradictions": contradictions, "evidence": evidence}

    async def specialist(analyst: Analyst):
        try:
            completion = await analyst.run(provider, context)
        except ProviderFailure as error:
            progress(f"{analyst.role} review unavailable")
            return None, error.metadata
        progress(f"{analyst.role} review complete")
        return {"agent": analyst.role, **completion.value}, completion.metadata

    reviews = await asyncio.gather(*(specialist(analyst) for analyst in ANALYSTS))
    findings = [finding for finding, _ in reviews if finding is not None]
    metadata = [details for _, details in reviews]
    if not findings:
        raise ProviderFailure({"status": "failed", "role": "all specialists"})
    risks = deduplicate(findings, completeness)
    progress("Comparing analyst findings")
    try:
        debate = await DebateModerator().run(provider, findings, risks)
        review = debate.value
        metadata.append(debate.metadata)
    except ProviderFailure as error:
        metadata.append(error.metadata)
        review = {"agreements": [], "disagreements": [], "unsupported": ["Moderator unavailable."], "questions": []}

    progress("Running deterministic stress scenarios")
    result = simulate(Inputs(**project["financials"]), risks, completeness, seed, iterations,
                      coverage=len(findings) / len(ANALYSTS), supplied=set(inputs))
    progress("Writing the report")
    try:
        synthesis = await SynthesisAnalyst().run(provider, project, risks, review, result)
        strategy = synthesis.value
        metadata.append(synthesis.metadata)
    except ProviderFailure as error:
        metadata.append(error.metadata)
        strategy = {"verdict": f"{result['recommendation']}. The synthesis analyst was unavailable.",
                    "seven_days": [risk["validation_test"] for risk in risks[:5]],
                    "thirty_days": [risk["mitigation"] for risk in risks[:5]],
                    "revised_strategy": "Use the specialist notes and validate the top assumptions before spending more."}

    timeline = [{"when": {"immediate": "Before launch", "short": "Months 1–2", "medium": "Months 3–4", "long": "Months 5–6"}[risk["time_horizon"]],
                 "event": risk["description"], "title": risk["title"], "assumptions": risk["supporting_assumption_ids"]}
                for risk in sorted(risks[:6], key=lambda r: ("immediate", "short", "medium", "long").index(r["time_horizon"]))]
    return {"project": {key: project[key] for key in ("title", "currency", "category", "stage")},
            "mock": provider.settings.provider == "mock", "partial": any(row["status"] == "failed" for row in metadata),
            "evidence": evidence, "contradictions": contradictions, "findings": findings,
            "risks": risks, "review": review, "strategy": strategy, "calculation": result,
            "timeline": timeline, "usage": metadata}
