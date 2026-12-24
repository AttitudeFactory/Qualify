"""Where Redis is. A leaf module: `config` reaches other modules, so importing it from a
module that `http` uses would close an import cycle (m-25398455)."""

from __future__ import annotations

import os


def redis_url() -> str:
    """Redis for the one-shot `state` jti (C-04.2), the refresh lock (C-03.4), and — since
    QUA-68 — the public-media token store (`publishing/media_token.py`)."""
    return os.environ.get("QUALIFY_REDIS_URL", "redis://localhost:6379/0")
