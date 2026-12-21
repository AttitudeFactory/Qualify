"""This server process, as a token — for state that outlives it.

Reflex saves each tab's state to disk between events and restarts (deploy/
docker-compose.prod.yml: one worker, no Redis), so a «busy» flag written by a process that
was killed mid-work comes back after the restart with nothing running behind it. A flag
whose token is not `PROCESS` belongs to work that died with its process. With several
workers a token per process would not be enough: the flag would need shared state."""

from __future__ import annotations

from uuid import uuid4

PROCESS = uuid4().hex
