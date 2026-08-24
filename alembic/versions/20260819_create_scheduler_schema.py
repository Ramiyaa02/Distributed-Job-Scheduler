"""Create the scheduler schema.

Revision ID: 20260819_create_scheduler_schema
Revises: 
Create Date: 2026-08-19 21:18:39.448000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "20260819_create_scheduler_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("firebase_uid", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("firebase_uid", name="uq_users_firebase_uid"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=False)
    op.create_index(op.f("ix_users_firebase_uid"), "users", ["firebase_uid"], unique=False)

    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], name="fk_organizations_owner_user_id_users", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_organizations_name"),
        sa.UniqueConstraint("slug", name="uq_organizations_slug"),
    )
    op.create_index(op.f("ix_organizations_owner_user_id"), "organizations", ["owner_user_id"], unique=False)

    op.create_table(
        "organization_members",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_organization_members_user_id_users", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name="fk_organization_members_organization_id_organizations", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "organization_id"),
    )

    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name="fk_projects_organization_id_organizations", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_project_org_name"),
    )
    op.create_index(op.f("ix_projects_organization_name"), "projects", ["organization_id", "name"], unique=False)
    op.create_index(op.f("ix_projects_organization_id"), "projects", ["organization_id"], unique=False)

    op.create_table(
        "retry_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("backoff_strategy", sa.String(length=32), nullable=False),
        sa.Column("base_delay_seconds", sa.Integer(), nullable=False),
        sa.Column("max_delay_seconds", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("max_retries >= 0", name="ck_retry_policy_max_retries_non_negative"),
        sa.CheckConstraint("base_delay_seconds >= 0", name="ck_retry_policy_base_delay_non_negative"),
        sa.CheckConstraint("backoff_strategy IN ('fixed','linear','exponential')", name="ck_retry_policy_backoff_strategy"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "queues",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("retry_policy_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("concurrency_limit", sa.Integer(), nullable=False),
        sa.Column("is_paused", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_queues_project_id_projects", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["retry_policy_id"], ["retry_policies.id"], name="fk_queues_retry_policy_id_retry_policies", ondelete="SET NULL"),
        sa.CheckConstraint("priority >= 0", name="ck_queue_priority_non_negative"),
        sa.CheckConstraint("concurrency_limit >= 1", name="ck_queue_concurrency_limit_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "name", name="uq_queue_project_name"),
    )
    op.create_index(op.f("ix_queues_project_id"), "queues", ["project_id"], unique=False)
    op.create_index(op.f("ix_queues_retry_policy_id"), "queues", ["retry_policy_id"], unique=False)
    op.create_index("ix_queues_project_priority", "queues", ["project_id", "priority"], unique=False)

    op.create_table(
        "workers",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("queue_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("shutdown_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_workers_project_id_projects", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["queue_id"], ["queues.id"], name="fk_workers_queue_id_queues", ondelete="SET NULL"),
        sa.CheckConstraint("status IN ('REGISTERED','ACTIVE','IDLE','DRAINING','STOPPED','LOST')", name="ck_worker_status"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "external_id", name="uq_worker_project_external_id"),
    )
    op.create_index(op.f("ix_workers_project_id"), "workers", ["project_id"], unique=False)
    op.create_index(op.f("ix_workers_queue_id"), "workers", ["queue_id"], unique=False)
    op.create_index("ix_workers_project_status", "workers", ["project_id", "status"], unique=False)

    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("queue_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("retry_policy_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("claimed_by_worker_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("job_type", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_attempt", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("dedupe_key", sa.String(length=255), nullable=True),
        sa.Column("batch_key", sa.String(length=255), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["queue_id"], ["queues.id"], name="fk_jobs_queue_id_queues", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["retry_policy_id"], ["retry_policies.id"], name="fk_jobs_retry_policy_id_retry_policies", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["claimed_by_worker_id"], ["workers.id"], name="fk_jobs_claimed_by_worker_id_workers", ondelete="SET NULL"),
        sa.CheckConstraint("priority >= 0", name="ck_job_priority_non_negative"),
        sa.CheckConstraint("current_attempt >= 0", name="ck_job_current_attempt_non_negative"),
        sa.CheckConstraint("max_retries >= 0", name="ck_job_max_retries_non_negative"),
        sa.CheckConstraint("job_type IN ('immediate','delayed','scheduled','recurring','batch')", name="ck_job_type"),
        sa.CheckConstraint("status IN ('QUEUED','SCHEDULED','CLAIMED','RUNNING','RETRY_WAITING','COMPLETED','FAILED','DLQ','CANCELLED')", name="ck_job_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_jobs_queue_id"), "jobs", ["queue_id"], unique=False)
    op.create_index("ix_jobs_queue_status_available", "jobs", ["queue_id", "status", "available_at"], unique=False)
    op.create_index("ix_jobs_queue_priority_available", "jobs", ["queue_id", "priority", "available_at"], unique=False)
    op.create_index("ix_jobs_claimed_worker", "jobs", ["claimed_by_worker_id"], unique=False)
    op.create_index("ix_jobs_dedupe_key", "jobs", ["dedupe_key"], unique=False)
    op.create_index("ix_jobs_batch_key", "jobs", ["batch_key"], unique=False)
    op.create_index(op.f("ix_jobs_status"), "jobs", ["status"], unique=False)

    op.create_table(
        "job_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name="fk_job_executions_job_id_jobs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.id"], name="fk_job_executions_worker_id_workers", ondelete="SET NULL"),
        sa.CheckConstraint("attempt_number >= 1", name="ck_job_execution_attempt_positive"),
        sa.CheckConstraint("status IN ('QUEUED','CLAIMED','RUNNING','RETRY_WAITING','COMPLETED','FAILED','DLQ')", name="ck_job_execution_status"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", "attempt_number", name="uq_job_attempt"),
    )
    op.create_index(op.f("ix_job_executions_job_id"), "job_executions", ["job_id"], unique=False)
    op.create_index(op.f("ix_job_executions_worker_id"), "job_executions", ["worker_id"], unique=False)
    op.create_index("ix_job_executions_job_started_at", "job_executions", ["job_id", "started_at"], unique=False)
    op.create_index("ix_job_executions_worker_status", "job_executions", ["worker_id", "status"], unique=False)

    op.create_table(
        "worker_heartbeats",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("worker_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["worker_id"], ["workers.id"], name="fk_worker_heartbeats_worker_id_workers", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_worker_heartbeats_worker_id"), "worker_heartbeats", ["worker_id"], unique=False)
    op.create_index("ix_worker_heartbeats_worker_time", "worker_heartbeats", ["worker_id", "heartbeat_at"], unique=False)

    op.create_table(
        "job_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("log_level", sa.String(length=16), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name="fk_job_logs_job_id_jobs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_id"], ["job_executions.id"], name="fk_job_logs_execution_id_job_executions", ondelete="CASCADE"),
        sa.CheckConstraint("log_level IN ('DEBUG','INFO','WARN','ERROR')", name="ck_job_log_level"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_job_logs_job_id"), "job_logs", ["job_id"], unique=False)
    op.create_index(op.f("ix_job_logs_execution_id"), "job_logs", ["execution_id"], unique=False)
    op.create_index("ix_job_logs_job_created_at", "job_logs", ["job_id", "created_at"], unique=False)
    op.create_index("ix_job_logs_execution_created_at", "job_logs", ["execution_id", "created_at"], unique=False)

    op.create_table(
        "scheduled_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("schedule_type", sa.String(length=32), nullable=False),
        sa.Column("cron_expression", sa.String(length=255), nullable=True),
        sa.Column("interval_seconds", sa.Integer(), nullable=True),
        sa.Column("timezone_name", sa.String(length=100), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name="fk_scheduled_jobs_job_id_jobs", ondelete="CASCADE"),
        sa.CheckConstraint("schedule_type IN ('delayed','scheduled','recurring')", name="ck_scheduled_job_schedule_type"),
        sa.CheckConstraint("(cron_expression IS NOT NULL AND schedule_type = 'recurring') OR schedule_type != 'recurring'", name="ck_scheduled_recurring_requires_cron"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", name="uq_scheduled_jobs_job_id"),
    )
    op.create_index(op.f("ix_scheduled_jobs_next_run_at"), "scheduled_jobs", ["next_run_at"], unique=False)
    op.create_index("ix_scheduled_jobs_active_next_run", "scheduled_jobs", ["is_active", "next_run_at"], unique=False)

    op.create_table(
        "dead_letter_queue_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("queue_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("last_execution_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name="fk_dead_letter_queue_entries_job_id_jobs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["queue_id"], ["queues.id"], name="fk_dead_letter_queue_entries_queue_id_queues", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_execution_id"], ["job_executions.id"], name="fk_dead_letter_queue_entries_last_execution_id_job_executions", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", name="uq_dlq_job_id"),
    )
    op.create_index(op.f("ix_dead_letter_queue_entries_job_id"), "dead_letter_queue_entries", ["job_id"], unique=False)
    op.create_index(op.f("ix_dead_letter_queue_entries_queue_id"), "dead_letter_queue_entries", ["queue_id"], unique=False)
    op.create_index(op.f("ix_dead_letter_queue_entries_last_execution_id"), "dead_letter_queue_entries", ["last_execution_id"], unique=False)
    op.create_index("ix_dlq_queue_created_at", "dead_letter_queue_entries", ["queue_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_table("dead_letter_queue_entries")
    op.drop_table("scheduled_jobs")
    op.drop_table("job_logs")
    op.drop_table("worker_heartbeats")
    op.drop_table("job_executions")
    op.drop_table("jobs")
    op.drop_table("workers")
    op.drop_table("queues")
    op.drop_table("retry_policies")
    op.drop_table("projects")
    op.drop_table("organization_members")
    op.drop_table("organizations")
    op.drop_table("users")
