# Demo Guide

A concise, evaluator-facing walkthrough of the Distributed Job Scheduler. Pair
this with `docs/final-submission-report.md` §21.

## What to show

The React Operations Console (`npm run dev` → `http://localhost:5173`, or the
built preview on `:4173`) has six pages reachable from the sidebar: Overview,
Queues, Jobs, Workers, Scheduler, Dead Letter Queue. Use the sidebar scope
selectors (Organization → Project → Queue) to focus the view.

## Suggested flow (2–3 minutes)

1. **Overview** — System metrics cards (Total / Queued / Running / Completed /
   Failed / DLQ). Talking point: these are live aggregates from PostgreSQL. Show
   the **Queue Health**, **Worker Health**, and **Scheduler** cards plus Recent
   Activity. Hit **Refresh** to show live updates.
2. **Queues** — Open **Queues**. For a queue show: `Priority`, `Concurrency`, live
   stats (queued/running/completed/failed/throughput 24h), retry policy metadata,
   and the **Pause/Resume** toggle (calls `POST /queues/{id}/pause|resume`).
   Talking point: concurrency limit is enforced transactionally at claim time.
3. **Workers** — Open **Workers**. Show administrative `status`, heartbeat age
   (ACTIVE vs STALE at 300s), and claimed/running counts. Talking point:
   heartbeats provide cheap liveness; `STALE` indicates a non-reporting worker.
4. **Jobs (Job Explorer)** — Open **Jobs**. Use the status filter and page-size
   selector; click a row to open the detail panel. Show payload, **execution
   timeline**, execution history, and logs. Talking point: priority labels
   HIGH/NORMAL/LOW are UI thresholds; backend orders by `priority DESC,
   available_at ASC`.
5. **Job Details + Retry** — For a `FAILED`/`DLQ` job, show the **Retry** button
   (`POST /jobs/{id}/retry`) and the resulting status change.
6. **Scheduler** — Open **Scheduler**. Show an active recurring schedule with its
   `cron_expression` and next run, plus **Recently Generated Child Jobs**. Talking
   point: the separate scheduler process evaluates cron and materializes child
   jobs; the dedupe key prevents duplicates.
7. **DLQ** — Open **Dead Letter Queue**. Select an entry to see the retry flow
   (attempts → DLQ), logs, and **Retry Job** action. Talking point: exhausted
   retries are captured, not lost, and are recoverable.

## Important technical talking points

- **Atomic claiming**: `SELECT ... FOR UPDATE SKIP LOCKED` on the job row, then a
  blocking `FOR UPDATE` on the queue row to serialize the concurrency check
  (prevents queue oversubscription). See report §6.
- **Concurrency limits**: `queues.concurrency_limit` is the hard cap enforced
  under the queue lock.
- **Retries & DLQ**: fixed/linear/exponential backoff via `RetryPolicy`;
  exhausted retries move to the DLQ.
- **Observability**: execution history, logs, retry history, queue stats, and
  worker health are all queryable and surfaced in the console.
- **Multi-tenant isolation**: org → project → queue hierarchy with membership-based
  authorization (cross-user access returns 403).

## Expected demo environment

- API on `:8000`, frontend on `:5173` (dev) or `:4173` (preview).
- A running scheduler process (`python -m app.scheduler_runner`) so recurring
  schedules generate child jobs during the demo.
- Seed data containing at least one organization, project, queue, a few jobs
  (including a `recurring` job and a `FAILED`/`DLQ` job) and a worker with recent
  heartbeats yields the richest walkthrough.

## Screenshots

Live console screenshots captured during end-to-end runs are in the repo root:
`e2e_overview.png`, `e2e_job_explorer.png`, `e2e_job_detail.png`,
`scheduler_page.png`, `workers_page.png`, `dlq_page.png`, `restructure_overview.png`,
`playwright_screenshot.png`. These reflect the final UI state.
