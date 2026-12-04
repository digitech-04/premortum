"""Run against a started development app and worker using disposable accounts."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx

ROOT = os.environ.get("SMOKE_ORIGIN", "http://127.0.0.1:8000")
PASSWORD = "smoke-" + uuid4().hex


def check(response, status=200):
    assert response.status_code == status, (response.request.url.path, response.status_code, response.text[:500])
    return response


def hidden(response, name):
    return re.search(rf'<input(?=[^>]*\bname="{name}")(?=[^>]*\bvalue="([^"]+)")[^>]*>', response.text)[1]


def post(client, url, csrf, **values):
    return client.post(url, data={"csrf": csrf, **values})


def register(client):
    signup = check(client.get("/signup"))
    email = f"smoke-{uuid4().hex}@example.test"
    check(post(client, "/signup", hidden(signup, "csrf"), email=email, password=PASSWORD), 303)
    settings = check(client.get("/settings"))
    csrf = hidden(settings, "csrf")
    check(post(client, "/settings", csrf, name="Smoke Analyst", country="India", currency="INR"), 303)
    return csrf


def run():
    assert check(httpx.get(f"{ROOT}/readyz")).json()["status"] == "ready"
    assert "Fixlane home services" in check(httpx.get(f"{ROOT}/sample-report")).text
    print("PASS readiness and public sample", flush=True)
    with httpx.Client(base_url=ROOT, timeout=30) as owner, httpx.Client(base_url=ROOT) as other:
        csrf = register(owner)
        other_csrf = register(other)
        try:
            check(owner.get("/admin"), 404)
            check(owner.post("/projects/create", data={"csrf": "wrong"}), 403)
            edit = check(post(owner, "/projects/create", csrf), 303).headers["location"]
            check(post(owner, "/projects/create", csrf), 409)
            check(other.get(edit), 404)
            editor = check(owner.get(edit))
            revision = int(hidden(editor, "revision"))
            project = {"title": "Repair desk pilot", "category": "Local business", "stage": "Pilot",
                       "currency": "INR", "details": {
                           "description": "Coordinate vetted local repair technicians.",
                           "problem": "Residents struggle to get a reliable repair quote.",
                           "solution": "Pilot a dispatch line and share a written quote before booking.",
                           "users": "Apartment households in two neighborhoods.",
                       }, "financials": {"budget": 180000, "burn": 38000, "revenue": 27000}}
            saved = owner.post(edit, json={"revision": revision, "project": project},
                               headers={"X-CSRF-Token": csrf, "Accept": "application/json"})
            assert check(saved).json()["revision"] == revision + 1
            check(owner.post(edit, json={"revision": revision, "project": project},
                             headers={"X-CSRF-Token": csrf, "Accept": "application/json"}), 409)
            assert project["title"] in check(owner.get(edit)).text
            check(owner.post(f"{edit}/documents", data={"csrf": csrf},
                             files={"document": ("brief.txt", b"Run a two-week pilot with fixed quotes.")}), 303)
            check(owner.post(f"{edit}/documents", data={"csrf": csrf},
                             files={"document": ("invalid.pdf", b"not a PDF")}), 415)
            print("PASS signup, profile, tenant isolation, CSRF, quota, autosave, upload", flush=True)
            key = hidden(check(owner.get(edit)), "request_key")

            def start():
                return check(post(owner, f"{edit}/start", csrf, request_key=key, seed=42, iterations=100), 303).headers["location"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                runs = list(pool.map(lambda _: start(), range(2)))
            assert runs[0] == runs[1]
            check(other.get(runs[0] + "/events"), 404)
            finished = None
            events = []
            with owner.stream("GET", runs[0] + "/events") as stream:
                assert stream.status_code == 200
                for line in stream.iter_lines():
                    if line.startswith("data: "):
                        item = json.loads(line[6:])
                        if "message" in item:
                            events.append(item["message"])
                        if item.get("status") == "completed":
                            finished = item["report"]
                            break
            assert finished and "Running deterministic stress scenarios" in events and "Report ready" in events
            report = f"/reports/{finished}"
            assert "Failure replay" in check(owner.get(report)).text
            check(other.get(report), 404)
            print("PASS concurrent idempotency, persistent worker, authenticated SSE and report", flush=True)
            comparison = check(post(owner, report + "/scenario", csrf, budget=80000), 303).headers["location"]
            assert "Baseline vs. modified" in check(owner.get(comparison.split("#")[0])).text
            assert check(owner.get(report + "/pdf")).content.startswith(b"%PDF-")
            shared = check(post(owner, report + "/share", csrf, confirm="yes"))
            link = re.search(r'id="share-link"|/s/[\w-]{43}', shared.text)[0]
            assert link.startswith("/s/")
            assert "Evidence values are hidden" in check(other.get(link)).text
            share_id = re.search(r'name="revoke" value="([\w-]+)"', check(owner.get(report)).text)[1]
            check(post(owner, report + "/share", csrf, revoke=share_id), 303)
            check(other.get(link), 404)
            exported = check(owner.get("/settings/export")).json()
            assert len(exported["projects"]) == 1 and len(exported["jobs"]) == 1
            print("PASS scenario comparison, PDF download, share and revocation, account export", flush=True)
        finally:
            for client, credential in ((owner, csrf), (other, other_csrf)):
                check(post(client, "/settings/delete", credential, confirm="DELETE", password=PASSWORD), 303)
                check(client.get("/workspace"), 303)
    print("PASS account deletion and session invalidation", flush=True)


if __name__ == "__main__":
    run()
