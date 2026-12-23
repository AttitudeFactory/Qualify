"""What the owner advises or warns about goes on a piece copied, never written (m-25042550).

«Es peligroso mezclar cloro con vinagre» lost its warning as «Mezclar cloro y vinagre», and each
list of verbs and warnings let another one through. So nothing here tries to understand a
sentence: in an idea, every sentence of the owner's is taken as advice unless its shape says that
it is not (`_is_ours`, `_announces_only`), and a text that shares a word with it is

- **the sentence, whole** (`copied`): only capitals, spaces and the final full stop may change; or
- **a name of its subject** (`names`), beside the texts that say it all: «Cloro y vinagre»; or
- refused.

All the sentences go, in the owner's order: one may depend on another («Si no, …»). The code
places them (`whole`): the model only decides that the piece tells them. In a product's description
the same goes for what has the shape of an order (`of_a_product`), and nothing is placed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from qualify_creative.layer_spec.text_rules import tokens

from qualify_api.creative.image_pipeline.style_check import stated_words
from qualify_api.creative.image_pipeline.style_text_rules import announces

_DETERMINERS = frozenset(
    "el la los las un una unos unas mi mis tu tus su sus nuestro nuestra nuestros nuestras "
    "este esta estos estas".split()
)
_OF = frozenset({"de", "del"})
_LINKS = _OF | {"a", "al", "para", "en", "y", "e", "o"}
#: «El aguacate en la nevera» is an order without its verb; «Un rincón para leer en casa», not.
_PLACES = frozenset({"a", "al", "en"})
#: A sentence with one of these says more than what its shape shows.
_LIMITS = frozenset(
    "no nunca jamas sin ni tampoco solo solamente unicamente si salvo excepto menos antes despues "
    "hasta pero sino".split()
)
#: Before a verb, and never before a name.
_BEFORE_A_VERB = _LIMITS | {"se", "te", "le", "les", "me", "nos", "lo", "hay", "que"}
_INFINITIVE = re.compile(r"\w+(?:ar|er|ir)(?:l[aeo]s?|les?|se|te)?|\w+ndo")
_WITH_PRONOUN = re.compile(r"\w*[áéíóú]\w*(?:l[aeo]s?|les?|me|te|se)", re.IGNORECASE)
#: An order by its shape and not by its verb: «Lava la lana», «Enjuágalo», «Ponle».
_ORDER = re.compile(
    r"(?:^|, |; | y )(?:(?:no|nunca|jamas) "
    r"|(?!(?:para|sobre|entre|desde|toda?s?) )\w{2,}[ae]s? "
    r"(?:el|la|los|las|un|una|unos|unas|tu|tus|su|sus) "
    r"|(?:pon|da|haz|di|ten)(?:me|te|se)?l[aeo]s? )"
)
_ORDER_IT = re.compile(r"\w*[áéíóú]\w*[aeon]l[aeo]s?\b", re.IGNORECASE)
#: «Así dejamos el taller». Without that word it may be advice: «Evitamos el sol».
_WE = re.compile(r"(?:asi|hoy|aqui) \w+[aei]mos\b")
_OUR_WORK = r"(?:publicacion|post|historia|anuncio|imagen|titulo|texto)"
#: «Haz una publicación de los helechos»: it asks us for the piece, and advises nothing.
_ASKS_FOR_IT = re.compile(
    rf"(?:\w+ )?(?:un|una|el|la) {_OUR_WORK}\b|(?:pon|escribe|publica|di)(?: esto| asi)? ?:$"
)
#: The owner speaks to us, so their sentence cannot be drawn as it is.
_TO_US = re.compile(
    rf"^(?:quiero|queremos|quisiera|quisieramos|necesito|necesitamos)\b|\b{_OUR_WORK}\b"
)
_QUOTED = re.compile(r"[«“\"]([^»”\"]+)[»”\"]")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[\"«“¿¡(]*[A-ZÁÉÍÓÚÑÜ0-9])|\s*\n+\s*")


def sentences(text: str) -> list[str]:
    """The sentences of a text as they are written. In doubt, two are one."""
    return [s for part in _SENTENCE_END.split(text.strip()) if (s := " ".join(part.split()))]


def _one(text: str) -> str:
    return " ".join(tokens(text))


def _same(text: str) -> str:
    """A sentence without what may change in it."""
    text = " ".join(text.replace("|", " ").split()).removesuffix(".")
    return text[:1].casefold() + text[1:]


def _drawn(sentence: str) -> str:
    sentence = sentence[:1].upper() + sentence[1:]
    return sentence if sentence[-1:] in '.!?…:»”"' else f"{sentence}."


def _is_ours(sentence: str) -> bool:
    """What advises nothing: what the business does («Así dejamos el taller»), what it asks of us,
    or a heading of single words joined by «de», «para», «en»… («Un rincón para leer en casa»)."""
    words = tokens(sentence)
    said = " ".join(words)
    if _LIMITS.intersection(words) or ":" in words:
        return False
    placed = _PLACES.intersection(words) and not (words[0] in ("un", "una") and "para" in words)
    if _ASKS_FOR_IT.match(said) or _WE.match(said):
        return True
    starts = words[0] in _DETERMINERS or (
        words[0].endswith("s") and words[1:2] and words[1] in _LINKS
    )
    names = [i for i, w in enumerate(words) if w not in _LINKS | _DETERMINERS]
    alone = all(b - a > 1 for a, b in zip(names, names[1:], strict=False))
    return bool(starts and not placed and names and alone and all(w.isalnum() for w in words))


def _announces_only(sentence: str) -> bool:
    """«Cinco señales de que tu perro…»: it promises something and says nothing of it."""
    words = tokens(re.sub(r"\bno puede[n]? faltar\b", "", sentence, flags=re.IGNORECASE))
    asks = "?" in sentence or ":" in sentence
    return announces(sentence) and not asks and not _LIMITS.intersection(words)


@dataclass(frozen=True)
class Tips:
    """What the owner wrote for an idea, by sentences."""

    #: they go whole, all of them and in this order
    advice: tuple[str, ...] = ()
    #: they only announce: the piece may name their subject, and nothing else of them
    headings: tuple[str, ...] = ()
    #: «Un rincón para leer en casa»: they may go without where
    places: tuple[str, ...] = ()
    #: words that are not only of the advice: of the product's name and of the rest of a description
    elsewhere: frozenset[str] = frozenset()

    @classmethod
    def of(cls, told: Iterable[str]) -> Tips:
        advice, headings, places = [], [], []
        for text in told:
            # «Haz una publicación que diga «…»»: the rest is not for the piece
            asks = _ASKS_FOR_IT.match(_one(_QUOTED.sub("", text)))
            quoted = _QUOTED.findall(text) if asks else []
            for sentence in [s for part in quoted or [text] for s in sentences(part)]:
                if not stated_words(sentence) or _is_ours(sentence):
                    places.append(sentence)
                    continue
                (headings if _announces_only(sentence) else advice).append(sentence)
        return cls(tuple(advice), tuple(headings), tuple(places))

    @classmethod
    def of_a_product(cls, told: Iterable[str], names: Iterable[str]) -> Tips:
        """How to use or care for a product, in its description: what gives an order. The rest says
        what the product is, and may be said in part (`style_check.mixed`)."""
        said = [s for text in told for s in sentences(text)]
        advice = [s for s in said if _ORDER.search(f"{_one(s)} ") or _ORDER_IT.search(s)]
        rest = [*names, *(s for s in said if s not in advice)]
        return cls(tuple(advice), elsewhere=frozenset(w for t in rest for w in stated_words(t)))

    def whole(self) -> str:
        """The owner's advice as it is drawn."""
        return " ".join(map(_drawn, self.advice))

    def copied(self, text: str) -> range:
        """The sentences of the advice that a text is, whole and one after another."""
        said, all_ = [_same(s) for s in sentences(text)], [_same(s) for s in self.advice]
        if [_same(text)] == all_[:1] or not said:
            return range(len(all_[:1]) if said else 0)
        for i in range(len(all_) - len(said) + 1):
            if all_[i : i + len(said)] == said:
                return range(i, i + len(said))
        return range(0)

    def told_by(self, texts: Iterable[str]) -> bool:
        """Whether the texts of a piece, in their order, say all the advice in the owner's."""
        said = [i for text in texts for i in self.copied(text)]
        return list(dict.fromkeys(said)) == list(range(len(self.advice)))

    def meant_by(self, texts: Iterable[str]) -> bool:
        """Whether the model wrote something of the advice, and the owner wrote it for their
        customers: only then it is drawn."""
        if any(_TO_US.search(_one(sentence)) for sentence in self.advice):
            return False
        asked = stated_words(" ".join(self.advice))
        return any(asked & stated_words(text) for text in texts)

    def problems(self, texts: Mapping[str, str]) -> dict[str, str]:
        """Each text of a piece, by its slot, that shares a word with what the owner wrote: why it
        cannot stay, or "" when it only copies or names that. The rest are not here."""
        whole, out = self.told_by(texts.values()), {}
        for slot, text in texts.items():
            words = stated_words(text) - self.elsewhere
            near = [s for s in self.advice if words & stated_words(s)]
            if near:
                fine = whole and (self.copied(text) or any(names(text, s) for s in near))
                out[slot] = "" if fine else _CUT
            elif any(words & stated_words(s) for s in self.headings):
                if not any(_same(text) == _same(s) for s in self.headings):
                    named = any(names(text, s, heading=True) for s in self.headings)
                    out[slot] = "" if named else _HEADED
            elif any(_without_where(text, s) for s in self.places):
                out[slot] = ""
        return out


