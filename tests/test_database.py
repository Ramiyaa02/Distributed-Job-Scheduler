import uuid

from sqlalchemy import inspect

REQUIRED_TABLES = [
    "users",
    "organizations",
    "organization_members",
    "projects",
    "retry_policies",
    "queues",
    "workers",
    "jobs",
    "job_executions",
    "worker_heartbeats",
    "job_logs",
    "scheduled_jobs",
    "dead_letter_queue_entries",
]


def test_required_tables_exist(inspector):
    tables = inspector.get_table_names()
    missing = [table for table in REQUIRED_TABLES if table not in tables]
    assert not missing, f"Missing tables: {missing}"


def test_key_relationships_are_present(inspector):
    foreign_keys = inspector.get_foreign_keys("jobs")
    fk_names = {fk["name"] for fk in foreign_keys}
    assert any("fk_jobs_queue_id_queues" in name for name in fk_names)
    assert any("fk_jobs_claimed_by_worker_id_workers" in name for name in fk_names)

    # verify the composite unique constraint used to keep per-job attempts unique
    unique_constraints = inspector.get_unique_constraints("job_executions")
    assert any(
        any(column == "attempt_number" for column in constraint["column_names"]) for constraint in unique_constraints
    )


def test_indexes_are_created(inspector):
    indexes = {idx["name"] for idx in inspector.get_indexes("jobs")}
    assert "ix_jobs_queue_status_available" in indexes
    assert "ix_jobs_queue_priority_available" in indexes
    assert "ix_jobs_claimed_worker" in indexes

    heartbeats = {idx["name"] for idx in inspector.get_indexes("worker_heartbeats")}
    assert "ix_worker_heartbeats_worker_time" in heartbeats


def test_model_data_round_trip():
    from scheduler_db.database import SessionLocal
    from scheduler_db.models import Organization, OrganizationMember, Project, Queue, RetryPolicy, User

    unique = uuid.uuid4().hex[:8]
    session = SessionLocal()
    try:
        user = User(
            firebase_uid=f"fb_user_{unique}",
            email=f"user_{unique}@example.com",
            display_name="Test User",
        )
        session.add(user)
        session.flush()

        org = Organization(name=f"Acme {unique}", slug=f"acme-{unique}", owner_user_id=user.id)
        session.add(org)
        session.flush()

        member = OrganizationMember(user_id=user.id, organization_id=org.id)
        session.add(member)

        project = Project(organization_id=org.id, name=f"Payments {unique}")
        session.add(project)
        session.flush()

        retry_policy = RetryPolicy(
            name=f"default-{unique}",
            max_retries=3,
            backoff_strategy="exponential",
            base_delay_seconds=60,
            max_delay_seconds=3600,
        )
        session.add(retry_policy)
        session.flush()

        queue = Queue(
            project_id=project.id,
            retry_policy_id=retry_policy.id,
            name=f"email-{unique}",
            priority=10,
            concurrency_limit=2,
            is_paused=False,
        )
        session.add(queue)
        session.commit()

        assert project.organization_id == org.id
        assert queue.project_id == project.id
        assert queue.retry_policy_id == retry_policy.id
    finally:
        session.rollback()
        session.close()
