"""Who wrote what a publication is about (m-25192166)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from qualify_creative.angles import AngleProduct, CreativeAngle, angle_brief, preset_by_key
from qualify_creative.schemas import MediaInputs

from qualify_api.creative.service import _brief_row, brief_from_row
from qualify_api.creative.topic_source import owned, topic_words

PRODUCT = AngleProduct(uuid4(), "Jugo de mango")
TYPED = "Jugo de mango. No apto para diabéticos."
CARD = "Un jugo de mango bien frío, hecho con fruta orgánica del Tolima. Ideal para la tarde."


def _owned(field: str, **over: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return owned(field, **{"typed": (TYPED,), "unsure": (), "proposed": (CARD,), **over})


@pytest.mark.parametrize(
    ("field", "typed", "unsure"),
    [
        (CARD, (TYPED,), ()),  # a card as it is: only what it was written from
        (f"{CARD} Pide por WhatsApp.", (TYPED, "Pide por WhatsApp."), ()),
        # changed in part: «fruta orgánica» is still the model's
        (
            "Un jugo de mango con fruta orgánica de mi finca. Ideal para la tarde.",
            (TYPED,),
            ("Un jugo de mango con fruta orgánica de mi finca.",),
        ),
        ("Orgánica del Tolima.", (TYPED,), ("Orgánica del Tolima.",)),
        ("Abrimos el domingo.", ("Abrimos el domingo.",), ()),  # nothing of the card is left
        ("", (), ()),
    ],
)
def test_only_what_the_owner_wrote_is_theirs(field: str, typed: Any, unsure: Any) -> None:
    assert _owned(field) == (typed, unsure)


def test_with_no_proposal_every_word_is_the_owner_s() -> None:
    assert _owned(CARD, typed=(), proposed=()) == ((CARD,), ())


def test_a_proposed_angle_is_nobody_s_and_an_old_brief_does_not_say() -> None:
    brief = angle_brief(
        angle=CreativeAngle(
            position=1, title="Para la tarde", scene="una mesa", composition="de cerca"
        ),
        preset=preset_by_key("escena_producto"),
        product=PRODUCT,
        brand_id=uuid4(),
    )
    assert topic_words(brief) == ((), ())
    stored = _brief_row(uuid4(), uuid4(), brief)
    assert brief_from_row(stored).media.topic_typed == ()
    stored.media = {k: v for k, v in stored.media.items() if not k.startswith("topic_")}
    assert topic_words(brief_from_row(stored)) == ((), (brief.topic,))
    typed = brief.model_copy(update={"media": MediaInputs(topic_typed=("Hola",))})
    assert topic_words(typed) == (("Hola",), ())
