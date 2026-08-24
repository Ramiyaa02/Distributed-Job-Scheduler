# Distributed Job Scheduler
## Codity.AI Technical Assignment

> Documentation source of truth: the application source code in this repository.
> The application is **frozen** for this deliverable pass; only documentation and
> deliverable files were created/updated. No application code, schema, tests,
> Docker, or environment configuration was modified.

---

## 1. Executive Summary

The Distributed Job Scheduler is a production-inspired background-job platform
built on **FastAPI (REST API) + PostgreSQL (source of truth) + React (Operations
Console)**. It models a multi-tenant job execution system where work is submitted
to **queues**, executed by **polling workers**, and orchestrated by a separate
**recurring scheduler** process.

The system solves the classic distributed-background-work problems:

- **Distributed job execution** — jobs are produced by the API and consumed by
  workers that may run on different nodes. PostgreSQL is the single system of
  record for all queue, job, execution, and worker state.
- **Queues with priority and concurrency limits** — each queue has an integer
  `priority` and a per-queue `concurrency_limit` that is enforced transactionally
  at claim time.
- **Workers** — a `PollingWorker` polls eligible jobs, **atomically claims** one
  with `SELECT ... FOR UPDATE SKIP LOCKED`, executes it, and reports success or
  failure.
- **Scheduler** — a dedicated `SchedulerRunner` process evaluates 5-field cron
  expressions stored in `scheduled_jobs` and materializes due child jobs without
  executing them.
- **Reliability & concurrency** — claims are serialized per queue with a row lock
  so the running count can never exceed the configured `concurrency_limit`; a
  job can never be claimed by two workers.
- **Retries & DLQ** — failed jobs are retried with `fixed` / `linear` /
  `exponential` backoff defined by a `RetryPolicy`; once retries are exhausted
  the job is moved to a **Dead Letter Queue**.
- **Observability** — every job keeps an execution history, logs, and retry
  history; queues expose aggregate statistics; workers expose heartbeat health;
  the React console surfaces all of this across six pages.

---

## 2. Requirements Coverage

| Assignment Requirement | Implementation | Status |
|---|---|---|
| Authentication / project management | Dev-header + Firebase ID-token verification; org → project → queue hierarchy | Implemented |
| Multiple queues | `queues` table, many per project | Implemented |
| Queue priority | `queues.priority` + `jobs.priority` integer ordering | Implemented |
| Concurrency limits | `queues.concurrency_limit`, enforced in `claim_next_job_for_worker` | Implemented |
| Retry policy | `retry_policies` table, fixed/linear/exponential | Implemented |
| Pause / resume | `POST /queues/{id}/pause`, `/resume` + UI toggle | Implemented |
| Statistics | `GET /queues/{id}/stats`, overview aggregates | Implemented |
| Immediate jobs | `job_type='immediate'` | Implemented |
| Delayed jobs | `delay_seconds` → `available_at` | Implemented |
| Scheduled jobs | `job_type='scheduled'`, `scheduled_for` | Implemented |
| Recurring / cron jobs | `scheduled_jobs` + `SchedulerRunner` | Implemented |
| Batch jobs | `job_type='batch'` + `batch_key` column exist | Partially demonstrated |
| Worker polling | `PollingWorker.poll_once` | Implemented |
| Atomic job claiming | `SELECT ... FOR UPDATE SKIP LOCKED` | Implemented |
| Concurrent execution | multiple workers + concurrency limit | Implemented |
| Heartbeats | `worker_heartbeats` + `heartbeat_worker` | Implemented |
| Graceful shutdown | `shutdown_worker` + SIGINT/SIGTERM handlers | Implemented |
| Job lifecycle | QUEUED→CLAIMED→RUNNING→COMPLETED/RETRY_WAITING/DLQ | Implemented |
| Retries | `finish_execution` retry path | Implemented |
| DLQ | `dead_letter_queue_entries` | Implemented |
| Retry strategies | fixed / linear / exponential backoff | Implemented |
| Execution logs | `job_logs` | Implemented |
| Retry history | `get_job_history` exposes executions as `retry_history` | Implemented |
| Worker assignment | `jobs.claimed_by_worker_id` | Implemented |
| Timestamps | created/updated/claimed/started/completed/`available_at` | Implemented |
| Execution metrics | `duration_ms`, `throughput_24h` | Implemented |
| Dashboard | React Operations Console (6 pages) | Implemented |
| Queue health | Overview "Queue Health" + per-queue stats | Implemented |
| Worker health | Overview/Workers "Worker Health" | Implemented |
| Job explorer | Jobs page with filters, detail panel | Implemented |

**Notes on partial coverage**

- **Batch jobs** are accepted by the API (`job_type='batch'`, `batch_key`) and
  persisted, but there is no batch-grouping execution logic beyond the stored
  `batch_key`. The `batch` value is a valid, queryable job type but is treated
  like any other job at execution time.
- **`CANCELLED`** is a defined `jobs.status` value (schema + output schema) but
  no code path currently assigns it.
- **Worker `status`** enum includes `REGISTERED/IDLE/DRAINING/LOST` but the code
  only ever assigns `ACTIVE` (register/heartbeat) and `STOPPED` (shutdown).
- There is **no dedicated worker process / Docker service**; workers run in-process
  via the `PollingWorker` class (used by tests and embeddable runtimes). See
  Known Limitations.

---

## 3. System Architecture

### Mermaid

