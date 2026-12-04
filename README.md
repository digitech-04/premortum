# PreMortem AI

**Test the failure before risking the future.**

A Termux-compatible project risk workspace. Create an account, capture a plan, run a persistent pre-mortem, and use the report to decide what to validate before spending more.

## Start locally

From the checkout on Termux with Python 3.14:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
sh scripts/start.sh
```

Open http://127.0.0.1:8000 and create your own account. Development analysis runs without credentials. Public sample data is available under **Sample report**. There are no default credentials.

To add the four labeled sample drafts after signing up:

```sh
python -m premortem.cli seed you@example.com
```

The seed command grants that local account the development Pro allowance. Enable `BILLING_PROVIDER=mock` to try plan changes without a payment. Restart the processes after editing `.env`.

## Architecture

- **Web** uses Starlette, Jinja2, vanilla JavaScript and CSS. No frontend build step.
- **Persistence** uses SQLAlchemy and SQLite in WAL mode. It stores accounts, drafts, documents, jobs, progress, reports, scenarios, reviews and share hashes.
- **Worker** uses transactional job claims, expiring leases, bounded retries and durable progress events. The browser connects via Server-Sent Events.
- **Analysts** use a bounded asyncio pipeline with deterministic fixture, OpenAI-compatible and Ollama-compatible providers. Every specialist result passes schema and evidence-reference checks.
- **Simulation** runs independently of the provider. See [scoring and operations](docs/operations.md).

Starlette and fastjsonschema replace FastAPI and Pydantic on this Termux build. The official PyPI Pydantic core package attempted a Rust build and failed on Android ARM64 with Python 3.14. The selected stack installs without that native Rust dependency.

## Commands

| Command | Action |
| --- | --- |
| `python -m premortem.cli migrate` | Initialize or check SQLite schema version |
| `sh scripts/start.sh` | Start the web process and worker |
| `python -m premortem.cli grant-admin you@example.com` | Grant an existing account administrator access |
| `python -m premortem.cli backup backup.sqlite3` | Create a consistent SQLite backup |
| `python -m premortem.jobs` | Run only the analysis worker |
| `python -m uvicorn premortem.app:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers` | Run only the web process |

## Verification

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
# In a second shell while the development app and worker are running:
python tests/live_smoke.py
```

The smoke script creates and removes disposable accounts. The suite covers engine repeatability, numeric validation, structured-provider retries, evidence links, PDF structure, expired job leases, test billing and the admin gate. The live smoke test covers the signed-in HTTP workflow, including tenant isolation and persisted progress. Browser rendering, paid providers and production deployment require separate verification. See [operations](docs/operations.md).

## Configuration

Copy [the example environment file](.env.example) and keep your local copy out of source control.

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `development`, `test`, or `production` |
| `APP_ORIGIN` | Browser origin. Production requires HTTPS. |
| `DATABASE_PATH` | SQLite path. Use an operator-owned persistent disk. |
| `AI_PROVIDER` | `mock`, `openai`, or `ollama`. Production refuses mock. |
| `AI_BASE_URL`, `AI_MODEL`, `AI_API_KEY` | Operator-trusted API base, model name and server-side key. OpenAI-compatible mode requires all three. Ollama supports a loopback HTTP URL ending in `/v1`. |
| `AI_TIMEOUT_SECONDS` | Per-attempt timeout in seconds |
| `AI_INPUT_USD_PER_MILLION`, `AI_OUTPUT_USD_PER_MILLION` | Optional model rates for usage estimates |
| `BILLING_PROVIDER` | `disabled` or development-only `mock` |
| `CONTACT_EMAIL` | Operator support address for the public Contact page |
| `BIND_HOST`, `PORT` | Optional exported shell overrides for the start script |

## Scope

This build includes password authentication and a personal workspace. Live payments and webhooks, emailed verification and recovery, OAuth, organizations, cross-user collaboration, and external telemetry are outstanding. The Team tier represents higher personal-workspace quotas. Document extraction supports UTF-8 TXT, Markdown, and CSV. The PDF exporter uses built-in Latin-script fonts. Browser printing supports the device's available fonts.
