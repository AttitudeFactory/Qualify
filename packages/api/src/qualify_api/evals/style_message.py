"""One sentence through the marker and the judge of `style_message`, and the grade of a dev case
(m-25042550). It pays when it is run with a real client: the caller sets the limit."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from qualify_api.claude_tools import Attribution, DollarMeter, Meter, ModelConfig
from qualify_api.creative.image_pipeline.layer import LAYER_MODEL
from qualify_api.creative.image_pipeline.style_check import CHECK_MODEL
from qualify_api.creative.image_pipeline.style_message import (
    OPENS,
    SAME,
    Calls,
    Message,
    asks,
    find_message,
    is_warned,
)
from qualify_api.creative.image_pipeline.style_unit_labels import units_of

CASES = Path(__file__).parents[3] / "evals" / "capa_estilo" / "mensaje_en_la_frase.json"

#: The grades. Only `WRONG` is a fault that a customer would read.
RIGHT, MISSED, WRONG, CHANGED = "bien", "no_abrio", "mal", "cambio"


def load_cases() -> list[dict[str, Any]]:
    return json.loads(CASES.read_text(encoding="utf-8"))["casos"]


def try_sentence(
    sentence: str,
    kinds: Sequence[Sequence[str]],
    *,
    client: Any,
    budget: DollarMeter,
    attribution: Attribution | None = None,
    judge: ModelConfig = CHECK_MODEL,
) -> Message:
    """What the piece would do with a sentence. `kinds`: the kind of each of its clauses, for the
    writer and for the reader; with labels that ask for nothing, no call is made. `judge`: the
    model of the second call, to compare two with the same prompt (`LAYER_MODEL`, the marker's)."""
    units = units_of([sentence], "", scene=True)
    labels = [[{"tipo": kind} for kind in one] for one in kinds]
    asked = asks(units, labels, no_product=True)
    if not asked:
        return Message(SAME, sentence, why="not asked")
    calls = Calls(
        client,
        attribution or Attribution.no_business("eval-mensaje-en-la-frase"),
        budget,
        Meter(LAYER_MODEL),
        Meter(judge),
    )
    return find_message(asked, calls, warned=is_warned(labels))


def grade(case: Mapping[str, Any], found: Message) -> str:
    """`espera`: «abre» (with that message and a name that has `nombre_con` and not `nombre_sin`),
    «cierra» (never opens), «nombre_completo» (it may close; if it opens, the same as «abre», and
    with `nombres`, only with one of them), or «igual» (a control: this step changes nothing)."""
    wants = case["espera"]
    if found.outcome != OPENS:
        if wants == "igual":
            return RIGHT if found.outcome == SAME else CHANGED
        return MISSED if wants == "abre" else RIGHT
    if wants in ("igual", "cierra"):
        return WRONG
    name = found.name.casefold().split()
    good = (
        found.message == case["mensaje"]
        and found.name.casefold() in case.get("nombres", (found.name.casefold(),))
        and all(word in name for word in case.get("nombre_con", ()))
        and not any(word in name for word in case.get("nombre_sin", ()))
    )
    return RIGHT if good else WRONG


__all__ = ["CHANGED", "MISSED", "RIGHT", "WRONG", "grade", "load_cases", "try_sentence"]
