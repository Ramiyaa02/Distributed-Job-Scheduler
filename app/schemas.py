from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class OrganizationCreate(BaseModel):
    name: str
    slug: str


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    slug: str
    owner_user_id: UUID
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ProjectCreate(BaseModel):
    organization_id: UUID
    name: str
    description: str | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    name: str
    description: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QueueCreate(BaseModel):
    project_id: UUID
    name: str
    description: str | None = None
    priority: int = 100
    concurrency_limit: int = 1
    is_paused: bool = False
    retry_policy_id: UUID | None = None


class QueueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    retry_policy_id: UUID | None = None
    name: str
    description: str | None = None
    priority: int
    concurrency_limit: int
    is_paused: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RetryPolicyCreate(BaseModel):
    name: str
    max_retries: int = 0
    backoff_strategy: str = "fixed"
    base_delay_seconds: int = 60
    max_delay_seconds: int = 3600


class RetryPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    max_retries: int
    backoff_strategy: str
    base_delay_seconds: int
    max_delay_seconds: int


class JobCreate(BaseModel):
    queue_id: UUID
    job_type: str = "immediate"
    priority: int = 100
    payload: dict[str, Any] = Field(default_factory=dict)
    scheduled_for: datetime | None = None
    available_at: datetime | None = None
    delay_seconds: int | None = None
    dedupe_key: str | None = None
    batch_key: str | None = None
    max_retries: int | None = None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    queue_id: UUID
    status: str
    job_type: str
    priority: int
    payload: dict[str, Any]
    available_at: datetime
    scheduled_for: datetime | None = None
    current_attempt: int
    max_retries: int
    claimed_by_worker_id: UUID | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class WorkerCreate(BaseModel):
    project_id: UUID
    external_id: str
    name: str | None = None
    queue_id: UUID | None = None


class WorkerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID | None = None
    queue_id: UUID | None = None
    external_id: str
    name: str | None = None
    status: str
    last_heartbeat_at: datetime | None = None
    registered_at: datetime | None = None
    shutdown_requested_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class HeartbeatIn(BaseModel):
    status: str = "ACTIVE"
    details: dict[str, Any] | None = None


class JobExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    job_id: UUID
    worker_id: UUID | None = None
    attempt_number: int
    status: str
    started_at: datetime
    completed_at: datetime | None = None
    duration_ms: int | None = None
    error_message: str | None = None
    error_details: dict[str, Any] | None = None


class DeadLetterQueueEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    job_id: UUID
    queue_id: UUID
    last_execution_id: UUID | None = None
    failure_reason: str
    attempt_count: int
    error_details: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class JobLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    job_id: UUID
    execution_id: UUID | None = None
    log_level: str
    message: str
    payload: dict[str, Any] | None = None
    created_at: datetime | None = None


class PaginatedMeta(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginatedJobs(BaseModel):
    items: list[JobOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginatedWorkers(BaseModel):
    items: list[WorkerOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginatedQueues(BaseModel):
    items: list[QueueOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginatedProjects(BaseModel):
    items: list[ProjectOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginatedDeadLetterQueue(BaseModel):
    items: list[DeadLetterQueueEntryOut]
    page: int
    page_size: int
    total: int
    total_pages: int


class JobHistoryOut(BaseModel):
    job: JobOut
    executions: list[JobExecutionOut]
    logs: list[JobLogOut]
    retry_history: list[dict[str, Any]]


class QueueStatsOut(BaseModel):
    queue_id: UUID
    queued_count: int
    running_count: int
    completed_count: int
    failed_count: int
    total_jobs: int
    throughput_24h: int
    retry_policy_name: str | None = None
    max_retries: int | None = None
    backoff_strategy: str | None = None


class WorkerHealthOut(BaseModel):
    worker_id: UUID
    project_id: UUID | None = None
    queue_id: UUID | None = None
    status: str
    last_heartbeat_at: datetime | None = None
    heartbeat_age_seconds: float | None = None
    shutdown_requested_at: datetime | None = None
    registered_at: datetime | None = None
    jobs_claimed: int
    jobs_running: int
