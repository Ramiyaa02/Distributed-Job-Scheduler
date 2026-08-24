from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from scheduler_db.models import (
    DeadLetterQueueEntry,
    Job,
    JobExecution,
    JobLog,
    Organization,
    OrganizationMember,
    Project,
    Queue,
    RetryPolicy,
    ScheduledJob,
    User,
    Worker,
    WorkerHeartbeat,
)


def get_or_create_user(db: Session, firebase_uid: str, email: str | None = None, display_name: str | None = None) -> User:
    user = db.query(User).filter(User.firebase_uid == firebase_uid).first()
    if user is not None:
        if email and user.email != email:
            user.email = email
        if display_name and user.display_name != display_name:
            user.display_name = display_name
        db.commit()
        return user
    user = User(
        firebase_uid=firebase_uid,
        email=email or f"{firebase_uid}@local.test",
        display_name=display_name or firebase_uid,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def ensure_member(db: Session, user_id: UUID | str, organization_id: UUID | str) -> None:
    exists = db.query(OrganizationMember).filter(
        OrganizationMember.user_id == user_id,
        OrganizationMember.organization_id == organization_id,
    ).first()
    if exists:
        return
    db.add(OrganizationMember(user_id=user_id, organization_id=organization_id))
    db.commit()


def create_organization(db: Session, user: User, name: str, slug: str) -> Organization:
    org = Organization(name=name, slug=slug, owner_user_id=user.id)
    db.add(org)
    db.flush()
    ensure_member(db, user.id, org.id)
    db.commit()
    db.refresh(org)
    return org


def list_organizations(db: Session, user: User):
    return (
        db.query(Organization)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .filter(OrganizationMember.user_id == user.id)
        .all()
    )


def create_project(db: Session, user: User, organization_id: str, name: str, description: str | None = None) -> Project:
    org = db.get(Organization, organization_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    if org.owner_user_id != user.id:
        ensure_member(db, user.id, org.id)
    project = Project(organization_id=org.id, name=name, description=description)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def list_projects(db: Session, user: User, organization_id: str | None = None):
    query = db.query(Project)
    if organization_id:
        query = query.filter(Project.organization_id == organization_id)
    return query.all()


def create_queue(db: Session, user: User, project_id: str, name: str, description: str | None, priority: int, concurrency_limit: int, retry_policy_id: str | None, is_paused: bool) -> Queue:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if project.organization_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Project missing organization")
    queue = Queue(
        project_id=project.id,
        name=name,
        description=description,
        priority=priority,
        concurrency_limit=concurrency_limit,
        is_paused=is_paused,
        retry_policy_id=retry_policy_id,
    )
    db.add(queue)
    db.commit()
    db.refresh(queue)
    return queue


def list_queues(db: Session, project_id: str | None = None):
    query = db.query(Queue)
    if project_id:
        query = query.filter(Queue.project_id == project_id)
    return query.all()


def upsert_retry_policy(db: Session, payload: dict) -> RetryPolicy:
    policy = RetryPolicy(
        name=payload["name"],
        max_retries=payload.get("max_retries", 0),
        backoff_strategy=payload.get("backoff_strategy", "fixed"),
        base_delay_seconds=payload.get("base_delay_seconds", 60),
        max_delay_seconds=payload.get("max_delay_seconds", 3600),
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


def create_job(db: Session, queue_id: str, payload: dict, priority: int, job_type: str = "immediate", scheduled_for: datetime | None = None, available_at: datetime | None = None, delay_seconds: int | None = None, dedupe_key: str | None = None, batch_key: str | None = None, max_retries: int | None = None) -> Job:
    queue = db.get(Queue, queue_id)
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")

    now = datetime.now(timezone.utc)
    if job_type == "delayed" and delay_seconds is not None:
        available_at = now + timedelta(seconds=delay_seconds)
    elif job_type == "scheduled" and scheduled_for is not None:
        available_at = scheduled_for
    elif available_at is None:
        available_at = now

    status = "QUEUED" if job_type != "scheduled" else "SCHEDULED"
    job = Job(
        queue_id=queue.id,
        status=status,
        job_type=job_type,
        priority=priority,
        payload=payload,
        available_at=available_at,
        scheduled_for=scheduled_for,
        current_attempt=0,
        max_retries=max_retries if max_retries is not None else (queue.retry_policy.max_retries if queue.retry_policy else 0),
        dedupe_key=dedupe_key,
        batch_key=batch_key,
        retry_policy_id=queue.retry_policy_id,
    )
    if job_type == "recurring":
        job.status = "SCHEDULED"
        db.add(job)
        db.flush()
        schedule = ScheduledJob(
            job_id=job.id,
            schedule_type="recurring",
            cron_expression=payload.get("cron_expression") if isinstance(payload, dict) else None,
            next_run_at=available_at,
            is_active=True,
        )
        db.add(schedule)
    else:
        db.add(job)
    db.commit(); db.refresh(job)
    return job


def list_jobs(db: Session, queue_id: str | None = None, status: str | None = None):
    query = db.query(Job)
    if queue_id:
        query = query.filter(Job.queue_id == queue_id)
    if status:
        query = query.filter(Job.status == status)
    return query.order_by(Job.priority.desc(), Job.available_at.asc()).all()


def get_job(db: Session, job_id: str):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


def paginate_query(query, page: int = 1, page_size: int = 50) -> dict:
    safe_page = max(1, int(page))
    safe_page_size = max(1, min(100, int(page_size)))
    total = query.count()
    total_pages = (total + safe_page_size - 1) // safe_page_size if total else 0
    items = query.offset((safe_page - 1) * safe_page_size).limit(safe_page_size).all()
    return {
        "items": items,
        "page": safe_page,
        "page_size": safe_page_size,
        "total": total,
        "total_pages": total_pages,
    }


def get_accessible_project_ids(db: Session, user: User):
    return [
        row[0]
        for row in db.query(Project.id)
        .join(OrganizationMember, OrganizationMember.organization_id == Project.organization_id)
        .filter(OrganizationMember.user_id == user.id)
        .all()
    ]


def get_accessible_queue_ids(db: Session, user: User):
    return [
        row[0]
        for row in db.query(Queue.id)
        .join(Project, Project.id == Queue.project_id)
        .join(OrganizationMember, OrganizationMember.organization_id == Project.organization_id)
        .filter(OrganizationMember.user_id == user.id)
        .all()
    ]


def list_projects_for_user(db: Session, user: User, organization_id: str | None = None, page: int = 1, page_size: int = 50):
    query = db.query(Project).join(OrganizationMember, OrganizationMember.organization_id == Project.organization_id).filter(OrganizationMember.user_id == user.id)
    if organization_id is not None:
        query = query.filter(Project.organization_id == organization_id)
    return paginate_query(query.order_by(Project.created_at.desc()), page=page, page_size=page_size)


def list_queues_for_user(db: Session, user: User, project_id: str | None = None, page: int = 1, page_size: int = 50):
    query = (
        db.query(Queue)
        .join(Project, Project.id == Queue.project_id)
        .join(OrganizationMember, OrganizationMember.organization_id == Project.organization_id)
        .filter(OrganizationMember.user_id == user.id)
    )
    if project_id is not None:
        query = query.filter(Queue.project_id == project_id)
    return paginate_query(query.order_by(Queue.priority.desc(), Queue.created_at.desc()), page=page, page_size=page_size)


def list_jobs_for_user(db: Session, user: User, queue_id: str | None = None, status: str | None = None, page: int = 1, page_size: int = 50):
    allowed_queues = get_accessible_queue_ids(db, user)
    query = db.query(Job).filter(Job.queue_id.in_(allowed_queues))
    if queue_id is not None:
        if queue_id not in allowed_queues:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Queue access denied")
        query = query.filter(Job.queue_id == queue_id)
    if status is not None:
        query = query.filter(Job.status == status)
    return paginate_query(query.order_by(Job.priority.desc(), Job.available_at.asc()), page=page, page_size=page_size)


def list_workers_for_user(db: Session, user: User, project_id: str | None = None, page: int = 1, page_size: int = 50):
    query = (
        db.query(Worker)
        .join(Project, Project.id == Worker.project_id)
        .join(OrganizationMember, OrganizationMember.organization_id == Project.organization_id)
        .filter(OrganizationMember.user_id == user.id)
    )
    if project_id is not None:
        query = query.filter(Worker.project_id == project_id)
    return paginate_query(query.order_by(Worker.registered_at.desc()), page=page, page_size=page_size)


def list_dead_letters_for_user(db: Session, user: User, queue_id: str | None = None, page: int = 1, page_size: int = 50):
    allowed_queues = get_accessible_queue_ids(db, user)
    query = db.query(DeadLetterQueueEntry).filter(DeadLetterQueueEntry.queue_id.in_(allowed_queues))
    if queue_id is not None:
        if queue_id not in allowed_queues:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Queue access denied")
        query = query.filter(DeadLetterQueueEntry.queue_id == queue_id)
    return paginate_query(query.order_by(DeadLetterQueueEntry.created_at.desc()), page=page, page_size=page_size)


def get_job_history(db: Session, job_id: str):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    executions = db.query(JobExecution).filter(JobExecution.job_id == job.id).order_by(JobExecution.started_at.asc()).all()
    logs = db.query(JobLog).filter(JobLog.job_id == job.id).order_by(JobLog.created_at.asc()).all()
    retry_history = [
        {
            "attempt": ex.attempt_number,
            "status": ex.status,
            "worker_id": str(ex.worker_id) if ex.worker_id else None,
            "started_at": ex.started_at.isoformat() if ex.started_at else None,
            "completed_at": ex.completed_at.isoformat() if ex.completed_at else None,
            "duration_ms": ex.duration_ms,
            "error_message": ex.error_message,
            "error_details": ex.error_details,
        }
        for ex in executions
    ]
    return {"job": job, "executions": executions, "logs": logs, "retry_history": retry_history}


def get_queue_stats(db: Session, queue_id: str):
    queue = db.get(Queue, queue_id)
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")
    now = datetime.now(timezone.utc)
    total = db.query(Job).filter(Job.queue_id == queue_id).count()
    queued = db.query(Job).filter(Job.queue_id == queue_id, Job.status.in_(["QUEUED", "SCHEDULED", "RETRY_WAITING"])) .count()
    running = db.query(Job).filter(Job.queue_id == queue_id, Job.status.in_(["CLAIMED", "RUNNING"])) .count()
    completed = db.query(Job).filter(Job.queue_id == queue_id, Job.status == "COMPLETED").count()
    failed = db.query(Job).filter(Job.queue_id == queue_id, Job.status.in_(["FAILED", "DLQ"])) .count()
    throughput_24h = db.query(Job).filter(Job.queue_id == queue_id, Job.completed_at >= now - timedelta(hours=24)).count()
    retry_policy = queue.retry_policy
    return {
        "queue_id": queue.id,
        "queued_count": queued,
        "running_count": running,
        "completed_count": completed,
        "failed_count": failed,
        "total_jobs": total,
        "throughput_24h": throughput_24h,
        "retry_policy_name": retry_policy.name if retry_policy else None,
        "max_retries": retry_policy.max_retries if retry_policy else None,
        "backoff_strategy": retry_policy.backoff_strategy if retry_policy else None,
    }


def get_worker_health(db: Session, worker_id: str):
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    last_heartbeat = (
        db.query(WorkerHeartbeat)
        .filter(WorkerHeartbeat.worker_id == worker.id)
        .order_by(WorkerHeartbeat.heartbeat_at.desc())
        .first()
    )
    now = datetime.now(timezone.utc)
    heartbeat_age = None
    if worker.last_heartbeat_at is not None:
        heartbeat_age = (now - worker.last_heartbeat_at).total_seconds()
    return {
        "worker_id": worker.id,
        "project_id": worker.project_id,
        "queue_id": worker.queue_id,
        "status": worker.status,
        "last_heartbeat_at": worker.last_heartbeat_at,
        "heartbeat_age_seconds": heartbeat_age,
        "shutdown_requested_at": worker.shutdown_requested_at,
        "registered_at": worker.registered_at,
        "jobs_claimed": db.query(Job).filter(Job.claimed_by_worker_id == worker.id).count(),
        "jobs_running": db.query(Job).filter(Job.claimed_by_worker_id == worker.id, Job.status.in_(["RUNNING", "CLAIMED"])) .count(),
    }


def _queue_running_jobs_count(db: Session, queue_id: str) -> int:
    return db.scalar(
        select(func.count(Job.id)).where(Job.queue_id == queue_id, Job.status.in_(["CLAIMED", "RUNNING"]))
    ) or 0


def claim_next_job_for_worker(db: Session, worker_id: str, queue_id: str | None = None) -> Job | None:
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")

    queue_filter = [Job.status.in_(["QUEUED", "SCHEDULED", "RETRY_WAITING"]), Job.available_at <= datetime.now(timezone.utc)]
    if queue_id is not None:
        queue_filter.insert(0, Job.queue_id == queue_id)

    queue = db.get(Queue, queue_id) if queue_id else None
    if queue and queue.is_paused:
        return None

    candidate = db.execute(
        select(Job)
        .where(*queue_filter)
        .order_by(Job.priority.desc(), Job.available_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    ).scalars().first()
    if candidate is None:
        return None

    # Acquire a row-level lock on the queue to serialize concurrency checks
    # Locking order: job row(s) (selected with FOR UPDATE SKIP LOCKED) then queue row
    queue = db.execute(
        select(Queue).where(Queue.id == candidate.queue_id).with_for_update()
    ).scalars().first()
    if queue is None:
        # no queue found; rollback and return
        db.rollback()
        return None

    if queue.is_paused:
        # release locks and return
        db.rollback()
        return None

    running_count = _queue_running_jobs_count(db, candidate.queue_id)
    if running_count >= queue.concurrency_limit:
        # concurrency limit reached; release locks and let caller try later
        db.rollback()
        return None

    # Proceed to claim the job
    candidate.status = "CLAIMED"
    candidate.claimed_by_worker_id = worker.id
    candidate.claimed_at = datetime.now(timezone.utc)
    candidate.updated_at = datetime.now(timezone.utc)
    db.add(candidate)
    db.commit(); db.refresh(candidate)
    return candidate


def calculate_retry_delay(policy: RetryPolicy | None, attempt_number: int) -> int:
    if policy is None:
        return 0
    delay = policy.base_delay_seconds
    if policy.backoff_strategy == "fixed":
        return max(delay, 0)
    if policy.backoff_strategy == "linear":
        return delay * attempt_number
    if policy.backoff_strategy == "exponential":
        return min(policy.max_delay_seconds, delay * (2 ** max(0, attempt_number - 1)))
    return delay


def begin_execution(db: Session, job_id: str, worker_id: str) -> JobExecution:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    attempt_number = job.current_attempt + 1
    execution = JobExecution(
        job_id=job.id,
        worker_id=worker_id,
        attempt_number=attempt_number,
        status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    job.status = "RUNNING"
    job.started_at = execution.started_at
    job.claimed_by_worker_id = worker_id
    job.updated_at = datetime.now(timezone.utc)
    db.add(execution)
    db.flush()
    db.add(JobLog(job_id=job.id, execution_id=execution.id, log_level="INFO", message="Job execution started", metadata={"worker_id": str(worker_id), "attempt_number": attempt_number}))
    db.commit(); db.refresh(execution)
    return execution


def finish_execution(db: Session, job_id: str, execution_id: str, worker_id: str, success: bool, error_message: str | None = None, error_details: dict | None = None) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    execution = db.get(JobExecution, execution_id)
    if execution is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")

    execution.status = "COMPLETED" if success else "FAILED"
    execution.completed_at = datetime.now(timezone.utc)
    execution.duration_ms = int((execution.completed_at - execution.started_at).total_seconds() * 1000)
    execution.error_message = error_message
    execution.error_details = error_details

    if success:
        job.status = "COMPLETED"
        job.completed_at = execution.completed_at
        job.claimed_by_worker_id = None
        job.last_error = None
        job.last_error_details = None
        job.updated_at = execution.completed_at
        db.add(JobLog(job_id=job.id, execution_id=execution.id, log_level="INFO", message="Job execution succeeded", metadata={"worker_id": str(worker_id)}))
    else:
        job.current_attempt = execution.attempt_number
        job.last_error = error_message
        job.last_error_details = error_details
        if job.current_attempt <= (job.max_retries if job.max_retries is not None else 0):
            job.status = "RETRY_WAITING"
            policy = db.get(RetryPolicy, job.retry_policy_id) if job.retry_policy_id else None
            delay_seconds = calculate_retry_delay(policy, job.current_attempt)
            job.available_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
            job.scheduled_for = job.available_at
            job.claimed_by_worker_id = None
            job.claimed_at = None
            db.add(JobLog(job_id=job.id, execution_id=execution.id, log_level="WARN", message="Job failed and is queued for retry", metadata={"retry_in_seconds": delay_seconds, "attempt_number": execution.attempt_number}))
        else:
            job.status = "DLQ"
            job.claimed_by_worker_id = None
            job.claimed_at = None
            job.last_error = error_message
            job.last_error_details = error_details
            dlq_entry = db.query(DeadLetterQueueEntry).filter(DeadLetterQueueEntry.job_id == job.id).first()
            if dlq_entry is None:
                dlq_entry = DeadLetterQueueEntry(
                    job_id=job.id,
                    queue_id=job.queue_id,
                    failure_reason=error_message or "job failed",
                    attempt_count=execution.attempt_number,
                    error_details=error_details,
                    last_execution_id=execution.id,
                )
                db.add(dlq_entry)
            db.add(JobLog(job_id=job.id, execution_id=execution.id, log_level="ERROR", message="Job exhausted retries and moved to DLQ", metadata={"attempt_number": execution.attempt_number}))
        job.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(job)
    return job


def register_worker(db: Session, project_id: str, external_id: str, name: str | None, queue_id: str | None = None) -> Worker:
    worker = db.query(Worker).filter(Worker.project_id == project_id, Worker.external_id == external_id).first()
    if worker is not None:
        worker.queue_id = queue_id
        worker.name = name
        worker.status = "ACTIVE"
        db.commit(); db.refresh(worker)
        return worker

    worker = Worker(project_id=project_id, external_id=external_id, name=name, queue_id=queue_id, status="ACTIVE")
    db.add(worker)
    db.commit(); db.refresh(worker)
    return worker


def heartbeat_worker(db: Session, worker_id: str, status: str = "ACTIVE", details: dict | None = None) -> Worker:
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    worker.status = status
    worker.last_heartbeat_at = datetime.now(timezone.utc)
    worker.updated_at = worker.last_heartbeat_at
    if details:
        worker.details = details
    hb = WorkerHeartbeat(worker_id=worker.id, heartbeat_at=worker.last_heartbeat_at, status=status, details=details)
    db.add(hb)
    db.commit(); db.refresh(worker)
    return worker


def shutdown_worker(db: Session, worker_id: str) -> Worker:
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found")
    worker.status = "STOPPED"
    worker.shutdown_requested_at = datetime.now(timezone.utc)
    worker.updated_at = worker.shutdown_requested_at
    db.commit(); db.refresh(worker)
    return worker


def pause_queue(db: Session, queue_id: str) -> Queue:
    queue = db.get(Queue, queue_id)
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")
    queue.is_paused = True
    queue.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(queue)
    return queue


def resume_queue(db: Session, queue_id: str) -> Queue:
    queue = db.get(Queue, queue_id)
    if queue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Queue not found")
    queue.is_paused = False
    queue.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(queue)
    return queue


def mark_job_for_retry(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    job.status = "QUEUED"
    job.available_at = datetime.now(timezone.utc)
    job.claimed_by_worker_id = None
    job.claimed_at = None
    job.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(job)
    return job


def list_dead_letter_entries(db: Session, queue_id: str | None = None):
    query = db.query(DeadLetterQueueEntry)
    if queue_id is not None:
        query = query.filter(DeadLetterQueueEntry.queue_id == queue_id)
    return query.order_by(DeadLetterQueueEntry.created_at.desc()).all()