_CUT = (
    "it cuts, mixes or rewords what the owner advises: copy the owner's whole text, word for word, "
    "in one slot, and elsewhere only name its subject, with no verb"
)
_HEADED = "it says something of what the owner only announces: name its subject alone, with no verb"


def names(text: str, sentence: str, *, heading: bool = False) -> bool:
    """Whether a text only names what a sentence is about: words of it that go together there,
    none of which may be a verb. In doubt, it is one. A `heading` may be about doing something:
    «Lavar la lana» of «Trucos para lavar la lana», but not of «Errores al lavar la lana»."""
    said = [w for w in tokens(text.replace("|", " ")) if w.isalnum() or w == ","]
    pronouns = {tokens(w)[0] for w in re.findall(r"\w+", sentence) if _WITH_PRONOUN.fullmatch(w)}
    there = [w for w in tokens(sentence) if w.isalnum() or w == ","]
    parts: list[list[str]] = [[]]
    for word in said:
        if word in ("y", "e", ","):
            parts.append([])
        else:
            parts[-1].append(word)
    return bool(said) and all(
        _a_name(part, there, pronouns, heading) for part in parts if part or said
    )


def _without_where(text: str, sentence: str) -> bool:
    said, there = tokens(text.replace("|", " ")), tokens(sentence)
    return "para" in said and there[: len(said)] == said and there[len(said) :][:1] == ["en"]


