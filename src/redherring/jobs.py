"""Long first-time analyses run as background jobs, so a tool call never outlives the
client's timeout.

A call waits up to REDHERRING_SYNC_BUDGET_S (default 40 s) for its result. If the work
isn't done by then, it keeps running in a small worker pool and the call returns status
"processing" with a job id, an ETA, the steps finished so far and a plain message. The
next call with the same arguments picks up the finished result (and, because every parse
is cached, later calls are fast anyway).
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import TypeVar

from redherring.models import JobInfo, ResponseStatus, ToolResponse

T = TypeVar("T", bound=ToolResponse)

SYNC_BUDGET_S = float(os.environ.get("REDHERRING_SYNC_BUDGET_S", "40"))
_POOL = ThreadPoolExecutor(
    max_workers=int(os.environ.get("REDHERRING_JOB_WORKERS", "1")), thread_name_prefix="rh-job"
)
_local = threading.local()
_lock = threading.Lock()


class _Job:
    def __init__(self, key: tuple, label: str, eta_s: int) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.key = key
        self.label = label
        self.eta_s = eta_s
        self.started = time.time()
        self.steps: list[str] = []
        self.future: Future | None = None


_JOBS: dict[tuple, _Job] = {}


def progress(step: str) -> None:
    """Record a finished step for the job running in this thread (no-op outside a job)."""
    steps = getattr(_local, "steps", None)
    if steps is not None and step not in steps:
        steps.append(step)


def _run(job: _Job, fn: Callable[[], T]) -> T:
    _local.steps = job.steps
    try:
        return fn()
    finally:
        _local.steps = None


def run_or_defer(key: tuple, fn: Callable[[], T], model: type[T], label: str,
                 eta_s: int = 120, budget_s: float | None = None) -> T:  # fmt: skip
    """Return fn()'s result if it finishes within the budget; otherwise a `processing`
    response of the same model, while the work continues in the background."""
    budget = SYNC_BUDGET_S if budget_s is None else budget_s
    with _lock:
        job = _JOBS.get(key)
        if job is None:
            job = _Job(key, label, eta_s)
            job.future = _POOL.submit(_run, job, fn)
            _JOBS[key] = job
            wait = budget
        else:
            wait = min(budget, 5.0)  # a repeat call: answer quickly either way
    try:
        result = job.future.result(timeout=wait)
    except FutureTimeout:
        pass
    except Exception:
        with _lock:
            _JOBS.pop(key, None)  # failed: don't keep a dead job around
        raise
    else:
        with _lock:
            _JOBS.pop(key, None)
        return result
    elapsed = int(time.time() - job.started)
    left = max(15, job.eta_s - elapsed)
    return model(
        status=ResponseStatus.PROCESSING,
        notes=[
            f"First-time analysis of {label} takes about {_mins(job.eta_s)} on this server. "
            f"It's running in the background ({elapsed} s so far, about {_mins(left)} left). "
            "Ask again shortly for the result."
        ],
        job=JobInfo(
            job_id=job.id, eta_seconds=left, elapsed_seconds=elapsed, done=list(job.steps)
        ),  # fmt: skip
    )


def _mins(s: int) -> str:
    return f"{s} seconds" if s < 90 else f"{round(s / 60)} minutes"
