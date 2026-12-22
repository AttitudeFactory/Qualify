"""What becomes of a proposal before it is drawn (m-25042555). Pure and free: no network, no
money, and the same answer always gives the same candidates, so a retry never changes one.

A proposal falls only for its drawing or its contrast. Everything else is settled here:

- **A name that fails is changed** (`own_words`) for a neutral one that says how the style looks
  (`brand_style_names`), different from every other name of the round.
- **A phrase that fails is removed** (`own_words`, `without`): a tag that breaks a rule, or that
  its recipe does not hold, is not drawn, and a ribbon left with fewer than `MIN_RIBBON` phrases
  is not either. No tag is a valid result.
- **The proposals of a round differ in composition** (`prepare`). The library has three recipes
  for the product and three for the story: every product recipe is used before one is repeated,
  and no two proposals share both. The proposal keeps the recipe it chose when that holds;
  otherwise it takes another one that draws its content; the story's are shared
  out the same way. The colours, the letters and the components are never touched.
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import product
from typing import Any, Final

from qualify_creative.brand_system.compile import compile_to_v0
from qualify_creative.brand_system.content_fit import content_problems, fitting_recipes
from qualify_creative.brand_system.library import load_library
from qualify_creative.brand_system.model_v1 import PIECES
from qualify_creative.brand_system.proposals import (
    CUTOUT_FRAMES,
    LOGO_OPAQUE,
    NOT_FOR_TITLES,
    SAMPLE_PIECES,
    story_photos,
)
from qualify_creative.brand_system.validator import phrase_facts, validate_v1
from qualify_creative.layer_spec.text_rules import normalise

from qualify_api.creative.brand_style_names import LONGEST, SHORTEST, neutral_names
from qualify_api.creative.brand_style_rounds import ROUND_MODEL_ID
from qualify_api.creative.brand_style_samples import (
    StyleInputs,
    sample_content,
    stand_ins,
    untitled,
)
from qualify_api.creative.brand_style_texts import name_problems, phrase_problems

#: A ribbon that repeats one phrase says nothing: with fewer than these it is not drawn.
MIN_RIBBON: Final = 2
MAX_RIBBON: Final = 3
_LONGEST: Final = {"etiqueta": 26, "cinta": 28}
#: A photo drawn larger than this looks blurred: 900 px across the whole canvas.
MAX_ENLARGED: Final = 1.2


class CandidateRefused(Exception):
    """The candidate is discarded, with why."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


# --- the words ----------------------------------------------------------------------------

#: The slot of a style's name among the texts of a candidate. No piece draws it.
NAME: Final = "nombre"


def drawn_words(doc: Mapping[str, Any]) -> dict[str, str]:
    """The phrases of a candidate that a piece draws and the model wrote."""
    tone = doc["tone"]
    words = {f"etiqueta_{piece}": text for piece, text in (tone.get("tags") or {}).items()}
    return words | {f"cinta_{i}": text for i, text in enumerate(tone.get("ticker") or [], 1)}


def without(doc: Mapping[str, Any], slots: Collection[str]) -> dict[str, Any]:
    """The candidate without those phrases (`drawn_words`), and without any for its ribbon when
    too few are left: the template draws no empty ribbon. How the style paints one stays, for the
    pieces that bring their own phrases."""
    kept = {slot: text for slot, text in drawn_words(doc).items() if slot not in slots}
    ribbon = [text for slot, text in kept.items() if slot.startswith("cinta_")]
    new = copy.deepcopy(dict(doc))
    new["tone"]["tags"] = {
        slot.removeprefix("etiqueta_"): text
        for slot, text in kept.items()
        if slot.startswith("etiqueta_")
    }
    new["tone"]["ticker"] = ribbon if len(ribbon) >= MIN_RIBBON else []
    return new


