# Database Design

## Entity list

- users
- organizations
- organization_members
- projects
- retry_policies
- queues
- jobs
- job_executions
- workers
- worker_heartbeats
- job_logs
- scheduled_jobs
- dead_letter_queue_entries

## Relational correctness

The schema uses UUID primary keys for the major entities and composite keys for membership records. Foreign keys map organization/project/queue/worker/job ownership. Unique constraints cover organization/project names, queue names per project, worker identity per project, user email, and DLQ job uniqueness. Check constraints ensure valid status values, queue concurrency, retry thresholds, and backoff strategy names.

## Important indexes

- `ix_jobs_queue_status_available` supports queue polling and status filtering
- `ix_jobs_queue_priority_available` supports priority ordering and job selection
- `ix_jobs_claimed_worker` supports claim ownership queries
- `ix_job_executions_job_started_at` supports execution history
- `ix_worker_heartbeats_worker_time` supports stale heartbeat checks
- `ix_scheduled_jobs_active_next_run` supports recurring scheduler scans
- `ix_dlq_queue_created_at` supports DLQ inspection

## Queue concurrency and atomic claim

Queue concurrency limits are stored on `queues.concurrency_limit` and validated in the transactional claim path. Workers claim jobs using PostgreSQL row locking (`SELECT ... FOR UPDATE SKIP LOCKED`) to ensure only one worker can obtain a given job while other workers skip locked rows.

## Retry and DLQ behavior

Retry policies are stored separately in `retry_policies` and referenced by queues or jobs. On failure, jobs transition through `RETRY_WAITING` and their delay is computed from `base_delay_seconds` and the selected backoff model. After retries are exhausted, the job moves to `DLQ` and preserves failure information in `dead_letter_queue_entries`.

## Scheduling

Recurring schedules are represented in `scheduled_jobs` with `cron_expression`, `next_run_at`, `starts_at`, `ends_at`, and `is_active`. The scheduler identifies due recurring rows and inserts the next job occurrence into the `jobs` table. Workers then claim that generated job normally.

## Heartbeats and worker health

Workers register in `workers`, and heartbeats are appended to `worker_heartbeats`. The `last_heartbeat_at` field plus heartbeat history support worker health detection and graceful shutdown visibility.

## Operational notes

The database is the system-of-record. The service layer and worker runtime are intentionally thin and deterministic, with all correctness relying on the relational schema and transactional semantics.
