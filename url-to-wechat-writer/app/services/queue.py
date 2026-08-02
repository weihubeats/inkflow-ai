import logging
import queue
import threading

from sqlmodel import select

from app.config import settings
from app.database import get_session
from app.models import GenerationJob, JobStatus
from app.utils import to_utc, utcnow

logger = logging.getLogger(__name__)

# Items are (-priority, job_id) so higher priority pops first
_job_queue: queue.PriorityQueue = queue.PriorityQueue()
_started = False
_lock = threading.Lock()


def _worker() -> None:
    from app.services.job_service import process_job

    while True:
        _priority, job_id = _job_queue.get()
        try:
            process_job(job_id)
        except Exception:
            logger.exception("Worker crashed while processing job %s", job_id)
        finally:
            _job_queue.task_done()


def _ensure_workers() -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True
        count = max(1, settings.QUEUE_WORKERS)
        for i in range(count):
            thread = threading.Thread(target=_worker, name=f"job-worker-{i}", daemon=True)
            thread.start()
        logger.info("Started %d job worker thread(s)", count)


def enqueue(job_id: int, priority: int | None = None) -> None:
    """Dispatch a job to the background queue for processing."""
    _ensure_workers()
    if priority is None:
        session = get_session()
        try:
            job = session.get(GenerationJob, job_id)
            priority = job.priority if job else 0
        finally:
            session.close()
    _job_queue.put((-priority, job_id))


def cancel_job(job_id: int) -> str:
    """Terminate a job. Queued jobs are skipped by workers; processing jobs
    stop at the next cancellation checkpoint in the generator."""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
        if job.status in (JobStatus.done.value, JobStatus.cancelled.value):
            return job.status
        job.status = JobStatus.cancelled.value
        job.error_message = "任务已取消"
        job.updated_at = utcnow()
        session.add(job)
        session.commit()
        logger.info("Job %s cancelled", job_id)
        return job.status
    finally:
        session.close()


def set_job_priority(job_id: int, priority: int) -> int:
    """Update a job's priority (higher = processed first). Re-queues the job so
    the priority reordering takes effect immediately."""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found")
        was_queued = job.status == JobStatus.queued.value
        job.priority = max(0, min(100, priority))
        job.updated_at = utcnow()
        session.add(job)
        session.commit()
        if was_queued:
            # Re-enqueue so the new priority wins; the old queue entry is a no-op
            # because the job is no longer in 'queued' state once claimed.
            enqueue(job_id, priority=job.priority)
        logger.info("Job %s priority set to %d", job_id, job.priority)
        return job.priority
    finally:
        session.close()


def recover_stale_jobs() -> int:
    """Re-queue jobs stuck in 'queued' and 'processing' jobs that exceeded the lease timeout.

    Newly created jobs used to stay queued forever because nothing dispatched them;
    this guarantees they get picked up after a restart. 'processing' jobs from a
    crashed run are reset to 'queued' and retried.
    """
    session = get_session()
    recovered_ids: list[tuple[int, int]] = []
    now = to_utc(utcnow())
    try:
        jobs = session.exec(
            select(GenerationJob).where(
                GenerationJob.status.in_([JobStatus.queued.value, JobStatus.processing.value])
            )
        ).all()
        for job in jobs:
            if job.status == JobStatus.processing.value:
                updated = to_utc(job.updated_at)
                if updated and (now - updated).total_seconds() < settings.JOB_STALE_TIMEOUT:
                    continue
            job.status = JobStatus.queued.value
            job.error_message = None
            job.updated_at = utcnow()
            session.add(job)
            recovered_ids.append((job.id, job.priority))
        session.commit()
    finally:
        session.close()

    for job_id, priority in recovered_ids:
        enqueue(job_id, priority=priority)
    if recovered_ids:
        logger.info("Recovered %d stuck job(s): %s", len(recovered_ids), [i for i, _ in recovered_ids])
    return len(recovered_ids)
