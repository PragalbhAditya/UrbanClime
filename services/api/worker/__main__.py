"""python -m worker <engine>: take that engine's simulations from the queue, one at a time."""

import sys
from datetime import timedelta

from redis import Redis
from rq import Queue, Worker
from rq.job import Job
from sqlalchemy import select, update

from app import alerts
from app.config import settings
from app.db import SessionLocal
from app.db import engine as database
from app.jobs import TIME_LIMIT_S, enqueue
from app.models import Engine, JobStatus, SimulationJob, utcnow
from worker.run import abandoned


def tidy(engine: Engine, connection: Redis) -> None:
    """After a crash or restart: end jobs nobody can still be running, and queue again those that got lost."""
    long_ago = utcnow() - timedelta(seconds=TIME_LIMIT_S[engine] + 300)
    with SessionLocal() as db:
        db.execute(
            update(SimulationJob)
            .where(
                SimulationJob.engine == engine,
                SimulationJob.status.in_([JobStatus.VALIDATING, JobStatus.RUNNING]),
                SimulationJob.started_at < long_ago,
            )
            .values(
                status=JobStatus.FAILED,
                error="The simulation worker stopped before it finished. Run it again.",
                finished_at=utcnow(),
            )
        )
        db.commit()
        waiting = select(SimulationJob).where(
            SimulationJob.engine == engine, SimulationJob.status == JobStatus.QUEUED
        )
        for job in db.scalars(waiting):
            if not Job.exists(str(job.id), connection=connection):
                enqueue(job)


class EngineWorker(Worker):
    """Jobs run in a fork, which must not share a database connection with this process. Hence dispose()."""

    def run_maintenance_tasks(self) -> None:  # at the start, then every 10 minutes
        super().run_maintenance_tasks()
        tidy(Engine(self.queues[0].name), self.connection)
        database.dispose()

    def handle_work_horse_killed(self, job, *how) -> None:
        super().handle_work_horse_killed(job, *how)
        abandoned(job.id)
        database.dispose()


if __name__ == "__main__":
    alerts.watch(wait=True)
    connection = Redis.from_url(settings.redis_url)
    EngineWorker([Queue(Engine(sys.argv[1]).value, connection=connection)], connection=connection).work()
