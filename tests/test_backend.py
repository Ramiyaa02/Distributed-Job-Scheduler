import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.scheduler import process_due_recurring_jobs
from app.services import (
    calculate_retry_delay,
    claim_next_job_for_worker,
    begin_execution,
    finish_execution,
    heartbeat_worker,
    list_dead_letter_entries,
    register_worker,
    upsert_retry_policy,
)
from app.worker import PollingWorker
from scheduler_db.database import SessionLocal
from scheduler_db.models import RetryPolicy, ScheduledJob


def isolate_due_recurring_schedules(db, keep_schedule_id: str | None = None, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    rows = db.query(ScheduledJob).filter(ScheduledJob.is_active.is_(True), ScheduledJob.schedule_type == "recurring").all()
    for schedule in rows:
        if keep_schedule_id is not None and str(schedule.id) == str(keep_schedule_id):
            continue
        schedule.is_active = False
        schedule.next_run_at = now + timedelta(days=365)
    db.commit()


def make_headers(uid: str, email: str | None = None):
    return {
        "Authorization": f"Bearer {uid}",
        "X-User-Firebase-Uid": uid,
        "X-User-Email": email or f"{uid}@example.com",
    }


def test_create_org_project_queue_and_job():
    client = TestClient(app)
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-{unique}")

    org_resp = client.post("/organizations", json={"name": f"Org {unique}", "slug": f"org-{unique}"}, headers=headers)
    assert org_resp.status_code == 200, org_resp.text
    org_id = org_resp.json()["id"]

    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Project {unique}"}, headers=headers)
    assert project_resp.status_code == 200, project_resp.text
    project_id = project_resp.json()["id"]

    queue_resp = client.post(
        "/queues",
        json={"project_id": project_id, "name": f"Queue {unique}", "concurrency_limit": 1, "priority": 10},
        headers=headers,
    )
    assert queue_resp.status_code == 200, queue_resp.text
    queue_id = queue_resp.json()["id"]

    job_resp = client.post(
        "/jobs",
        json={"queue_id": queue_id, "job_type": "immediate", "priority": 200, "payload": {"task": "ping"}},
        headers=headers,
    )
    assert job_resp.status_code == 200, job_resp.text
    job = job_resp.json()
    assert job["status"] in {"QUEUED", "SCHEDULED"}
    assert job["queue_id"] == queue_id


def test_atomic_claiming_two_workers_same_job():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-claim-{unique}")
    client = TestClient(app)
    org_resp = client.post("/organizations", json={"name": f"Claim Org {unique}", "slug": f"claim-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Claim Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Claim Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]
    job_resp = client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": "claim"}, "priority": 50}, headers=headers)
    job_id = job_resp.json()["id"]

    db = SessionLocal()
    try:
        worker_one = register_worker(db, project_id, f"w1-{unique}", "Worker 1", queue_id)
        worker_two = register_worker(db, project_id, f"w2-{unique}", "Worker 2", queue_id)
    finally:
        db.close()

    def try_claim(worker_id: str):
        session = SessionLocal()
        try:
            return claim_next_job_for_worker(session, worker_id, queue_id)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(try_claim, [str(worker_one.id), str(worker_two.id)]))

    successful_claims = [job for job in results if job is not None]
    assert len(successful_claims) == 1
    assert successful_claims[0].id == job_id


def test_retry_and_dlq_flow():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-retry-{unique}")
    client = TestClient(app)
    org_resp = client.post("/organizations", json={"name": f"Retry Org {unique}", "slug": f"retry-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Retry Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    retry_policy = client.post("/retry-policies", json={"name": f"retry-{unique}", "max_retries": 1, "backoff_strategy": "fixed", "base_delay_seconds": 0}, headers=headers)
    queue_resp = client.post(
        "/queues",
        json={"project_id": project_id, "name": f"Retry Queue {unique}", "concurrency_limit": 1, "retry_policy_id": retry_policy.json()["id"]},
        headers=headers,
    )
    queue_id = queue_resp.json()["id"]
    job_resp = client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": "retry"}, "priority": 10, "max_retries": 1}, headers=headers)
    job_id = job_resp.json()["id"]

    session = SessionLocal()
    try:
        worker = register_worker(session, project_id, f"retry-worker-{unique}", "Retry Worker", queue_id)
        claimed = claim_next_job_for_worker(session, str(worker.id), queue_id)
        assert claimed is not None
        execution = begin_execution(session, str(job_id), str(worker.id))
        finish_execution(session, str(job_id), str(execution.id), str(worker.id), success=False, error_message="boom", error_details={"phase": "retry"})
        retried = session.get(type(claimed), claimed.id)
        assert retried.status == "RETRY_WAITING"

        claimed_again = claim_next_job_for_worker(session, str(worker.id), queue_id)
        assert claimed_again is not None
        execution_2 = begin_execution(session, str(job_id), str(worker.id))
        finish_execution(session, str(job_id), str(execution_2.id), str(worker.id), success=False, error_message="boom again", error_details={"phase": "dlq"})
        final = session.get(type(claimed), claimed.id)
        assert final.status == "DLQ"
    finally:
        session.close()


def test_retry_backoff_variants_and_execution_flow():
    policy_fixed = RetryPolicy(name="fixed", max_retries=3, backoff_strategy="fixed", base_delay_seconds=10, max_delay_seconds=60)
    policy_linear = RetryPolicy(name="linear", max_retries=3, backoff_strategy="linear", base_delay_seconds=15, max_delay_seconds=60)
    policy_exponential = RetryPolicy(name="exponential", max_retries=5, backoff_strategy="exponential", base_delay_seconds=5, max_delay_seconds=60)

    assert calculate_retry_delay(policy_fixed, 1) == 10
    assert calculate_retry_delay(policy_linear, 2) == 30
    assert calculate_retry_delay(policy_exponential, 3) == 20

    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-lifecycle-{unique}")
    client = TestClient(app)
    org_resp = client.post("/organizations", json={"name": f"Lifecycle Org {unique}", "slug": f"lifecycle-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Lifecycle Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Lifecycle Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]
    job_resp = client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": "success"}, "priority": 5}, headers=headers)
    job_id = job_resp.json()["id"]

    session = SessionLocal()
    try:
        worker = register_worker(session, project_id, f"lifecycle-worker-{unique}", "Lifecycle Worker", queue_id)
        claimed = claim_next_job_for_worker(session, str(worker.id), queue_id)
        assert claimed is not None
        execution = begin_execution(session, str(job_id), str(worker.id))
        finished = finish_execution(session, str(job_id), str(execution.id), str(worker.id), success=True)
        assert finished.status == "COMPLETED"
        assert finished.completed_at is not None
    finally:
        session.close()


def test_queue_concurrency_limit_is_enforced():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-concurrency-{unique}")
    client = TestClient(app)
    org_resp = client.post("/organizations", json={"name": f"Concurrency Org {unique}", "slug": f"concurrency-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Concurrency Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Concurrency Queue {unique}", "concurrency_limit": 2}, headers=headers)
    queue_id = queue_resp.json()["id"]
    for index in range(3):
        client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": f"job-{index}"}, "priority": 20}, headers=headers)

    db = SessionLocal()
    try:
        worker_a = register_worker(db, project_id, f"concurrency-w1-{unique}", "Worker A", queue_id)
        worker_b = register_worker(db, project_id, f"concurrency-w2-{unique}", "Worker B", queue_id)
        worker_c = register_worker(db, project_id, f"concurrency-w3-{unique}", "Worker C", queue_id)

        claims = [
            claim_next_job_for_worker(db, str(worker_a.id), queue_id),
            claim_next_job_for_worker(db, str(worker_b.id), queue_id),
            claim_next_job_for_worker(db, str(worker_c.id), queue_id),
        ]
        successful = [job for job in claims if job is not None]
        assert len(successful) == 2
        assert len({str(job.id) for job in successful}) == 2
    finally:
        db.close()


def test_dead_letter_queue_inspection_and_retry_exhaustion():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-dlq-{unique}")
    client = TestClient(app)
    org_resp = client.post("/organizations", json={"name": f"DLQ Org {unique}", "slug": f"dlq-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"DLQ Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"DLQ Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]
    job_resp = client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": "fail"}, "priority": 10, "max_retries": 0}, headers=headers)
    job_id = job_resp.json()["id"]

    db = SessionLocal()
    try:
        worker = register_worker(db, project_id, f"dlq-worker-{unique}", "DLQ Worker", queue_id)
        claimed = claim_next_job_for_worker(db, str(worker.id), queue_id)
        assert claimed is not None
        execution = begin_execution(db, str(job_id), str(worker.id))
        finished = finish_execution(db, str(job_id), str(execution.id), str(worker.id), success=False, error_message="permanent failure", error_details={"phase": "dlq"})
        assert finished.status == "DLQ"
        entries = list_dead_letter_entries(db, queue_id)
        assert any(entry.job_id == claimed.id for entry in entries)
    finally:
        db.close()


def test_worker_heartbeat_register_and_graceful_shutdown():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-worker-{unique}")
    client = TestClient(app)
    org_resp = client.post("/organizations", json={"name": f"Worker Org {unique}", "slug": f"worker-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Worker Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Worker Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]
    job_resp = client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": "heartbeat"}, "priority": 1}, headers=headers)
    job_id = job_resp.json()["id"]

    session = SessionLocal()
    try:
        worker = register_worker(session, project_id, f"heartbeat-worker-{unique}", "Heartbeat Worker", queue_id)
        refreshed = heartbeat_worker(session, str(worker.id), "ACTIVE", {"queue_id": queue_id})
        assert refreshed.status == "ACTIVE"
        assert refreshed.last_heartbeat_at is not None
        claimed = claim_next_job_for_worker(session, str(worker.id), queue_id)
        assert claimed is not None and str(claimed.id) == str(job_id)
        worker_loop = PollingWorker(project_id=project_id, worker_name=f"loop-{unique}", queue_id=queue_id, poll_interval=0.05)
        worker_loop.register()
        stop_thread = threading.Thread(target=worker_loop.run, kwargs={"callback": lambda job: {"status": "ok", "job_id": str(job.id)}})
        stop_thread.start()
        time.sleep(0.2)
        worker_loop.stop()
        stop_thread.join(timeout=5)
        assert not stop_thread.is_alive()
        assert worker_loop.stop_event.is_set()
    finally:
        session.close()


def test_recurring_scheduler_creates_due_jobs_once():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-recurring-{unique}")
    client = TestClient(app)

    org_resp = client.post("/organizations", json={"name": f"Recurring Org {unique}", "slug": f"recurring-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Recurring Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Recurring Queue {unique}", "concurrency_limit": 2}, headers=headers)
    queue_id = queue_resp.json()["id"]

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    job_resp = client.post(
        "/jobs",
        json={
            "queue_id": queue_id,
            "job_type": "recurring",
            "payload": {"task": "recurring", "cron_expression": "*/5 * * * *"},
            "priority": 10,
            "available_at": now.isoformat(),
        },
        headers=headers,
    )
    assert job_resp.status_code == 200, job_resp.text
    parent_job_id = job_resp.json()["id"]

    db = SessionLocal()
    try:
        schedule = db.query(ScheduledJob).filter(ScheduledJob.job_id == parent_job_id).one()
        isolate_due_recurring_schedules(db, keep_schedule_id=str(schedule.id), now=schedule.next_run_at or datetime.now(timezone.utc))
        db.refresh(schedule)
        assert schedule.next_run_at is not None
        created = process_due_recurring_jobs(db, now=schedule.next_run_at + timedelta(minutes=1))
        assert len(created) == 1
        assert created[0].status == "QUEUED"
        assert created[0].queue_id == queue_id
        db.refresh(schedule)
        assert schedule.next_run_at is not None
        assert schedule.next_run_at > (schedule.last_run_at or datetime.min.replace(tzinfo=timezone.utc))
    finally:
        db.close()


def test_recurring_scheduler_skips_future_and_expired_jobs():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-recurring-skip-{unique}")
    client = TestClient(app)

    org_resp = client.post("/organizations", json={"name": f"Skip Org {unique}", "slug": f"skip-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Skip Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Skip Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    job_resp = client.post(
        "/jobs",
        json={
            "queue_id": queue_id,
            "job_type": "recurring",
            "payload": {"task": "future", "cron_expression": "*/15 * * * *"},
            "priority": 5,
            "available_at": now.isoformat(),
        },
        headers=headers,
    )
    parent_job_id = job_resp.json()["id"]

    db = SessionLocal()
    try:
        schedule = db.query(ScheduledJob).filter(ScheduledJob.job_id == parent_job_id).one()
        isolate_due_recurring_schedules(db, keep_schedule_id=str(schedule.id), now=now)
        future = now + timedelta(minutes=30)
        schedule.next_run_at = future
        schedule.is_active = True
        db.commit()

        created = process_due_recurring_jobs(db, now=now)
        assert created == []

        schedule.ends_at = now - timedelta(minutes=1)
        schedule.next_run_at = now - timedelta(minutes=5)
        schedule.is_active = True
        db.commit()
        expired = process_due_recurring_jobs(db, now=now)
        assert expired == []
        db.refresh(schedule)
        assert schedule.is_active is False
    finally:
        db.close()


def test_recurring_scheduler_duplicate_runs_do_not_duplicate_jobs():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-recurring-dupe-{unique}")
    client = TestClient(app)

    org_resp = client.post("/organizations", json={"name": f"Dupe Org {unique}", "slug": f"dupe-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Dupe Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Dupe Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    job_resp = client.post(
        "/jobs",
        json={
            "queue_id": queue_id,
            "job_type": "recurring",
            "payload": {"task": "dupe", "cron_expression": "*/10 * * * *"},
            "priority": 7,
            "available_at": now.isoformat(),
        },
        headers=headers,
    )
    parent_job_id = job_resp.json()["id"]

    db = SessionLocal()
    try:
        schedule = db.query(ScheduledJob).filter(ScheduledJob.job_id == parent_job_id).one()
        isolate_due_recurring_schedules(db, keep_schedule_id=str(schedule.id), now=schedule.next_run_at or datetime.now(timezone.utc))
        due_time = schedule.next_run_at
        first = process_due_recurring_jobs(db, now=due_time + timedelta(minutes=1))
        second = process_due_recurring_jobs(db, now=due_time + timedelta(minutes=1))
        assert len(first) == 1
        assert len(second) == 0
        queued_jobs = db.query(type(first[0])).filter_by(queue_id=queue_id, status="QUEUED").count()
        assert queued_jobs == 1
    finally:
        db.close()


def test_recurring_scheduler_job_becomes_claimable_to_workers():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-recurring-claim-{unique}")
    client = TestClient(app)

    org_resp = client.post("/organizations", json={"name": f"Claimable Org {unique}", "slug": f"claimable-org-{unique}"}, headers=headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Claimable Project {unique}"}, headers=headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Claimable Queue {unique}", "concurrency_limit": 1}, headers=headers)
    queue_id = queue_resp.json()["id"]

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    job_resp = client.post(
        "/jobs",
        json={
            "queue_id": queue_id,
            "job_type": "recurring",
            "payload": {"task": "claimable", "cron_expression": "*/5 * * * *"},
            "priority": 2,
            "available_at": now.isoformat(),
        },
        headers=headers,
    )
    parent_job_id = job_resp.json()["id"]

    db = SessionLocal()
    try:
        schedule = db.query(ScheduledJob).filter(ScheduledJob.job_id == parent_job_id).one()
        isolate_due_recurring_schedules(db, keep_schedule_id=str(schedule.id), now=schedule.next_run_at or datetime.now(timezone.utc))
        process_due_recurring_jobs(db, now=schedule.next_run_at + timedelta(minutes=1))
        worker = register_worker(db, project_id, f"recurring-worker-{unique}", "Recurring Worker", queue_id)
        claimed = claim_next_job_for_worker(db, str(worker.id), queue_id)
        assert claimed is not None
        assert claimed.payload.get("task") == "claimable"
    finally:
        db.close()


def test_api_pagination_history_logs_stats_and_authz():
    unique = uuid.uuid4().hex[:8]
    primary_headers = make_headers(f"uid-primary-{unique}")
    other_headers = make_headers(f"uid-other-{unique}")
    client = TestClient(app)

    org_resp = client.post("/organizations", json={"name": f"Paginated Org {unique}", "slug": f"paginated-org-{unique}"}, headers=primary_headers)
    org_id = org_resp.json()["id"]
    project_resp = client.post("/projects", json={"organization_id": org_id, "name": f"Paginated Project {unique}"}, headers=primary_headers)
    project_id = project_resp.json()["id"]
    queue_resp = client.post("/queues", json={"project_id": project_id, "name": f"Paginated Queue {unique}", "concurrency_limit": 2, "priority": 10}, headers=primary_headers)
    queue_id = queue_resp.json()["id"]

    delayed = client.post("/jobs", json={"queue_id": queue_id, "job_type": "delayed", "delay_seconds": 60, "payload": {"task": "delayed"}, "priority": 20}, headers=primary_headers)
    scheduled = client.post("/jobs", json={"queue_id": queue_id, "job_type": "scheduled", "scheduled_for": "2099-01-01T00:00:00Z", "payload": {"task": "scheduled"}, "priority": 30}, headers=primary_headers)
    recurring = client.post("/jobs", json={"queue_id": queue_id, "job_type": "recurring", "payload": {"task": "recurring", "cron_expression": "*/5 * * * *"}, "priority": 40}, headers=primary_headers)
    batch = client.post("/jobs", json={"queue_id": queue_id, "job_type": "batch", "batch_key": f"batch-{unique}", "payload": {"task": "batch"}, "priority": 50}, headers=primary_headers)
    assert delayed.status_code == 200
    assert scheduled.status_code == 200
    assert recurring.status_code == 200
    assert batch.status_code == 200

    jobs_page = client.get("/jobs", params={"page": 1, "page_size": 2}, headers=primary_headers)
    assert jobs_page.status_code == 200, jobs_page.text
    jobs_payload = jobs_page.json()
    assert jobs_payload["page"] == 1
    assert jobs_payload["page_size"] == 2
    assert len(jobs_payload["items"]) == 2
    assert jobs_payload["total"] >= 4

    workers_resp = client.post("/workers", json={"project_id": project_id, "external_id": f"worker-{unique}", "name": "Stats Worker", "queue_id": queue_id}, headers=primary_headers)
    worker_id = workers_resp.json()["id"]
    worker_page = client.get("/workers", params={"page": 1, "page_size": 10}, headers=primary_headers)
    assert worker_page.status_code == 200
    worker_payload = worker_page.json()
    assert worker_payload["page_size"] == 10
    assert any(item["id"] == worker_id for item in worker_payload["items"])

    stats_resp = client.get(f"/queues/{queue_id}/stats", headers=primary_headers)
    assert stats_resp.status_code == 200, stats_resp.text
    stats = stats_resp.json()
    assert stats["queue_id"] == queue_id
    assert "throughput_24h" in stats
    assert "queued_count" in stats

    worker_health = client.get(f"/workers/{worker_id}/health", headers=primary_headers)
    assert worker_health.status_code == 200, worker_health.text
    health = worker_health.json()
    assert health["worker_id"] == worker_id
    assert isinstance(health.get("heartbeat_age_seconds"), (int, float)) or health.get("heartbeat_age_seconds") is None

    history_target = client.post("/jobs", json={"queue_id": queue_id, "payload": {"task": "history"}, "priority": 5}, headers=primary_headers)
    job_id = history_target.json()["id"]
    session = SessionLocal()
    try:
        worker = register_worker(session, project_id, f"history-worker-{unique}", "History Worker", queue_id)
        claimed = claim_next_job_for_worker(session, str(worker.id), queue_id)
        assert claimed is not None
        execution = begin_execution(session, str(job_id), str(worker.id))
        finish_execution(session, str(job_id), str(execution.id), str(worker.id), success=True)
    finally:
        session.close()

    job_history = client.get(f"/jobs/{job_id}/history", headers=primary_headers)
    assert job_history.status_code == 200, job_history.text
    history = job_history.json()
    assert history["job"]["id"] == job_id
    assert len(history["executions"]) >= 1
    assert len(history["logs"]) >= 1

    job_logs = client.get(f"/jobs/{job_id}/logs", headers=primary_headers)
    assert job_logs.status_code == 200, job_logs.text
    assert len(job_logs.json()) >= 1

    job_executions = client.get(f"/jobs/{job_id}/executions", headers=primary_headers)
    assert job_executions.status_code == 200, job_executions.text
    assert len(job_executions.json()) >= 1

    forbidden = client.get(f"/jobs/{job_id}", headers=other_headers)
    assert forbidden.status_code == 403, forbidden.text

    queue_list = client.get("/queues", params={"page": 1, "page_size": 1}, headers=primary_headers)
    assert queue_list.status_code == 200
    qpayload = queue_list.json()
    assert qpayload["page_size"] == 1
    assert len(qpayload["items"]) == 1

    dlq_page = client.get("/dead-letter-queue", params={"page": 1, "page_size": 10}, headers=primary_headers)
    assert dlq_page.status_code == 200
    assert "items" in dlq_page.json()
