"""`POST /api/lark/events` — the Lark ticket bot's single callback (m-25369456): the URL
challenge, `im.message.receive_v1` and the card buttons (`card.action.trigger`) all arrive
here, encrypted and signed by Lark (`qualify_api.larkbot.bot`).

`413` over `MAX_EVENT_BYTES`, `401` for anything not verifiably from Lark, `200` with the
answer otherwise (Lark wants it within 3 s); the slow work runs after it as a background
task. The dependency raises until wired: an unconfigured deployment fails loudly.
"""

from __future__ import annotations

import functools

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from qualify_api.larkbot.bot import LarkTicketBot, Unauthorized

router = APIRouter(prefix="/api/lark", tags=["lark"])

MAX_EVENT_BYTES = 64 * 1024


def get_bot() -> LarkTicketBot:
    """Overridden at app startup (to `production_bot`) and in tests."""
    raise NotImplementedError("lark bot dependency is not configured")


@functools.cache
def build_production_bot() -> LarkTicketBot:
    """One bot per process (its Lark and Meegle token caches); a failure is not cached."""
    from qualify_api.larkbot.bot import production_bot  # noqa: PLC0415

    return production_bot()


@router.post("/events")
async def receive_event(
    request: Request,
    background: BackgroundTasks,
    bot: LarkTicketBot = Depends(get_bot),
) -> JSONResponse:
    body = await request.body()
    if len(body) > MAX_EVENT_BYTES:
        raise HTTPException(status_code=413, detail="payload too large")
    try:
        outcome = await run_in_threadpool(bot.handle, body, dict(request.headers))
    except Unauthorized as exc:
        raise HTTPException(status_code=401, detail="invalid event") from exc
    if outcome.job is not None:
        background.add_task(outcome.job)
    return JSONResponse(outcome.body)
