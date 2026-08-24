import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.utcnow()


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    firebase_uid = Column(String(128), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    display_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    organization_memberships = relationship(
        "OrganizationMember",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    owned_organizations = relationship(
        "Organization",
        back_populates="owner",
        foreign_keys="Organization.owner_user_id",
        cascade="all, delete-orphan",
    )


class Organization(Base):
    __tablename__ = "organizations"

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False, unique=True)
    slug = Column(String(120), nullable=False, unique=True)
    owner_user_id = Column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    owner = relationship("User", back_populates="owned_organizations", foreign_keys=[owner_user_id])
    projects = relationship("Project", back_populates="organization", cascade="all, delete-orphan")
    members = relationship("OrganizationMember", back_populates="organization", cascade="all, delete-orphan")


class OrganizationMember(Base):
    __tablename__ = "organization_members"

    user_id = Column(UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    organization_id = Column(
        UUID(as_uuid=False),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    user = relationship("User", back_populates="organization_memberships")
    organization = relationship("Organization", back_populates="members")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_project_org_name"),
        Index("ix_projects_organization_name", "organization_id", "name"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=False),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    organization = relationship("Organization", back_populates="projects")
    queues = relationship("Queue", back_populates="project", cascade="all, delete-orphan")
    workers = relationship("Worker", back_populates="project", cascade="all, delete-orphan")


class RetryPolicy(Base):
    __tablename__ = "retry_policies"
    __table_args__ = (
        CheckConstraint("max_retries >= 0", name="ck_retry_policy_max_retries_non_negative"),
        CheckConstraint("base_delay_seconds >= 0", name="ck_retry_policy_base_delay_non_negative"),
        CheckConstraint(
            "backoff_strategy IN ('fixed','linear','exponential')",
            name="ck_retry_policy_backoff_strategy",
        ),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    name = Column(String(150), nullable=False)
    max_retries = Column(Integer, nullable=False, default=0)
    backoff_strategy = Column(String(32), nullable=False, default="fixed")
    base_delay_seconds = Column(Integer, nullable=False, default=60)
    max_delay_seconds = Column(Integer, nullable=False, default=3600)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    queues = relationship("Queue", back_populates="retry_policy")
    jobs = relationship("Job", back_populates="retry_policy")


class Queue(Base):
    __tablename__ = "queues"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_queue_project_name"),
        CheckConstraint("priority >= 0", name="ck_queue_priority_non_negative"),
        CheckConstraint("concurrency_limit >= 1", name="ck_queue_concurrency_limit_positive"),
        Index("ix_queues_project_priority", "project_id", "priority"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    project_id = Column(
        UUID(as_uuid=False),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    retry_policy_id = Column(
        UUID(as_uuid=False),
        ForeignKey("retry_policies.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    priority = Column(Integer, nullable=False, default=100)
    concurrency_limit = Column(Integer, nullable=False, default=1)
    is_paused = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    project = relationship("Project", back_populates="queues")
    retry_policy = relationship("RetryPolicy", back_populates="queues")
    jobs = relationship("Job", back_populates="queue", cascade="all, delete-orphan")
    workers = relationship("Worker", back_populates="queue")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("priority >= 0", name="ck_job_priority_non_negative"),
        CheckConstraint("current_attempt >= 0", name="ck_job_current_attempt_non_negative"),
        CheckConstraint("max_retries >= 0", name="ck_job_max_retries_non_negative"),
        CheckConstraint(
            "job_type IN ('immediate','delayed','scheduled','recurring','batch')",
            name="ck_job_type",
        ),
        CheckConstraint(
            "status IN ('QUEUED','SCHEDULED','CLAIMED','RUNNING','RETRY_WAITING','COMPLETED','FAILED','DLQ','CANCELLED')",
            name="ck_job_status",
        ),
        Index("ix_jobs_queue_status_available", "queue_id", "status", "available_at"),
        Index("ix_jobs_queue_priority_available", "queue_id", "priority", "available_at"),
        Index("ix_jobs_claimed_worker", "claimed_by_worker_id"),
        Index("ix_jobs_dedupe_key", "dedupe_key"),
        Index("ix_jobs_batch_key", "batch_key"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    queue_id = Column(
        UUID(as_uuid=False),
        ForeignKey("queues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    retry_policy_id = Column(
        UUID(as_uuid=False),
        ForeignKey("retry_policies.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    claimed_by_worker_id = Column(UUID(as_uuid=False), ForeignKey("workers.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(32), nullable=False, default="QUEUED", index=True)
    job_type = Column(String(32), nullable=False, default="immediate")
    priority = Column(Integer, nullable=False, default=100)
    payload = Column(JSON, nullable=False, default=dict)
    available_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    scheduled_for = Column(DateTime(timezone=True), nullable=True)
    current_attempt = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=0)
    dedupe_key = Column(String(255), nullable=True, index=True)
    batch_key = Column(String(255), nullable=True)
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    last_error_details = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    queue = relationship("Queue", back_populates="jobs")
    retry_policy = relationship("RetryPolicy", back_populates="jobs")
    claimed_worker = relationship("Worker", back_populates="claimed_jobs")
    executions = relationship("JobExecution", back_populates="job", cascade="all, delete-orphan")
    logs = relationship("JobLog", back_populates="job", cascade="all, delete-orphan")
    scheduled_job = relationship("ScheduledJob", back_populates="job", uselist=False, cascade="all, delete-orphan")
    dlq_entry = relationship("DeadLetterQueueEntry", back_populates="job", uselist=False, cascade="all, delete-orphan")


class JobExecution(Base):
    __tablename__ = "job_executions"
    __table_args__ = (
        UniqueConstraint("job_id", "attempt_number", name="uq_job_attempt"),
        CheckConstraint("attempt_number >= 1", name="ck_job_execution_attempt_positive"),
        CheckConstraint(
            "status IN ('QUEUED','CLAIMED','RUNNING','RETRY_WAITING','COMPLETED','FAILED','DLQ')",
            name="ck_job_execution_status",
        ),
        Index("ix_job_executions_job_started_at", "job_id", "started_at"),
        Index("ix_job_executions_worker_status", "worker_id", "status"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    worker_id = Column(UUID(as_uuid=False), ForeignKey("workers.id", ondelete="SET NULL"), nullable=True, index=True)
    attempt_number = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="RUNNING")
    started_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    error_details = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    job = relationship("Job", back_populates="executions")
    worker = relationship("Worker", back_populates="job_executions")
    logs = relationship("JobLog", back_populates="execution", cascade="all, delete-orphan")


class Worker(Base):
    __tablename__ = "workers"
    __table_args__ = (
        UniqueConstraint("project_id", "external_id", name="uq_worker_project_external_id"),
        CheckConstraint("status IN ('REGISTERED','ACTIVE','IDLE','DRAINING','STOPPED','LOST')", name="ck_worker_status"),
        Index("ix_workers_project_status", "project_id", "status"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=False), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    queue_id = Column(UUID(as_uuid=False), ForeignKey("queues.id", ondelete="SET NULL"), nullable=True, index=True)
    external_id = Column(String(255), nullable=False)
    name = Column(String(255), nullable=True)
    status = Column(String(32), nullable=False, default="REGISTERED")
    last_heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    registered_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    shutdown_requested_at = Column(DateTime(timezone=True), nullable=True)
    details = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    project = relationship("Project", back_populates="workers")
    queue = relationship("Queue", back_populates="workers")
    claimed_jobs = relationship("Job", back_populates="claimed_worker")
    job_executions = relationship("JobExecution", back_populates="worker")
    heartbeats = relationship("WorkerHeartbeat", back_populates="worker", cascade="all, delete-orphan")


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"
    __table_args__ = (
        Index("ix_worker_heartbeats_worker_time", "worker_id", "heartbeat_at"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    worker_id = Column(UUID(as_uuid=False), ForeignKey("workers.id", ondelete="CASCADE"), nullable=False, index=True)
    heartbeat_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    status = Column(String(32), nullable=False, default="ACTIVE")
    details = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    worker = relationship("Worker", back_populates="heartbeats")


class JobLog(Base):
    __tablename__ = "job_logs"
    __table_args__ = (
        CheckConstraint("log_level IN ('DEBUG','INFO','WARN','ERROR')", name="ck_job_log_level"),
        Index("ix_job_logs_job_created_at", "job_id", "created_at"),
        Index("ix_job_logs_execution_created_at", "execution_id", "created_at"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id = Column(UUID(as_uuid=False), ForeignKey("job_executions.id", ondelete="CASCADE"), nullable=True, index=True)
    log_level = Column(String(16), nullable=False, default="INFO")
    message = Column(Text, nullable=False)
    payload = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    job = relationship("Job", back_populates="logs")
    execution = relationship("JobExecution", back_populates="logs")


class ScheduledJob(Base):
    __tablename__ = "scheduled_jobs"
    __table_args__ = (
        CheckConstraint(
            "schedule_type IN ('delayed','scheduled','recurring')",
            name="ck_scheduled_job_schedule_type",
        ),
        CheckConstraint(
            "(cron_expression IS NOT NULL AND schedule_type = 'recurring') OR schedule_type != 'recurring'",
            name="ck_scheduled_recurring_requires_cron",
        ),
        Index("ix_scheduled_jobs_active_next_run", "is_active", "next_run_at"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True)
    schedule_type = Column(String(32), nullable=False, default="scheduled")
    cron_expression = Column(String(255), nullable=True)
    interval_seconds = Column(Integer, nullable=True)
    timezone_name = Column(String(100), nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=True)
    ends_at = Column(DateTime(timezone=True), nullable=True)
    next_run_at = Column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    job = relationship("Job", back_populates="scheduled_job")


class DeadLetterQueueEntry(Base):
    __tablename__ = "dead_letter_queue_entries"
    __table_args__ = (
        UniqueConstraint("job_id", name="uq_dlq_job_id"),
        Index("ix_dlq_queue_created_at", "queue_id", "created_at"),
    )

    id = Column(UUID(as_uuid=False), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    queue_id = Column(UUID(as_uuid=False), ForeignKey("queues.id", ondelete="RESTRICT"), nullable=False, index=True)
    last_execution_id = Column(
        UUID(as_uuid=False),
        ForeignKey("job_executions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    failure_reason = Column(Text, nullable=False)
    attempt_count = Column(Integer, nullable=False, default=0)
    error_details = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    job = relationship("Job", back_populates="dlq_entry")
    queue = relationship("Queue", foreign_keys=[queue_id])
    last_execution = relationship("JobExecution", foreign_keys=[last_execution_id])
