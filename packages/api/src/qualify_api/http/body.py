"""Reading the body of a public, unauthenticated POST without trusting its size or speed."""

from __future__ import annotations

import asyncio
from typing import Final

from fastapi import HTTPException, Request

#: Every sender here posts at most 1 MiB in one go; a body slower than this is not one.
BODY_TIMEOUT_SECONDS: Final = 10.0


async def read_body(request: Request, max_bytes: int) -> bytes:
    """The raw body, exactly as received. `413` as soon as it passes `max_bytes`, without
    reading the rest; `408` when it is not complete in `BODY_TIMEOUT_SECONDS`."""
    body = bytearray()
    try:
        async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
            async for chunk in request.stream():
                if len(body) + len(chunk) > max_bytes:
                    raise HTTPException(status_code=413, detail="payload too large")
                body += chunk
    except TimeoutError as exc:
        raise HTTPException(status_code=408, detail="body too slow") from exc
    return bytes(body)
