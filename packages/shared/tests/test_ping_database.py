"""m-25377742: the health probe's connection gives up on its own (`session.ping_database`)."""

from __future__ import annotations

import socket
import time
from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from qualify_shared.db import session


@pytest.fixture(autouse=True)
def fresh_ping_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "_ping_engine", None)


@pytest.fixture
def silent_server() -> Iterator[int]:
    """Accepts the TCP connection (kernel backlog) and never says a word."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        yield server.getsockname()[1]


def test_a_server_that_never_answers_fails_within_the_timeout(
    monkeypatch: pytest.MonkeyPatch, silent_server: int
) -> None:
    monkeypatch.setenv(
        "QUALIFY_APP_DSN", f"postgresql+psycopg://u:p@127.0.0.1:{silent_server}/qualify"
    )
    monkeypatch.setattr(session, "PING_TIMEOUT_SECONDS", 2)  # libpq's minimum
    started = time.monotonic()
    with pytest.raises(OperationalError):
        session.ping_database()
    assert time.monotonic() - started < 10


def test_its_limits_stay_on_their_own_unpooled_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, object]] = []
    monkeypatch.setattr(session, "create_engine", lambda dsn, **kwargs: built.append(kwargs))
    monkeypatch.setattr(session, "_engine", None)
    session._get_ping_engine()
    session._get_engine()
    probe, ordinary = built
    assert probe["poolclass"] is session.NullPool
    limits = probe["connect_args"]
    assert limits["connect_timeout"] == 5 and limits["keepalives"] == 1  # type: ignore[index]
    assert limits["options"] == "-c statement_timeout=5000"  # type: ignore[index]
    assert "connect_args" not in ordinary


@pytest.mark.db
def test_a_real_server_accepts_the_probe_and_its_limits() -> None:
    session.ping_database()
    with session._get_ping_engine().connect() as conn:
        assert conn.execute(text("SHOW statement_timeout")).scalar() == "5s"
