import json

from starlette.exceptions import HTTPException

from . import store
from .db import execute, now, one, rows, uid
from .jobs import record
from .web import database, form, go, page, settings, user


async def billing(request):
    account = user(request)
    development = settings(request).billing == "mock"
    db = database(request)
    if request.method == "POST":
        values = await form(request)
        if not development:
            raise HTTPException(403, "Billing is not enabled.")
        plan = str(values.get("plan", ""))
        if plan not in store.PLANS:
            raise HTTPException(422, "Choose a valid plan.")
        with db.transaction(write=True) as connection:
            current = store.plan(connection, account["id"])
            if plan != current:
                execute(connection, "UPDATE users SET plan=:plan WHERE id=:id", plan=plan, id=account["id"])
                execute(connection, "INSERT INTO billing_events VALUES(:id,:user,:plan,:at)",
                        id=uid(), user=account["id"], plan=plan, at=now())
                store.audit(connection, account["id"], "development_plan_changed", plan)
        return go("/billing")
    with db.transaction() as connection:
        history = rows(connection, "SELECT plan,created_at FROM billing_events WHERE user_id=:id ORDER BY created_at DESC LIMIT 30",
                       id=account["id"])
    return page(request, "billing.html", plans=store.PLANS, development=development, history=history)


async def admin(request):
    account = user(request)
    if account["role"] != "admin":
        raise HTTPException(404, "This area is unavailable.")
    db = database(request)
    if request.method == "POST":
        values = await form(request)
        job = str(values.get("job", ""))
        with db.transaction(write=True) as connection:
            result = execute(connection, """UPDATE jobs SET status='queued',attempts=0,available=:at,finished_at=NULL
                WHERE id=:id AND status='failed'""", id=job, at=now())
            if result.rowcount:
                record(connection, job, "An administrator queued a retry")
                store.audit(connection, account["id"], "job_retried", job)
        return go("/admin")
    with db.transaction() as connection:
        counts = one(connection, """SELECT
            (SELECT count(*) FROM users) users, (SELECT count(*) FROM projects) projects,
            (SELECT count(*) FROM jobs) jobs, (SELECT count(*) FROM jobs WHERE status='failed') failed""")
        plans = rows(connection, "SELECT plan,count(*) total FROM users GROUP BY plan")
        failed = rows(connection, "SELECT id,attempts,finished_at FROM jobs WHERE status='failed' ORDER BY finished_at DESC LIMIT 25")
        usage = rows(connection, """SELECT json_extract(value,'$.provider') provider,
            count(*) runs, sum(json_extract(value,'$.input_tokens')) input_tokens,
            sum(json_extract(value,'$.output_tokens')) output_tokens,
            round(avg(json_extract(value,'$.latency_ms'))) latency_ms,
            sum(json_extract(value,'$.status')='failed') failures, sum(json_extract(value,'$.cost_usd')) cost
            FROM reports JOIN json_each(reports.data,'$.usage') GROUP BY provider""")
        audit = rows(connection, "SELECT action,entity,created_at FROM audit ORDER BY created_at DESC LIMIT 35")
    return page(request, "admin.html", counts=counts, usage=usage, failed=failed, audit=audit, plans=plans)


async def activity(request):
    account = user(request)
    with database(request).transaction() as connection:
        items = rows(connection, "SELECT action,entity,created_at FROM audit WHERE user_id=:id ORDER BY created_at DESC LIMIT 60",
                     id=account["id"])
    return page(request, "activity.html", items=items)