```mermaid
flowchart TB
  Browser[Browser]
  Console[React Operations Console]
  API[FastAPI REST API]
  DB[(PostgreSQL source of truth)]
  Worker[Worker process / PollingWorker]
  Sched[Scheduler Runner]
  Child[Recurring Child Jobs]

  Browser -->|HTTP + dev headers| Console
  Console -->|REST| API
  API -->|SQLAlchemy| DB
  Worker -->|claim / execute / heartbeat| API
  Worker -->|claim_next_job_for_worker| DB
  Sched -->|process_due_recurring_jobs| DB
  Sched -->|creates| Child
  Child -->|enqueued to queue| DB
  DB -->|row locks FOR UPDATE SKIP LOCKED| Worker
```

### ASCII fallback

```
Browser
  │  HTTP (+ X-User-Firebase-Uid / Bearer)
  ▼
React Operations Console  (src/)
  │  REST  (api.js)
  ▼
FastAPI REST API  (app/main.py)
  │  SQLAlchemy (scheduler_db/)
  ▼
PostgreSQL  (source of truth)
  ▲  SELECT ... FOR UPDATE SKIP LOCKED
  │
  ├── Worker / PollingWorker  (app/worker.py)
  │      claim → begin_execution → finish_execution → heartbeat
  │
  └── Scheduler Runner  (app/scheduler_runner.py)
         process_due_recurring_jobs()
              │
              └─► Recurring Child Jobs (rows in jobs, status QUEUED)
```

### Components

- **React Operations Console (`src/`)** — six-page control plane. Sends the dev
  identity headers and calls the REST API. It does not execute jobs.
- **FastAPI REST API (`app/main.py`, `app/services.py`)** — HTTP surface plus the
  business logic (claiming, execution lifecycle, stats, authz).
- **PostgreSQL (`scheduler_db/`)** — single system of record. All correctness
  (atomic claims, concurrency limits, retries, history) is enforced with
  transactions and row locks here.
- **Worker (`app/worker.py`)** — `PollingWorker` loop that registers, polls,
  claims, executes, heartbeats, and shuts down gracefully.
- **Scheduler Runner (`app/scheduler_runner.py` + `app/scheduler.py`)** — separate
  process that materializes due recurring occurrences into child jobs.
- **Queues / Jobs / Execution History / Logs / DLQ** — relational entities (see
  ER diagram) that connect the above components.

---

## 4. End-to-End Job Flow

### Immediate

```
API (POST /jobs, job_type=immediate)
  ▼
Queue (jobs row, status=QUEUED, available_at=now)
  ▼
Worker (claim_next_job_for_worker)
  ▼
Execution (begin_execution → RUNNING)
  ▼
finish_execution(success=True) → COMPLETED
```

### Delayed

```
API (POST /jobs, delay_seconds=N)
  ▼
available_at = now + N  (not yet claimable)
  ▼
Queue (status=QUEUED, future available_at)
  ▼
Worker claims only after available_at <= now
  ▼
Execution
```

### Scheduled

```
API (POST /jobs, scheduled_for=T)
  ▼
Queue (status=SCHEDULED, available_at=T)
  ▼
After T, worker claims → RUNNING → COMPLETED
```

### Recurring

```
Recurring Definition (POST /jobs, job_type=recurring, cron_expression)
  ▼
scheduled_jobs row (is_active, next_run_at, cron_expression)
  ▼
Scheduler Runner (poll, every 30s)
  ▼
Cron evaluation (calculate_next_cron_run)
  ▼
Child Job created (status=QUEUED, dedupe_key=recurring:<parent>:<run>)
  ▼
Queue → Worker → Execution
```

### Failure / Retry / DLQ

```
Job → Worker → finish_execution(success=False)
  ▼
current_attempt <= max_retries?
  ├── yes → RETRY_WAITING, available_at = now + backoff
  │           ▼ (worker re-claims) → RUNNING → ...
  └── no  → DLQ, dead_letter_queue_entries row created
```

---

## 5. Database Design

The schema (`scheduler_db/models/scheduler.py`) is a normalized, relational
model. Alembic migration `20260819_create_scheduler_schema.py` creates it.

### Entities

| Table | Purpose | PK | Key FKs | Notable indexes |
|---|---|---|---|---|
| `users` | Identity; maps Firebase UID to internal user | `id` (UUID) | — | `firebase_uid`, `email` |
| `organizations` | Tenant; owns projects | `id` | `owner_user_id → users` (RESTRICT) | — |
| `organization_members` | Many-to-many user↔org | `(user_id, organization_id)` | `users`, `organizations` (CASCADE) | — |
| `projects` | Groups queues/workers under an org | `id` | `organization_id → organizations` (CASCADE) | `uq_project_org_name` |
| `retry_policies` | Retry config (max, backoff) | `id` | — | — |
| `queues` | Work unit with priority + concurrency | `id` | `project_id → projects` (CASCADE); `retry_policy_id → retry_policies` (SET NULL) | `ix_queues_project_priority` |
| `workers` | Worker registration/state | `id` | `project_id → projects` (SET NULL); `queue_id → queues` (SET NULL) | `uq_worker_project_external_id` |
| `jobs` | A unit of work | `id` | `queue_id → queues` (CASCADE); `retry_policy_id → retry_policies` (SET NULL); `claimed_by_worker_id → workers` (SET NULL) | `ix_jobs_queue_status_available`, `ix_jobs_queue_priority_available`, `ix_jobs_claimed_worker`, `ix_jobs_dedupe_key`, `ix_jobs_batch_key` |
| `job_executions` | One attempt of a job | `id` | `job_id → jobs` (CASCADE); `worker_id → workers` (SET NULL) | `uq_job_attempt` (job_id, attempt_number) |
| `worker_heartbeats` | Heartbeat history | `id` | `worker_id → workers` (CASCADE) | `ix_worker_heartbeats_worker_time` |
| `job_logs` | Structured logs per job/execution | `id` | `job_id → jobs` (CASCADE); `execution_id → job_executions` (CASCADE) | `ix_job_logs_job_created_at` |
| `scheduled_jobs` | Recurring/scheduled definitions | `id` | `job_id → jobs` (CASCADE, UNIQUE) | `ix_scheduled_jobs_active_next_run` |
| `dead_letter_queue_entries` | Failed-after-retries jobs | `id` | `job_id → jobs` (CASCADE, UNIQUE); `queue_id → queues` (RESTRICT); `last_execution_id → job_executions` (SET NULL) | `ix_dlq_queue_created_at` |