def _a_name(part: Sequence[str], there: Sequence[str], pronouns: set[str], heading: bool) -> bool:
    if any(w in _LINKS - _OF for w in part):
        return False
    mine = [w for w in part if w not in _DETERMINERS | _OF]
    at = [i for i, w in enumerate(there) if w not in _DETERMINERS | _OF | {"a", "al"}]
    if not mine or part[-1] not in mine:
        return False
    for i in range(len(at) - len(mine) + 1):
        spots = at[i : i + len(mine)]
        if [there[s] for s in spots] == mine and _no_verb(spots, there, pronouns, heading):
            return True
    return False


def _no_verb(spots: Sequence[int], there: Sequence[str], pronouns: set[str], heading: bool) -> bool:
    for n, spot in enumerate(spots):
        word, before = there[spot], there[spot - 1] if spot else ""
        if not before or before in _BEFORE_A_VERB or word in pronouns or word[0].isdigit():
            return False  # a sentence may begin with its verb
        if _INFINITIVE.fullmatch(word) and before not in _DETERMINERS:
            if heading and n == 0 and before in ("para", "como"):
                continue
            return False
        if n + 1 == len(spots):
            break
        between = there[spot + 1 : spots[n + 1]]
        named = before in _DETERMINERS | _LINKS | {"con"}
        if not named or (between and between[0] in _DETERMINERS):
            return False  # «usa cloro», «talla el baño»
    return True


__all__ = ["Tips", "names", "sentences"]
