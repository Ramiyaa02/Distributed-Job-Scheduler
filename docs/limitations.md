# Known Limitations and Assumptions

## Test Environment: Shared Database

The `.env` file in this repository points both `DATABASE_URL` and `TEST_DATABASE_URL` to the same Neon PostgreSQL instance. This is a development convenience but creates a known test-environment issue:

- The `test_recurring_scheduler_duplicate_runs_do_not_duplicate_jobs` test in `tests/test_backend.py` creates a recurring schedule and calls `process_due_recurring_jobs()` twice to verify idempotency. If the scheduler process (`python -m app.scheduler_runner`) is running during the test, it may process the test-created recurring schedule and generate a child job before or during the test's second call, causing a test failure.

**Mitigation:** Ensure the scheduler process is stopped before running `pytest -q`. This is not a production defect — it is a limitation of the shared development/test database configuration. In production, a dedicated test database would eliminate this interference.

**Verified result:** With the scheduler stopped, all 21 tests pass. With the scheduler running, this specific test fails due to concurrent schedule processing.

## Custom Cron Parser Scope

The cron parser (`app/scheduler.py`) implements a standard 5-field cron format (minute, hour, day-of-month, month, day-of-week). Supported features:

- Wildcards: `*`
- Step values: `*/N`
- Ranges: `A-B`
- Comma-separated lists: `A,B,C`

Not supported:
- `?` (either/neither — common in Quartz-style cron)
- `L` (last), `W` (weekday), `#` (nth weekday)
- Named months/days
- Seconds field (6-field cron)

All tests use `*/5 * * * *` and `*/10 * * * *`, which are fully supported.

## Staleness Detection is Frontend-Side Only

The backend does not actively mark workers as stale or reassign their claimed jobs. Worker health is computed on-demand by `get_worker_health()`, which calculates `heartbeat_age_seconds = now - last_heartbeat_at`. The frontend interprets `heartbeat_age_seconds > 300` as STALE.

Implication: if a worker dies without a graceful shutdown, its claimed jobs remain in `CLAIMED` or `RUNNING` status indefinitely until an operator intervenes (e.g., via job retry or manual database update). There is no automatic job reassignment or worker failover mechanism.

## Dev-Mode Authentication

The repository uses `AUTH_MODE=dev` with a hardcoded dev identity (`dashboard-user`) in `src/api.js`. This is sufficient for local development and testing but is not secure for production:

- Dev headers (`X-User-Firebase-Uid`, `X-User-Email`) are accepted without token signature verification
- The frontend hardcodes `dashboard-user` as the identity
- All organizations/projects accessible to this user are visible

In production mode (`AUTH_MODE=prod`), Firebase ID tokens are verified via the Admin SDK, but the `FIREBASE_PROJECT_ID` environment variable must be configured.

## Polling-Based Worker Architecture

Workers use a polling pattern (default: 1 poll per second) rather than a push-based queue. This introduces:

- Up to `poll_interval` seconds of latency between job creation and worker pickup
- Continuous database queries even when no work is available
- `SKIP LOCKED` mitigates contention but does not eliminate polling overhead

This is acceptable for the assignment's scale but would need optimization for high-throughput production use.

## Single Scheduler Instance

The scheduler runs as a dedicated process with a 30-second poll interval. The deduplication logic (via `dedupe_key` and `FOR UPDATE SKIP LOCKED` on `scheduled_jobs`) prevents duplicate child job creation if multiple scheduler instances run concurrently. However, there is no leader election mechanism — the system assumes a single active scheduler process.

## No Real-Time Updates

The frontend Operations Console does not use WebSockets or Server-Sent Events. Data refreshes via:

- Initial load on page visit
- Manual "Refresh" button click
- `useEffect` triggers on scope changes (organization/project/queue selection)

There is no automatic polling of the API for updates.

## Priority Labels are UI-Only

The frontend displays `HIGH` (priority ≥ 180), `NORMAL` (100–179), and `LOW` (< 100) labels. These are presentation-only — the backend accepts any non-negative integer priority and orders by `priority DESC`. There are no backend-enforced semantic priority tiers.

## Retry Does Not Reset Attempt Count

When a job is retried via `POST /jobs/{job_id}/retry` (calling `mark_job_for_retry`), the job status is reset to `QUEUED` and `available_at` is set to now. However, `current_attempt` is not reset. If a job that was in DLQ (attempt = max_retries) is retried, `current_attempt` remains at `max_retries`. On the next failure, `finish_execution()` checks `current_attempt <= max_retries`, which will be true (equal), so the job will get one more retry before moving back to DLQ.

## Alembic Migration State

The single Alembic migration (`20260819_create_scheduler_schema.py`) creates the full schema. The `alembic.ini` `sqlalchemy.url` is set to a placeholder (`driver://user:pass@localhost/dbname`) and is overridden at runtime by `alembic/env.py` using `settings.DATABASE_URL` from the `.env` file.

## No Batch Job Processing

The `batch_key` field exists on the `jobs` table and supports deduplication/grouping, but there is no dedicated batch processing logic in the worker or scheduler. Batch jobs are created with `job_type = "batch"` but are processed individually like any other job. The `batch_key` is stored and queryable but does not trigger special batch execution behavior.