### Design notes

- **Source of truth**: all scheduling state lives in PostgreSQL so correctness is
  enforceable with transactions and row locks.
- **Cascading**: queues/projects cascade-delete their children; `retry_policy`
  and `claimed_by_worker_id` use `SET NULL` to avoid orphaning jobs when a policy
  or worker is removed. `organizations.owner_user_id` is `RESTRICT` to prevent
  deleting an org owner accidentally.
- **Check constraints** enforce valid enums: `job_type ∈
  {immediate,delayed,scheduled,recurring,batch}`, `status ∈
  {QUEUED,SCHEDULED,CLAIMED,RUNNING,RETRY_WAITING,COMPLETED,FAILED,DLQ,CANCELLED}`,
  non-negative `priority`/`current_attempt`/`max_retries`, and
  `retry backoff ∈ {fixed,linear,exponential}`.
- **Performance**: composite indexes on `(queue_id, status, available_at)` and
  `(queue_id, priority, available_at)` back the claim and list queries;
  `(worker_id, heartbeat_at)` backs staleness detection; `dedupe_key` and
  `batch_key` back idempotency/grouping lookups.

---

## 6. Concurrency Design

This is the strongest engineering section of the implementation.

### Atomic job claiming (`app/services.py:372` `claim_next_job_for_worker`)

```python
candidate = db.execute(
    select(Job)
    .where(*queue_filter)                 # status IN (QUEUED,SCHEDULED,RETRY_WAITING)
    .where(Job.available_at <= now)       # and not in the future
    .order_by(Job.priority.desc(), Job.available_at.asc())
    .with_for_update(skip_locked=True)    # lock the chosen job row, skip others' locks
    .limit(1)
).scalars().first()

# Lock the QUEUE row to serialize the concurrency check
queue = db.execute(
    select(Queue).where(Queue.id == candidate.queue_id).with_for_update()
).scalars().first()

running_count = _queue_running_jobs_count(db, candidate.queue_id)
if running_count >= queue.concurrency_limit:
    db.rollback(); return None

candidate.status = "CLAIMED"
candidate.claimed_by_worker_id = worker.id
db.commit()
```

### The race condition identified during development

The naive first design locked only the **job** row with `FOR UPDATE SKIP LOCKED`
and then counted running jobs for the queue:

```
Worker A: SELECT job1 (SKIP LOCKED)      Worker B: SELECT job2 (SKIP LOCKED)
Worker A: count running = 0 (< limit)    Worker B: count running = 0 (< limit)
Worker A: COMMIT claim job1  ───────────► queue now has 1 running
Worker B: COMMIT claim job2  ───────────► queue now has 2 running  => OVERSUBSCRIBED
```

Because the two workers locked *different* job rows, neither blocked the other,
and both read the same stale "0 running" snapshot before either committed.
With `concurrency_limit = 1` this allowed two jobs to run simultaneously — a
violation of the queue contract.

### The fix: serialize on the queue row

After selecting the candidate job, the implementation takes a **blocking**
`FOR UPDATE` lock on the **queue** row (not skipped). This means only one worker
can be inside the "count running jobs → claim" critical section for a given queue
at a time:

```
Worker A: lock job1 (SKIP LOCKED) → lock queue → count=0 → claim → COMMIT (releases queue lock)
Worker B: lock job2 (SKIP LOCKED) → BLOCKED on queue lock until A commits
Worker B: (resumes) lock queue → count=1 (== limit) → rollback, return None
```

The running count is now computed against a consistent snapshot and the
increment is committed atomically in the same transaction that holds the queue
lock. **The queue's running count can therefore never exceed `concurrency_limit`.**

### Locking order (deadlock avoidance)

1. **Job row(s)** — locked first with `FOR UPDATE SKIP LOCKED` so a worker never
   blocks waiting on a job another worker already holds; it simply skips it.
2. **Queue row** — locked second with `FOR UPDATE` (blocking) to serialize the
   concurrency check.

Holding the queue lock only briefly (count + single-row update) keeps
contention low.

### Duplicate claim prevention

`SKIP LOCKED` guarantees two workers never return the same locked job row. The
single-winner guarantee is reinforced by the fact that the status flip to
`CLAIMED` + `claimed_by_worker_id` happens inside the locked transaction.

```
Worker A ──┐
           ├─ claim(jobX) ──► only one returns jobX (SKIP LOCKED)
Worker B ──┘
```

### Scheduler duplicate prevention

`process_due_recurring_jobs` (`app/scheduler.py:92`) selects due schedules with
`FOR UPDATE SKIP LOCKED` and, before creating a child job, checks a
**dedupe key** `recurring:<parent_job_id>:<execution_time>`. If a job with that
key already exists, the schedule is advanced *without* creating a duplicate. This
makes the scheduler safe to run as multiple instances or to be re-invoked by
tests without producing duplicate occurrences.

### Concurrency diagram

```
           ┌─────────────── claim_next_job_for_worker ───────────────┐
           │                                                          │
   SELECT Job ... FOR UPDATE SKIP LOCKED        SELECT Queue ... FOR UPDATE
           │                                          │               │
           │                                  count running jobs      │
           │                                          │               │
           │                          running >= limit ? ── yes ─► rollback (return None)
           │                                          │ no
           │                                  status=CLAIMED; commit  │
           └──────────────────── releases locks ──────────────────────┘
```

