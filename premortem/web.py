import hmac
import logging
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

from .db import now, one
from .security import ANON_CSRF, COOKIE, digest, token

ROOT = Path(__file__).parent
templates = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(),
                        trim_blocks=True, lstrip_blocks=True)
templates.filters["date"] = lambda value: datetime.fromtimestamp(value, timezone.utc).strftime("%d %b %Y") if value else "—"
log = logging.getLogger("premortem.web")


def database(request: Request):
    return request.app.state.database


def settings(request: Request):
    return request.app.state.settings


def identity(request: Request) -> dict | None:
    if hasattr(request.state, "identity"):
        return request.state.identity
    credential = request.cookies.get(COOKIE, "")
    request.state.identity = None
    if len(credential) == 43:
        with database(request).transaction() as connection:
            request.state.identity = one(connection, """SELECT u.id,u.email,u.name,u.profile,u.role,u.plan,s.csrf
                FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=:token AND s.expires>:at""",
                token=digest(credential), at=now())
    return request.state.identity


def user(request: Request) -> dict:
    account = identity(request)
    if not account:
        raise HTTPException(401, "Sign in to continue.")
    return account


def page(request: Request, template: str, *, status: int = 200, **context) -> HTMLResponse:
    account = identity(request)
    csrf = account["csrf"] if account else request.cookies.get(ANON_CSRF, "")
    if len(csrf) != 43:
        csrf = token()
    body = templates.get_template(template).render(
        request=request, account=account, csrf=csrf, mock=settings(request).provider == "mock", **context
    )
    response = HTMLResponse(body, status_code=status)
    if not account and csrf != request.cookies.get(ANON_CSRF):
        response.set_cookie(ANON_CSRF, csrf, secure=settings(request).secure, httponly=True, samesite="strict", max_age=7200)
    return response


async def form(request: Request):
    origin = request.headers.get("origin")
    if origin is not None and origin != settings(request).origin:
        raise HTTPException(403, "This action must originate on the application.")
    kind = request.headers.get("content-type", "").split(";", 1)[0]
    if kind not in {"application/x-www-form-urlencoded", "multipart/form-data", "application/json"}:
        raise HTTPException(415, "Unsupported request format.")
    account = identity(request)
    expected = account["csrf"] if account else request.cookies.get(ANON_CSRF, "")
    values = None if kind == "application/json" else await request.form(max_files=1, max_fields=64, max_part_size=128_000)
    submitted = request.headers.get("x-csrf-token", "") if values is None else str(values.get("csrf", ""))
    if len(expected) != 43 or not hmac.compare_digest(expected.encode(), submitted.encode()):
        raise HTTPException(403, "This form expired. Reload and try again.")
    return await request.json() if values is None else values


def go(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


async def error(request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        status, message = exc.status_code, str(exc.detail)
    elif isinstance(exc, ValueError):
        status, message = 400, "Check the supplied values and try again."
    else:
        log.error("request_failed request_id=%s error_type=%s", getattr(request.state, "request_id", None), type(exc).__name__)
        status, message = 500, "An unexpected error occurred. Try again or contact the operator."
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"error": message}, status_code=status)
    if status == 401:
        return go("/login")
    return page(request, "error.html", status=status, title=f"Error {status}", message=message)
