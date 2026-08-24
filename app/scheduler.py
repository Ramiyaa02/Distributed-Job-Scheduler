from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from scheduler_db.database import SessionLocal
from scheduler_db.models import Job, ScheduledJob

logger = logging.getLogger("scheduler.recurring")


def _expand_cron_field(pattern: str, minimum: int, maximum: int) -> set[int]:
    values: set[int] = set()
    for segment in pattern.split(","):
        if not segment:
            continue
        if "/" in segment:
            base, step_text = segment.split("/", 1)
            step = int(step_text)
            if step <= 0:
                raise ValueError(f"Invalid cron step: {segment}")
            if base == "*":
                start, end = minimum, maximum
            elif "-" in base:
                start_str, end_str = base.split("-", 1)
                start, end = int(start_str), int(end_str)
            else:
                start = end = int(base)
            values.update(range(start, end + 1, step))
            continue

        if segment == "*":
            values.update(range(minimum, maximum + 1))
        elif "-" in segment:
            start_str, end_str = segment.split("-", 1)
            start, end = int(start_str), int(end_str)
            values.update(range(start, end + 1))
        else:
            values.add(int(segment))

    return {value for value in values if minimum <= value <= maximum}


def _cron_matches(cron_expression: str, candidate: datetime) -> bool:
    fields = cron_expression.split()
    if len(fields) != 5:
        raise ValueError(f"Cron expression must have 5 fields: {cron_expression}")

    minute_expr, hour_expr, dom_expr, month_expr, dow_expr = fields
    minute_ok = candidate.minute in _expand_cron_field(minute_expr, 0, 59)
    hour_ok = candidate.hour in _expand_cron_field(hour_expr, 0, 23)
    month_ok = candidate.month in _expand_cron_field(month_expr, 1, 12)
    dom_ok = candidate.day in _expand_cron_field(dom_expr, 1, 31)

    dow_values = {0 if value == 7 else value for value in _expand_cron_field(dow_expr, 0, 7)}
    dow_ok = candidate.isoweekday() % 7 in dow_values

    dom_wildcard = dom_expr == "*"
    dow_wildcard = dow_expr == "*"
    if dom_wildcard and dow_wildcard:
        day_ok = True
    elif dom_wildcard:
        day_ok = dow_ok
    elif dow_wildcard:
        day_ok = dom_ok
    else:
        day_ok = dom_ok or dow_ok

    return minute_ok and hour_ok and month_ok and day_ok


def calculate_next_cron_run(cron_expression: str, from_time: datetime) -> datetime | None:
    candidate = from_time.astimezone(timezone.utc).replace(second=0, microsecond=0)
    if candidate < from_time:
        candidate += timedelta(minutes=1)
    max_probe = candidate + timedelta(days=366 * 5)

    while candidate <= max_probe:
        candidate += timedelta(minutes=1)
        if candidate > max_probe:
            break
        if _cron_matches(cron_expression, candidate):
            return candidate
    return None


def process_due_recurring_jobs(db: Session, now: datetime | None = None) -> list[Job]:
    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    due_rows = db.execute(
        select(ScheduledJob)
        .where(
            ScheduledJob.is_active.is_(True),
            ScheduledJob.schedule_type == "recurring",
            ScheduledJob.cron_expression.is_not(None),
            ScheduledJob.next_run_at.is_not(None),
            ScheduledJob.next_run_at <= current_time,
        )
        .order_by(ScheduledJob.next_run_at.asc())
        .with_for_update(skip_locked=True)
    ).scalars().all()

    created_jobs: list[Job] = []

    for schedule in due_rows:
        if schedule.ends_at is not None and schedule.ends_at <= current_time:
            schedule.is_active = False
            schedule.next_run_at = None
            db.add(schedule)
            continue

        parent_job = db.get(Job, schedule.job_id)
        if parent_job is None:
            schedule.is_active = False
            schedule.next_run_at = None
            db.add(schedule)
            logger.warning("Discarding recurring schedule %s because parent job no longer exists", schedule.id)
            continue

        execution_time = schedule.next_run_at
        if execution_time is None or execution_time > current_time:
            continue

        payload = parent_job.payload.copy() if isinstance(parent_job.payload, dict) else {"task": parent_job.payload}
        dedupe = parent_job.dedupe_key or f"recurring:{parent_job.id}:{execution_time.isoformat()}"

        # Avoid creating duplicates when multiple scheduler instances run or tests re-invoke the processor.
        existing = None
        if dedupe:
            existing = db.query(Job).filter(Job.dedupe_key == dedupe).first()
        if existing is not None:
            # Advance the schedule as if this occurrence was handled, but do not create a duplicate job
            schedule.last_run_at = execution_time
            schedule.next_run_at = calculate_next_cron_run(schedule.cron_expression, execution_time)
            if schedule.next_run_at is None or (schedule.ends_at is not None and schedule.next_run_at > schedule.ends_at):
                schedule.is_active = False
                schedule.next_run_at = None
            db.add(schedule)
            continue

        job = Job(
            queue_id=parent_job.queue_id,
            retry_policy_id=parent_job.retry_policy_id,
            status="QUEUED",
            job_type="immediate",
            priority=parent_job.priority,
            payload=payload,
            available_at=execution_time,
            scheduled_for=execution_time,
            current_attempt=0,
            max_retries=parent_job.max_retries,
            dedupe_key=dedupe,
            batch_key=parent_job.batch_key,
        )
        db.add(job)
        db.flush()

        schedule.last_run_at = execution_time
        schedule.next_run_at = calculate_next_cron_run(schedule.cron_expression, execution_time)
        if schedule.next_run_at is None or (schedule.ends_at is not None and schedule.next_run_at > schedule.ends_at):
            schedule.is_active = False
            schedule.next_run_at = None
        db.add(schedule)
        created_jobs.append(job)

    db.commit()
    for job in created_jobs:
        db.refresh(job)
    return created_jobs


class RecurringJobScheduler:
    def __init__(self, poll_interval: float = 30.0) -> None:
        self.poll_interval = float(poll_interval)
        self.stop_event = threading.Event()

    def poll_once(self, now: datetime | None = None) -> list[Job]:
        with SessionLocal() as db:
            return process_due_recurring_jobs(db, now=now)

    def run(self, stop_event: threading.Event | None = None) -> None:
        if stop_event is not None:
            self.stop_event = stop_event
        while not self.stop_event.is_set():
            self.poll_once()
            time.sleep(self.poll_interval)

    def request_stop(self) -> None:
        self.stop_event.set()