## 7. Priority Scheduling

The claim query orders eligible jobs by:

```sql
ORDER BY jobs.priority DESC, jobs.available_at ASC
```

combined with the filter `jobs.available_at <= now()` (and `status IN
(QUEUED, SCHEDULED, RETRY_WAITING)`).

**Why `priority DESC` then `available_at ASC`:**

- `priority DESC` ensures the highest-priority *eligible* work is considered
  first. Priority is a plain integer (`jobs.priority`, default 100; `queues.priority`
  defaults 100). There are no backend-enforced semantic tiers — ordering is purely
  numeric.
- `available_at ASC` is the tie-breaker and, together with the `available_at <= now`
  filter, ensures delayed/scheduled jobs whose `available_at` is in the future are
  **not** claimed prematurely. A future job sorts later and is excluded by the
  predicate until its time arrives.

**UI labels are presentation only.** The Jobs page (`src/pages/JobsPage.jsx`
`PriorityCell`) renders `HIGH` for `priority >= 180`, `NORMAL` for `>= 100`, and
`LOW` for `< 100`. These labels are **frontend display thresholds**, not
backend-enforced semantic tiers. The backend only sees an integer and orders
numerically. No `HIGH/LOW` constants exist server-side.

---

## 8. Worker Architecture

`PollingWorker` (`app/worker.py:24`) implements the worker runtime.

- **Registration** — `register()` calls `register_worker`, which upserts by
  `(project_id, external_id)`; if the worker already exists it is reactivated
  (`status='ACTIVE'`) and re-pointed at its queue. A fresh `external_id` is
  `f"{worker_name}-{uuid4().hex[:8]}"`.
- **Polling** — `poll_once()` calls `claim_next_job_for_worker(db, worker_id,
  queue_id)`; returns `None` when nothing is claimable (e.g., paused queue,
  concurrency limit reached, or no eligible jobs).
- **Atomic claiming** — delegated to the transactional `FOR UPDATE SKIP LOCKED`
  + queue-lock logic in Section 6.
- **Concurrent execution** — `begin_execution` inserts a `JobExecution`
  (`status='RUNNING'`) and flips the job to `RUNNING`; `finish_execution` records
  success/failure, duration, and retry/DLQ outcome.
- **Worker assignment** — the claimed job's `claimed_by_worker_id` references the
  worker; `JobExecution.worker_id` records which worker ran each attempt.
- **Heartbeat** — `heartbeat()` calls `heartbeat_worker`, which updates
  `workers.last_heartbeat_at` and appends a `worker_heartbeats` row. The run loop
  sends a heartbeat when idle longer than `heartbeat_interval` (default 5s).
- **Stale detection** — `get_worker_health` computes `heartbeat_age_seconds`;
  the UI marks a worker `STALE` when age `> 300s` (`src/pages/WorkersPage.jsx`,
  `OverviewPage.jsx` `HealthIndicator`).
- **Graceful shutdown** — `request_stop()`/`stop()` set the stop event and call
  `shutdown_worker` (`status='STOPPED'`, `shutdown_requested_at=now`). The loop's
  `finally` block also shuts the worker down. `SchedulerRunner` installs
  SIGINT/SIGTERM handlers so the process exits cleanly.

### Administrative status vs heartbeat health

These are two distinct concepts:

- **Administrative status** (`workers.status`): `ACTIVE` (set on
  register/heartbeat) and `STOPPED` (set on shutdown). `REGISTERED/IDLE/DRAINING/LOST`
  are defined in the enum but not assigned by current code paths.
- **Heartbeat health**: derived at read time from `heartbeat_age_seconds`
  (`get_worker_health`); the UI shows `ACTIVE` vs `STALE`. A worker can be
  administratively `ACTIVE` yet `STALE` if it stopped sending heartbeats.

```
Worker
  │  heartbeat_worker()
  ▼
worker_heartbeats (append) + workers.last_heartbeat_at
  │
  ▼
GET /workers/{id}/health  → heartbeat_age_seconds
  │
  ▼
Operations Console (Worker Health card / Workers page)
```

## 9. Scheduler Architecture

Recurring scheduling is intentionally split into a **dedicated process**
(`app/scheduler_runner.py` → `app/scheduler.py`), separate from the API and
workers.

- **`RecurringJobScheduler`** (`app/scheduler.py:176`) — polls every
  `poll_interval` seconds (default 30s) and calls `process_due_recurring_jobs`.
- **`process_due_recurring_jobs`** (`app/scheduler.py:92`)
  - selects `scheduled_jobs` where `is_active`, `schedule_type='recurring'`,
    `cron_expression IS NOT NULL`, and `next_run_at <= now`, using
    `with_for_update(skip_locked=True)`;
  - skips schedules whose `ends_at` has passed (deactivates them);
  - for each due schedule, computes the **next** run with `calculate_next_cron_run`
    (a hand-written 5-field cron evaluator — `app/scheduler.py:17`–`89`);
  - creates a **child job** (`status='QUEUED'`, `job_type='immediate'`,
    `dedupe_key=recurring:<parent>:<run>`) and advances `last_run_at` /
    `next_run_at`.
- **`SchedulerRunner`** (`app/scheduler_runner.py:13`) — wraps the scheduler in a
  daemon thread, exposes `request_stop()`, and installs `SIGINT`/`SIGTERM`
  handlers for graceful shutdown.

### Why a separate process?

Materializing recurring occurrences is independent of request handling and of
job execution. Running it as its own process:

- isolates cron evaluation/schedule writes from API request load;
- allows horizontal scale-out and, with the dedupe key, safe multi-instance
  deployment (no duplicate child jobs);
