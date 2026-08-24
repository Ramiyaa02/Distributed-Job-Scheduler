# Architecture

Technical architecture of the Distributed Job Scheduler (source of truth:
`app/`, `scheduler_db/`, `src/`).

## Component Architecture

```
┌──────────────────────────────────────────────────────────────┐
│ Browser                                                        │
│   └─ React Operations Console (src/)  ── REST ──┐              │
└──────────────────────────────────────────────────┼───────────┘
                                                     │
                                          ┌──────────▼──────────┐
                                          │  FastAPI API         │
                                          │  app/main.py         │
                                          │  app/services.py     │
                                          │  app/auth.py         │
                                          └──────────┬──────────┘
                                                     │ SQLAlchemy
                                          ┌──────────▼──────────┐
                                          │  PostgreSQL          │
                                          │  (source of truth)   │
                                          └──────────┬──────────┘
                claim_next_job_for_worker │           │ SELECT ... FOR UPDATE
                begin/finish_execution     │           │ SKIP LOCKED
                                          ▼           ▼
                                  ┌──────────────────────────┐
                                  │ Worker (PollingWorker)   │
                                  │ app/worker.py            │
                                  └──────────────────────────┘
                                          ┌──────────────────────────┐
                                          │ Scheduler Runner         │
                                          │ app/scheduler_runner.py  │
                                          │ app/scheduler.py         │
                                          │ → creates child jobs     │
                                          └──────────────────────────┘
```

- **Frontend** (`src/`): React + Vite SPA, six pages, talks to the API over REST
  with dev-identity headers. No job execution happens here.
- **API** (`app/main.py` + `app/services.py`): HTTP routes and all business logic
  (claiming, execution lifecycle, stats, authz, retry/DLQ).
- **Database** (`scheduler_db/`): SQLAlchemy models + engine. Single system of
  record; all invariants enforced via transactions and row locks.
- **Worker** (`app/worker.py`): `PollingWorker` registers, polls, claims, executes,
  heartbeats, and shuts down. Runs in-process today.
- **Scheduler** (`app/scheduler_runner.py` + `app/scheduler.py`): separate process
  that materializes due recurring occurrences into child jobs.

## Deployment Architecture

- **Processes**: API (`python -m app.main`), Scheduler (`python -m
  app.scheduler_runner`), and Worker(s) (`PollingWorker`). The API and Scheduler
  are also provided as Docker services (`docker-compose.yml`); the worker is not a
  standalone service (see limitations).
- **Database**: PostgreSQL 16 (or Neon-compatible). One primary DB for runtime; a
  separate `TEST_DATABASE_URL` for pytest.
- **Ports**: API `8000`, Vite dev `5173`/preview `4173`, Postgres `5432`. CORS
  allows `localhost` origins.

## Request Flow (read/control)

```
Browser → Console (api.js) → GET /jobs,/queues,/workers,/dead-letter-queue,
         /queues/{id}/stats, /workers/{id}/health, /jobs/{id}/history
       → FastAPI → get_current_user → membership checks → service query → JSON
```

## Job Lifecycle

```
QUEUED → CLAIMED → RUNNING → COMPLETED
                 ↘ RETRY_WAITING → (backoff) → QUEUED
                              ↘ DLQ  (retries exhausted)
SCHEDULED (future available_at) → becomes QUEUED at available_at
```

State transitions are performed in `app/services.py`:
- `claim_next_job_for_worker` → `CLAIMED`
- `begin_execution` → `RUNNING`
- `finish_execution(success=True)` → `COMPLETED`
- `finish_execution(success=False)`: `current_attempt <= max_retries` →
  `RETRY_WAITING`; else → `DLQ`
- `mark_job_for_retry` → `QUEUED`

## Worker Lifecycle

```
register_worker (status=ACTIVE)
   → poll_once: claim_next_job_for_worker
       → begin_execution (RUNNING)
       → callback / default success
       → finish_execution
   → heartbeat when idle past heartbeat_interval
   → request_stop / stop → shutdown_worker (status=STOPPED)
```

`PollingWorker` (`app/worker.py:24`) owns this loop. Claiming and execution are
transactional and use the queue-lock concurrency guard (see Concurrency Model).

## Scheduler Lifecycle

```
SchedulerRunner.run (daemon thread, SIGINT/SIGTERM handlers)
   → every poll_interval (30s): RecurringJobScheduler.poll_once
       → process_due_recurring_jobs
           - SELECT scheduled_jobs WHERE is_active AND recurring AND
             next_run_at <= now  (FOR UPDATE SKIP LOCKED)
           - for each: compute next run (cron), create child job with
             dedupe_key, advance last_run_at/next_run_at
```

Recurring definitions are created via `POST /jobs` with `job_type='recurring'` and
a `cron_expression` in the payload; the scheduler only *generates* child jobs and
never executes them.

## Concurrency Model

- **Atomic claim**: `SELECT ... FOR UPDATE SKIP LOCKED` on the candidate job row
  (`app/services.py:385`).
- **Queue serialization**: after selecting the candidate, a blocking
  `FOR UPDATE` lock on the **queue** row serializes the running-count check and
  claim (`app/services.py:397`), preventing queue oversubscription.
- **Duplicate claim prevention**: `SKIP LOCKED` ensures distinct workers never
  return the same job row.
- **Concurrency limit**: `_queue_running_jobs_count` vs
  `queues.concurrency_limit`; if exceeded the transaction rolls back and returns
  `None`.
- **Scheduler dedupe**: `dedupe_key = recurring:<parent>:<run>` prevents duplicate
  child jobs across instances/re-invocations.

See `docs/final-submission-report.md` §6 for the race-condition analysis.

## Failure Handling

- **Job failure** → retry with backoff or DLQ (§10 of the report).
- **Worker crash** → job remains `CLAIMED`/`RUNNING`; no automatic reclamation is
  implemented (known limitation), but a new worker can re-claim only after the row
  is released. Heartbeats let operators detect `STALE` workers.
- **Scheduler failure** → child-job generation is idempotent via dedupe key; the
  process can be restarted safely.
- **API/DB errors** → `RequestValidationError` (422) and `HTTPException` handlers
  return structured JSON; request logging middleware records method/path/status.
