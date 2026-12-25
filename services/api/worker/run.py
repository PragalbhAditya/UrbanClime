"""Runs one queued simulation: checks it, starts its engine as a separate program, and keeps the results.

The engine sees two folders and nothing else: no database, no storage, no passwords. If it fails, or isn't
installed, the job fails and says why. A result is never made up or replaced by an estimate.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import suppress
from pathlib import Path

from sqlalchemy import select, update

from app import storage
from app.db import SessionLocal
from app.jobs import TIME_LIMIT_S as LIMITS
from app.models import ACTIVE, JobStatus, SimulationJob, SimulationOutput, Validation, utcnow

log = logging.getLogger("urbanclime.worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

ROOT = Path(__file__).resolve().parents[1]
POLL_S = 0.5
TIME_LIMIT_S = {engine.value: seconds for engine, seconds in LIMITS.items()}
TYPES = {".json": "application/json", ".csv": "text/csv", ".png": "image/png", ".jpg": "image/jpeg"}
TYPES |= {".pdf": "application/pdf", ".zip": "application/zip"}


class Failed(Exception):
    """Its message is shown to the person who asked for the simulation."""


class Cancelled(Exception):
    pass


def command(engine: str, given: str, out: str) -> list[str]:
    return [sys.executable, "-m", "worker.child", engine, given, out]


def folder_name(id: uuid.UUID) -> str:
    return f"simulation-{id}-"


def surroundings_for_engine() -> dict[str, str]:
    """Only harmless settings reach an engine, whose input comes from customers."""
    return {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "LANG", "TMPDIR"} or k.startswith("ENGINE_")
    }


def _change(job_id: uuid.UUID, **values) -> bool:
    """Update a job that is still going. False means it was cancelled or finished meanwhile."""
    with SessionLocal() as db:
        found = db.execute(
            update(SimulationJob)
            .where(SimulationJob.id == job_id, SimulationJob.status.in_(ACTIVE))
            .values(**values)
            .returning(SimulationJob.id)
        ).one_or_none()
        db.commit()
    return found is not None


def run(job_id: str) -> None:
    id = uuid.UUID(job_id)
    with SessionLocal() as db:
        # Taking the job and marking it are one step, so two workers can't run the same one.
        job = db.execute(
            update(SimulationJob)
            .where(SimulationJob.id == id, SimulationJob.status == JobStatus.QUEUED)
            .values(status=JobStatus.VALIDATING, started_at=utcnow())
            .returning(SimulationJob.engine, SimulationJob.input_key, SimulationJob.input_sha256)
        ).one_or_none()
        db.commit()
    if job is None:
        return
    log.info("job=%s engine=%s started", id, job.engine.value)
    try:
        with tempfile.TemporaryDirectory(prefix=folder_name(id)) as folder:
            given, out = Path(folder, "in"), Path(folder, "out")
            given.mkdir()
            out.mkdir()
            content = _checked(job.input_key, job.input_sha256)
            (given / "input.json").write_bytes(content)
            if weather := json.loads(content).get("weather"):
                (given / "weather.epw").write_bytes(_checked(weather["key"], weather["sha256"]))
            for name, file in json.loads(content).get("files", {}).items():
                (given / name).write_bytes(_checked(file["key"], file["sha256"]))
            _watch(id, job.engine.value, given, out)
            _keep(id, out)
        log.info("job=%s completed", id)
    except Cancelled:
        log.info("job=%s cancelled", id)
    except Failed as reason:
        log.warning("job=%s failed: %s", id, reason)
        _change(id, status=JobStatus.FAILED, error=str(reason), finished_at=utcnow())
    except Exception:
        log.exception("job=%s crashed", id)
        _change(
            id, status=JobStatus.FAILED, error="The simulation stopped unexpectedly.", finished_at=utcnow()
        )


def _checked(key: str, sha256: str) -> bytes:
    content = storage.get(key).read()
    if hashlib.sha256(content).hexdigest() != sha256:
        raise Failed("The stored input doesn't match its checksum, so it can't be trusted.")
    return content


def _watch(id: uuid.UUID, engine: str, given: Path, out: Path) -> None:
    """Start the engine, pass on its progress, and stop it when it is cancelled or takes too long."""
    with (out / "log.txt").open("wb") as output:
        child = subprocess.Popen(  # noqa: S603 -- our own command with our own paths
            command(engine, str(given), str(out)),
            cwd=ROOT,
            # Its temporary files go where they are removed with the job, even if it is killed.
            env=surroundings_for_engine() | {"TMPDIR": str(out.parent)},
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        (out.parent / "pid").write_text(str(child.pid))
        deadline = time.monotonic() + TIME_LIMIT_S[engine]
        try:
            while child.poll() is None:
                time.sleep(POLL_S)
                share = _progress(out)
                if share is not None:
                    going = _change(id, status=JobStatus.RUNNING, progress=min(share, 0.99))
                else:
                    going = _still_wanted(id)
                if not going:
                    raise Cancelled
                if time.monotonic() > deadline and child.poll() is None:
                    minutes = TIME_LIMIT_S[engine] / 60
                    raise Failed(
                        f"It took longer than {minutes:.0f} minutes. Try a smaller or coarser simulation."
                    )
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)  # and whatever programs it started
            child.wait()
    said = (out / "log.txt").read_text(errors="replace")[-20_000:]
    problems = out / "problems.json"
    if problems.exists():
        raise Failed(" ".join(json.loads(problems.read_text()))[:1000])
    if child.returncode != 0:
        log.error("job=%s engine said: %s", id, said)
        if missing := re.search(r"ModuleNotFoundError: No module named '([\w.]+)'", said):
            raise Failed(f"This needs {missing[1]}, which isn't installed on the simulation worker.")
        raise Failed("The engine stopped with an error. Our logs have the details.")


def _progress(out: Path) -> float | None:
    try:
        return float((out / "progress").read_text())
    except (OSError, ValueError):
        return None


def _still_wanted(id: uuid.UUID) -> bool:
    with SessionLocal() as db:
        return db.scalar(select(SimulationJob.status).where(SimulationJob.id == id)) in ACTIVE


def _refuse(constant: str):
    raise ValueError(f"{constant} is not a result")


def _keep(id: uuid.UUID, out: Path) -> None:
    """Check what the engine left behind, store it, and mark the job as completed."""
    try:
        result = json.loads((out / "result.json").read_text(), parse_constant=_refuse)
        files = {name: out / name for name in result["outputs"]}
        for name, path in files.items():
            if not re.fullmatch(r"[\w-]+\.\w+", name) or path.is_symlink() or path.stat().st_size == 0:
                raise ValueError(f"unusable output {name!r}")
            if name.endswith(".json"):
                json.loads(path.read_text(), parse_constant=_refuse)
        values = {
            "engine_name": result["engine"],
            "engine_version": result["engine_version"],
            "validation": Validation(result["validation"]),
            "assumptions": result["assumptions"],
            "warnings": result["warnings"],
            "summary": result["summary"],
        }
    except (OSError, ValueError, KeyError, TypeError) as problem:
        log.exception("job=%s left unusable results", id)
        raise Failed("The engine's results were incomplete, so they were not kept.") from problem
    rows = []
    for name, path in files.items():
        key = f"simulations/{id}/{name}"
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
            file.seek(0)
            kind = TYPES.get(path.suffix, "application/octet-stream")
            storage.put(key, file, path.stat().st_size, kind)
        rows.append(
            SimulationOutput(
                job_id=id, name=name, storage_key=key, size_bytes=path.stat().st_size, sha256=digest
            )
        )
    with SessionLocal() as db:
        done = db.execute(
            update(SimulationJob)
            .where(SimulationJob.id == id, SimulationJob.status.in_(ACTIVE))
            .values(status=JobStatus.COMPLETED, progress=1, finished_at=utcnow(), **values)
            .returning(SimulationJob.id)
        ).one_or_none()
        if done is None:
            db.rollback()
            raise Cancelled
        db.add_all(rows)
        db.commit()


def abandoned(job_id: str) -> None:
    """The process running this job was killed, for example because memory ran out. Clean up after it."""
    id = uuid.UUID(job_id)
    log.error("job=%s its process was killed", id)
    for folder in Path(tempfile.gettempdir()).glob(folder_name(id) + "*"):
        with suppress(OSError, ValueError):
            os.killpg(int((folder / "pid").read_text()), signal.SIGKILL)
        shutil.rmtree(folder, ignore_errors=True)
    _change(
        id,
        status=JobStatus.FAILED,
        error="The simulation worker stopped unexpectedly. A smaller or coarser simulation may work.",
        finished_at=utcnow(),
    )
