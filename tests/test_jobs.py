import threading
import time

import pytest

from redherring import jobs
from redherring.models import ProspectusScan, ResponseStatus


def test_slow_work_returns_processing_then_result():
    gate = threading.Event()

    def work():
        jobs.progress("prospectus downloaded")
        gate.wait(5)
        return ProspectusScan(notes=["done"])

    first = jobs.run_or_defer(("t", "slow"), work, ProspectusScan, "Acme", eta_s=60, budget_s=0.2)
    assert first.status == ResponseStatus.PROCESSING and first.job is not None
    assert first.job.done == ["prospectus downloaded"] and "Acme" in first.notes[0]
    gate.set()
    time.sleep(0.2)
    second = jobs.run_or_defer(("t", "slow"), work, ProspectusScan, "Acme", budget_s=1)
    assert second.status == ResponseStatus.OK and second.notes == ["done"]


def test_fast_work_returns_directly_and_errors_propagate():
    r = jobs.run_or_defer(("t", "fast"), lambda: ProspectusScan(), ProspectusScan, "x")
    assert r.status == ResponseStatus.OK

    def boom():
        raise ValueError("bad")

    with pytest.raises(ValueError):
        jobs.run_or_defer(("t", "boom"), boom, ProspectusScan, "x", budget_s=1)
    assert ("t", "boom") not in jobs._JOBS
