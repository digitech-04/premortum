import json
import re

from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from .db import dump, execute, now, one, rows, uid
from .security import COOKIE, DUMMY_PASSWORD, SESSION_AGE, digest, hash_password, token, verify_password
from .store import audit, limit
from .web import database, form, go, identity, page, settings, user

EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


async def sign(request):
    mode = "signup" if request.url.path == "/signup" else "login"
    if identity(request):
        return go("/workspace")
    if request.method == "GET":
        return page(request, "auth.html", mode=mode)
    data = await form(request)
    email = str(data.get("email", "")).strip().casefold()
    password = str(data.get("password", ""))
    db = database(request)
    source = request.client.host if request.client else "unknown"
    limit(db, f"auth:{digest(source)}", 25, 900)
    limit(db, f"email:{digest(email)}", 12, 900)
    if not EMAIL.fullmatch(email) or len(email) > 254 or not 12 <= len(password) <= 128:
        return page(request, "auth.html", mode=mode, message="Use a valid email address and a password of 12–128 characters.", status=400)
    if mode == "signup":
        identifier = uid()
        password_hash = hash_password(password)
        try:
            with db.transaction(write=True) as connection:
                execute(connection, "INSERT INTO users(id,email,password,created_at) VALUES(:id,:email,:password,:at)",
                        id=identifier, email=email, password=password_hash, at=now())
                audit(connection, identifier, "signup_completed", identifier)
        except IntegrityError:
            return page(request, "auth.html", mode=mode, message="Account creation failed. If you already have an account, sign in.", status=409)
    else:
        with db.transaction() as connection:
            account = one(connection, "SELECT id,password FROM users WHERE email=:email", email=email)
        if not verify_password(password, account["password"] if account else DUMMY_PASSWORD) or not account:
            return page(request, "auth.html", mode=mode, message="Email or password is incorrect.", status=401)
        identifier = account["id"]
    secret = token()
    with db.transaction(write=True) as connection:
        execute(connection, "DELETE FROM sessions WHERE expires<=:at", at=now())
        execute(connection, "INSERT INTO sessions VALUES(:hash,:user,:csrf,:expires)", hash=digest(secret),
                user=identifier, csrf=token(), expires=now()+SESSION_AGE)
    response = go("/settings?onboarding=1" if mode == "signup" else "/workspace")
    response.set_cookie(COOKIE, secret, httponly=True, secure=settings(request).secure, samesite="lax", max_age=SESSION_AGE)
    return response


async def logout(request):
    account = user(request)
    data = await form(request)
    with database(request).transaction(write=True) as connection:
        if data.get("scope") == "all":
            execute(connection, "DELETE FROM sessions WHERE user_id=:user", user=account["id"])
        else:
            execute(connection, "DELETE FROM sessions WHERE token_hash=:token", token=digest(request.cookies[COOKIE]))
    response = go("/")
    response.delete_cookie(COOKIE, secure=settings(request).secure, httponly=True, samesite="lax")
    return response


PROFILE = {"role": "Main role", "category": "Typical project type", "country": "Country",
           "currency": "Preferred currency", "experience": "Experience level", "goal": "Main goal"}


async def profile(request):
    account = user(request)
    if request.method == "GET":
        return page(request, "settings.html", profile=json.loads(account["profile"]), fields=PROFILE,
                    onboarding=request.query_params.get("onboarding") == "1")
    data = await form(request)
    name = str(data.get("name", "")).strip()[:100]
    values = {key: str(data.get(key, "")).strip()[:200] for key in PROFILE}
    with database(request).transaction(write=True) as connection:
        execute(connection, "UPDATE users SET name=:name,profile=:profile WHERE id=:id",
                name=name, profile=dump(values), id=account["id"])
    return go("/workspace")


async def remove(request):
    account = user(request)
    values = await form(request)
    limit(database(request), f"delete:{account['id']}", 8, 900)
    with database(request).transaction() as connection:
        current = one(connection, "SELECT password FROM users WHERE id=:id", id=account["id"])
    password = str(values.get("password", ""))
    if values.get("confirm") != "DELETE" or len(password) > 128 or not current or not verify_password(password, current["password"]):
        raise HTTPException(400, "Type DELETE and enter your current password.")
    with database(request).transaction(write=True) as connection:
        execute(connection, "DELETE FROM users WHERE id=:id", id=account["id"])
    response = go("/")
    response.delete_cookie(COOKIE, secure=settings(request).secure, httponly=True, samesite="lax")
    return response


async def export(request):
    account = user(request)
    data = {}
    with database(request).transaction() as connection:
        for table, query in {
            "projects": "SELECT * FROM projects WHERE user_id=:id",
            "documents": "SELECT d.* FROM documents d JOIN projects p ON p.id=d.project_id WHERE p.user_id=:id",
            "jobs": "SELECT id, project_id, status, seed, iterations, snapshot, created_at, finished_at FROM jobs WHERE user_id=:id",
            "reports": "SELECT r.* FROM reports r JOIN projects p ON p.id=r.project_id WHERE p.user_id=:id",
            "scenarios": "SELECT s.* FROM scenarios s JOIN reports r ON r.id=s.report_id JOIN projects p ON p.id=r.project_id WHERE p.user_id=:id",
            "risk_reviews": "SELECT rr.* FROM risk_reviews rr JOIN reports r ON r.id=rr.report_id JOIN projects p ON p.id=r.project_id WHERE p.user_id=:id",
            "billing": "SELECT * FROM billing_events WHERE user_id=:id",
        }.items():
            data[table] = rows(connection, query, id=account["id"])
            for record in data[table]:
                for key in ("data", "snapshot", "changes", "result"):
                    if key in record:
                        record[key] = json.loads(record[key])
    data["account"] = {key: account[key] for key in ("id", "email", "name", "plan")}
    data["account"]["profile"] = json.loads(account["profile"])
    return JSONResponse(data, headers={"Content-Disposition": 'attachment; filename="premortem-export.json"'})
