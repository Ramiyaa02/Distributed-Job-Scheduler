from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

import logging
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_org_membership, require_project_membership, require_queue_membership
from app.schemas import (
    DeadLetterQueueEntryOut,
    HeartbeatIn,
    JobCreate,
    JobExecutionOut,
    JobHistoryOut,
    JobLogOut,
    JobOut,
    OrganizationCreate,
    OrganizationOut,
    PaginatedDeadLetterQueue,
    PaginatedJobs,
    PaginatedProjects,
    PaginatedQueues,
    PaginatedWorkers,
    ProjectCreate,
    ProjectOut,
    QueueCreate,
    QueueOut,
    QueueStatsOut,
    RetryPolicyCreate,
    RetryPolicyOut,
    WorkerCreate,
    WorkerHealthOut,
    WorkerOut,
)
from app.services import (
    begin_execution,
    claim_next_job_for_worker,
    create_job,
    create_organization,
    create_project,
    create_queue,
    finish_execution,
    get_job,
    get_job_history,
    get_or_create_user,
    get_queue_stats,
    get_worker_health,
    heartbeat_worker,
    list_dead_letter_entries,
    list_dead_letters_for_user,
    list_jobs,
    list_jobs_for_user,
    list_organizations,
    list_projects,
    list_projects_for_user,
    list_queues,
    list_queues_for_user,
    list_workers_for_user,
    mark_job_for_retry,
    pause_queue,
    register_worker,
    resume_queue,
    shutdown_worker,
    upsert_retry_policy,
)
from scheduler_db.database import get_db
from scheduler_db.models import JobExecution, JobLog, Organization, Project, Queue, User, Worker

logger = logging.getLogger("scheduler.api")
app = FastAPI(title="Distributed Job Scheduler API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5174", "http://127.0.0.1:5174", "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"^http://localhost(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*", "X-User-Firebase-Uid", "X-User-Email"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning("validation_error path=%s errors=%s", request.url.path, exc.errors())
    return JSONResponse(status_code=422, content={"error": {"type": "validation_error", "detail": exc.errors()}})


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    logger.warning("http_error path=%s status=%s detail=%s", request.url.path, exc.status_code, exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"error": {"type": "http_error", "detail": exc.detail}})


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    logger.info("request method=%s path=%s", request.method, request.url.path)
    try:
        response = await call_next(request)
        logger.info("response method=%s path=%s status=%s", request.method, request.url.path, response.status_code)
        return response
    except Exception:
        logger.exception("request_failed method=%s path=%s", request.method, request.url.path)
        raise


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/auth/dev-login")
def dev_login(
    payload: dict,
    db: Annotated[Session, Depends(get_db)],
):
    firebase_uid = payload.get("firebase_uid") or payload.get("user_id") or "dev-user"
    email = payload.get("email") or f"{firebase_uid}@local.test"
    user = get_or_create_user(db, firebase_uid, email=email, display_name=payload.get("display_name"))
    return {"user": {"id": str(user.id), "email": user.email, "firebase_uid": user.firebase_uid}}