def own_words(
    raw: Mapping[str, Any], inputs: StyleInputs, neutral: str | None
) -> tuple[dict[str, Any], list[str]]:
    """The proposal without the phrases that break a rule of ours, called `neutral` if its name
    breaks one, and why each one went."""
    doc = copy.deepcopy(dict(raw))
    tone = doc["tone"]
    tags, ribbon = tone.get("tags"), tone.get("ticker")
    tone["tags"] = dict(tags) if isinstance(tags, Mapping) else {}
    tone["ticker"] = list(ribbon) if isinstance(ribbon, list) else []
    owner, support, brand = inputs.owner_data(), inputs.support(), inputs.brand_context()
    why: dict[str, list[str]] = {}
    name = doc.get("name")
    if not isinstance(name, str) or not SHORTEST <= len(name.strip()) <= LONGEST:
        why[NAME] = ["it is missing, too short or too long"]
    else:
        why[NAME] = phrase_facts(NAME, name, brand) + name_problems(name, owner, support)
    if why[NAME] and neutral:
        doc["name"] = neutral
    for slot, text in drawn_words(doc).items():
        kind, _, where = slot.partition("_")
        if not isinstance(text, str) or not 2 <= len(text.strip()) <= _LONGEST[kind]:
            why[slot] = ["it is empty, too short or too long"]
        elif kind == "etiqueta" and where not in PIECES:
            why[slot] = ["no such piece"]
        elif kind == "cinta" and int(where) > MAX_RIBBON:
            why[slot] = ["too many phrases"]
        else:
            why[slot] = phrase_facts(slot, text, brand) + phrase_problems(text, owner, support)
    bad = {slot for slot, reasons in why.items() if reasons}
    return without(doc, bad), [f"{slot}: {reason}" for slot in why for reason in why[slot]]


# --- one candidate ------------------------------------------------------------------------


def check_candidate(raw: Any, inputs: StyleInputs, *, logo: str, library_version: int) -> Any:
    """The proposal, once the validator and our own rules accept it. Raises `CandidateRefused`."""
    if not isinstance(raw, dict):
        raise CandidateRefused(["json: the proposal could not be read"])
    proposal, problems = validate_v1(raw, inputs.brand_context(), library_version=library_version)
    if proposal is None:
        raise CandidateRefused(problems)
    problems = []
    if logo == LOGO_OPAQUE and raw["components"]["logo"]["variant"] == "plain":
        problems.append("logo: an opaque logo drawn without its badge")
    if inputs.hero.cut is None and raw["components"]["product_frame"]["variant"] in CUTOUT_FRAMES:
        problems.append("frame: it needs a cutout and the product has none")
    if raw["typography"]["display"]["family"] in NOT_FOR_TITLES:
        problems.append("font: display: the digits of a price touch each other in it")
    if problems:
        raise CandidateRefused(problems)
    return proposal


def compiled(
    proposal: Any,
    inputs: StyleInputs,
    created_at: datetime,
    library_version: int,
    prompt_version: str,
) -> dict[str, Any]:
    return compile_to_v0(
        proposal,
        library_version=library_version,
        brand=inputs.business_name,
        model=ROUND_MODEL_ID,
        prompt_version=prompt_version,
        created_at=created_at.isoformat(),
    )


@dataclass(frozen=True)
class ReadyStyle:
    """A candidate compiled, with what each of its samples draws."""

    document: dict[str, Any]
    contents: Mapping[str, Mapping[str, Any]]


def fit_candidate(
    raw: dict[str, Any],
    proposal: Any,
    inputs: StyleInputs,
    *,
    created_at: datetime,
    library_version: int,
    prompt_version: str,
) -> ReadyStyle:
    """The candidate, once its recipes hold what the business has: the price whole, the tags, and
    the name of each product. A name so long that no recipe of the library takes it in this style's
    letters is not the candidate's fault: its samples draw another product of the round, or none
    of the names. Free. Raises `CandidateRefused`.

    Not measured here: a description that is too long is left out, and no recipe needs one (the
    template draws the rest without it). No sample has hours. A proposal only uses the closed list
    of fonts (validator), and `content_fit` says nothing of a brand's own."""
    document = compiled(proposal, inputs, created_at, library_version, prompt_version)
    contents: dict[str, Mapping[str, Any]] = {}
    problems: list[str] = []
    for piece in SAMPLE_PIECES:
        own = sample_content(inputs, piece, doc=raw, document=document)
        rest = content_problems(document, piece, untitled(own))
        name = [p for p in content_problems(document, piece, own) if p not in rest]
        problems += rest
        if name and _another_takes(document, piece, own, raw, library_version):
            problems += name
        contents[piece] = own
        if name:
            others = [
                sample_content(inputs, piece, doc=raw, document=document, photo=photo)
                for photo in stand_ins(inputs, piece)
            ]
            fits = [c for c in others if not content_problems(document, piece, c)]
            contents[piece] = next(iter(fits), untitled(own))
    if problems:
        raise CandidateRefused([f"fit: {problem}" for problem in dict.fromkeys(problems)])
    return ReadyStyle(document, contents)


