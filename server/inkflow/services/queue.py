"""后台任务队列：优先级队列 + 守护线程池。

单人自用工具，不需要 Celery/RQ；队列细节全部隔离在本模块，
worker 通过延迟导入调用管线 runner，避免循环依赖。
"""
import logging
import queue
import threading

from sqlmodel import select

from inkflow.core.config import settings
from inkflow.core.utils import to_utc, utcnow
from inkflow.db import get_session
from inkflow.models import GenerationJob, JobStatus

logger = logging.getLogger(__name__)

# Items are (-priority, job_id) so higher priority pops first
_job_queue: queue.PriorityQueue = queue.PriorityQueue()
_started = False
_lock = threading.Lock()


def _worker() -> None:
    from inkflow.services.pipeline.runner import process_job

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
    """把任务派发到后台队列。"""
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
    """取消任务。排队中的任务会被 worker 跳过；处理中的任务停在下一个取消检查点。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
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
    """更新优先级（越大越先处理）。排队中的任务重新入队让新优先级立即生效。"""
    session = get_session()
    try:
        job = session.get(GenerationJob, job_id)
        if not job:
            raise NotFoundError(f"任务 {job_id} 不存在")
        was_queued = job.status == JobStatus.queued.value
        job.priority = max(0, min(100, priority))
        job.updated_at = utcnow()
        session.add(job)
        session.commit()
        if was_queued:
            # 旧队列条目会在认领时因状态已变化而被跳过，重新入队即可
            enqueue(job_id, priority=job.priority)
        logger.info("Job %s priority set to %d", job_id, job.priority)
        return job.priority
    finally:
        session.close()


def recover_stale_jobs() -> int:
    """重启后恢复：卡在 queued 的任务重新入队；超过租约超时的 processing 任务重置重跑。"""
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