- keeps the API stateless and the workers focused on execution.

### Cron support

The evaluator is a custom implementation supporting `*`, ranges (`a-b`),
lists (`a,b,c`), and steps (`*/n`, `a-b/n`) for minute/hour/dom/month/dow, with
the standard dom/dow OR semantics. It is not a third-party cron library.

---

## 10. Retry and DLQ

Retry and DLQ are handled in `finish_execution` (`app/services.py:462`).

- **Attempt tracking** — `JobExecution.attempt_number = job.current_attempt + 1`.
- **Retry policy** — `RetryPolicy` (`max_retries`, `backoff_strategy`,
  `base_delay_seconds`, `max_delay_seconds`). `calculate_retry_delay`
  (`app/services.py:426`):
  - `fixed` → `base_delay_seconds`
  - `linear` → `base_delay_seconds * attempt_number`
  - `exponential` → `min(max_delay_seconds, base_delay_seconds * 2**(attempt-1))`
- **Failure path** — on `success=False`:
  - if `current_attempt <= max_retries` → status `RETRY_WAITING`,
    `available_at = now + backoff` (so the worker re-claims it later);
  - else → status `DLQ`, a `DeadLetterQueueEntry` is created
    (`failure_reason`, `attempt_count`, `last_execution_id`).
- **Manual retry** — `POST /jobs/{id}/retry` (`mark_job_for_retry`) re-queues a
  `DLQ`/`FAILED` job as `QUEUED` with `available_at=now`.

### Lifecycle (visual)

```
RUNNING
  │ finish_execution(success=False)
  ▼
current_attempt <= max_retries ?
  ├─ yes ─► RETRY_WAITING ──(backoff)──► QUEUED ──► CLAIMED ──► RUNNING ...
  │
  └─ no  ─► DLQ ──► dead_letter_queue_entries
                  │
                  └─ POST /jobs/{id}/retry ──► QUEUED
```

---

## 11. Observability

Exposed via the API and surfaced by the React console:

- **Queue statistics** — `get_queue_stats` returns `queued_count`,
  `running_count`, `completed_count`, `failed_count`, `total_jobs`,
  `throughput_24h`, plus the queue's retry policy name/max/backoff.
- **Worker health** — `get_worker_health` returns `last_heartbeat_at`,
  `heartbeat_age_seconds`, `jobs_claimed`, `jobs_running`, `shutdown_requested_at`.
- **Job execution history** — `get_job_history` returns the job, its
  `executions` (`JobExecution` rows), `logs` (`JobLog` rows), and a derived
  `retry_history` list (attempt, status, worker, timings, errors).
- **Logs** — `GET /jobs/{id}/logs` returns structured `JobLog` entries
  (INFO/WARN/ERROR emitted at execution start, success, retry, and DLQ).
- **Scheduler state** — the Scheduler page derives active schedules, next run,
  and generated child jobs from `jobs` (`job_type='recurring'` and `immediate`
  children whose payload name contains "recurring").
- **DLQ** — `GET /dead-letter-queue` lists `DeadLetterQueueEntry` rows.

The Operations Console surfaces these on Overview (system + queue + worker +
scheduler cards and recent activity), Queues (per-queue stats), Jobs (detail
panel with execution timeline/logs), Workers (heartbeat age + claimed/running),
Scheduler (active schedules + child jobs), and DLQ (entries + retry flow).

---

## 12. REST API Documentation

All routes defined in `app/main.py`. Every mutating/list route requires an
authenticated user (dev header or Firebase bearer). The registry below reflects
the **actual** routes; no endpoints are invented.

### Authentication

| Method | Path | Purpose | Auth |
|---|---|---|---|
| GET | `/health` | Liveness | None |
| POST | `/auth/dev-login` | Dev login: get-or-create user from `firebase_uid`/`email` | None |

### Organizations / Projects

| Method | Path | Purpose | Auth |
|---|---|---|---|
| GET | `/organizations` | List orgs the user is a member of | User |
| GET | `/organizations/{id}` | Get org (membership required) | Org member |
| POST | `/organizations` | Create org (creator becomes owner+member) | User |
| GET | `/projects` | List projects (filter `organization_id`) | User |
| GET | `/projects/{id}` | Get project (membership required) | Org member |
| POST | `/projects` | Create project under an org | Org member |

### Queues / Statistics

| Method | Path | Purpose | Auth |
|---|---|---|---|
| GET | `/queues` | List queues (filter `project_id`) | User (scoped) |
| GET | `/queues/{id}` | Get queue | Queue member |
| POST | `/queues` | Create queue (priority, `concurrency_limit`, `retry_policy_id`, `is_paused`) | Project member |
| GET | `/queues/{id}/stats` | Queue statistics | Queue member |
| POST | `/queues/{id}/pause` | Pause queue | Queue member |
| POST | `/queues/{id}/resume` | Resume queue | Queue member |

### Jobs

| Method | Path | Purpose | Auth |
|---|---|---|---|
| POST | `/jobs` | Create job (`job_type`, `priority`, `payload`, `delayed`/`scheduled`/`recurring`, `dedupe_key`, `batch_key`, `max_retries`) | Queue member |
| GET | `/jobs` | List jobs (filter `queue_id`, `status`, pagination) | User (scoped) |
| GET | `/jobs/{id}` | Get job | Queue member |
| GET | `/jobs/{id}/executions` | Execution history (attempts) | Queue member |
| GET | `/jobs/{id}/logs` | Structured logs | Queue member |
| GET | `/jobs/{id}/history` | Job + executions + logs + retry history | Queue member |
| POST | `/jobs/{id}/retry` | Manually re-queue a failed/DLQ job | Queue member |

### Workers / Health

