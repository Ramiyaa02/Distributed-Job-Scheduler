# ER Diagram

Generated from the actual SQLAlchemy models in
`scheduler_db/models/scheduler.py`. Entities, columns, and relationships reflect
the implemented schema (no invented entities/columns).

## Mermaid ER Diagram

```mermaid
erDiagram
    users ||--o{ organization_members : "owns via memberships"
    users ||--o{ organizations : "owner_user_id"
    organizations ||--o{ organization_members : "members"
    organizations ||--o{ projects : "has"
    projects ||--o{ queues : "has"
    projects ||--o{ workers : "has"
    retry_policies ||--o{ queues : "applies to"
    retry_policies ||--o{ jobs : "applies to"
    queues ||--o{ jobs : "contains"
    queues ||--o{ workers : "serves"
    queues ||--o{ dead_letter_queue_entries : "belongs to"
    workers ||--o{ jobs : "claimed_by_worker_id"
    workers ||--o{ job_executions : "runs"
    workers ||--o{ worker_heartbeats : "emits"
    jobs ||--o{ job_executions : "has attempts"
    jobs ||--o{ job_logs : "has"
    jobs ||--|| scheduled_jobs : "defines (recurring/scheduled)"
    jobs ||--o| dead_letter_queue_entries : "moved to"
    job_executions ||--o{ job_logs : "emits"
    job_executions ||--o| dead_letter_queue_entries : "last_execution_id"

    users {
        uuid id PK
        string firebase_uid UK
        string email UK
        string display_name
        timestamptz created_at
        timestamptz updated_at
    }
    organizations {
        uuid id PK
        string name UK
        string slug UK
        uuid owner_user_id FK
        timestamptz created_at
        timestamptz updated_at
    }
    organization_members {
        uuid user_id PK,FK
        uuid organization_id PK,FK
        timestamptz created_at
    }
    projects {
        uuid id PK
        uuid organization_id FK
        string name
        text description
        timestamptz created_at
        timestamptz updated_at
    }
    retry_policies {
        uuid id PK
        string name
        int max_retries
        string backoff_strategy
        int base_delay_seconds
        int max_delay_seconds
        timestamptz created_at
        timestamptz updated_at
    }
    queues {
        uuid id PK
        uuid project_id FK
        uuid retry_policy_id FK
        string name
        text description
        int priority
        int concurrency_limit
        bool is_paused
        timestamptz created_at
        timestamptz updated_at
    }
    workers {
        uuid id PK
        uuid project_id FK
        uuid queue_id FK
        string external_id
        string name
        string status
        timestamptz last_heartbeat_at
        timestamptz registered_at
        timestamptz shutdown_requested_at
        json metadata
        timestamptz created_at
        timestamptz updated_at
    }
    jobs {
        uuid id PK
        uuid queue_id FK
        uuid retry_policy_id FK
        uuid claimed_by_worker_id FK
        string status
        string job_type
        int priority
        json payload
        timestamptz available_at
        timestamptz scheduled_for
        int current_attempt
        int max_retries
        string dedupe_key
        string batch_key
        timestamptz claimed_at
        timestamptz started_at
        timestamptz completed_at
        text last_error
        json last_error_details
        timestamptz created_at
        timestamptz updated_at
    }
    job_executions {
        uuid id PK
        uuid job_id FK
        uuid worker_id FK
        int attempt_number
        string status
        timestamptz started_at
        timestamptz completed_at
        int duration_ms
        text error_message
        json error_details
        timestamptz created_at
    }
    worker_heartbeats {
        uuid id PK
        uuid worker_id FK
        timestamptz heartbeat_at
        string status
        json metadata
        timestamptz created_at
    }
    job_logs {
        uuid id PK
        uuid job_id FK
        uuid execution_id FK
        string log_level
        text message
        json metadata
        timestamptz created_at
    }
    scheduled_jobs {
        uuid id PK
        uuid job_id FK,UK
        string schedule_type
        string cron_expression
        int interval_seconds
        string timezone_name
        timestamptz starts_at
        timestamptz ends_at
        timestamptz next_run_at
        timestamptz last_run_at
        bool is_active
        timestamptz created_at
        timestamptz updated_at
    }
    dead_letter_queue_entries {
        uuid id PK
        uuid job_id FK,UK
        uuid queue_id FK
        uuid last_execution_id FK
        text failure_reason
        int attempt_count
        json error_details
        timestamptz created_at
        timestamptz updated_at
    }
```

## Relationship summary

- **Organization → Project → Queue** ownership hierarchy (CASCADE delete).
- **User ↔ Organization** via `organization_members` (many-to-many).
- **Queue → Jobs** (one-to-many); a job references its `queue_id` and an optional
  `claimed_by_worker_id`.
- **Job → JobExecution** (one-to-many attempts; `(job_id, attempt_number)` unique).
- **Job → JobLog** and **JobExecution → JobLog** (logs tied to a job and optionally
  an attempt).
- **Job → ScheduledJob** (one-to-one; only for `recurring`/`scheduled`).
- **Job → DeadLetterQueueEntry** (one-to-one when retries exhausted).
- **Worker → JobExecutions / WorkerHeartbeats** (one-to-many).
- **RetryPolicy → Queues / Jobs** (set null on delete).

## Cardinalities

| From | To | Type | Notes |
|---|---|---|---|
| organizations | projects | 1:N | cascade |
| projects | queues | 1:N | cascade |
| projects | workers | 1:N | cascade |
| queues | jobs | 1:N | cascade |
| jobs | job_executions | 1:N | cascade |
| jobs | job_logs | 1:N | cascade |
| jobs | scheduled_jobs | 1:1 | unique job_id |
| jobs | dead_letter_queue_entries | 1:1 | unique job_id |
| workers | worker_heartbeats | 1:N | cascade |
| users | organizations | 1:N (owner) | restrict |
| users | organization_members | 1:N | cascade |