def _another_takes(
    document: Mapping[str, Any],
    piece: str,
    content: Mapping[str, Any],
    raw: Mapping[str, Any],
    library_version: int,
) -> bool:
    """Whether another recipe of the library holds `content` in this style. The second product
    piece picks from the recipes of the first: `product_hero.center`."""
    kind = raw["recipes"][piece].split(".")[0]
    own = {**document, "recipes": {kind: document["recipes"][piece]}}
    found = fitting_recipes(own, kind, content, library_version=library_version)
    return any(not problems for problems in found.values())


@dataclass(frozen=True)
class Maker:
    """What turns a document into a candidate, the same for a whole round."""

    inputs: StyleInputs
    logo: str
    library_version: int
    prompt_version: str
    created_at: datetime

    def ready(self, doc: dict[str, Any]) -> Candidate:
        """The document checked and compiled, without the tags its recipes do not hold. Raises
        `CandidateRefused`."""
        library = self.library_version
        proposal = check_candidate(doc, self.inputs, logo=self.logo, library_version=library)
        removed = [
            f"etiqueta_{piece}: it does not fit in {doc['recipes'][piece]}"
            for piece in SAMPLE_PIECES
            if self._too_long(doc, proposal, piece)
        ]
        if removed:
            doc = without(doc, {why.partition(":")[0] for why in removed})
            proposal = check_candidate(doc, self.inputs, logo=self.logo, library_version=library)
        fitted = fit_candidate(
            doc,
            proposal,
            self.inputs,
            created_at=self.created_at,
            library_version=library,
            prompt_version=self.prompt_version,
        )
        return Candidate(doc, fitted, tuple(removed))

    def _too_long(self, doc: dict[str, Any], proposal: Any, piece: str) -> bool:
        if piece not in doc["tone"]["tags"]:
            return False

        def problems(some: dict[str, Any], made: Any) -> int:
            document = compiled(
                made, self.inputs, self.created_at, self.library_version, self.prompt_version
            )
            content = sample_content(self.inputs, piece, doc=some, document=document)
            return len(content_problems(document, piece, untitled(content)))

        before = problems(doc, proposal)
        if not before:
            return False
        less = without(doc, {f"etiqueta_{piece}"})
        return problems(less, type(proposal).model_validate(less)) < before


@dataclass(frozen=True)
class Candidate:
    """A proposal as it will be drawn and stored."""

    doc: dict[str, Any]
    ready: ReadyStyle
    #: the texts that went, with why
    removed: tuple[str, ...] = ()
    #: what it is called if its name does not pass the check
    neutral: str | None = None

    @property
    def words(self) -> dict[str, str]:
        """What the model wrote and somebody reads: its phrases, and its name while it keeps it."""
        name = self.doc["name"]
        return drawn_words(self.doc) | ({NAME: name} if name != self.neutral else {})

    def without(self, slots: Collection[str], maker: Maker) -> Candidate:
        """The candidate without those texts of `words`. Raises `CandidateRefused`."""
        doc = without(self.doc, slots)
        if NAME in slots and self.neutral:
            doc["name"] = self.neutral
        return replace(maker.ready(doc), removed=self.removed, neutral=self.neutral)


# --- the round ----------------------------------------------------------------------------


