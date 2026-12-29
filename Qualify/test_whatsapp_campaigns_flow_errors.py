"""m-25362558 — «Enviar» on a promotion whose template carries a form button: an
unpublished form and an unprepared send each say so, and «Enviar» never keeps spinning."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from qualify_api.whatsapp.campaigns import FlowNotSendable
from qualify_api.whatsapp.flow_token import FlowTokenUnavailable

from . import whatsapp_campaigns_state as state_module
from .whatsapp_campaigns_state import WhatsAppCampaignsState

TENANT = UUID("a0000000-0000-4000-8000-00000025a558")
CAMPAIGN = str(uuid4())


class _Context(SimpleNamespace):
    async def __aenter__(self) -> _Context:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def _scope(self) -> tuple[str, UUID | None, str]:
        return str(uuid4()), TENANT, "duena@negocio.co"

    async def _login(self) -> str:
        return str(uuid4())


def _context() -> _Context:
    return _Context(
        launching=False,
        campaigns=[SimpleNamespace(campaign_id=CAMPAIGN)],
        w_campaign_id="",
        wizard_open=False,
        detail_banner="",
        detail_banner_tone="info",
        w_error="",
        w_error_tone="info",
    )


@pytest.mark.parametrize(
    ("error", "message", "tone"),
    [
        (
            FlowNotSendable("the template's Flow is not published"),
            "El formulario de este mensaje todavía no está publicado. Publícalo y vuelve a "
            "enviar la promoción.",
            "warn",
        ),
        (
            FlowTokenUnavailable(),
            "No pudimos preparar el envío. Intenta en unos minutos; si sigue, escríbenos.",
            "error",
        ),
    ],
)
async def test_launch_errors_show_their_message_and_reset_the_button(
    monkeypatch: pytest.MonkeyPatch, error: Exception, message: str, tone: str
) -> None:
    def launch(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(state_module, "launch", launch)
    context = _context()
    await WhatsAppCampaignsState.launch_campaign.fn(context, CAMPAIGN)
    assert context.launching is False
    assert (context.detail_banner, context.detail_banner_tone) == (message, tone)
