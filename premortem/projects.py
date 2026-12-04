import asyncio
import json
from pathlib import PurePath

from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, StreamingResponse

from . import store
from .db import dump, execute, now, one, rows, uid
from .models import CATEGORIES, CURRENCIES, DETAILS, FINANCIAL_FIELDS, REQUIRED, STAGES, STEPS, Invalid, blank, clean_project, run_check
from .web import database, form, go, page, user

DOCUMENT_LIMIT = 96_000


async def dashboard(request):
    account = user(request)
    query = request.query_params
    status = query.get("status", "all")
    search = query.get("q", "").strip()[:100]
    sort = "p.title COLLATE NOCASE,p.id" if query.get("sort") == "title" else "p.updated_at DESC,p.id"
    try:
        offset = max(0, min(10_000, int(query.get("offset", "0"))))
    except ValueError:
        offset = 0
    with database(request).transaction() as connection:
        projects = rows(connection, f"""SELECT p.id,p.title,p.state,p.updated_at,p.data,
            (SELECT r.score FROM reports r WHERE r.project_id=p.id ORDER BY r.created_at DESC,r.id DESC LIMIT 1) score,
            (SELECT r.created_at FROM reports r WHERE r.project_id=p.id ORDER BY r.created_at DESC,r.id DESC LIMIT 1) analyzed
            FROM projects p WHERE p.user_id=:user AND instr(lower(p.title),lower(:q))>0
            AND (:state='all' OR p.state=:state) ORDER BY {sort} LIMIT 21 OFFSET :offset""",
                        user=account["id"], q=search, state=status if status in {"draft", "active", "archived"} else "all", offset=offset)
        jobs = rows(connection, """SELECT j.id,j.status,j.created_at,p.title FROM jobs j JOIN projects p ON p.id=j.project_id
                                    WHERE j.user_id=:user ORDER BY j.created_at DESC LIMIT 8""", user=account["id"])
        rollup = one(connection, """SELECT count(*) projects, avg((SELECT r.score FROM reports r WHERE r.project_id=p.id
            ORDER BY r.created_at DESC,r.id DESC LIMIT 1)) score FROM projects p WHERE p.user_id=:user AND p.state!='archived'""",
                     user=account["id"])
        counter = store.run_count(connection, account["id"])
    for item in projects:
        value = json.loads(item.pop("data"))
        item.update(stage=value["stage"], category=value["category"])
    return page(request, "dashboard.html", projects=projects[:20], more=len(projects)>20, offset=offset,
                jobs=jobs, search=search, status_filter=status, sort=query.get("sort", ""), rollup=rollup,
                used=counter, allowance=store.PLANS[account["plan"]][1])


async def create(request):
    account = user(request)
    await form(request)
    value = blank()
    currency = json.loads(account["profile"]).get("currency", "")
    if currency.upper() in CURRENCIES:
        value["currency"] = currency.upper()
    with database(request).transaction(write=True) as connection:
        key = store.create_project(connection, account, value)
    return go(f"/projects/{key}")


def editor_page(request, key: str, message: str | None = None, status: int = 200):
    account = user(request)
    with database(request).transaction() as connection:
        item = store.project(connection, account["id"], key)
        reports = rows(connection, "SELECT id,score,created_at FROM reports WHERE project_id=:id ORDER BY created_at DESC,id DESC LIMIT 30", id=key)
        jobs = rows(connection, "SELECT id,status,created_at FROM jobs WHERE project_id=:id ORDER BY created_at DESC,id DESC LIMIT 8", id=key)
        documents = rows(connection, "SELECT id,name,bytes FROM documents WHERE project_id=:id ORDER BY created_at", id=key)
    return page(request, "project.html", status=status, project=item, reports=reports, jobs=jobs, documents=documents,
                steps=STEPS, categories=CATEGORIES, stages=STAGES, currencies=CURRENCIES, financial_fields=FINANCIAL_FIELDS,
                message=message, request_key=uid())


