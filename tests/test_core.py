import asyncio
import json
from dataclasses import replace

import httpx
import pytest
from starlette.testclient import TestClient

from premortem import jobs, store
from premortem.analysts import analyze
from premortem.app import create_app
from premortem.config import Settings
from premortem.db import Database, execute, now, one
from premortem.engine import Inputs, cashflow, simulate
from premortem.models import Invalid, blank, financial_check
from premortem.pdf import export_pdf
from premortem.providers import Provider
from premortem.sample import SAMPLES
from premortem.security import digest
from live_smoke import hidden


def config(tmp_path):
    return Settings(str(tmp_path / "test.sqlite3"), "http://testserver", "test",
                    "mock", "https://example.test/v1", "", "", 5, "mock")


def test_engine_repeatability_and_direction():
    baseline = Inputs(budget=120000, burn=20000, revenue=12000, launch_delay=2)
    original = simulate(baseline, [], .8, 42, 150)
    assert original == simulate(baseline, [], .8, 42, 150)
    assert original["stress"]["Budget cut by 30%"]["runway"] < original["baseline"]["runway"]
    assert cashflow(replace(baseline, budget=0))["runway"] == 0
    assert not simulate(Inputs(), [], .8, 42, 100)["financial_modeled"]
    assert simulate(Inputs(burn=20), [], .8, 42, 100, supplied={"budget", "burn"})["financial_modeled"]


def test_invalid_numeric_fields():
    for value in ({"burn": float("nan")}, {"conversion": 1.01}, {"revenue": -1}, {"bogus": 100}):
        with pytest.raises(Invalid):
            financial_check(value)


def test_provider_retries_invalid_json(tmp_path):
    settings = replace(config(tmp_path), provider="openai", model="fixture", ai_key="test")
    calls = []

    def response(request):
        calls.append(json.loads(request.content))
        content = "not json" if len(calls) == 1 else '{"answer":"checked"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
            return await Provider(settings, client).complete(
                "Fixture", "Return an answer", {}, {"type": "object", "required": ["answer"]}, lambda: {}
            )

    result = asyncio.run(run())
    assert result.value == {"answer": "checked"}
    assert result.metadata["attempts"] == len(calls) == 2


def test_report_evidence_links_and_pdf_cross_reference(tmp_path):
    async def run():
        async with httpx.AsyncClient() as client:
            project = {**blank(), **SAMPLES[1]}
            return await analyze({"project": project, "documents": []}, 42, 100,
                                 Provider(config(tmp_path), client), lambda _: None)

    report = asyncio.run(run())
    evidence = {item["id"] for item in report["evidence"]}
    assert len(report["findings"]) == 7
    assert all(set(risk["supporting_assumption_ids"]) <= evidence for risk in report["risks"])
    document = export_pdf(report)
    xref = int(document.split(b"startxref\n")[1].splitlines()[0])
    assert document[xref:].startswith(b"xref\n")
    records = document[xref:].splitlines()
    count = int(records[1].split()[1])
    for number, row in enumerate(records[3:2+count], 1):
        offset = int(row.split()[0])
        assert document[offset:].startswith(f"{number} 0 obj".encode())


def test_expired_lease_is_reclaimed_and_dead_lettered(tmp_path):
    database = Database(config(tmp_path).database)
    database.migrate()
    with database.transaction(write=True) as connection:
        execute(connection, "INSERT INTO users(id,email,password,created_at) VALUES('u','job@example.test','x',:at)", at=now())
        account = {"id": "u"}
        key = store.create_project(connection, account, blank())
        job = store.start(connection, account, store.project(connection, "u", key), "key", {"seed": 42, "iterations": 100})
    initial = jobs.claim(database)
    assert initial["id"] == job and initial["attempts"] == 1
    with database.transaction(write=True) as connection:
        execute(connection, "UPDATE jobs SET expires=:expires WHERE id=:id", expires=now()-1, id=job)
    reclaimed = jobs.claim(database)
    assert reclaimed["attempts"] == 2 and initial["lease"] != reclaimed["lease"]
    with database.transaction(write=True) as connection:
        with pytest.raises(jobs.LeaseLost):
            jobs.protect(connection, initial)
        execute(connection, "UPDATE jobs SET attempts=:attempts, expires=:expires WHERE id=:id",
                attempts=jobs.ATTEMPTS, expires=now()-1, id=job)
    assert jobs.claim(database) is None
    with database.transaction() as connection:
        assert one(connection, "SELECT status FROM jobs WHERE id=:id", id=job)["status"] == "failed"


def test_mock_billing_and_admin_gate(tmp_path):
    with TestClient(create_app(config(tmp_path)), base_url="http://testserver", follow_redirects=False) as client:
        csrf = hidden(client.get("/signup"), "csrf")
        assert client.post("/signup", data={"csrf": csrf, "email": "test@example.test", "password": "long safe password"}).status_code == 303
        csrf = hidden(client.get("/settings"), "csrf")
        assert client.get("/admin").status_code == 404
        assert client.post("/billing", data={"csrf": csrf, "plan": "pro"}).status_code == 303
        assert "Current plan <strong>Pro" in client.get("/billing").text
        database = Database(config(tmp_path).database)
        with database.transaction(write=True) as connection:
            execute(connection, "UPDATE users SET role='admin' WHERE email='test@example.test'")
        assert client.get("/admin").status_code == 200
        cookie = client.cookies["premortem_session"]
        with database.transaction() as connection:
            assert one(connection, "SELECT token_hash FROM sessions")["token_hash"] == digest(cookie)
