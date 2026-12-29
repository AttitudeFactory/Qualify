"""The mark a screen puts around whatever publishes, schedules or approves (m-25435800).

Inside it, the services check, fresh, that the session's login is still a member of the
business (`qualify_api.tenancy.acting.require_acting_member`). A session with no usable
login is refused: the block does not run.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from qualify_api.auth import NotAMember
from qualify_api.tenancy.acting import acting_login

from .tenant import tenant_uuid


@contextmanager
def acting_session(auth_user_id: str) -> Iterator[None]:
    """Mark the session's login (`AuthState._auth_user_id`) as acting inside the block.
    Raises `NotAMember` when it is missing or not a UUID."""
    login = tenant_uuid(auth_user_id)
    if login is None:
        raise NotAMember()
    with acting_login(login):
        yield
