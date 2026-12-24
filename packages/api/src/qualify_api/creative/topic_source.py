"""Who wrote what a publication is about (m-25192166).

`ContentBrief.topic` may be the owner's, a proposal of a model's (`angles.angle_brief`) or a version
that «Mejorar mi texto» wrote and the owner then edited. What the owner typed proves what the piece
says; what a model wrote proves nothing. `MediaInputs.topic_typed` and `topic_unsure` keep it with
the brief, and nothing else may guess it: a product does not mean that the topic is a proposal.

Only what the text says when the publication is ordered counts: what the owner typed before and
took out, or a proposal replaced, says who wrote what is there and nothing else. A sentence that
they typed whole is theirs, and so is a new one that keeps nothing of a proposal. One that keeps
two words of it in a row, or that says only what it says, is of both, like a sentence of the
model's about something that they had typed: it proves nothing, but a warning in it is not lost."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from qualify_creative.layer_spec.text_rules import tokens
from qualify_creative.schemas import ContentBrief

from qualify_api.creative.image_pipeline.style_check import stated_words
from qualify_api.creative.image_pipeline.style_unit_labels import sentences_in


def _words(sentence: str) -> list[str]:
    return [word for word in tokens(sentence) if word[0].isalnum()]


def _stated(sentence: str) -> list[str]:
    """The stems of the words that state something, in their order."""
    return [stem for word in _words(sentence) for stem in stated_words(word)]


def owned(
    field: str, *, typed: Sequence[str], unsure: Sequence[str], proposed: Sequence[str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What is the owner's in `field`, and what is of both: sentences of `field`, never others.
    `proposed`: the texts of a model that it may come from; `typed` and `unsure`: what those were
    written from. When nothing of a proposal is left, the whole field is the owner's."""
    mine = [_words(s) for text in typed for s in sentences_in(text)]
    shared = [_words(s) for text in unsure for s in sentences_in(text)]
    before = {stem for text in (*typed, *unsure) for stem in _stated(text)}
    theirs = [s for text in proposed for s in sentences_in(text)]
    whole = [_words(s) for s in theirs]
    words = {stem for s in theirs for stem in _stated(s)}
    pairs = {pair for s in theirs for pair in pairwise(_stated(s))}
    new: list[str] = []
    both: list[str] = []
    left = True  # nothing of a proposal is in it
    for sentence in sentences_in(field):
        said = _stated(sentence)
        if _words(sentence) in mine:
            new.append(sentence)
        elif _words(sentence) in shared:
            both.append(sentence)
        elif _words(sentence) in whole:
            left = False
            if before.intersection(said):
                both.append(sentence)
        elif words.issuperset(said) or pairs.intersection(pairwise(said)):
            both.append(sentence)
        else:
            new.append(sentence)
    if left and not both:
        return ((field,) if field.strip() else ()), ()
    return tuple(dict.fromkeys(new)), tuple(dict.fromkeys(both))


def topic_words(brief: ContentBrief) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What the owner typed of a brief's topic, and what may be theirs. A brief from before this was
    kept does not say: its whole topic may be."""
    typed = brief.media.topic_typed
    if typed is None:
        return (), (brief.topic,)
    return typed, brief.media.topic_unsure


__all__ = ["owned", "topic_words"]
