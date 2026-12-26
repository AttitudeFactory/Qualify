"""E2E-only: the Claude client of «Cuéntanos cómo vendes» (m-25414545). It plans a menu
with the first sentences of what the owner wrote; the checks, the daily limit and the ledger
are the real ones. A text with «falla» fails like the network does."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any


class _Claude:
    def __init__(self) -> None:
        self.messages = self

    def count_tokens(self, **_kwargs: Any) -> Any:
        return SimpleNamespace(input_tokens=1_000)

    def create(self, **kwargs: Any) -> Any:
        from qualify_api.whatsapp.menus.propose_ai import TOOL_NAME

        sent = str(kwargs["messages"])
        time.sleep(3)  # the waiting step is seen, and can be cancelled
        if "falla" in sent:
            raise ConnectionError("e2e")

        def answer(role: str, *quotes: str, label: str = "", missing: tuple[str, ...] = ()) -> Any:
            return {"role": role, "label": label, "quotes": [*quotes], "missing": [*missing]}

        plan: dict[str, Any] = {
            "food": False,
            "answers": [
                answer("order"),
                answer("hours", "Atiendo de lunes a sábado de 9 a 6."),
                answer("delivery", "Mando a todo Medellín.", missing=("duration",)),
            ],
            "products": [],
            "form": [
                {"kind": "product", "label": "Producto", "required": True, "options": []},
                {"kind": "choice", "label": "Talla", "required": True, "options": ["S", "M", "L"]},
            ],
        }
        if "'image'" in sent:
            quote = "Cambios dentro de los 5 días."
            plan["answers"].append(answer("info", quote, label="Cambios"))
            plan["products"] = [
                {"name": name, "price_text": price, "evidence": f"{name} {price}"}
                for name, price in (("Blusa de lino", "$60.000"), ("Falda larga", "$75.000"))
            ]
        return SimpleNamespace(
            id=f"msg_e2e_{time.time_ns()}",
            model="claude-sonnet-5-6",
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=1_000, output_tokens=200),
            content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=plan)],
        )


def install() -> None:
    from qualify_api.whatsapp.menus import propose_ai

    # Before `menu_proposals` is imported: it takes this name as its default.
    propose_ai.claude_client = lambda _key: _Claude()
