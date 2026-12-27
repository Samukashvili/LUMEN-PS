"""Run independent pieces of work on all processor cores."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor


def each(fn, items, workers=None):
    """Yield ``fn(item)`` in order.  Threads suffice: numpy and OpenCV release the lock."""
    pool = ThreadPoolExecutor(min(workers or 16, os.cpu_count() or 1))
    try:
        for f in [pool.submit(fn, i) for i in items]:
            yield f.result()
    finally:                                               # also when cancelled half-way
        pool.shutdown(wait=True, cancel_futures=True)
