import asyncio
import json
import logging
import random
import signal

import httpx

from .analysts import analyze
from .config import Settings
from .db import Database, dump, execute, now, one, uid
from .providers import Provider, ProviderFailure

log = logging.getLogger("premortem.worker")
ATTEMPTS = 3
LEASE_SECONDS = 900


class LeaseLost(Exception):
    pass


def record(connection, job: str, message: str) -> None:
    execute(connection, "INSERT INTO events(job_id,message,created_at) VALUES(:job,:message,:at)",
            job=job, message=message, at=now())


def claim(database: Database) -> dict | None:
    with database.transaction(write=True) as connection:
        expired = all_expired(connection)
        for row in expired:
            execute(connection, "UPDATE jobs SET status='failed',lease=NULL,expires=NULL,finished_at=:at WHERE id=:id",
                    at=now(), id=row)
            record(connection, row, "Worker lease expired after the final attempt.")
        job = one(connection, """
            SELECT * FROM jobs
            WHERE (status='queued' AND available<=:at) OR (status='running' AND expires<=:at AND attempts<:max)
            ORDER BY available,created_at LIMIT 1
        """, at=now(), max=ATTEMPTS)
        if not job:
            return None
        lease = uid()
        execute(connection, """UPDATE jobs SET status='running',attempts=attempts+1,lease=:lease,expires=:expires
                               WHERE id=:id""", lease=lease, expires=now()+LEASE_SECONDS, id=job["id"])
        record(connection, job["id"], "Worker started analysis")
        return {**job, "lease": lease, "attempts": job["attempts"] + 1}


def all_expired(connection) -> list[str]:
    return list(execute(connection, """SELECT id FROM jobs
        WHERE status='running' AND expires<=:at AND attempts>=:max LIMIT 100""", at=now(), max=ATTEMPTS).scalars())


def protect(connection, job: dict) -> None:
    row = one(connection, "SELECT lease,status,expires FROM jobs WHERE id=:id", id=job["id"])
    if not row or row["lease"] != job["lease"] or row["status"] != "running" or row["expires"] <= now():
        raise LeaseLost


async def handle(database: Database, job: dict, provider: Provider) -> None:
    def progress(message: str) -> None:
        with database.transaction(write=True) as connection:
            protect(connection, job)
            record(connection, job["id"], message)

    try:
        report = await analyze(json.loads(job["snapshot"]), job["seed"], job["iterations"], provider, progress)
        with database.transaction(write=True) as connection:
            protect(connection, job)
            execute(connection, """INSERT INTO reports(id,job_id,project_id,data,score,created_at)
                VALUES(:id,:job,:project,:data,:score,:at)""", id=uid(), job=job["id"],
                    project=job["project_id"], data=dump(report), score=report["calculation"]["score"], at=now())
            execute(connection, """UPDATE jobs SET status='completed',lease=NULL,expires=NULL,finished_at=:at
                                   WHERE id=:id""", at=now(), id=job["id"])
            record(connection, job["id"], "Report ready")
    except LeaseLost:
        return
    except Exception as error:
        log.warning("job_failed id=%s error_type=%s", job["id"], type(error).__name__)
        try:
            with database.transaction(write=True) as connection:
                protect(connection, job)
                retry = job["attempts"] < ATTEMPTS
                execute(connection, """UPDATE jobs SET status=:status,available=:available,lease=NULL,expires=NULL,
                    finished_at=:finished WHERE id=:id""", status="queued" if retry else "failed",
                        available=now() + 2 ** job["attempts"] + random.randrange(3),
                        finished=None if retry else now(), id=job["id"])
                reason = "Analysts are temporarily unavailable." if isinstance(error, ProviderFailure) else "Analysis encountered an error."
                record(connection, job["id"], reason + (" A retry is queued." if retry else " Review settings or start a new run."))
        except LeaseLost:
            return


async def work() -> None:
    settings = Settings.load()
    database = Database(settings.database)
    database.migrate()
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with httpx.AsyncClient(timeout=settings.ai_timeout, follow_redirects=False, trust_env=False) as client:
        provider = Provider(settings, client)
        while not stop.is_set():
            job = claim(database)
            if job:
                await handle(database, job, provider)
            else:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except TimeoutError:
                    pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(work())
