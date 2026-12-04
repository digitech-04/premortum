import logging
import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, operations, projects, reports, sample
from .config import Settings
from .db import Database, execute, uid
from .web import ROOT, database, error, page, settings

log = logging.getLogger("premortem.requests")
PUBLIC = ("/", "/how-it-works", "/sample-report", "/pricing", "/about", "/faq", "/contact", "/privacy",
          "/terms", "/cookies", "/responsible-ai")


class Boundaries:
    def __init__(self, app, config):
        self.app, self.config = app, config

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uid()
        scope.setdefault("state", {})["request_id"] = request_id
        path = scope["path"]

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for key, value in {
                    "x-request-id": request_id,
                    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
                    "x-content-type-options": "nosniff", "referrer-policy": "no-referrer",
                    "permissions-policy": "camera=(), microphone=(), geolocation=()",
                    "x-frame-options": "DENY",
                }.items():
                    headers[key] = value
                if self.config.secure:
                    headers["strict-transport-security"] = "max-age=31536000"
                if path not in PUBLIC and not path.startswith("/static/"):
                    headers["x-robots-tag"] = "noindex, nofollow"
                    headers["cache-control"] = "no-store"
                if message["status"] >= 500:
                    log.warning("response_error request_id=%s status=%s", request_id, message["status"])
            await send(message)

        if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            buffer = bytearray()
            while True:
                chunk = await receive()
                if chunk["type"] == "http.disconnect":
                    return
                buffer.extend(chunk.get("body", b""))
                if len(buffer) > 512_000:
                    return await PlainTextResponse("Request body too large.", status_code=413)(scope, receive, guarded_send)
                if not chunk.get("more_body"):
                    break

            async def replay():
                if buffer is None:
                    return await receive()
                return take()

            def take():
                nonlocal buffer
                body, buffer = bytes(buffer), None
                return {"type": "http.request", "body": body, "more_body": False}

            return await self.app(scope, replay, guarded_send)
        return await self.app(scope, receive, guarded_send)


async def home(request):
    return page(request, "home.html", plans=projects.store.PLANS)


async def public(request):
    slug = request.url.path.strip("/")
    return page(request, "public.html", slug=slug, contact=os.getenv("CONTACT_EMAIL", ""))


async def health(request):
    return JSONResponse({"status": "ok"})


async def ready(request):
    with database(request).transaction() as connection:
        version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
        execute(connection, "SELECT id FROM jobs LIMIT 1")
    return JSONResponse({"status": "ready" if version == 1 else "unavailable"}, status_code=200 if version == 1 else 503)


async def robots(request):
    root = settings(request).origin
    return PlainTextResponse(f"User-agent: *\nAllow: /\nDisallow: /workspace\nDisallow: /projects/\nDisallow: /reports/\nDisallow: /runs/\nDisallow: /s/\nDisallow: /admin\nSitemap: {root}/sitemap.xml\n")


async def sitemap(request):
    root = settings(request).origin
    elements = "".join(f"<url><loc>{root}{path}</loc></url>" for path in PUBLIC)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{elements}</urlset>', media_type="application/xml")


def create_app(config: Settings | None = None):
    config = config or Settings.load()
    db = Database(config.database)

    @asynccontextmanager
    async def lifespan(application):
        db.migrate()
        application.state.database = db
        application.state.settings = config
        yield
        db.engine.dispose()

    post = ["POST"]
    both = ["GET", "POST"]
    routes = [
        Route("/", home),
        *[Route(path, public) for path in PUBLIC if path not in {"/", "/sample-report"}],
        Route("/sample-report", sample.sample_report),
        Route("/login", auth.sign, methods=both), Route("/signup", auth.sign, methods=both),
        Route("/logout", auth.logout, methods=post),
        Route("/settings", auth.profile, methods=both), Route("/settings/delete", auth.remove, methods=post),
        Route("/settings/export", auth.export),
        Route("/workspace", projects.dashboard), Route("/projects/create", projects.create, methods=post),
        Route("/projects/{key}", projects.editor, methods=both),
        Route("/projects/{key}/actions", projects.change, methods=post),
        Route("/projects/{key}/documents", projects.document, methods=post),
        Route("/projects/{key}/documents/{document}/delete", projects.drop_document, methods=post),
        Route("/projects/{key}/start", projects.start, methods=post),
        Route("/runs/{key}", projects.room), Route("/runs/{key}/events", projects.stream),
        Route("/runs/{key}/cancel", projects.cancel, methods=post),
        Route("/reports/{key}", reports.detail), Route("/reports/{key}/scenario", reports.compare, methods=post),
        Route("/reports/{key}/risk/{risk}", reports.risk_review, methods=post),
        Route("/reports/{key}/pdf", reports.pdf), Route("/reports/{key}/share", reports.share, methods=post),
        Route("/s/{credential}", reports.shared),
        Route("/billing", operations.billing, methods=both), Route("/admin", operations.admin, methods=both),
        Route("/activity", operations.activity),
        Route("/healthz", health), Route("/readyz", ready), Route("/robots.txt", robots),
        Route("/sitemap.xml", sitemap), Mount("/static", StaticFiles(directory=ROOT / "static"), name="static"),
    ]
    hosts = [urlsplit(config.origin).hostname]
    if config.environment != "production":
        hosts += ["localhost", "127.0.0.1", "testserver"]
    application = Starlette(routes=routes, lifespan=lifespan, exception_handlers={HTTPException: error, ValueError: error, Exception: error},
                            middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=hosts)])
    return Boundaries(application, config)


app = create_app()
