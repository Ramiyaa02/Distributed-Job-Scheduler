# Design Decisions

Each decision follows: Context → Chosen approach → Reason → Trade-offs →
Alternatives considered.

## 1. PostgreSQL as the source of truth

- **Context**: A distributed job system needs a single, authoritative place for
  queue, job, execution, and worker state so multiple workers/schedulers agree.
- **Chosen approach**: All state lives in PostgreSQL; SQLAlchemy models in
  `scheduler_db/models/scheduler.py`.
- **Reason**: Relational DB gives ACID transactions and row locks, which are
  required to make atomic claims and concurrency limits correct.
- **Trade-offs**: Adds an operational dependency; eventual-consistency patterns
  are harder.
- **Alternatives considered**: Redis (fast but weaker multi-entity consistency
  and relational authz joins); a document store (flexible but no row locks).

## 2. Relational schema with 13 normalized tables

- **Context**: Need to model orgs, projects, queues, jobs, executions, logs,
  workers, heartbeats, schedules, and DLQ with integrity.
- **Chosen approach**: Normalized tables with FKs, unique constraints, and check
  constraints (enums/non-negativity).
- **Reason**: Integrity and join-friendly authorization/stats queries; Alembic
  migrations (`20260819_create_scheduler_schema.py`).
- **Trade-offs**: More modeling effort than a single JSON blob.
- **Alternatives considered**: Single wide `jobs` table with embedded history
  (simpler but weak integrity and slow authz).

## 3. Transactional claiming with `FOR UPDATE SKIP LOCKED`

- **Context**: Many workers poll concurrently; a job must be claimed exactly once
  and the queue's running count must never exceed its limit.
- **Chosen approach**: `SELECT ... FOR UPDATE SKIP LOCKED` on the candidate job
  (`app/services.py:385`), then a blocking `FOR UPDATE` on the queue row
  (`app/services.py:397`) before evaluating the concurrency count.
- **Reason**: `SKIP LOCKED` prevents two workers from returning the same job; the
  queue lock serializes the count-and-claim critical section, eliminating the
  oversubscription race (see report §6).
- **Trade-offs**: Per-queue serialization at claim time; lock contention at very
  high claim rates.
- **Alternatives considered**: Application-level locking (unsafe across
  processes); optimistic concurrency (complex for this access pattern); advisory
  locks (works, but row locks reuse DB guarantees).

## 4. Queue-level concurrency protection

- **Context**: A queue must cap simultaneously running jobs.
- **Chosen approach**: `queues.concurrency_limit` enforced in
  `claim_next_job_for_worker` via `_queue_running_jobs_count` under the queue lock.
- **Reason**: Enforced at the only place a claim is granted, atomically.
- **Trade-offs**: A crashed worker can leave a job `CLAIMED`/`RUNNING` (no
  automatic reclamation implemented).
- **Alternatives considered**: Client-side counters (not safe), separate
  rate-limiter service (heavier).

## 5. Priority ordering (`priority DESC, available_at ASC`)

- **Context**: Higher-priority work should run first; future jobs must not be
  claimed early.
- **Chosen approach**: Numeric ordering on `jobs.priority` then `available_at`,
  with `available_at <= now()` filter.
- **Reason**: Deterministic and simple; the filter excludes not-yet-due jobs.
- **Trade-offs**: No semantic tiers; `HIGH/NORMAL/LOW` are UI-only labels.
- **Alternatives considered**: Strict priority classes (starvation risk for low
  priority), weighted fair queues (more complex).

## 6. Separate scheduler process

- **Context**: Recurring evaluation is independent of request handling and job
  execution.
- **Chosen approach**: `SchedulerRunner` (`app/scheduler_runner.py`) runs
  `RecurringJobScheduler` in a daemon thread with signal handlers; creates child
  jobs only.
- **Reason**: Isolation, independent scaling, and — with the dedupe key — safe
  multi-instance deployment.
- **Trade-offs**: One more process to operate; no leader election yet.
- **Alternatives considered**: In-request cron checks (couples scheduling to API
  load); Celery beat (brings a broker/worker framework not used here).

## 7. Worker heartbeats and age-based health

- **Context**: Need liveness without a consensus system.
- **Chosen approach**: `heartbeat_worker` appends `worker_heartbeats` and updates
  `workers.last_heartbeat_at`; `get_worker_health` computes
  `heartbeat_age_seconds` (UI marks `STALE` > 300s).
- **Reason**: Cheap, DB-backed liveness; supports graceful shutdown flag.
- **Trade-offs**: Heuristic threshold.
- **Alternatives considered**: Lease/expiry with distributed lock (heavier).

## 8. Execution history, logs, and retry history

- **Context**: Debugging and audit require per-attempt and per-event records.
- **Chosen approach**: `job_executions`, `job_logs`, and a derived
  `retry_history` from `get_job_history`.
- **Reason**: Full observability surfaced in the Jobs detail panel.
- **Trade-offs**: Storage growth (acceptable at assignment scale).
- **Alternatives considered**: Append-only JSON column on the job (harder to
  query/join).

## 9. Retry policy with fixed/linear/exponential backoff

- **Context**: Different jobs need different retry behaviors.
- **Chosen approach**: `RetryPolicy` (`max_retries`, `backoff_strategy`,
  `base_delay_seconds`, `max_delay_seconds`); `calculate_retry_delay`
  implements the three strategies.
- **Reason**: Configurable without code changes; pluggable backoff.
- **Trade-offs**: Policies are insert-only (no update endpoint).
- **Alternatives considered**: Hard-coded constants (inflexible).

## 10. Dead Letter Queue for exhausted retries

- **Context**: Permanently failing jobs must be captured, not dropped.
- **Chosen approach**: On `current_attempt > max_retries`, set `DLQ` and create a
  `dead_letter_queue_entries` row; re-queue via `POST /jobs/{id}/retry`.
- **Reason**: Failed work is observable and recoverable.
- **Trade-offs**: Requires manual intervention to recover.
- **Alternatives considered**: Auto-discard (data loss), infinite retry (resource
  drain).

## 11. React Operations Console

- **Context**: Operators need to inspect and control the system.
- **Chosen approach**: Six-page SPA (`src/`): Overview, Queues, Jobs, Workers,
  Scheduler, Dead Letter Queue.
- **Reason**: Familiar control plane; demonstrates observability end-to-end.
- **Trade-offs**: Must be served/hosted separately from the API.
- **Alternatives considered**: Server-rendered admin (slower iteration), CLI only
  (poor demo).