async def editor(request):
    key = request.path_params["key"]
    if request.method == "GET":
        return editor_page(request, key)
    account = user(request)
    data = await form(request)
    is_json = isinstance(data, dict)
    with database(request).transaction(write=True) as connection:
        item = store.project(connection, account["id"], key)
        if item["state"] == "archived":
            raise HTTPException(409, "Restore this project before editing.")
        try:
            revision = int(data.get("revision", 0))
            if is_json:
                value = clean_project(data.get("project"))
            else:
                value = project_from_form(data)
        except (Invalid, ValueError) as error:
            raise HTTPException(422, str(error)) from error
        if revision != item["revision"]:
            raise HTTPException(409, "This draft changed elsewhere. Reload before making more edits.")
        execute(connection, """UPDATE projects SET title=:title,data=:data,updated_at=:at,revision=revision+1 WHERE id=:id""",
                title=value["title"], data=dump(value), at=now(), id=key)
    return JSONResponse({"revision": revision + 1}) if is_json else go(f"/projects/{key}")


def project_from_form(data) -> dict:
    financials = {}
    for field in FINANCIAL_FIELDS:
        raw = str(data.get(field, "")).strip()
        if raw:
            try:
                financials[field] = float(raw)
            except ValueError as error:
                raise Invalid(f"Enter a number for {FINANCIAL_FIELDS[field]}.") from error
    return clean_project({**{key: str(data.get(key, "")) for key in ("title", "category", "stage", "currency")},
                          "details": {key: str(data.get(key, "")) for key in DETAILS}, "financials": financials})


async def change(request):
    account = user(request)
    data = await form(request)
    key = request.path_params["key"]
    action = data.get("action")
    with database(request).transaction(write=True) as connection:
        item = store.project(connection, account["id"], key)
        if action == "duplicate":
            value = item["data"]
            value["title"] = f"{value['title'][:110]} (copy)"
            return go(f"/projects/{store.create_project(connection, account, value)}")
        if action == "delete":
            if data.get("confirm") != "DELETE":
                raise HTTPException(400, "Type DELETE to confirm permanent deletion.")
            execute(connection, "DELETE FROM projects WHERE id=:id", id=key)
            store.audit(connection, account["id"], "project_deleted", key)
        elif action == "archive":
            execute(connection, "UPDATE projects SET state='archived',updated_at=:at WHERE id=:id", at=now(), id=key)
        elif action == "restore":
            if item["state"] == "archived":
                store.activate_limit(connection, account)
                execute(connection, "UPDATE projects SET state='draft',updated_at=:at WHERE id=:id", at=now(), id=key)
        else:
            raise HTTPException(400, "Unknown project action.")
    return go("/workspace")


async def document(request):
    account = user(request)
    values = await form(request)
    key = request.path_params["key"]
    upload = values.get("document")
    if not isinstance(upload, UploadFile):
        raise HTTPException(400, "Select a document first.")
    try:
        name = PurePath((upload.filename or "").replace("\\", "/")).name[:120]
        if PurePath(name).suffix.lower() not in {".txt", ".md", ".csv"}:
            raise HTTPException(415, "Upload a UTF-8 TXT, Markdown or CSV file.")
        raw = await upload.read(DOCUMENT_LIMIT + 1)
        if not raw or len(raw) > DOCUMENT_LIMIT:
            raise HTTPException(413, "Documents must be between 1 byte and 96 KB.")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise HTTPException(415, "This file is not UTF-8 text.") from error
        if not content.strip() or any(ord(char) < 32 and char not in "\n\r\t" for char in content):
            raise HTTPException(415, "Upload a plain-text document.")
        with database(request).transaction(write=True) as connection:
            item = store.project(connection, account["id"], key)
            if item["state"] == "archived":
                raise HTTPException(409, "Restore this project before uploading.")
            count = execute(connection, "SELECT count(*) FROM documents WHERE project_id=:id", id=key).scalar_one()
            if count >= store.PLANS[store.plan(connection, account["id"])][2]:
                raise HTTPException(409, "Your plan has reached its document limit for this project.")
            execute(connection, "INSERT INTO documents VALUES(:id,:project,:name,:content,:size,:at)",
                    id=uid(), project=key, name=name, content=content, size=len(raw), at=now())
    finally:
        await upload.close()
    return go(f"/projects/{key}#documents")


