"""Tenant boundary and transactional account, project, and usage operations."""
import json

from starlette.exceptions import HTTPException

from .db import dump, execute, now, one, rows, uid
from .jobs import record
from .security import digest

PLANS = {"free": (1, 3, 2), "pro": (20, 60, 8), "team": (100, 250, 12)}
WINDOW = 30 * 86400
TERMINAL = {"completed", "failed", "cancelled"}


def require(record_: dict | None) -> dict:
    if record_ is None:
        raise HTTPException(404, "This item is unavailable.")
    return record_


def audit(connection, user: str, action: str, entity: str) -> None:
    execute(connection, "INSERT INTO audit VALUES (:id,:user,:action,:entity,:at)",
            id=uid(), user=user, action=action, entity=entity, at=now())


def project(connection, user: str, key: str) -> dict:
    row = require(one(connection, "SELECT * FROM projects WHERE id=:id AND user_id=:user", id=key, user=user))
    return {**row, "data": json.loads(row["data"])}


def job(connection, user: str, key: str) -> dict:
    return require(one(connection, "SELECT * FROM jobs WHERE id=:id AND user_id=:user", id=key, user=user))


def report(connection, user: str, key: str) -> dict:
    row = require(one(connection, """SELECT r.* FROM reports r JOIN projects p ON p.id=r.project_id
                                      WHERE r.id=:id AND p.user_id=:user""", id=key, user=user))
    return {**row, "data": json.loads(row["data"])}


def activate_limit(connection, user: dict) -> None:
    count = execute(connection, "SELECT count(*) FROM projects WHERE user_id=:user AND state!='archived'",
                    user=user["id"]).scalar_one()
    if count >= PLANS[plan(connection, user["id"])][0]:
        raise HTTPException(409, "Your plan has reached its active project limit. Archive a project to continue.")


def plan(connection, user: str) -> str:
    return require(one(connection, "SELECT plan FROM users WHERE id=:id", id=user))["plan"]


def create_project(connection, user: dict, value: dict) -> str:
    activate_limit(connection, user)
    key = uid()
    execute(connection, """INSERT INTO projects(id,user_id,title,data,state,created_at,updated_at)
        VALUES(:id,:user,:title,:data,'draft',:at,:at)""", id=key, user=user["id"],
            title=value["title"], data=dump(value), at=now())
    audit(connection, user["id"], "project_created", key)
    return key


def start(connection, user: dict, item: dict, request_key: str, options: dict) -> str:
    identifier, project_id = user["id"], item["id"]
    fingerprint = digest(dump({"project": project_id, **options}))
    existing = one(connection, "SELECT id,fingerprint FROM jobs WHERE user_id=:user AND request_key=:key",
                   user=identifier, key=request_key)
    if existing:
        if existing["fingerprint"] != fingerprint:
            raise HTTPException(409, "This request key has already been used for other inputs.")
        return existing["id"]
    if item["state"] == "archived":
        raise HTTPException(409, "Restore this project before starting an analysis.")
    usage = run_count(connection, identifier)
    if usage >= PLANS[plan(connection, identifier)][1]:
        raise HTTPException(409, "Your plan has reached its 30-day simulation allowance.")
    running = execute(connection, """SELECT count(*) FROM jobs
        WHERE user_id=:user AND status IN ('queued','running')""", user=identifier).scalar_one()
    if running >= 2:
        raise HTTPException(409, "Wait for one of your active analyses to finish.")
    documents = rows(connection, "SELECT id,name,content FROM documents WHERE project_id=:id ORDER BY created_at,id", id=project_id)
    snapshot = dump({"project": item["data"], "revision": item["revision"], "documents": documents})
    key = uid()
    execute(connection, """INSERT INTO jobs(id,project_id,user_id,request_key,fingerprint,snapshot,seed,iterations,
        status,available,created_at) VALUES(:id,:project,:user,:key,:fingerprint,:snapshot,:seed,:iterations,'queued',:at,:at)""",
            id=key, project=project_id, user=identifier, key=request_key, fingerprint=fingerprint,
            snapshot=snapshot, seed=options["seed"], iterations=options["iterations"], at=now())
    execute(connection, "UPDATE projects SET state='active',updated_at=:at WHERE id=:id", at=now(), id=project_id)
    record(connection, key, "Queued for the worker")
    audit(connection, identifier, "simulation_started", key)
    return key


def run_count(connection, user: str) -> int:
    return execute(connection, "SELECT count(*) FROM audit WHERE user_id=:user AND action='simulation_started' AND created_at>=:start",
                   user=user, start=now()-WINDOW).scalar_one()


def limit(database, bucket: str, allowance: int, duration: int) -> None:
    period = now() // duration * duration
    with database.transaction(write=True) as connection:
        execute(connection, "DELETE FROM rate_limits WHERE period<:cutoff", cutoff=now()-86400)
        hits = execute(connection, """INSERT INTO rate_limits VALUES(:key,:period,1)
            ON CONFLICT(bucket,period) DO UPDATE SET count=count+1 RETURNING count""", key=bucket, period=period).scalar_one()
    if hits > allowance:
        raise HTTPException(429, "Too many requests. Please try again later.")