def prepare(raws: Sequence[Any], maker: Maker, n: int) -> list[Candidate | CandidateRefused]:
    """The first `n` proposals of an answer, each one ready or refused, all of different composition
    as far as the library allows. They depend on the ones after them only in their neutral name,
    which is none of theirs."""
    seen = [style.get("nombre", "") for style in maker.inputs.seen]
    neutral, own = neutral_names(raws, seen), set[str]()
    out: list[Candidate | CandidateRefused] = []
    taken: list[Mapping[str, str]] = []
    for at, raw in enumerate(raws[:n]):
        try:
            if raw is not None and raw in raws[:at]:
                raise CandidateRefused(["repeated: the same proposal twice"])
            name = normalise(str(raw.get("name"))) if isinstance(raw, dict) else ""
            if name in own:  # two styles of a round are never called the same
                raw = {**raw, "name": ""}
            own.add(name)
            made = _composed(raw, taken, maker, neutral[at])
        except CandidateRefused as exc:
            out.append(exc)
            continue
        taken.append(made.doc["recipes"])
        out.append(made)
    return out


def _composed(
    raw: Any, taken: Sequence[Mapping[str, str]], maker: Maker, neutral: str | None
) -> Candidate:
    if not isinstance(raw, dict) or not _has_shape(raw):
        check_candidate(raw, maker.inputs, logo=maker.logo, library_version=maker.library_version)
        raise CandidateRefused(["schema: the proposal is not complete"])
    doc, removed = own_words(raw, maker.inputs, neutral)
    first: CandidateRefused | None = None
    for recipes in _compositions(doc["recipes"], taken, maker):
        try:
            made = maker.ready({**doc, "recipes": {**doc["recipes"], **recipes}})
            return Candidate(made.doc, made.ready, (*removed, *made.removed), neutral)
        except CandidateRefused as exc:
            first = first or exc
    try:  # nothing of the library holds it: refused for what its own choice has wrong
        maker.ready(doc)
    except CandidateRefused as exc:
        first = exc
    assert first is not None
    raise first


def _has_shape(raw: Mapping[str, Any]) -> bool:
    """Enough of a proposal to read its words and its recipes; the validator says the rest."""
    components, tone, recipes = (raw.get(key) for key in ("components", "tone", "recipes"))
    return (
        isinstance(tone, dict)
        and isinstance(components, dict)
        and isinstance(recipes, dict)
        and all(isinstance(recipes.get(piece), str) for piece in SAMPLE_PIECES)
    )


def _compositions(
    chosen: Mapping[str, str], taken: Sequence[Mapping[str, str]], maker: Maker
) -> Iterator[dict[str, str]]:
    """The recipes a proposal may take, best first: a product recipe the round has used the least,
    then a pair (product, story) nobody has, then what the proposal chose. A story that would
    enlarge its photo too much is only the proposal's own choice. A recipe that is not in the
    library is not guessed: the validator refuses it."""
    variants = load_library(maker.library_version).variants
    heroes, stories = (
        [v.id for v in variants if v.piece == kind] for kind in ("product_hero", "story")
    )
    own = tuple(chosen[piece] for piece in SAMPLE_PIECES)
    if not {*own[:2]} <= {*heroes} or own[2] not in stories:
        yield dict(zip(SAMPLE_PIECES, own, strict=True))
        return
    photo, sizes = maker.inputs.story, story_photos(maker.library_version)
    if photo.width and photo.height:
        by = {s: max(sizes[s][0] / photo.width, sizes[s][1] / photo.height) for s in stories}
        stories = [s for s in stories if by[s] <= max(MAX_ENLARGED, by[own[2]])]
    used = Counter(r["product_hero"] for r in taken)
    pairs = Counter((r["product_hero"], r["story"]) for r in taken)
    told = Counter(r["story"] for r in taken)

    def cost(option: tuple[str, str, str]) -> tuple[int, ...]:
        hero, alt, story = option
        changed = (hero != own[0], story != own[2], alt != own[1])
        return (used[hero], pairs[hero, story], told[story], *map(int, changed))

    options = [(h, a, s) for h, a, s in product(heroes, heroes, stories) if a != h]
    for option in sorted(options, key=cost):
        yield dict(zip(SAMPLE_PIECES, option, strict=True))
