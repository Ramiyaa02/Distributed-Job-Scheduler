# API Documentation

Generated from the actual FastAPI routes in `app/main.py` and Pydantic schemas in
`app/schemas.py`. Every endpoint below exists in the code; none are invented.

Base URL (local): `http://localhost:8000`

## Conventions

- **Auth**: all routes except `GET /health` and `POST /auth/dev-login` require an
  authenticated user.
  - Dev (`AUTH_MODE=dev`): headers `X-User-Firebase-Uid` and/or `X-User-Email`,
    or `Authorization: Bearer <uid>`.
  - Prod (`AUTH_MODE=prod`): `Authorization: Bearer <Firebase ID token>` verified
    with Firebase Admin SDK.
- **Pagination**: list endpoints accept `page` (≥1) and `page_size` (1–100) and
  return `{ items, page, page_size, total, total_pages }`.
- **Errors**: `422` validation (`{error:{type,detail}}`), `401`/`403`/`404`
  (`{error:{type,detail}}`).

## Authentication

### `GET /health`
Liveness check. **No auth.**
- Response: `{ "status": "ok" }`

### `POST /auth/dev-login`
Get-or-create a user from identity claims.
- Body: `{ "firebase_uid"?, "user_id"?, "email"?, "display_name"? }`
- Response: `{ "user": { "id", "email", "firebase_uid" } }`

## Organizations

### `GET /organizations`
List organizations the caller is a member of. **Auth: user.**
- Response: `OrganizationOut[]`

### `GET /organizations/{organization_id}`
Get an organization. **Auth: org member.**

### `POST /organizations`
Create an organization (caller becomes owner + member). **Auth: user.**
- Body: `{ "name": str, "slug": str }`
- Response: `OrganizationOut`

## Projects

### `GET /projects`
List projects. **Auth: user.** Query: `organization_id?`, `page`, `page_size`.

### `GET /projects/{project_id}`
Get a project. **Auth: org member.**

### `POST /projects`
Create a project. **Auth: org member.**
- Body: `{ "organization_id": uuid, "name": str, "description"?: str }`
- Response: `ProjectOut`

## Queues

### `GET /queues`
List queues. **Auth: user (scoped).** Query: `project_id?`, `page`, `page_size`.
### `POST /queues`
Create a queue. **Auth: project member.**
- Body:
  ```json
  {
    "project_id": "uuid",
    "name": "str",
    "description"?: "str",
    "priority": 100,
    "concurrency_limit": 1,
    "is_paused": false,
    "retry_policy_id"?: "uuid"
  }
  ```
- Response: `QueueOut`

### `GET /queues/{queue_id}`
Get a queue. **Auth: queue member.**

### `GET /queues/{queue_id}/stats`
Queue statistics. **Auth: queue member.**
- Response: `QueueStatsOut` — `queued_count`, `running_count`, `completed_count`,
  `failed_count`, `total_jobs`, `throughput_24h`, `retry_policy_name`,
  `max_retries`, `backoff_strategy`.

### `POST /queues/{queue_id}/pause`
Pause the queue (no claims while paused). **Auth: queue member.** → `QueueOut`

### `POST /queues/{queue_id}/resume`
Resume the queue. **Auth: queue member.** → `QueueOut`

## Jobs

### `POST /jobs`
Create a job. **Auth: queue member.**
- Body:
  ```json
  {
    "queue_id": "uuid",
    "job_type": "immediate|delayed|scheduled|recurring|batch",
    "priority": 100,
    "payload": {},
    "scheduled_for"?: "datetime",
    "available_at"?: "datetime",
    "delay_seconds"?: int,
    "dedupe_key"?: "str",
    "batch_key"?: "str",
    "max_retries"?: int
  }
  ```
  - `recurring` jobs expect `payload.cron_expression`.
- Response: `JobOut`

### `GET /jobs`
List jobs. **Auth: user (scoped).** Query: `queue_id?`, `status?`, `page`,
`page_size`.

### `GET /jobs/{job_id}`
Get a job. **Auth: queue member.** → `JobOut`

### `GET /jobs/{job_id}/executions`
Execution history (attempts). **Auth: queue member.** → `JobExecutionOut[]`

### `GET /jobs/{job_id}/logs`
Structured logs. **Auth: queue member.** → `JobLogOut[]`

### `GET /jobs/{job_id}/history`
Job + executions + logs + retry history. **Auth: queue member.**
- Response: `JobHistoryOut` — `{ job, executions[], logs[], retry_history[] }`

### `POST /jobs/{job_id}/retry`
Manually re-queue a `FAILED`/`DLQ` job (`QUEUED`, `available_at=now`). **Auth:
queue member.** → `{ job: JobOut }`

## Workers

### `POST /workers`
Register/activate a worker. **Auth: project member.**
- Body: `{ "project_id": uuid, "external_id": str, "name"?: str, "queue_id"?: uuid }`
- Response: `WorkerOut`

### `GET /workers`
List workers. **Auth: user (scoped).** Query: `project_id?`, `page`, `page_size`.

### `GET /workers/{worker_id}`
Get a worker. **Auth: project member.** → `WorkerOut`

### `GET /workers/{worker_id}/health`
Worker health. **Auth: project member.**
- Response: `WorkerHealthOut` — `status`, `last_heartbeat_at`,
  `heartbeat_age_seconds`, `jobs_claimed`, `jobs_running`,
  `shutdown_requested_at`.

### `POST /workers/{worker_id}/heartbeat`
Record a heartbeat. **Auth: project member.**
- Body: `{ "status"?: "ACTIVE", "details"?: {} }` → `WorkerOut`

### `POST /workers/{worker_id}/shutdown`
Graceful shutdown (`status=STOPPED`). **Auth: project member.** → `WorkerOut`

## Scheduler / Retry policies / DLQ

### `POST /retry-policies`
Create a retry policy (insert-only). **Auth: user.**
- Body: `{ "name": str, "max_retries"?: 0, "backoff_strategy"?: "fixed",
  "base_delay_seconds"?: 60, "max_delay_seconds"?: 3600 }` → `RetryPolicyOut`

### `GET /dead-letter-queue`
List DLQ entries. **Auth: user (scoped).** Query: `queue_id?`, `page`,
`page_size`. → `PaginatedDeadLetterQueue`

## Worker execution protocol (HTTP)

Mirrors the in-process service functions used by `PollingWorker`.

### `POST /queues/{queue_id}/claim?worker_id=<uuid>`
Claim next eligible job for a worker (atomic). **Auth: queue member.**
- Response: `{ "job": JobOut | null }`

### `POST /jobs/{job_id}/execute?worker_id=<uuid>`
Begin execution. **Auth: queue member.**
- Response: `{ "execution": JobExecutionOut, "status": "started" }`

### `POST /jobs/{job_id}/complete?execution_id=<uuid>&worker_id=<uuid>`
Finish successfully. **Auth: queue member.** → `{ "status": "COMPLETED" }`

### `POST /jobs/{job_id}/fail?execution_id=<uuid>&worker_id=<uuid>&message=<str>`
Finish with failure (triggers retry/DLQ). **Auth: queue member.**
- Response: `{ "status": "RETRY_WAITING"|"DLQ", "message": str }`
