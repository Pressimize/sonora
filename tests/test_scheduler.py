import asyncio
import threading

import pytest

from sonora.metrics import Metrics
from sonora.scheduler import DeadlineExceeded, QueueFull, Scheduler, Unavailable, WorkFailed
from tests.fakes import Gate


def run(test, **options):
    options.setdefault("max_waiting", 16)
    options.setdefault("deadline", 5.0)

    async def main():
        scheduler = Scheduler(metrics=Metrics(), **options)
        scheduler.start()
        try:
            await test(scheduler)
        finally:
            await scheduler.close()

    asyncio.run(main())


def submit(scheduler, gate, label):
    return asyncio.create_task(scheduler.submit("fake", lambda: gate.run(label) or label))


async def entered(gate):
    assert await asyncio.to_thread(gate.entered.acquire, timeout=5)


def closed_gate():
    gate = Gate()
    gate.open = False
    return gate


def test_fifo_and_never_two_at_once():
    async def test(scheduler):
        gate = Gate()
        results = await asyncio.gather(*(submit(scheduler, gate, str(n)) for n in range(10)))
        assert results == gate.calls == [str(n) for n in range(10)]
        assert gate.max_running == 1

    run(test)


def test_full_queue_is_refused_and_a_cancelled_job_frees_its_slot():
    async def test(scheduler):
        gate = closed_gate()
        first = submit(scheduler, gate, "first")
        await entered(gate)
        second, third = submit(scheduler, gate, "second"), submit(scheduler, gate, "third")
        await asyncio.sleep(0)
        with pytest.raises(QueueFull):
            await scheduler.submit("fake", lambda: None)
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)
        fourth = submit(scheduler, gate, "fourth")
        gate.release.release(3)
        assert await asyncio.gather(first, third, fourth) == ["first", "third", "fourth"]
        assert gate.calls == ["first", "third", "fourth"]

    run(test, max_waiting=2)


def test_burst_on_an_idle_scheduler_takes_one_active_plus_the_queue():
    async def test(scheduler):
        gate = Gate()
        jobs = [submit(scheduler, gate, str(n)) for n in range(5)]
        results = await asyncio.gather(*jobs, return_exceptions=True)
        assert results[:3] == ["0", "1", "2"]
        assert all(isinstance(result, QueueFull) for result in results[3:])

    run(test, max_waiting=2)


def test_timeout_answers_at_once_but_the_next_job_waits_for_the_engine():
    async def test(scheduler):
        gate = closed_gate()
        slow = submit(scheduler, gate, "slow")
        await entered(gate)
        with pytest.raises(DeadlineExceeded):
            await slow
        scheduler.deadline = 5.0
        after = submit(scheduler, gate, "after")
        await asyncio.sleep(0.1)
        assert gate.calls == ["slow"] and scheduler.busy
        gate.release.release(2)
        assert await after == "after"
        assert gate.max_running == 1

    run(test, deadline=0.2)


def test_expired_queued_job_is_never_run():
    async def test(scheduler):
        gate = closed_gate()
        first = submit(scheduler, gate, "first")
        await entered(gate)
        scheduler.deadline = 0.05
        with pytest.raises(DeadlineExceeded):
            await scheduler.submit("fake", lambda: gate.run("expired"))
        assert scheduler.depth == 0
        gate.release.release()
        await first
        assert gate.calls == ["first"]

    run(test)


def test_cancelled_running_job_does_not_overlap_the_next():
    async def test(scheduler):
        gate = closed_gate()
        running = submit(scheduler, gate, "running")
        await entered(gate)
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        after = submit(scheduler, gate, "after")
        await asyncio.sleep(0.1)
        assert gate.calls == ["running"]
        gate.release.release(2)
        assert await after == "after"
        assert gate.max_running == 1

    run(test)


class Panic(BaseException):
    pass


@pytest.mark.parametrize("error", [RuntimeError("boom"), TimeoutError(), Panic()])
def test_engine_errors_do_not_stop_the_worker(error):
    async def test(scheduler):
        def fail():
            raise error

        with pytest.raises(WorkFailed) as failure:
            await scheduler.submit("fake", fail)
        assert failure.value.cause is error
        assert await scheduler.submit("fake", lambda: "next") == "next"

    run(test)


def test_a_hanging_engine_makes_the_scheduler_unavailable():
    async def test(scheduler):
        release = threading.Event()
        with pytest.raises(DeadlineExceeded):
            await scheduler.submit("fake", lambda: release.wait(5))
        await asyncio.sleep(0.1)
        assert scheduler.stuck and not scheduler.available
        with pytest.raises(Unavailable):
            await scheduler.submit("fake", lambda: None)
        release.set()
        await asyncio.sleep(0.1)
        assert scheduler.available

    run(test, deadline=0.1, stuck_after=0.15)


def test_close_releases_waiting_callers():
    async def test(scheduler):
        gate = closed_gate()
        first = submit(scheduler, gate, "first")
        await entered(gate)
        waiting = submit(scheduler, gate, "waiting")
        await asyncio.sleep(0)
        await scheduler.close()
        with pytest.raises(Unavailable):
            await waiting
        gate.release.release()
        first.cancel()

    run(test)