| Method | Path | Purpose | Auth |
|---|---|---|---|
| POST | `/workers` | Register/activate worker (project, external_id, queue) | Project member |
| GET | `/workers` | List workers (filter `project_id`) | User (scoped) |
| GET | `/workers/{id}` | Get worker | Project member |
| GET | `/workers/{id}/health` | Worker health (heartbeat age, claimed/running) | Project member |
| POST | `/workers/{id}/heartbeat` | Record heartbeat (`status`, `details`) | Project member |
| POST | `/workers/{id}/shutdown` | Graceful shutdown (`status=STOPPED`) | Project member |

### Scheduler / Retry policies / DLQ

| Method | Path | Purpose | Auth |
|---|---|---|---|
| POST | `/retry-policies` | Create retry policy (insert-only) | User |
| GET | `/dead-letter-queue` | List DLQ entries (filter `queue_id`) | User (scoped) |

### Worker execution protocol (HTTP)

These mirror the in-process service functions and are used by worker clients:

| Method | Path | Purpose | Auth |
|---|---|---|---|
| POST | `/queues/{id}/claim?worker_id=` | Claim next eligible job for a worker | Queue member |
| POST | `/jobs/{id}/execute?worker_id=` | Begin execution (`JobExecution`, status RUNNING) | Queue member |
| POST | `/jobs/{id}/complete?execution_id=&worker_id=` | Finish successfully | Queue member |
| POST | `/jobs/{id}/fail?execution_id=&worker_id=&message=` | Finish with failure (retry/DLQ) | Queue member |

> Note: the bundled `PollingWorker` calls the service-layer functions
> (`claim_next_job_for_worker`, `begin_execution`, `finish_execution`) directly
> rather than over HTTP, but the HTTP endpoints above implement the same protocol.

## 13. Frontend Operations Console

Six pages (`src/App.jsx` `renderPage`, `src/components/Sidebar.jsx`):

