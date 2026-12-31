"""E2E-only: the Claude client of «Proponer desde mis publicaciones» (m-25446178). It answers
with fragments of the texts it was sent and leaves one axis without evidence; the texts, the
checks, the daily limit and the ledger are the real ones."""

from __future__ import annotations

import re
import time
from types import SimpleNamespace
from typing import Any


class _Claude:
    def __init__(self) -> None:
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        from qualify_api.creative.tone_proposal import TOOL

        sent = re.findall(
            r"<publicacion[^>]*>(.*?)</publicacion>", kwargs["messages"][0]["content"]
        )
        time.sleep(3)  # the waiting text is seen, and a second press can be tried

        def axis(value: int, reason: str, text: str = "") -> dict[str, Any]:
            fragment = " ".join(text.split()[:6])
            return {"value": value, "reason": reason, "fragment": fragment}

        answer = {
            "formal_casual": axis(90, "Tuteas y saludas como a un vecino de siempre.", sent[0]),
            "sober_enthusiastic": axis(75, "Escribes con energía y das las gracias.", sent[2]),
            "technical_plain": axis(50, ""),
            "brief_elaborate": axis(10, "Vas al grano, en una sola frase.", sent[1]),
        }
        return SimpleNamespace(
            id=f"msg_e2e_{time.time_ns()}",
            model="claude-sonnet-5-6",
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=1_000, output_tokens=200),
            content=[SimpleNamespace(type="tool_use", name=TOOL, input=answer)],
        )


def install() -> None:
    from dataclasses import replace

    from qualify_api.creative.tone_proposal import ToneProposalService

    real = ToneProposalService.production
    ToneProposalService.production = staticmethod(
        lambda: replace(real(), client_factory=lambda _key: _Claude())
    )
