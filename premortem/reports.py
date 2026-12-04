import json
from datetime import date

from starlette.exceptions import HTTPException
from starlette.responses import Response

from . import store
from .db import dump, execute, now, one, rows, uid
from .engine import VERSION, Inputs, simulate
from .models import FINANCIAL_FIELDS, financial_check
from .pdf import export_pdf
from .security import digest, token
from .web import database, form, go, page, settings, user

RISK_STATES = ("Open", "Under review", "Accepted", "Mitigation planned", "Mitigated", "Closed")


def report_page(request, item: dict, *, shared: bool = False, sample: bool = False, **context):
    data = item["data"]
    evidence = {entry["id"]: entry for entry in data["evidence"]}
    return page(request, "report.html", item=item, report=data, calc=data["calculation"], shared=shared,
                sample=sample, evidence=evidence, financial_fields=FINANCIAL_FIELDS, risk_states=RISK_STATES, **context)


async def detail(request):
    account = user(request)
    key = request.path_params["key"]
    with database(request).transaction() as connection:
        item = store.report(connection, account["id"], key)
        history = rows(connection, "SELECT id,score,created_at FROM reports WHERE project_id=:id ORDER BY created_at DESC,id DESC LIMIT 30",
                       id=item["project_id"])
        scenarios = rows(connection, "SELECT * FROM scenarios WHERE report_id=:id ORDER BY created_at DESC,id DESC LIMIT 20", id=key)
        reviews = {row["risk_id"]: row for row in rows(connection, "SELECT * FROM risk_reviews WHERE report_id=:id", id=key)}
        shares = rows(connection, "SELECT id,expires,created_at FROM shares WHERE report_id=:id ORDER BY created_at DESC LIMIT 30", id=key)
    for scenario in scenarios:
        scenario["result"] = json.loads(scenario["result"])
        scenario["changes"] = json.loads(scenario["changes"])
    selected = request.query_params.get("compare")
    comparison = next((candidate for candidate in scenarios if candidate["id"] == selected), None)
    if comparison is None and selected:
        with database(request).transaction() as connection:
            comparison = one(connection, "SELECT * FROM scenarios WHERE id=:id AND report_id=:report", id=selected, report=key)
        if comparison:
            comparison.update(result=json.loads(comparison["result"]), changes=json.loads(comparison["changes"]))
    return report_page(request, item, history=history, scenarios=scenarios, reviews=reviews, shares=shares, comparison=comparison)


async def compare(request):
    account = user(request)
    data = await form(request)
    key = request.path_params["key"]
    db = database(request)
    store.limit(db, f"scenario:{account['id']}", 30, 3600)
    try:
        changes = financial_check({name: float(str(data[name])) for name in FINANCIAL_FIELDS
                                   if str(data.get(name, "")).strip()})
    except ValueError as error:
        raise HTTPException(422, "Check the scenario values and their allowed ranges.") from error
    if not changes:
        raise HTTPException(400, "Change at least one scenario variable.")
    with db.transaction() as connection:
        item = store.report(connection, account["id"], key)
    original = item["data"]
    baseline = original["calculation"]
    if baseline["version"] != VERSION:
        raise HTTPException(409, "Generate a new report before comparing scenarios with this scoring version.")
    changed = simulate(Inputs(**{**baseline["inputs"], **changes}), original["risks"], baseline.get("completeness_fraction", baseline["completeness"] / 100),
                       baseline["seed"], baseline["iterations"], coverage=baseline.get("coverage", 1),
                       supplied=set(baseline.get("supplied") or ()) | changes.keys())
    scenario_key = uid()
    with db.transaction(write=True) as connection:
        store.report(connection, account["id"], key)
        execute(connection, "INSERT INTO scenarios VALUES(:id,:report,:changes,:result,:at)",
                id=scenario_key, report=key, changes=dump(changes), result=dump(changed), at=now())
        store.audit(connection, account["id"], "scenario_compared", scenario_key)
    return go(f"/reports/{key}?compare={scenario_key}#scenarios")


async def risk_review(request):
    account = user(request)
    data = await form(request)
    key, risk = request.path_params["key"], request.path_params["risk"]
    status = str(data.get("status", ""))
    deadline = str(data.get("deadline", ""))
    note = str(data.get("note", "")).strip()
    if status not in RISK_STATES or len(note) > 2000:
        raise HTTPException(422, "Check the status and keep the note under 2,000 characters.")
    if deadline:
        try:
            deadline = date.fromisoformat(deadline).isoformat()
        except ValueError as error:
            raise HTTPException(422, "Enter a valid deadline.") from error
    with database(request).transaction(write=True) as connection:
        item = store.report(connection, account["id"], key)
        if not any(row["id"] == risk for row in item["data"]["risks"]):
            raise HTTPException(404, "This risk is unavailable.")
        execute(connection, """INSERT INTO risk_reviews VALUES(:report,:risk,:status,:note,:deadline,:at)
            ON CONFLICT(report_id,risk_id) DO UPDATE SET status=excluded.status,note=excluded.note,
            deadline=excluded.deadline,updated_at=excluded.updated_at""",
                report=key, risk=risk, status=status, note=note, deadline=deadline or None, at=now())
        store.audit(connection, account["id"], "risk_review_updated", risk)
    return go(f"/reports/{key}#risk-{risk}")


async def pdf(request):
    account = user(request)
    key = request.path_params["key"]
    with database(request).transaction() as connection:
        item = store.report(connection, account["id"], key)
    return Response(export_pdf(item["data"]), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="premortem-report.pdf"'})


async def share(request):
    account = user(request)
    data = await form(request)
    key = request.path_params["key"]
    db = database(request)
    store.limit(db, f"share:{account['id']}", 15, 3600)
    with db.transaction(write=True) as connection:
        store.report(connection, account["id"], key)
        if data.get("revoke"):
            execute(connection, "DELETE FROM shares WHERE id=:id AND report_id=:report", id=str(data["revoke"]), report=key)
            store.audit(connection, account["id"], "share_revoked", key)
            return go(f"/reports/{key}#sharing")
        if data.get("confirm") != "yes":
            raise HTTPException(400, "Confirm that you want to share the report narrative.")
        credential = token()
        execute(connection, "INSERT INTO shares VALUES(:id,:hash,:report,:expires,:at)",
                id=uid(), hash=digest(credential), report=key, expires=now()+settings(request).share_days * 86400, at=now())
        store.audit(connection, account["id"], "share_created", key)
    return page(request, "share.html", link=f"{settings(request).origin}/s/{credential}", key=key,
                days=settings(request).share_days)


async def shared(request):
    credential = request.path_params["credential"]
    if len(credential) != 43:
        raise HTTPException(404, "This link is unavailable.")
    with database(request).transaction() as connection:
        item = store.require(one(connection, """SELECT r.* FROM shares s JOIN reports r ON r.id=s.report_id
            WHERE s.token_hash=:hash AND s.expires>:at""", hash=digest(credential), at=now()))
    item["data"] = json.loads(item["data"])
    return report_page(request, item, shared=True)
