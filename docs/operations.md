# Scoring, security and deployment

## Calculation

The cash engine simulates 18 monthly periods using the user's currency. Launch, development and regulatory delay gate sales. The cash ledger starts with budget, subtracts burn, service costs and modeled acquisition costs, and records the first month cash falls below zero. Operating break-even is the first positive-sales month with nonnegative net operating cash. A complete reachable-market, price and conversion model applies churn and caps acquisition at the remaining market. Otherwise the engine uses expected monthly revenue or expected customers times price. Costs and demand use illustrative triangular ranges with a reproducible seed. Runway limits resolve to months, with 18 representing survival through the modeled horizon.

The resilience calculation starts from 40 points and adds up to 60 from cash resilience. Cash resilience weights median runway at 70% and the worst listed stress runway at 30%. With no usable financial baseline it uses a neutral 0.5 before deductions. The engine subtracts up to 50 points from the five highest priority risks and up to 15 for incomplete inputs. Priority multiplies likelihood, impact, detectability adjustment, urgency, confidence and completeness. The displayed interval widens with missing data, run variability and partial analyst coverage. Recommendation thresholds are 80 Proceed, 60 Validate, 45 Pivot, 25 Pause, and below 25 Stop. These are heuristics, and the interval has no statistical confidence interpretation.

The comparison lab changes numerical assumptions while preserving the original seed and analyst findings. A new qualitative assessment requires a new project run. The ten stress scenarios apply explicit illustrative shocks. Team size is tracked in scenarios, but delivery consequences from losing a member are represented by the documented delay, demand and cost shocks.

## Trust boundaries

The app uses bound SQL parameters and owner-scoped lookups. SQLite tenancy separation lives in the application and requires verification before a public rollout. Passwords use salted PBKDF2-SHA256 with 600,000 rounds. Random session tokens and share tokens are hashed at rest. Mutations require CSRF tokens, with an Origin check when available. Production sets secure cookies, strict transport security, and a same-origin Content Security Policy. The worker does not follow provider redirects, and operators control the provider URL. Uploaded documents are treated as inert UTF-8 data. Review provider transfers and backup retention before accepting sensitive projects.

## Deployment on one host

1. Provision Python and writable disk outside shared/public directories. Run under a dedicated unprivileged account.
2. Install `requirements.txt` in a virtual environment. Use a persistent SQLite path and restrict the database, WAL, secret file and backups to that account.
3. Set `APP_ENV=production`, an HTTPS `APP_ORIGIN`, a real AI provider and its secrets. Set `BILLING_PROVIDER=disabled`. Review the public privacy notice and set a support address.
4. Use a TLS reverse proxy and pass through the canonical Host header. Disable response buffering on `/runs/*/events` and set its idle timeout beyond sixty seconds. Do not log private share URLs or enable caching for authenticated content. Configure request limits at the edge.
5. Start the web process and worker in the same host and on the same local disk through a process supervisor available on the target host. `sh scripts/start.sh` provides a foreground launcher for Termux. Android may suspend or terminate background processes.
6. Confirm `/healthz` and `/readyz`. Monitor worker process health, queued and failed job counts, disk space, API 5xx, and provider failures. Use the protected Admin page to retry dead-lettered jobs. Request logs omit private URLs by default when the documented launch command is used.
7. Back up with `python -m premortem.cli backup /secure/path/backup.sqlite3`. Restrict access and rotate encrypted backups. Restore into a separate test directory and verify schema and an existing account before replacing a production database. Pause writers for rollback or a production restore.

SQLite and the worker are designed for one host. Moving to several hosts requires a shared transactional database, a coordinated queue, and deployment-specific security checks.

## Manual verification before launch

1. Create two accounts and verify one cannot open the other's projects, run events, or reports.
2. Edit a draft, leave, return, and check saved inputs. Upload a UTF-8 document and reject an unsupported file.
3. Start a run, leave the page, reopen it, and watch persisted progress reach the report.
4. Compare a lower-budget scenario, save a risk review, download a PDF, and open then revoke a private share link.
5. In development mode, change plan and verify server-side allowances. Confirm the admin route denies an ordinary account.
6. Export data, then delete the test account. Check that public shares expire and revoked or deleted sessions lose access.
7. Interrupt the worker, then restart it and verify an expired job lease is recovered without publishing duplicate reports.
