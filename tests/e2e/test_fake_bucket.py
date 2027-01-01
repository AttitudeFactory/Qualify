"""pytest's own process stores in the fake bucket (m-25460583), no browser needed.

`just e2e` runs it, and `packages/shared/tests/test_real_bucket_guard.py` runs it with fake
keys and without the root `conftest.py`.
"""

from __future__ import annotations

import io

from qualify_shared.objects.config import R2Settings
from qualify_shared.objects.local_dir import LocalDirObjectStore
from qualify_shared.objects.s3 import R2ObjectStore


def test_the_store_of_this_process_is_the_fake_bucket() -> None:
    store = R2ObjectStore(R2Settings.from_env())
    assert isinstance(store, LocalDirObjectStore)  # checked first: nothing else is written to
    store.put("t/probe.txt", io.BytesIO(b"probe"), "text/plain")
