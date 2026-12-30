"""E2E-only: the Claude client of «¿Qué quieres cambiar?» (m-25434965). The test writes in
`menu-map-ai-answer` (in `QUALIFY_E2E_SWITCHES`) what it answers and how many seconds it takes, and
reads in `menu-map-ai-asked` one line per call; without an answer it fails like the network does.
The rules that apply the answer, the daily limit and the ledger are the real ones."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any


class _Claude:
    def __init__(self) -> None:
        self.messages = self

    def count_tokens(self, **_kwargs: Any) -> Any:
        return SimpleNamespace(input_tokens=1_000)

    def create(self, **_kwargs: Any) -> Any:
        from qualify_api.whatsapp.menus.edit_ai import TOOL_NAME

        folder = Path(os.environ["QUALIFY_E2E_SWITCHES"])
        with (folder / "menu-map-ai-asked").open("a", encoding="utf-8") as asked:
            asked.write("1\n")
        said = folder / "menu-map-ai-answer"
        if not said.exists():
            raise ConnectionError("e2e")
        answer = json.loads(said.read_text(encoding="utf-8"))
        time.sleep(answer.pop("seconds"))
        return SimpleNamespace(
            id=f"msg_e2e_{time.time_ns()}",
            model="claude-sonnet-5-6",
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=1_000, output_tokens=200),
            content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=answer)],
        )


def install() -> None:
    from qualify_api.whatsapp.menus import edit_ai

    edit_ai.claude_client = lambda *_args, **_kwargs: _Claude()
