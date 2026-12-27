"""Keep the objects loaded at startup out of later full garbage collections (m-25414577).

The backend holds some 630,000 objects from start-up that are almost never freed, and every
generation 2 collection walked them all, 240-600 ms each time. `gc.freeze()` moves them to a
permanent generation the collector does not visit. Thresholds are left as they are.
"""

from __future__ import annotations

import gc
import logging
import time

logger = logging.getLogger(__name__)

_frozen = False


def freeze_startup_objects() -> int | None:
    """Collect, then freeze what survived; once per process.

    Returns the number of frozen objects, or None when it had already run. Collecting first
    keeps start-up garbage from being frozen with the rest, where it would never be freed.
    """
    global _frozen
    if _frozen:
        return None
    _frozen = True
    started = time.perf_counter()
    gc.collect()
    gc.freeze()
    elapsed_ms = (time.perf_counter() - started) * 1000
    count = gc.get_freeze_count()
    logger.info("startup_gc: froze %d objects in %.0f ms (m-25414577)", count, elapsed_ms)
    return count