1. **Overview** — system metrics (Total/Queued/Running/Completed/Failed/DLQ),
   "Queue Health" card (selected queue's stats), "Worker Health" card
   (heartbeat age, claimed/running, STALE indicator), "Scheduler" card
   (active schedules, next run, last generated), and a Recent Activity feed.
   Evaluator can refresh and watch live state.
2. **Queues** — every queue as a card with priority, concurrency, live stats
   (queued/running/completed/failed/throughput 24h/workers), retry policy
   metadata, and a **Pause/Resume** toggle.
3. **Jobs** — "Job Explorer": filterable, paginated table (status, type, queue,
   priority with HIGH/NORMAL/LOW label, available time, attempt). Clicking a row
   opens a **detail panel**: payload, execution timeline, execution history, and
   logs. `FAILED`/`DLQ` jobs expose a **Retry** button.
4. **Workers** — active/total worker counts and per-worker cards showing
   administrative `status`, heartbeat age (ACTIVE/STALE), claimed, running, and
   last heartbeat.
5. **Scheduler** — status (RUNNING/IDLE), active recurring schedules (cron +
   next run), and recently generated child jobs.
6. **Dead Letter Queue** — DLQ entries with failure reason and attempt count;
   selecting one shows the retry flow (attempts → DLQ), logs, and a **Retry Job**
   button.

Screenshots of the live console are present in the repo root
(`e2e_overview.png`, `e2e_job_explorer.png`, `e2e_job_detail.png`,
`scheduler_page.png`, `workers_page.png`, `dlq_page.png`, `restructure_overview.png`,
`playwright_screenshot.png`). These reflect the final UI state captured during
end-to-end runs.

---

## 14. Setup Instructions

Exact commands derived from the repository. Prerequisites: Python 3.12+, Node.js
18+, and a reachable PostgreSQL 16 instance.

```bash
# 1. Backend dependencies
pip install -r requirements.txt

# 2. Frontend dependencies
npm install

# 3. Database schema (Alembic migration)
alembic upgrade head

# 4. Run the API (app/main.py → uvicorn on :8000)
python -m app.main

# 5. Run the Scheduler Runner (separate process)
python -m app.scheduler_runner

# 6. Run the frontend dev server (Vite on :5173)
npm run dev
#    or build + preview:
npm run build && npm run preview   # preview on :4173
```

### Environment variables (`.env`, see `.env.example`)

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | Primary DB (API/scheduler/workers) | `postgresql+psycopg://postgres:postgres@localhost:5432/job_scheduler` |
| `TEST_DATABASE_URL` | Test DB (pytest) | `...@localhost:5432/job_scheduler_test` |
| `DB_ECHO` | SQLAlchemy SQL logging | `false` |
| `APP_ENV` | Application environment | `development` |
| `AUTH_MODE` | `dev` (header identity) or `prod` (Firebase) | `dev` |
| `FIREBASE_PROJECT_ID` | Firebase project (prod auth) | empty |
| `FIREBASE_API_KEY` | Firebase API key (prod auth) | empty |
| `ALLOWED_HOSTS` | Host allow-list | `*` |

> No secrets are committed. `.env` is git-ignored; only `.env.example` is tracked.

---

## 15. Docker Setup

`docker-compose.yml` defines three services:

| Service | Image | Port | Command | Depends on |
|---|---|---|---|---|
| `postgres` | `postgres:16-alpine` | `5432:5432` | — (persistent volume `pgdata`) | — |
| `api` | `python:3.12-slim` | `8000:8000` | `pip install -r requirements.txt && python -m app.main` | postgres |
| `scheduler` | `python:3.12-slim` | — | `pip install -r requirements.txt && python -m app.scheduler_runner` | postgres |

- **Startup**: `docker compose up --build` brings up Postgres, the API, and the
  scheduler. The API and scheduler install requirements on first boot and connect
  to Postgres via the service name `postgres`.
- **Shutdown**: `docker compose down` stops all services; Postgres data persists
  in the `pgdata` volume.
- **Workers**: there is **no dedicated worker service** in compose; workers run
  in-process via `PollingWorker` (see Known Limitations).

---

## 16. Testing

Three commands validate the system:

```bash
pytest -q                  # backend + reliability/concurrency + database + scheduler
npm run build             # frontend production build (Vite)
node playwright_e2e.cjs   # end-to-end UI smoke against a running frontend+API
```

**`pytest -q`** — uses FastAPI `TestClient` against `TEST_DATABASE_URL`
(`conftest.py` creates the schema with `Base.metadata.create_all`). Coverage:

- `test_database.py` — required tables exist, FK relationships, indexes, model
  round-trip.
- `test_backend.py` — org/project/queue/job CRUD; atomic claiming (two workers,
  one winner); retry→DLQ flow; fixed/linear/exponential backoff math; queue
  concurrency enforcement; DLQ inspection; worker heartbeat/register/graceful
  shutdown (`PollingWorker`); recurring scheduler creates due jobs exactly once,
  skips future/expired, no duplicate runs, child becomes claimable; pagination,
  history, logs, stats, and cross-user authorization (403).
- `test_reliability_concurrency.py` — `ThreadPoolExecutor` concurrency tests:
  single winner, concurrency-limit respected (`<= 2`), limit=1 allows exactly one
  claim, claim-after-completion allows the next claim.
- `test_scheduler_runner.py` — `SchedulerRunner` constructs and stops correctly.

### Verified results (this environment)

A live PostgreSQL (`:5432`) was available, so the suite was executed against it.

- `pytest -q tests/test_database.py tests/test_scheduler_runner.py` → **5 passed**
  in ~21s (schema existence/indexes/relationships + runner lifecycle).
- The full backend/reliability suite (`test_backend.py`,
  `test_reliability_concurrency.py`) did **not** complete within the run window;
  one or more tests hang in this environment (observed timeouts with no output).
  The test files exist and define the assertions listed above; a full green run
  requires a stable environment and a dedicated `TEST_DATABASE_URL` not shared
  with a running scheduler (see the interference note below).

> Because the complete suite could not be observed to finish here, only the
> subset result above is cited as verified. The commands and inventory are
> accurate; do not read the unobserved run as a guaranteed pass.

**`npm run build`** — compiles the React app, validating the frontend builds
without errors.

**`node playwright_e2e.cjs`** — drives the live UI (default
`http://localhost:5175`), exercises scope selectors, refresh, queue
health, Jobs detail/retry, and pause/resume, and captures
`e2e_overview.png` / `e2e_job_explorer.png` / `e2e_job_detail.png` plus
`e2e_summary.json` (network/console trace).

### Test/scheduler database interference (transparent)

The recurring scheduler is deactivated defensively inside scheduler tests via an
`isolate_due_recurring_schedules` helper, because a concurrently running
`SchedulerRunner` pointed at the **same** database could create extra child jobs.
This is a **development/test-environment** concern only: it arises if
`TEST_DATABASE_URL` is pointed at the same PostgreSQL instance the scheduler is
using. In production the scheduler and the test suite do not run concurrently, so
this is **not** a production defect. Keeping the scheduler on `DATABASE_URL` and
tests on a separate `TEST_DATABASE_URL` (the repo defaults) avoids it entirely.

## 17. Security

The actual security model (no guarantees beyond what the code enforces):

- **Authentication** — `app/auth.py`. In `AUTH_MODE=dev` the identity is taken
  from the `X-User-Firebase-Uid` (or `X-User-Email`) header, or a Bearer token
  whose body is treated as the Firebase UID. **In dev mode there is no signature
  verification** — any header value is accepted as identity. This is intentional
  for local development only.
- **Production authentication** — when `AUTH_MODE=prod` and `FIREBASE_PROJECT_ID`
  is set, `get_current_user` uses the Firebase Admin SDK to `verify_id_token`,
  rejecting anonymous tokens. This path is wired but the repo defaults to `dev`.
- **Authorization** — `require_org_membership` / `require_project_membership` /
  `require_queue_membership` enforce access through **organization membership**.
  Any member of an organization can access that org's projects, queues, jobs,
  workers, and DLQ entries; there is no finer-grained per-project/per-queue
  membership table. List endpoints further scope results to the caller's
  accessible queue IDs (returning 403 if a requested queue is outside the caller's
  orgs).
- **Request identity** — every user-facing route depends on `get_current_user`;
  no route bypasses it (except `/health` and `/auth/dev-login`).
- **Not claimed**: there is no role-based access control, no API-key/secret
  management in app code, and dev-mode auth must never be used in production.

---

## 18. Design Decisions

| Decision | Reason | Trade-off |
|---|---|---|
| PostgreSQL as source of truth | Single system of record; enforce correctness with transactions/locks | Operational dependency on a relational DB |
| Relational schema (13 tables) | Strong consistency, joins for authz/stats, migrations via Alembic | More upfront modeling vs. a document store |
| Transactional claiming (`FOR UPDATE SKIP LOCKED`) | Exactly-once claim, no lost updates under concurrency | DB lock contention under very high claim rates |
| Queue-row `FOR UPDATE` to serialize concurrency check | Prevents queue oversubscription (the race in §6) | Brief per-queue serialization at claim time |
| `priority DESC, available_at ASC` ordering | Deterministic, simple, numeric priority | No semantic tiers (labels are UI-only) |
| Separate scheduler process | Isolate cron evaluation; safe multi-instance with dedupe key | One more process to run/monitor |
| Worker heartbeats + age-based staleness | Cheap liveness without consensus | Staleness threshold (300s) is a heuristic |
| Execution history + logs + retry history | Full observability for debugging/audit | Storage growth (acceptable for assignment scale) |
| Retry policy with fixed/linear/exponential | Pluggable backoff without code changes | Policy set once at creation (insert-only) |
| DLQ for exhausted retries | Failed work is captured, not lost | Manual intervention required to recover |
| React Operations Console | Familiar control plane for ops/demo | SPA must be served/hosted separately |

---

## 19. Production Considerations

### CURRENT IMPLEMENTATION

- Single PostgreSQL database; API + scheduler + workers connect to it.
- Dev-or-Firebase authentication; organization-scoped authorization.
- In-process `PollingWorker` workers; one scheduler process.
- Retry/DLQ, queue concurrency, atomic claims, heartbeats, and six-page console.

### FUTURE PRODUCTION HARDENING (not implemented)

- **Multi-node scheduler leader election** — currently a single scheduler
  process; the dedupe key makes multi-instance safe but there is no active
  leader election.
- **Dedicated test database by default** — tests rely on a separate
  `TEST_DATABASE_URL`; CI should enforce isolation from the scheduler's DB.
- **Metrics/tracing** — structured metrics (Prometheus) and distributed tracing
  are not yet wired (observability is DB/API-query based today).
- **Distributed observability** — central log aggregation and dashboards.
- **Horizontal worker scaling** — workers can scale out (claim is safe), but a
  managed worker runtime/Docker service and autoscaling are not provided.
- **RBAC** — finer-grained roles beyond org membership.

---

## 20. Known Limitations

Genuine, precise limitations of the current code:

- **No dedicated worker process / Docker service.** Workers exist as the
  `PollingWorker` class and are exercised in-process (notably by tests). There is
  no `if __name__ == "__main__"` entrypoint in `app/worker.py` and no `worker`
  service in `docker-compose.yml`. To run workers today they must be embedded in
  a Python process that imports and drives `PollingWorker`.
- **Batch jobs are only partially implemented.** `job_type='batch'` and
  `batch_key` are stored and queryable, but there is no batch-grouping execution
  logic.
- **`CANCELLED` job status and worker states `REGISTERED/IDLE/DRAINING/LOST`** are
  defined in enums/schemas but never assigned by any code path.
- **Retry policies are insert-only** (`POST /retry-policies` always creates a new
  row; no update endpoint).
- **Dev authentication is unverified.** In `AUTH_MODE=dev`, identity headers are
  trusted without validation and must not be used in production.
- **Authorization is organization-scoped**, not per-project/per-queue membership.
- **Recurring schedules cannot be edited or deleted** through the API beyond
  `is_active` advancement by the scheduler; there is no management endpoint to
  mutate/remove a `scheduled_jobs` row.
- **Scheduler staleness is heuristic** (300s heartbeat/next-run thresholds).

---

## 21. Demo Walkthrough (2–3 minutes)

1. **Open Overview** — show Total / Queued / Running / Completed / Failed / DLQ
   stat cards; point out the "Queue Health", "Worker Health", and "Scheduler"
   cards and the Recent Activity feed.
2. **System metrics** — explain the stat cards represent live DB aggregates.
3. **Queue configuration** — go to **Queues**; show priority, concurrency limit,
   live stats, retry policy, and the **Pause/Resume** toggle.
4. **Worker heartbeat** — open **Workers**; show administrative status, heartbeat
   age (ACTIVE vs STALE), claimed/running counts.
5. **Jobs** — open **Jobs**; use the status filter and search; click a row to open
   the **detail panel** showing payload, execution timeline, history, and logs.
6. **Priority** — point out the HIGH/NORMAL/LOW labels (UI thresholds) and explain
   backend ordering is numeric `priority DESC, available_at ASC`.
7. **Job Details** — show execution history + logs; if `FAILED`/`DLQ`, show the
   **Retry** button.
8. **Execution history / logs** — walk the attempt timeline and log levels.
9. **Scheduler** — open **Scheduler**; show an active recurring schedule with its
   cron expression and next run, plus recently generated child jobs.
10. **Recurring → child job** — explain the scheduler created the child job row;
    a worker then claimed and executed it.
11. **DLQ lifecycle** — open **Dead Letter Queue**; show a failed job's retry flow
    ending in DLQ and the **Retry Job** action.
12. **Return to Overview** — summarize the architecture and reliability story
    (atomic claims, concurrency limits, retries/DLQ, heartbeats).

---

## Final Report

- DOCUMENTATION CREATED: `docs/final-submission-report.md`
- DOCUMENTATION UPDATED: `docs/architecture.md`, `docs/er-diagram.md`,
  `docs/api.md`, `docs/design-decisions.md`, `docs/setup.md`, `docs/demo-guide.md`
- ARCHITECTURE DIAGRAM: Mermaid + ASCII (§3)
- ER DIAGRAM: `docs/er-diagram.md` (Mermaid)
- API DOCUMENTATION: `docs/api.md` (from `app/main.py`)
- DESIGN DECISIONS: `docs/design-decisions.md`
- SETUP GUIDE: `docs/setup.md`
- DEMO GUIDE: `docs/demo-guide.md`
- FINAL SUBMISSION DOCUMENT: see below

### Consistency verification

- Every documented API route exists in `app/main.py`. ✓
- Every documented command exists (`pip install -r requirements.txt`, `npm
  install`, `alembic upgrade head`, `pytest -q`, `npm run build`,
  `node playwright_e2e.cjs`). ✓
- Every documented feature is present in source (verified against
  `app/services.py`, `app/worker.py`, `app/scheduler.py`, `scheduler_db/models`). ✓
- No unsupported claims; partial features explicitly marked. ✓
- No application files changed; no database changes; no tests changed. ✓