@app.get("/organizations", response_model=list[OrganizationOut])
def list_organizations_route(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return list_organizations(db, current_user)


@app.get("/organizations/{organization_id}", response_model=OrganizationOut)
def get_organization_route(
    organization_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    org = db.get(Organization, organization_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    require_org_membership(str(org.id), current_user, db)
    return org


@app.post("/organizations", response_model=OrganizationOut)
def create_organization_route(
    payload: OrganizationCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    org = create_organization(db, current_user, payload.name, payload.slug)
    return org


@app.get("/projects", response_model=PaginatedProjects)
def list_projects_route(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    organization_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    result = list_projects_for_user(db, current_user, organization_id=organization_id, page=page, page_size=page_size)
    return {**result, "items": result["items"]}


@app.get("/projects/{project_id}", response_model=ProjectOut)
def get_project_route(
    project_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    require_project_membership(str(project.id), current_user, db)
    return project


@app.post("/projects", response_model=ProjectOut)
def create_project_route(
    payload: ProjectCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_org_membership(str(payload.organization_id), current_user, db)
    project = create_project(db, current_user, str(payload.organization_id), payload.name, payload.description)
    return project


@app.get("/queues", response_model=PaginatedQueues)
def list_queues_route(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    project_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    result = list_queues_for_user(db, current_user, project_id=project_id, page=page, page_size=page_size)
    return {**result, "items": result["items"]}


@app.get("/queues/{queue_id}", response_model=QueueOut)
def get_queue_route(
    queue_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    queue = db.get(Queue, queue_id)
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")
    require_queue_membership(str(queue.id), current_user, db)
    return queue


@app.post("/queues", response_model=QueueOut)
def create_queue_route(
    payload: QueueCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_project_membership(payload.project_id, current_user, db)
    return create_queue(
        db,
        current_user,
        project_id=payload.project_id,
        name=payload.name,
        description=payload.description,
        priority=payload.priority,
        concurrency_limit=payload.concurrency_limit,
        retry_policy_id=payload.retry_policy_id,
        is_paused=payload.is_paused,
    )


@app.post("/retry-policies", response_model=RetryPolicyOut)
def create_retry_policy_route(
    payload: RetryPolicyCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return upsert_retry_policy(db, payload.model_dump())


@app.post("/jobs", response_model=JobOut)
def create_job_route(
    payload: JobCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_queue_membership(payload.queue_id, current_user, db)
    job = create_job(
        db,
        queue_id=payload.queue_id,
        payload=payload.payload,
        priority=payload.priority,
        job_type=payload.job_type,
        scheduled_for=payload.scheduled_for,
        available_at=payload.available_at,
        delay_seconds=payload.delay_seconds,
        dedupe_key=payload.dedupe_key,
        batch_key=payload.batch_key,
        max_retries=payload.max_retries,
    )
    return job


@app.get("/jobs", response_model=PaginatedJobs)
def list_jobs_route(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    queue_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    result = list_jobs_for_user(db, current_user, queue_id=queue_id, status=status, page=page, page_size=page_size)
    return {**result, "items": result["items"]}


@app.get("/jobs/{job_id}", response_model=JobOut)
def get_job_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    job = get_job(db, job_id)
    require_queue_membership(str(job.queue_id), current_user, db)
    return job


@app.get("/jobs/{job_id}/executions", response_model=list[JobExecutionOut])
def get_job_executions_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    job = get_job(db, job_id)
    require_queue_membership(str(job.queue_id), current_user, db)
    return db.query(JobExecution).filter(JobExecution.job_id == job.id).order_by(JobExecution.started_at.asc()).all()


@app.get("/jobs/{job_id}/logs", response_model=list[JobLogOut])
def get_job_logs_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    job = get_job(db, job_id)
    require_queue_membership(str(job.queue_id), current_user, db)
    return db.query(JobLog).filter(JobLog.job_id == job.id).order_by(JobLog.created_at.asc()).all()


@app.get("/jobs/{job_id}/history", response_model=JobHistoryOut)
def get_job_history_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    job = get_job(db, job_id)
    require_queue_membership(str(job.queue_id), current_user, db)
    history = get_job_history(db, job_id)
    return {
        "job": history["job"],
        "executions": history["executions"],
        "logs": history["logs"],
        "retry_history": history["retry_history"],
    }


@app.post("/jobs/{job_id}/retry")
def retry_job_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    job = get_job(db, job_id)
    require_queue_membership(str(job.queue_id), current_user, db)
    return mark_job_for_retry(db, job_id)


@app.get("/dead-letter-queue", response_model=PaginatedDeadLetterQueue)
def list_dlq_route(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    queue_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    result = list_dead_letters_for_user(db, current_user, queue_id=queue_id, page=page, page_size=page_size)
    return {**result, "items": result["items"]}


@app.post("/workers", response_model=WorkerOut)
def create_worker_route(
    payload: WorkerCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_project_membership(str(payload.project_id), current_user, db)
    return register_worker(db, str(payload.project_id), payload.external_id, payload.name, str(payload.queue_id) if payload.queue_id else None)


@app.get("/workers", response_model=PaginatedWorkers)
def list_workers_route(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    project_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    result = list_workers_for_user(db, current_user, project_id=project_id, page=page, page_size=page_size)
    return {**result, "items": result["items"]}


@app.get("/workers/{worker_id}", response_model=WorkerOut)
def get_worker_route(
    worker_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    if worker.project_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker project not found")
    require_project_membership(str(worker.project_id), current_user, db)
    return worker


@app.get("/workers/{worker_id}/health", response_model=WorkerHealthOut)
def worker_health_route(
    worker_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    if worker.project_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker project not found")
    require_project_membership(str(worker.project_id), current_user, db)
    return get_worker_health(db, worker_id)


@app.post("/workers/{worker_id}/heartbeat", response_model=WorkerOut)
def heartbeat_route(
    worker_id: str,
    payload: HeartbeatIn,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    if worker.project_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker project not found")
    require_project_membership(str(worker.project_id), current_user, db)
    return heartbeat_worker(db, worker_id, payload.status, payload.details)


@app.post("/workers/{worker_id}/shutdown", response_model=WorkerOut)
def shutdown_route(
    worker_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    if worker.project_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker project not found")
    require_project_membership(str(worker.project_id), current_user, db)
    return shutdown_worker(db, worker_id)


@app.post("/queues/{queue_id}/pause", response_model=QueueOut)
def pause_queue_route(
    queue_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_queue_membership(queue_id, current_user, db)
    return pause_queue(db, queue_id)


@app.post("/queues/{queue_id}/resume", response_model=QueueOut)
def resume_queue_route(
    queue_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_queue_membership(queue_id, current_user, db)
    return resume_queue(db, queue_id)


@app.get("/queues/{queue_id}/stats", response_model=QueueStatsOut)
def queue_stats_route(
    queue_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    require_queue_membership(queue_id, current_user, db)
    return get_queue_stats(db, queue_id)


@app.post("/queues/{queue_id}/claim")
def claim_route(
    queue_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    worker_id: str = Query(...),
):
    job = claim_next_job_for_worker(db, worker_id, queue_id)
    if job is None:
        return {"job": None}
    return {"job": JobOut.model_validate(job)}


@app.post("/jobs/{job_id}/execute")
def execute_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    worker_id: str = Query(...),
):
    execution = begin_execution(db, job_id, worker_id)
    return {"execution": JobExecutionOut.model_validate(execution), "status": "started"}


@app.post("/jobs/{job_id}/complete")
def complete_job_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    execution_id: str = Query(...),
    worker_id: str = Query(...),
):
    job = finish_execution(db, job_id, execution_id, worker_id, success=True)
    return {"status": job.status}


@app.post("/jobs/{job_id}/fail")
def fail_job_route(
    job_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    execution_id: str = Query(...),
    worker_id: str = Query(...),
    message: str = "Job failed",
):
    job = finish_execution(db, job_id, execution_id, worker_id, success=False, error_message=message, error_details={"worker_id": worker_id})
    return {"status": job.status, "message": message}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
