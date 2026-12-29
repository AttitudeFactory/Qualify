"""m-25435800: the mark a screen puts around publishing, scheduling and approving."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest
from qualify_api.auth import NOT_A_MEMBER_MESSAGE, NotAMember
from qualify_api.tenancy.acting import current_acting_login

from . import publish_engine as engine
from .acting import acting_session
from .planner_provider import approve_error_message, planner_error_message
from .planner_state import MODE_ASSIGN, MODE_RESCHEDULE, schedule_plan_rows
from .publish_wizard_vm import STATUS_FAILED
from .test_campaigns_drawer import TENANT, _post, _row

LOGIN = uuid4()


def test_a_session_login_is_acting_inside_the_block() -> None:
    with acting_session(str(LOGIN)):
        assert current_acting_login() == LOGIN
    assert current_acting_login() is None


@pytest.mark.parametrize("login", ["", "not-a-uuid"])
def test_without_a_usable_login_the_block_is_refused(login: str) -> None:
    with pytest.raises(NotAMember), acting_session(login):
        pytest.fail("the block ran")


def test_a_refused_start_is_a_settled_failure_in_the_owners_words() -> None:
    assert engine.start_failure(NotAMember(), None) == (  # type: ignore[arg-type]
        STATUS_FAILED,
        NOT_A_MEMBER_MESSAGE,
        False,
    )


def test_the_planner_says_the_refusal_as_it_is() -> None:
    assert planner_error_message(NotAMember()) == NOT_A_MEMBER_MESSAGE
    assert approve_error_message(NotAMember()) == NOT_A_MEMBER_MESSAGE


def _plan(mode: str, login: str, seen: list[UUID | None]) -> tuple[int, list[str], str]:
    def schedule(*_args: object) -> int:
        seen.append(current_acting_login())
        return 1

    return asyncio.run(
        schedule_plan_rows(
            TENANT,
            [_row(_post())],
            mode=mode,
            event_id="",
            view_tz="UTC",
            goals=(),
            login=login,
            schedule=schedule,
            reschedule=schedule,
        )
    )


@pytest.mark.parametrize("mode", [MODE_ASSIGN, MODE_RESCHEDULE])
def test_scheduling_runs_with_the_login_acting(mode: str) -> None:
    seen: list[UUID | None] = []

    created, _planned, failure = _plan(mode, str(LOGIN), seen)

    assert (created, failure, seen) == (1, "", [LOGIN])


@pytest.mark.parametrize("mode", [MODE_ASSIGN, MODE_RESCHEDULE])
def test_scheduling_with_no_login_creates_nothing_and_says_why(
    mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[UUID | None] = []

    created, planned, failure = _plan(mode, "", seen)

    assert (created, planned, seen) == (0, [], [])
    assert failure.endswith(NOT_A_MEMBER_MESSAGE)
    assert not [record for record in caplog.records if record.levelname == "ERROR"]
