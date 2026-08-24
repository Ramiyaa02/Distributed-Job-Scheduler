# Distributed Job Scheduler

A production-inspired relational background-job system built on FastAPI + PostgreSQL + React.

## Architecture

Frontend
  -> FastAPI API
  -> service layer
  -> PostgreSQL (source of truth)

Scheduler runtime
  -> polls recurring schedules in PostgreSQL
  -> creates due jobs without executing them
  -> workers later claim and execute the jobs

Workers
  -> poll PostgreSQL for eligible jobs
  -> use SELECT ... FOR UPDATE SKIP LOCKED to atomically claim work
  -> execute jobs
  -> update retry / DLQ / heartbeat state

## Core capabilities

- Multi-tenant organization/project/queue model
- Priority-aware job queues with concurrency limits
- Immediate, delayed, scheduled, recurring/cron, and batch jobs
- Retry policies with fixed, linear, and exponential backoff
- Dead Letter Queue handling
- Worker lifecycle, heartbeats, and graceful shutdown
- Job execution history, logs, retry history, and queue statistics
- React dashboard for control-plane operations

## Stack

- Frontend: React + Vite
- API: FastAPI
- Database: PostgreSQL / Neon-compatible relational database
- Auth: Firebase ID-token verification in production; dev header fallback for local testing
- Migrations: Alembic
- Testing: pytest

## Environment

Create a local `.env` file from the template below, without committing real secrets.

```env
DATABASE_URL=postgresql://user:password@localhost:5432/job_scheduler
TEST_DATABASE_URL=postgresql://user:password@localhost:5432/job_scheduler_test
DB_ECHO=false
APP_ENV=development
AUTH_MODE=dev
FIREBASE_PROJECT_ID=
FIREBASE_API_KEY=
ALLOWED_HOSTS=*
```

Production mode uses Firebase Admin SDK token verification when `AUTH_MODE=prod` and `FIREBASE_PROJECT_ID` is configured. Local development continues to accept the dev header fallback for convenience.

## Running locally

```bash
pip install -r requirements.txt
npm install
alembic upgrade head
pytest -q
npm run build
```

## Database source of truth

The PostgreSQL database is the system of record for all scheduling and operational state. Worker selection, claim semantics, queue concurrency, retries, execution history, heartbeats, and dead-letter metadata all live in relational tables so that the system can enforce correctness with transactions and row locks.

## Why FOR UPDATE SKIP LOCKED

Workers poll for eligible jobs and attempt to claim them with a transactional `SELECT ... FOR UPDATE SKIP LOCKED` pattern. This ensures that two workers cannot both claim the same job while still allowing a worker to skip rows already locked by another process.

## Recurring scheduling

Recurring schedules are stored in `scheduled_jobs` with `cron_expression`, `next_run_at`, and `is_active`. A small scheduler service reads due rows and creates the next job occurrence in PostgreSQL without executing the job itself. Workers then claim and execute the generated job.

## Auth boundary

- Dev mode: local header-based identity for fast testing
- Production mode: Firebase Admin SDK verifies ID tokens and maps the Firebase UID to `users.firebase_uid`
- Authorization remains based on organization/project/queue ownership joins and membership checks

## Docs

See the docs folder for database model details, architecture notes, API docs, and setup guidance.
