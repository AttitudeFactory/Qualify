"""The title that the program writes when no other can go on the image (m-25042550). It says
nothing that the owner did not: the product's name as they saved it, never cut; if there is no
product, or its name does not fit or is already beside it, `PROGRAM_TITLE`; and the business's name
only where that does not fit. When the title is all that the image says, the business's name goes
before `PROGRAM_TITLE`, which announces something that is not there. Never a sentence of theirs, an
offer, news, urgency, a question nor a promise.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from qualify_creative.layer_spec.text_rules import tokens

PROGRAM_TITLE = "Les contamos"
#: `image_assets.params`, only when it is so: the image's title is one of these.
PROGRAM_TITLE_PARAM = "layer_program_title"
#: The same in the provenance of today's layer (`piece_layers.prompt_version`).
PROGRAM_TITLE_SUFFIX = "+titulo-del-programa"


def program_titles(product: str, business: str, beside: Iterable[str]) -> Iterator[str]:
    """The titles, the best first; whoever draws them says which fits. `beside`: the image's other
    texts."""
    named = tokens(product)
    said = [words for text in beside if (words := tokens(text))]
    if named and not any(
        text[at : at + len(named)] == named for text in said for at in range(len(text))
    ):
        yield " ".join(product.split())
    ours = " ".join(business.split())
    yield from filter(None, (PROGRAM_TITLE, ours) if said else (ours, PROGRAM_TITLE))


__all__ = ["PROGRAM_TITLE", "PROGRAM_TITLE_PARAM", "PROGRAM_TITLE_SUFFIX", "program_titles"]
