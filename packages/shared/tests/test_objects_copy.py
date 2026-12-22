"""m-25388360: `ObjectGate.copy_object` — a copy inside one business, repeatable, never an
overwrite. All offline: the in-memory and directory stores, and a fake S3 client."""

from __future__ import annotations

import io
from typing import Any
from uuid import UUID

import pytest
from botocore.exceptions import ClientError

from qualify_shared.objects.config import R2Settings
from qualify_shared.objects.gate import DestinationConflict, ObjectGate, ObjectNotFound
from qualify_shared.objects.keys import TenantPrefixViolation
from qualify_shared.objects.local_dir import LocalDirObjectStore
from qualify_shared.objects.memory import MemoryObjectStore, ObjectLockedError
from qualify_shared.objects.s3 import R2ObjectStore

TENANT = UUID("11111111-1111-1111-1111-111111111111")
OTHER = UUID("22222222-2222-2222-2222-222222222222")
SOURCE = f"t/{TENANT}/generated/a/r1/video.mp4"
DESTINATION = f"t/{TENANT}/generated/b/copied-r1/video.mp4"


def _gate(data: bytes = b"video") -> tuple[ObjectGate, MemoryObjectStore]:
    store = MemoryObjectStore()  # `t/` locked, as in production
    store.put(SOURCE, io.BytesIO(data), "video/mp4")
    return ObjectGate(store), store


def test_the_copy_keeps_bytes_and_content_type_and_leaves_the_source() -> None:
    gate, store = _gate()
    gate.copy_object(TENANT, SOURCE, DESTINATION)
    assert store.objects[DESTINATION] == store.objects[SOURCE] == b"video"
    assert store.content_types[DESTINATION] == "video/mp4"


def test_repeating_a_copy_writes_nothing() -> None:
    gate, store = _gate()
    gate.copy_object(TENANT, SOURCE, DESTINATION)
    gate.copy_object(TENANT, SOURCE, DESTINATION)
    assert store.puts == [SOURCE, DESTINATION]


def test_an_object_of_another_size_at_the_destination_is_never_overwritten() -> None:
    held = b"a longer file"
    gate, store = _gate()
    store.put(DESTINATION, io.BytesIO(held), "video/mp4")
    with pytest.raises(DestinationConflict):
        gate.copy_object(TENANT, SOURCE, DESTINATION)
    assert store.objects[DESTINATION] == held


def test_only_sizes_are_compared_nothing_is_downloaded(monkeypatch) -> None:
    gate, store = _gate()
    gate.copy_object(TENANT, SOURCE, DESTINATION)

    def downloaded(key: str) -> str:
        raise AssertionError(f"downloaded {key}")

    monkeypatch.setattr(store, "sha256", downloaded)
    monkeypatch.setattr(store, "open", downloaded)
    gate.copy_object(TENANT, SOURCE, DESTINATION)


def _refused_copy(store: MemoryObjectStore, landed: bytes | None) -> None:
    """The next copy finds, after the first look, that `landed` took the key (or nothing
    did) and the bucket refuses it — another copy at the same time, or a lost answer."""

    def copy(source_key: str, destination_key: str) -> None:
        if landed is not None:
            store.put(destination_key, io.BytesIO(landed), "video/mp4")
        raise ObjectLockedError("ObjectLockedByBucketPolicy")

    store.copy = copy  # type: ignore[method-assign]


def test_two_copies_at_once_the_one_the_lock_refuses_succeeds() -> None:
    gate, store = _gate()
    _refused_copy(store, b"video")
    gate.copy_object(TENANT, SOURCE, DESTINATION)
    assert store.objects[DESTINATION] == b"video"


@pytest.mark.parametrize("landed", [None, b"a longer file"])
def test_a_failed_copy_without_the_same_object_keeps_the_stores_error(
    landed: bytes | None,
) -> None:
    gate, store = _gate()
    _refused_copy(store, landed)
    with pytest.raises(ObjectLockedError):
        gate.copy_object(TENANT, SOURCE, DESTINATION)


def test_a_missing_source_is_said_so() -> None:
    gate, store = _gate()
    with pytest.raises(ObjectNotFound):
        gate.copy_object(TENANT, f"t/{TENANT}/generated/a/r1/gone.mp4", DESTINATION)
    assert DESTINATION not in store.objects


@pytest.mark.parametrize(
    ("source", "destination"),
    [
        (SOURCE, f"t/{OTHER}/generated/b/video.mp4"),
        (f"t/{OTHER}/generated/a/r1/video.mp4", DESTINATION),
        (SOURCE, f"gallery/{TENANT}/b/video.mp4"),  # copies are written under t/ only
        (SOURCE, f"t/{TENANT}/../{OTHER}/video.mp4"),
    ],
)
def test_keys_outside_the_business_are_refused_in_both_directions(
    source: str, destination: str
) -> None:
    gate, store = _gate()
    store.put(f"t/{OTHER}/generated/a/r1/video.mp4", io.BytesIO(b"theirs"), "video/mp4")
    before = dict(store.objects)
    with pytest.raises(TenantPrefixViolation):
        gate.copy_object(TENANT, source, destination)
    assert store.objects == before


def test_the_directory_store_copies_too(tmp_path) -> None:
    store = LocalDirObjectStore(tmp_path)
    store.put(SOURCE, io.BytesIO(b"video"), "video/mp4")
    gate = ObjectGate(store)
    gate.copy_object(TENANT, SOURCE, DESTINATION)
    gate.copy_object(TENANT, SOURCE, DESTINATION)
    assert store.open(DESTINATION).read() == b"video"
    with pytest.raises(ObjectNotFound):
        store.copy(f"t/{TENANT}/nothing", f"t/{TENANT}/x")


class _CopyClient:
    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def copy_object(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)
        if self.error:
            raise ClientError({"Error": {"Code": self.error, "Message": "x"}}, "CopyObject")


def _r2(client: _CopyClient) -> R2ObjectStore:
    settings = R2Settings("https://example.invalid", "key", "secret", "bucket")
    return R2ObjectStore(settings, client=client)


def test_r2_copies_server_side_keeping_the_source_metadata() -> None:
    client = _CopyClient()
    _r2(client).copy(SOURCE, DESTINATION)
    # no MetadataDirective: the default copies content type and metadata
    assert client.calls == [
        {
            "Bucket": "bucket",
            "Key": DESTINATION,
            "CopySource": {"Bucket": "bucket", "Key": SOURCE},
        }
    ]


def test_r2_maps_a_missing_source_and_lets_other_errors_out() -> None:
    with pytest.raises(ObjectNotFound):
        _r2(_CopyClient("NoSuchKey")).copy(SOURCE, DESTINATION)
    with pytest.raises(ClientError):
        _r2(_CopyClient("AccessDenied")).copy(SOURCE, DESTINATION)
