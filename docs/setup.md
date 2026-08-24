# Setup Guide

Exact local-development commands for the Distributed Job Scheduler. Derived from
`requirements.txt`, `package.json`, `.env.example`, `docker-compose.yml`, and
`alembic/`.

## Prerequisites

- Python 3.12+
- Node.js 18+ (npm)
- PostgreSQL 16 (local install or Docker)
- `pip`, `npm` available on `PATH`

## 1. Clone / open the project

```bash
cd Job_scheduler
```

## 2. Backend dependencies

```bash
pip install -r requirements.txt
```

Key packages: `SQLAlchemy==2.0.36`, `fastapi==0.110.0`, `uvicorn==0.29.0`,
`psycopg[binary]==3.3.4`, `pydantic-settings==2.6.1`, `alembic==1.14.0`,
`firebase-admin==6.6.0`, `pytest==8.3.4`.

## 3. Frontend dependencies

```bash
npm install
```

## 4. Environment configuration

Create a local `.env` (copy from the tracked template):

```bash
cp .env.example .env
```

`.env.example`:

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

- Point `DATABASE_URL` at your Postgres instance (the default matches the
  `docker-compose.yml` Postgres service).
- Keep `TEST_DATABASE_URL` on a **separate** database so pytest does not interfere
  with a running scheduler (see report §16).
- `AUTH_MODE=dev` trusts dev identity headers; set `prod` + `FIREBASE_PROJECT_ID`
  only for Firebase-verified auth.

## 5. Database schema

```bash
alembic upgrade head
```

This applies `alembic/versions/20260819_create_scheduler_schema.py`, creating all
13 tables, indexes, constraints, and the `uq_*`/`ck_*` rules.

> If you prefer not to use Alembic, the test suite also creates the schema via
> `Base.metadata.create_all` against `TEST_DATABASE_URL`. For the runtime DB,
> `alembic upgrade head` is the supported path.

## 6. Run the API

```bash
python -m app.main
```

Serves FastAPI on `http://localhost:8000` (uvicorn). CORS allows `localhost`
origins (`5173`/`5174`/`3000`).

## 7. Run the Scheduler Runner (separate process)

```bash
python -m app.scheduler_runner
```

Polls `scheduled_jobs` every 30s and creates due recurring child jobs. Handles
SIGINT/SIGTERM for graceful shutdown.

## 8. Run the frontend

Dev server:

```bash
npm run dev
```

Served on `http://localhost:5173` (configured in `vite.config.js`). Or build and
preview:

```bash
npm run build
npm run preview   # http://localhost:4173
```

Open the console and use the org/project/queue scope selectors in the sidebar.

## 9. Workers

Workers run in-process via the `PollingWorker` class (`app/worker.py`). There is
no standalone `python -m app.worker` entrypoint and no Docker worker service
today; embed `PollingWorker` in a Python process to run a worker (tests exercise
this path directly).

## Docker (optional)

```bash
docker compose up --build     # postgres + api + scheduler
docker compose down           # stops services; pgdata volume persists
```

The `api` and `scheduler` services install requirements on first boot and connect
to Postgres via the `postgres` service name.

## Verify the setup

```bash
pytest -q                  # backend + reliability/concurrency + db + scheduler
npm run build              # frontend compiles
node playwright_e2e.cjs    # end-to-end UI smoke (requires API + frontend running)
```
