"""One FIFO for all engines, one inference at a time, bounded waiting and a deadline per job.

A running inference cannot be interrupted safely. When its deadline passes or its client leaves, the
caller gets its answer at once, but the worker waits for the engine to return before it starts the next
job. Work therefore never overlaps. All state lives on the event loop thread.
"""

import asyncio
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from .metrics import Metrics


class QueueFull(Exception):
    pass


class Unavailable(Exception):
    pass


class DeadlineExceeded(Exception):
    pass


class WorkFailed(Exception):
    """The engine raised. `cause` is the original error; its text must not be logged."""

    def __init__(self, cause: BaseException):
        super().__init__(type(cause).__name__)
        self.cause = cause


class _Job:
    def __init__(self, engine: str, work: Callable[[], object], deadline_at: float, future: asyncio.Future):
        self.engine = engine
        self.work = work
        self.deadline_at = deadline_at
        self.future = future
        self.queued_at = time.monotonic()
        self.started_at = 0.0


class Scheduler:
    def __init__(self, max_waiting: int, deadline: float, metrics: Metrics, stuck_after: float | None = None):
        self.max_waiting = max_waiting
        self.deadline = deadline
        self.stuck_after = stuck_after if stuck_after is not None else max(3 * deadline, 60.0)
        self._metrics = metrics
        self._waiting: deque[_Job] = deque()
        self._active: _Job | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inference")
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._closed = False

    @property
    def depth(self) -> int:
        return len(self._waiting)

    @property
    def busy(self) -> bool:
        return self._active is not None

    @property
    def stuck(self) -> bool:
        job = self._active
        return job is not None and time.monotonic() - job.started_at > self.stuck_after

    @property
    def available(self) -> bool:
        return not self._closed and self._task is not None and not self._task.done() and not self.stuck

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def close(self) -> None:
        self._closed = True
        while self._waiting:
            job = self._waiting.popleft()
            if not job.future.done():
                job.future.set_exception(Unavailable())
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def submit(self, engine: str, work: Callable[[], object]):
        """Run `work` in its turn and return its result. Cancel the awaiting task to give the job up."""
        if not self.available:
            raise Unavailable()
        # A job that the idle worker has not picked up yet does not count as waiting.
        if len(self._waiting) >= self.max_waiting + (0 if self._active else 1):
            raise QueueFull()
        loop = asyncio.get_running_loop()
        job = _Job(engine, work, time.monotonic() + self.deadline, loop.create_future())
        self._waiting.append(job)
        self._wake.set()
        try:
            done, _ = await asyncio.wait({job.future}, timeout=self.deadline)
        except asyncio.CancelledError:
            self._drop(job)
            raise
        if not done:
            self._drop(job)
            raise DeadlineExceeded()
        return job.future.result()

    def _drop(self, job: _Job) -> None:
        """Free the queue slot at once. A job that already runs finishes unheard."""
        if job in self._waiting:
            self._waiting.remove(job)
        job.future.cancel()

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            while not self._waiting:
                self._wake.clear()
                await self._wake.wait()
            job = self._waiting.popleft()
            if job.future.done():
                continue
            now = time.monotonic()
            if now >= job.deadline_at:
                job.future.set_exception(DeadlineExceeded())
                continue
            job.started_at = now
            self._active = job
            self._metrics.observe("sonora_queue_wait_seconds", now - job.queued_at, engine=job.engine)
            try:
                result = await loop.run_in_executor(self._executor, _capture, job.work)
            finally:
                self._active = None
                self._metrics.observe("sonora_inference_seconds", time.monotonic() - now, engine=job.engine)
            value, error = result
            if job.future.done():
                continue
            if error is None:
                job.future.set_result(value)
            else:
                job.future.set_exception(WorkFailed(error))


def _capture(work):
    """BaseException too: a Rust engine reports a panic as one, and it must not end the worker."""
    try:
        return work(), None
    except BaseException as error:
        return None, error
