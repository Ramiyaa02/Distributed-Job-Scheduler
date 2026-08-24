import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app
from app.services import claim_next_job_for_worker, register_worker
from scheduler_db.database import SessionLocal


from tests.test_backend import make_headers


def test_atomic_claim_single_winner_and_status():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-atomic-{unique}")
    client = TestClient(app)
    org = client.post("/organizations", json={"name": f"AOrg {unique}", "slug": f"aorg-{unique}"}, headers=headers).json()["id"]
    project = client.post("/projects", json={"organization_id": org, "name": f"AProject {unique}"}, headers=headers).json()["id"]
    queue = client.post("/queues", json={"project_id": project, "name": f"AQueue {unique}", "concurrency_limit": 1}, headers=headers).json()["id"]
    job = client.post("/jobs", json={"queue_id": queue, "payload": {"task": "atomic"}, "priority": 10}, headers=headers).json()
    job_id = job["id"]

    db = SessionLocal()
    try:
        w1 = register_worker(db, project, f"aw1-{unique}", "W1", queue)
        w2 = register_worker(db, project, f"aw2-{unique}", "W2", queue)
    finally:
        db.close()

    def try_claim(worker_id: str):
        session = SessionLocal()
        try:
            return claim_next_job_for_worker(session, worker_id, queue)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(try_claim, [str(w1.id), str(w2.id)]))

    winners = [r for r in results if r is not None]
    assert len(winners) == 1
    winner = winners[0]
    assert winner.id == job_id
    # verify persisted status and claimed_by_worker_id
    session = SessionLocal()
    try:
        from scheduler_db.models import Job
        j = session.get(Job, job_id)
        assert j is not None
        assert j.status == "CLAIMED"
        assert str(j.claimed_by_worker_id) == str(winner.claimed_by_worker_id)
    finally:
        session.close()


def test_concurrent_workers_respect_queue_concurrency_limit():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-concur-{unique}")
    client = TestClient(app)
    org = client.post("/organizations", json={"name": f"COrg {unique}", "slug": f"corg-{unique}"}, headers=headers).json()["id"]
    project = client.post("/projects", json={"organization_id": org, "name": f"CProject {unique}"}, headers=headers).json()["id"]
    queue = client.post("/queues", json={"project_id": project, "name": f"CQueue {unique}", "concurrency_limit": 2}, headers=headers).json()["id"]

    # create 3 jobs
    for i in range(3):
        client.post("/jobs", json={"queue_id": queue, "payload": {"task": f"job-{i}"}, "priority": 10}, headers=headers)

    db = SessionLocal()
    try:
        w1 = register_worker(db, project, f"cw1-{unique}", "CW1", queue)
        w2 = register_worker(db, project, f"cw2-{unique}", "CW2", queue)
        w3 = register_worker(db, project, f"cw3-{unique}", "CW3", queue)
    finally:
        db.close()

    def claim(worker_id: str):
        session = SessionLocal()
        try:
            return claim_next_job_for_worker(session, worker_id, queue)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(claim, [str(w1.id), str(w2.id), str(w3.id)]))

    successes = [r for r in results if r is not None]
    # At most concurrency_limit should succeed
    assert len(successes) <= 2
    # ensure unique job ids
    ids = {str(r.id) for r in successes}
    assert len(ids) == len(successes)

    # Confirm that the queue running count respects limit
    session = SessionLocal()
    try:
        from scheduler_db.models import Job
        # Running may be zero because CLAIMED is used; include both statuses
        claimed_count = session.query(Job).filter(Job.queue_id == queue, Job.status == "CLAIMED").count()
        running_count = session.query(Job).filter(Job.queue_id == queue, Job.status == "RUNNING").count()
        total_running = claimed_count + running_count
        assert total_running <= 2
    finally:
        session.close()


def test_concurrency_limit_one_allows_single_claim():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-concur1-{unique}")
    client = TestClient(app)
    org = client.post("/organizations", json={"name": f"OneOrg {unique}", "slug": f"oneorg-{unique}"}, headers=headers).json()["id"]
    project = client.post("/projects", json={"organization_id": org, "name": f"OneProject {unique}"}, headers=headers).json()["id"]
    queue = client.post("/queues", json={"project_id": project, "name": f"OneQueue {unique}", "concurrency_limit": 1}, headers=headers).json()["id"]

    # create 3 jobs
    for i in range(3):
        client.post("/jobs", json={"queue_id": queue, "payload": {"task": f"job-{i}"}, "priority": 10}, headers=headers)

    db = SessionLocal()
    try:
        w1 = register_worker(db, project, f"cw1a-{unique}", "CW1a", queue)
        w2 = register_worker(db, project, f"cw2a-{unique}", "CW2a", queue)
        w3 = register_worker(db, project, f"cw3a-{unique}", "CW3a", queue)
    finally:
        db.close()

    def claim(worker_id: str):
        session = SessionLocal()
        try:
            return claim_next_job_for_worker(session, worker_id, queue)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(claim, [str(w1.id), str(w2.id), str(w3.id)]))

    successes = [r for r in results if r is not None]
    assert len(successes) == 1


def test_claim_after_completion_allows_subsequent_claim():
    unique = uuid.uuid4().hex[:8]
    headers = make_headers(f"uid-after-{unique}")
    client = TestClient(app)
    org = client.post("/organizations", json={"name": f"AfterOrg {unique}", "slug": f"afterorg-{unique}"}, headers=headers).json()["id"]
    project = client.post("/projects", json={"organization_id": org, "name": f"AfterProject {unique}"}, headers=headers).json()["id"]
    queue = client.post("/queues", json={"project_id": project, "name": f"AfterQueue {unique}", "concurrency_limit": 1}, headers=headers).json()["id"]

    # create 2 jobs
    job1 = client.post("/jobs", json={"queue_id": queue, "payload": {"task": "first"}, "priority": 10}, headers=headers).json()["id"]
    job2 = client.post("/jobs", json={"queue_id": queue, "payload": {"task": "second"}, "priority": 10}, headers=headers).json()["id"]

    session = SessionLocal()
    try:
        w1 = register_worker(session, project, f"ca1-{unique}", "CA1", queue)
        w2 = register_worker(session, project, f"ca2-{unique}", "CA2", queue)
        # worker1 claims and begins execution
        claimed = claim_next_job_for_worker(session, str(w1.id), queue)
        assert claimed is not None
        from app.services import begin_execution, finish_execution
        exec = begin_execution(session, str(claimed.id), str(w1.id))
        # finish successfully
        finish_execution(session, str(claimed.id), str(exec.id), str(w1.id), success=True)
        # now worker2 should be able to claim the next job
        claimed2 = claim_next_job_for_worker(session, str(w2.id), queue)
        assert claimed2 is not None
    finally:
        session.close()
