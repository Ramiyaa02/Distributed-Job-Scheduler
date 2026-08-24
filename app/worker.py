from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from scheduler_db.database import SessionLocal
from app.services import (
    begin_execution,
    claim_next_job_for_worker,
    finish_execution,
    heartbeat_worker,
    register_worker,
    shutdown_worker,
)
from scheduler_db.models import Worker

logger = logging.getLogger("scheduler.worker")


class PollingWorker:
    def __init__(
        self,
        project_id: str,
        worker_name: str,
        queue_id: str | None = None,
        poll_interval: float = 1.0,
        heartbeat_interval: float = 5.0,
    ) -> None:
        self.project_id = project_id
        self.worker_name = worker_name
        self.queue_id = queue_id
        self.poll_interval = float(poll_interval)
        self.heartbeat_interval = float(heartbeat_interval)
        self.stop_event = threading.Event()
        self.worker_id: str | None = None
        self._last_heartbeat = 0.0

    def register(self) -> Worker:
        if self.worker_id is not None:
            with SessionLocal() as db:
                worker = db.get(Worker, self.worker_id)
                if worker is not None:
                    return worker
        external_id = f"{self.worker_name}-{uuid4().hex[:8]}"
        with SessionLocal() as db:
            worker = register_worker(db, self.project_id, external_id, self.worker_name, self.queue_id)
            self.worker_id = str(worker.id)
            self._last_heartbeat = time.monotonic()
            logger.info("Worker %s registered for project %s", self.worker_id, self.project_id)
            return worker

    def heartbeat(self, status: str = "ACTIVE", details: dict[str, Any] | None = None) -> Worker:
        if self.worker_id is None:
            self.register()
        with SessionLocal() as db:
            worker = heartbeat_worker(db, self.worker_id, status=status, details=details)
            self._last_heartbeat = time.monotonic()
            logger.info("Worker %s heartbeat: %s", self.worker_id, status)
            return worker

    def request_stop(self) -> None:
        self.stop_event.set()
        if self.worker_id is not None:
            with SessionLocal() as db:
                shutdown_worker(db, self.worker_id)

    def stop(self) -> None:
        self.request_stop()

    def _execute_job(self, job: Any, callback: Callable[[Any], Any] | None = None) -> dict[str, Any]:
        if self.worker_id is None:
            raise RuntimeError("Worker must be registered before executing jobs")

        with SessionLocal() as db:
            execution = begin_execution(db, str(job.id), self.worker_id)
            try:
                if callback is not None:
                    result = callback(job)
                else:
                    result = {"status": "ok"}
                finish_execution(db, str(job.id), str(execution.id), self.worker_id, success=True)
                logger.info("Worker %s completed job %s", self.worker_id, job.id)
                return {"job_id": str(job.id), "status": "COMPLETED", "result": result}
            except Exception as exc:  # pragma: no cover - exercised by tests via service flow
                logger.exception("Worker %s failed job %s: %s", self.worker_id, job.id, exc)
                finish_execution(
                    db,
                    str(job.id),
                    str(execution.id),
                    self.worker_id,
                    success=False,
                    error_message=str(exc),
                    error_details={"type": type(exc).__name__},
                )
                return {"job_id": str(job.id), "status": "FAILED", "error": str(exc)}

    def poll_once(self, callback: Callable[[Any], Any] | None = None) -> dict[str, Any] | None:
        if self.stop_event.is_set():
            return None
        if self.worker_id is None:
            self.register()

        with SessionLocal() as db:
            job = claim_next_job_for_worker(db, self.worker_id, self.queue_id)
            if job is None:
                return None
            execution = begin_execution(db, str(job.id), self.worker_id)
            try:
                if callback is not None:
                    result = callback(job)
                else:
                    result = {"status": "ok"}
                finish_execution(db, str(job.id), str(execution.id), self.worker_id, success=True)
                logger.info("Worker %s completed job %s", self.worker_id, job.id)
                return {"job_id": str(job.id), "status": "COMPLETED", "result": result}
            except Exception as exc:
                logger.exception("Worker %s failed job %s: %s", self.worker_id, job.id, exc)
                finish_execution(
                    db,
                    str(job.id),
                    str(execution.id),
                    self.worker_id,
                    success=False,
                    error_message=str(exc),
                    error_details={"type": type(exc).__name__},
                )
                return {"job_id": str(job.id), "status": "FAILED", "error": str(exc)}

    def run(self, callback: Callable[[Any], Any] | None = None) -> None:
        if self.worker_id is None:
            self.register()
        logger.info("Worker loop started for %s", self.worker_id)
        try:
            while not self.stop_event.is_set():
                result = self.poll_once(callback)
                if result is None and time.monotonic() - self._last_heartbeat >= self.heartbeat_interval:
                    self.heartbeat()
                if result is None:
                    time.sleep(self.poll_interval)
        finally:
            self.stop_event.set()
            if self.worker_id is not None:
                with SessionLocal() as db:
                    shutdown_worker(db, self.worker_id)
            logger.info("Worker loop stopped for %s", self.worker_id)