async def drop_document(request):
    account = user(request)
    await form(request)
    project, key = request.path_params["key"], request.path_params["document"]
    with database(request).transaction(write=True) as connection:
        store.project(connection, account["id"], project)
        execute(connection, "DELETE FROM documents WHERE id=:id AND project_id=:project", id=key, project=project)
    return go(f"/projects/{project}#documents")


async def start(request):
    account = user(request)
    values = await form(request)
    key = request.path_params["key"]
    request_key = str(values.get("request_key", ""))
    try:
        from uuid import UUID
        request_key = str(UUID(request_key))
        options = run_check({"seed": int(values.get("seed", 42)), "iterations": int(values.get("iterations", 1000))})
    except (ValueError, TypeError) as error:
        raise HTTPException(422, "Use a valid seed and 100–10,000 iterations.") from error
    with database(request).transaction(write=True) as connection:
        item = store.project(connection, account["id"], key)
        if missing := [DETAILS[name] for name in REQUIRED if not item["data"]["details"].get(name)]:
            raise HTTPException(422, f"Complete these fields before analysis: {', '.join(missing)}.")
        job = store.start(connection, account, item, request_key, options)
    return go(f"/runs/{job}")


async def room(request):
    account = user(request)
    key = request.path_params["key"]
    with database(request).transaction() as connection:
        job = store.job(connection, account["id"], key)
        project = store.project(connection, account["id"], job["project_id"])
        result = one(connection, "SELECT id FROM reports WHERE job_id=:id", id=key)
        events = rows(connection, "SELECT * FROM events WHERE job_id=:id ORDER BY id", id=key)
    return page(request, "room.html", job=job, project=project, result=result, events=events)


async def cancel(request):
    account = user(request)
    await form(request)
    key = request.path_params["key"]
    with database(request).transaction(write=True) as connection:
        job = store.job(connection, account["id"], key)
        if job["status"] not in store.TERMINAL:
            execute(connection, "UPDATE jobs SET status='cancelled',lease=NULL,expires=NULL,finished_at=:at WHERE id=:id", at=now(), id=key)
            store.record(connection, key, "Cancelled by the project owner")
    return go(f"/runs/{key}")


async def stream(request):
    account = user(request)
    key = request.path_params["key"]
    db = database(request)
    with db.transaction() as connection:
        store.job(connection, account["id"], key)
    try:
        cursor = max(0, int(request.headers.get("last-event-id", request.query_params.get("after", "0"))))
    except ValueError:
        cursor = 0

    async def events():
        nonlocal cursor
        for tick in range(45):
            with db.transaction() as connection:
                session = one(connection, "SELECT user_id FROM sessions WHERE csrf=:csrf AND expires>:at AND user_id=:id",
                              csrf=account["csrf"], at=now(), id=account["id"])
                job = one(connection, "SELECT status FROM jobs WHERE id=:key AND user_id=:uid", key=key, uid=account["id"])
                if not session or not job:
                    return
                batch = rows(connection, "SELECT id,message FROM events WHERE job_id=:key AND id>:cursor ORDER BY id", key=key, cursor=cursor)
                result = one(connection, "SELECT id FROM reports WHERE job_id=:id", id=key)
            for event in batch:
                cursor = event["id"]
                yield f"id: {cursor}\nevent: progress\ndata: {dump(event)}\n\n"
            yield f"event: state\ndata: {dump({'status': job['status'], 'report': result['id'] if result else None})}\n\n"
            if job["status"] in store.TERMINAL:
                return
            await asyncio.sleep(1)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
