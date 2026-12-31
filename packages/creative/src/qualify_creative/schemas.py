"""The contracts of the Brand Content Engine.

`CopyPayload` is the one that leaves the module: publishing and the future ads module
both consume it, which is why it is structured rather than a caption blob. An ad renders
primary text, headline and description in three different slots — handing downstream a
single string would force it to re-generate, losing the voice guarantee that is the whole
point of the engine.

Everything here is pure: no database, no clock, no network. Serialization is deterministic
so `render_prompt` can rely on byte-identical output for the cacheable prefix.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, NamedTuple, get_args
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError

from qualify_creative.ad_destination import (
    AdCTA,
    normalize_legacy_ad_cta,
    validate_ad_destination_url,
)
from qualify_creative.enums import (
    AdImageMode,
    AvatarSource,
    AwarenessLevel,
    BriefIntent,
    BriefObjective,
    ContentFormat,
    ContentKind,
    ContentType,
    EmojiPolicy,
    ImageRoute,
    Platform,
    SlideSource,
    SlideText,
    VideoEffect,
    VideoEngine,
    VoiceProfileStatus,
    VoiceSourceKind,
)
from qualify_creative.layer_spec.schema import LayoutId

# Meta renders these two in fixed-width slots; longer strings are truncated with an
# ellipsis in the ad unit, which reads as sloppy rather than as a design choice.
ADS_HEADLINE_MAX = 40
ADS_DESCRIPTION_MAX = 30
HOOK_MAX = 60
#: A hook and a CTA PRINTED on an image (the ad image, a template's outputs): what still
#: reads at a glance and fits the template's text ports (hook 60, cta 40) with room to
#: spare. Asked for in the prompt; the CTA came back at 46-57 characters without a
#: number to aim at (§ request 2026-10-08).
PRINTED_HOOK_MAX = 50
PRINTED_CTA_MAX = 32

#: A script is capped well below what the voice vendor reads in one request (Seed Speech
#: `byteplus_speech.MAX_TEXT_CHARS`), so a 60-second piece never gets near its limit.
SCRIPT_MAX = 2000
#: Target lengths a video / script can be asked for, in seconds.
DURATIONS_SECONDS = (5, 10, 15, 30, 45, 60)
#: Product images per brief — a carousel is at most 10 slides on Instagram.
MAX_PRODUCT_IMAGES = 10
#: Brand Kit elements (not the logo) one piece may draw on (§ request 2026-10-06).
MAX_BRAND_ELEMENTS = 6
AVATAR_PROMPT_MAX = 600
#: The presenter has no library (Seedance 2026-10-07, OmniHuman 2026-10-16): «Mujer» /
#: «Hombre» are a described synthetic person, with this description — what «Crear pieza»
#: and «Publicación del mes» (m-25121346) send as `avatar_prompt`.
PRESENTER_DESCRIPTIONS: dict[str, str] = {
    "female": "Mujer latina de unos 30 años, sonriente y cercana, ropa casual moderna.",
    "male": "Hombre latino de unos 30 años, sonriente y cercano, ropa casual moderna.",
}
#: The scene an advertising image asks the image model for ("a hand holding the glass,
#: the bar blurred behind").
SCENE_PROMPT_MAX = 600
#: The price a composition prints (`MediaInputs.price_line`, ticket 24803289) — the
#: catalog's label, short enough for a pill or the template's `price_line` port.
PRICE_LINE_MAX = 40
#: HeyGen's avatar engines: IV is the more natural, III costs about a third for stock
#: avatars (pricing_data v2) — the operator picks per piece.
AVATAR_ENGINES = ("avatar_iv", "avatar_iii")
#: A carousel on Instagram is 2 to 10 items (the closing slide counts as one).
CAROUSEL_MIN_SLIDES = 2
CAROUSEL_MAX_SLIDES = 10
#: A Galería slide (CM-6, m-24955927): who the medium belongs to — the business
#: (`business_media`) or one of its products (`product_media`).
GALLERY_ORIGIN_BUSINESS = "business"
GALLERY_ORIGIN_PRODUCT = "product"
GALLERY_ORIGINS = (GALLERY_ORIGIN_BUSINESS, GALLERY_ORIGIN_PRODUCT)
#: The longest stretch of a Galería video a slide takes: what Instagram plays in a
#: carousel (and the longest business video Galería keeps, D2).
GALLERY_SEGMENT_MAX_MS = 60_000
#: An animated carousel slide's length: Instagram plays a carousel video from 3 s, and
#: every Seedance family renders 5 and 10 (1.0 takes 2-12, 2.x 4-15).
SLIDE_SECONDS = (5, 10)
#: A part of a video by parts (ADR 44, VE-06; founder 2026-11-04): its length in the
#: joined video, 1 to 10 whole seconds (10 = the per-video ceiling, D5) — whole so the
#: `edit` cut keeps its ±0.5 s check.
PART_SECONDS = range(1, 11)
#: Seedance 2.x makes no video shorter than 4 s (`SeedanceFamily.min_seconds`): a part of
#: 1-3 s is GENERATED at 4 s and trimmed to its length at the join (VE-07's `JoinClip`).
PART_GENERATION_MIN_SECONDS = 4
#: The lengths a part's child clip asks Seedance for: `max(part, 4)`, so 4 to 10.
PART_GENERATION_SECONDS = range(PART_GENERATION_MIN_SECONDS, PART_SECONDS.stop)
#: How far a part's trim may differ from its whole seconds (a cut is rarely whole).
PART_TRIM_TOLERANCE_S = 0.5
#: Parts per video by parts; `content_drafts.part_index` is 1..PARTS_MAX (migration 0119).
PARTS_MAX = 6
#: UI-4: the parts a parent may keep aside (`MediaInputs.parts_removed`) — the plan's own
#: plus as many parts added by hand and removed again; removed parts take no active place.
PARTS_REMOVED_MAX = PARTS_MAX * 2
#: How a part is made: `reference` (new, from the product photos and the shot's sheet, no
#: bytes of the original reel), `edit` (the original's window with the product in it),
#: `extend` (continues the previous part — never the first one).
#: EF-02 (ADR 50): `local` = «Tu video, con efectos» — the owner's own video with local
#: effects, no Seedance, cost 0. Fails closed until EF-05/EF-06 produce it.
PART_MODES = ("reference", "edit", "extend", "local")
#: The longest description a part keeps (what the part shows), as long as a scene.
PART_DESCRIPTION_MAX = 600


class ToneAxes(BaseModel):
    """Numeric rather than adjectives. "Warm but professional" cannot be scored; a point
    on an axis can, which is what the fidelity judge needs to compare against."""

    model_config = ConfigDict(frozen=True)

    formal_casual: int = Field(ge=0, le=100)
    sober_enthusiastic: int = Field(ge=0, le=100)
    technical_plain: int = Field(ge=0, le=100)
    brief_elaborate: int = Field(ge=0, le=100)


#: m-25026376: what Meta's API accepts per post (IG User Media `caption`: 30 hashtags).
#: The one hard cap — the editor (`Qualify.creative_vm.HASHTAG_LIMIT`) and the owner's
#: edit (`ContentService.edit_variant`) both read it from here.
HASHTAG_HARD_LIMIT = 30


class HashtagPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    minimum: int = Field(default=0, ge=0)
    # m-25026376 (founder, 2026-11-13): five well-chosen tags unless the brand says
    # otherwise. Only the default moves: a policy the brand saved keeps its own maximum.
    maximum: int = Field(default=5, ge=0)
    always: tuple[str, ...] = ()
    never: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _range_is_sane(self) -> HashtagPolicy:
        if self.minimum > self.maximum:
            raise ValueError("hashtag policy minimum cannot exceed maximum")
        return self


class LengthTargets(BaseModel):
    model_config = ConfigDict(frozen=True)

    caption_min_chars: int = Field(default=80, ge=0)
    caption_max_chars: int = Field(default=600, ge=1)


class ImagePolicy(BaseModel):
    """Which image routes this brand may use at all. Enforced by layer 1 of the fidelity
    gate BEFORE a vendor is called, so a blocked route costs nothing rather than being
    caught after the money is spent. For a food brand, `GENERATE` of the product is
    blocked here as policy — not left to whoever writes the brief that day."""

    model_config = ConfigDict(frozen=True)

    allowed_routes: frozenset[ImageRoute] = frozenset(
        {ImageRoute.TEMPLATE_ONLY, ImageRoute.FROM_UPLOAD}
    )
    blocked_reason: dict[ImageRoute, str] = Field(default_factory=dict)

    def allows(self, route: ImageRoute) -> bool:
        return route in self.allowed_routes

    def reason_for(self, route: ImageRoute) -> str:
        """Why a route is unavailable. The UI shows blocked routes disabled WITH the
        reason rather than hiding them — a missing option invites the question, a
        disabled one with an explanation answers it."""
        return self.blocked_reason.get(route, "No habilitada para esta marca.")


#: The longest type face name a prompt carries — a family name is short (`BrandKit.typeface`).
TYPEFACE_MAX = 60

#: The owner's business perks (`BrandKit.business_perks`): how many facts a kit keeps and
#: how long each one may be — short lines the owner types («Parqueadero gratis»).
BUSINESS_PERKS_MAX = 12
BUSINESS_PERK_MAX_CHARS = 80


def normalize_business_perks(values: object) -> tuple[str, ...]:
    """The owner's perks as the kit stores them: each one trimmed to one line and cut at
    `BUSINESS_PERK_MAX_CHARS`, empties dropped, repeats (ignoring case) dropped keeping
    the first, at most `BUSINESS_PERKS_MAX` kept in the owner's order. Lenient like the
    kit's other lists — what does not fit is trimmed, never refused — and idempotent, so
    a stored list rehydrates to the same bytes."""
    if values is None:
        return ()
    if isinstance(values, str):
        values = values.splitlines()
    out: list[str] = []
    seen: set[str] = set()
    for value in values if isinstance(values, (list, tuple)) else ():
        text = " ".join(str(value or "").split())[:BUSINESS_PERK_MAX_CHARS].strip()
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) == BUSINESS_PERKS_MAX:
            break
    return tuple(out)


class BrandKit(BaseModel):
    """What the operator declares about their brand. One per tenant (D14)."""

    model_config = ConfigDict(frozen=True)

    brand_id: UUID
    positioning: str
    audience: str
    language: str = "es"
    regional_variant: str = "es-CO"
    tone_axes: ToneAxes
    do_examples: tuple[str, ...] = ()
    dont_examples: tuple[str, ...] = ()
    banned_words: tuple[str, ...] = ()
    forbidden_claims: tuple[str, ...] = ()
    emoji_policy: EmojiPolicy = EmojiPolicy.SPARSE
    hashtag_policy: HashtagPolicy = HashtagPolicy()
    cta_patterns: tuple[str, ...] = ()
    length_targets: LengthTargets = LengthTargets()
    palette_rgb: tuple[str, ...] = ()
    #: The brand's type faces by family name ("" = not declared): headlines and body copy.
    font_heading: str = ""
    font_body: str = ""
    logo_asset_key: str | None = None
    template_asset_key: str | None = None
    reference_image_keys: tuple[str, ...] = Field(default=(), max_length=14)
    image_policy: ImagePolicy = ImagePolicy()
    #: Declared by the owner; a default for new ad pieces, never an LLM-generated URL.
    ads_destination_url: str | None = None
    #: What the business offers beyond its products, typed by the owner («Parqueadero
    #: gratis», «Abierto hasta las 11 p. m.»): the only venue facts generation may state.
    #: Manual input (no provenance); normalized by `normalize_business_perks`.
    business_perks: tuple[str, ...] = ()

    @field_validator("business_perks", mode="before")
    @classmethod
    def _perks(cls, value: object) -> tuple[str, ...]:
        return normalize_business_perks(value)

    @field_validator("ads_destination_url")
    @classmethod
    def _ad_destination(cls, value: str | None) -> str | None:
        return validate_ad_destination_url(value)

    @property
    def typeface(self) -> str:
        """The brand's ONE type face, as every generation prompt names it ("" = none).
        The Brand Kit asks a single family and stores it in both columns
        (`set_kit_font_heading`); a kit saved when it asked two keeps its headline face.
        One line, at most `TYPEFACE_MAX` characters: the kit stores no cap."""
        for face in (self.font_heading, self.font_body):
            name = " ".join(face.split())[:TYPEFACE_MAX].strip()
            if name:
                return name
        return ""


class VoiceSource(BaseModel):
    """Provenance of one inference in the distilled profile. A voice profile without
    sources is an opinion, and an opinion propagates silently into every piece the brand
    ever publishes."""

    model_config = ConfigDict(frozen=True)

    kind: VoiceSourceKind
    ref: str
    excerpt: str


class BrandElement(BaseModel):
    """One element of the brandboard, as the operator described it (a logo version, a
    mascot, a pattern...): what it is and when to use it."""

    model_config = ConfigDict(frozen=True)

    name: str
    context: str = ""
    #: Its R2 key and whether it is a logo ("logo") or another element ("element"):
    #: what lets a piece that CHOSE it (`MediaInputs.brand_logo_key` /
    #: `brand_element_keys`) be told its name and usage note. Never rendered in the
    #: cached prefix.
    key: str = ""
    kind: str = "element"


class BrandAccount(BaseModel):
    """One account the operator sorted — referente, competencia or detractor — with what
    the discovery learned about it (§ request 2026-10-06: the prompt carried only the
    handle, so the model knew WHO but not WHY). Every text is one line, already capped."""

    model_config = ConfigDict(frozen=True)

    handle: str  # "@name"
    network: str
    kind: str = ""  # creador | marca | medio
    why: str = ""  # the discovery's review of the account
    note: str = ""  # the operator's own note
    sample: str = ""  # their own words: a post (or the bio) as found


class BrandContext(BaseModel):
    """What the Brand Kit knows about the business beyond the kit itself (§ request
    2026-10-01): its rubro and location, its hashtags, the account as read, the
    brandboard's elements and the accounts it looks up to / competes with / does not
    want to resemble. Every field may be empty; an empty context renders nothing."""

    model_config = ConfigDict(frozen=True)

    sector: str = ""
    location: str = ""
    hashtags: tuple[str, ...] = ()
    account_bio: str = ""
    account_category: str = ""
    elements: tuple[BrandElement, ...] = ()
    referentes: tuple[BrandAccount, ...] = ()
    competitors: tuple[BrandAccount, ...] = ()
    detractors: tuple[BrandAccount, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not any(
            (
                self.sector,
                self.location,
                self.hashtags,
                self.account_bio,
                self.account_category,
                self.elements,
                self.referentes,
                self.competitors,
                self.detractors,
            )
        )


class BrandVoiceProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    brand_id: UUID
    version: int = Field(ge=1)
    status: VoiceProfileStatus
    tone_axes: ToneAxes
    lexicon: tuple[str, ...] = ()
    avoid_lexicon: tuple[str, ...] = ()
    sentence_rhythm: str = ""
    signature_moves: tuple[str, ...] = ()
    sources: tuple[VoiceSource, ...] = ()
    distilled_by_model: str = ""
    distilled_at: datetime | None = None


class ScriptShot(BaseModel):
    """One shot of a script for a real creator: what the camera shows and what is said
    over it. The avatar kinds do not use shots — HeyGen reads `CopyPayload.script`."""

    model_config = ConfigDict(frozen=True)

    visual: str
    line: str = ""
    seconds: int = Field(default=5, ge=1, le=60)


class CopyPayload(BaseModel):
    """The artifact that leaves the module. Frozen on purpose: if a downstream consumer
    could mutate it, the provenance recorded alongside would stop meaning anything.

    `script` / `shots` are the libreto of the video kinds (`ContentKind.has_script`):
    the spoken text, whole, and — for a real creator — the shot list it is recorded
    from. Empty for a flyer."""

    model_config = ConfigDict(frozen=True)

    hook: str = Field(max_length=HOOK_MAX)
    caption: str
    hashtags: tuple[str, ...] = ()
    cta: str = ""
    # No length cap on the stored script (founder, 2026-10-06): the operator writes as
    # much as the video needs. `SCRIPT_MAX` stays the GENERATION target (`render.py`) and
    # the cap of a script handed in for generation (`own_script`).
    script: str = ""
    shots: tuple[ScriptShot, ...] = ()

    ads_primary_text: str | None = None
    ads_headline: str | None = Field(default=None, max_length=ADS_HEADLINE_MAX)
    ads_description: str | None = Field(default=None, max_length=ADS_DESCRIPTION_MAX)
    ads_cta_type: AdCTA | None = None
    ads_destination_url: str | None = None

    @field_validator("ads_cta_type", mode="before")
    @classmethod
    def _ad_cta(cls, value: object, info: ValidationInfo) -> object:
        # Existing snapshots carried arbitrary free text. New model/editor inputs
        # opt into strict validation; reading a snapshot only projects a safe enum.
        if (info.context or {}).get("strict_ad_cta"):
            return value
        return normalize_legacy_ad_cta(value)

    @field_validator("ads_destination_url")
    @classmethod
    def _ad_destination(cls, value: str | None) -> str | None:
        return validate_ad_destination_url(value)

    def rendered_caption(self) -> str:
        """The organic string as it would be pasted. Defined once, here, so the UI, the
        export and the publisher cannot drift into three different concatenations."""
        tags = " ".join(f"#{tag.lstrip('#')}" for tag in self.hashtags)
        blocks = [self.hook, self.caption, self.cta, tags]
        return "\n\n".join(block for block in blocks if block)


#: What a clip's reference image is for (§ request 2026-10-14): the client's real
#: product, the client's real place, or a look (light, framing, mood) to borrow.
CLIP_IMAGE_ROLES = ("product", "place", "style")

#: «Datos clave» (§ request 2026-10-14): how many facts a brief carries, and how long
#: a fact's name and value may be.
HIGHLIGHTS_MAX = 12
HIGHLIGHT_KEY_MAX = 40
HIGHLIGHT_VALUE_MAX = 200


class BriefConstraints(BaseModel):
    model_config = ConfigDict(frozen=True)

    must_mention: tuple[str, ...] = ()
    must_avoid: tuple[str, ...] = ()
    max_caption_chars: int | None = None
    #: «Datos clave»: facts the piece must feature exactly as the operator wrote them —
    #: the price, a discount, a date… — as (name, value) pairs, in the operator's order.
    highlights: tuple[tuple[str, str], ...] = ()

    @field_validator("highlights")
    @classmethod
    def _highlights_fit(cls, value: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
        if len(value) > HIGHLIGHTS_MAX:
            raise ValueError(f"at most {HIGHLIGHTS_MAX} highlights")
        for name, fact in value:
            if not name.strip() or not fact.strip():
                raise ValueError("a highlight needs a name and a value")
            if len(name) > HIGHLIGHT_KEY_MAX or len(fact) > HIGHLIGHT_VALUE_MAX:
                raise ValueError("highlight too long")
        return value


class TextOverlay(BaseModel):
    """A timed text card over the operator's own footage. Fixed slots rather than a
    timeline: a timeline editor is a product in itself, and start/duration/fade covers
    the promotional Reel this module actually needs to produce."""

    model_config = ConfigDict(frozen=True)

    text: str
    start_seconds: float = Field(ge=0)
    duration_seconds: float = Field(gt=0)
    fade_seconds: float = Field(default=0.3, ge=0)


class VideoPlan(BaseModel):
    """Declared BEFORE processing, previewable, and re-runnable at zero cost because
    every step is deterministic ffmpeg over footage that already exists."""

    model_config = ConfigDict(frozen=True)

    source_media_key: str
    effects: tuple[VideoEffect, ...] = ()
    trim_seconds: float | None = Field(default=None, gt=0)
    overlays: tuple[TextOverlay, ...] = ()
    intro_card: bool = False
    outro_card: bool = False


class CarouselSlide(BaseModel):
    """One slide of a `ContentKind.CAROUSEL`, in the order Instagram will show it.

    A generated or animated slide is a Seedream scene described by `scene_prompt` (empty:
    the brief's topic), with the brief's product photo `product_index` and its
    background as references; `text` is what is printed on it. An existing slide is the
    file `object_key` of a piece the brand already made — the producer checks it is one
    of this brand's before reading it, and reuses it as it is (no text added)."""

    model_config = ConfigDict(frozen=True)

    source: SlideSource
    scene_prompt: str = Field(default="", max_length=SCENE_PROMPT_MAX)
    product_index: int | None = Field(default=None, ge=0, lt=MAX_PRODUCT_IMAGES)
    #: When `product_index` is an inspiration GUIDE (role «composition», live test
    #: 2026-11-03), the product photo that appears in the slide — chosen by the owner
    #: among the gallery's product photos. None (every brief before it): the guide
    #: pairs with the only product photo, and with several it is refused, as before.
    guide_product_index: int | None = Field(default=None, ge=0, lt=MAX_PRODUCT_IMAGES)
    #: m-24985141 (Deivid, 2026-11-13): the slide is made from its GUIDE alone — the
    #: owner's «Estilo» with no «Producto» — whatever product photos the piece has: no
    #: product joins it (`scene_plan._target_photos`). `product_index` must point at a
    #: composition guide and `guide_product_index` stays None. False (every brief before
    #: it): the guide pairs with a product as before.
    guide_alone: bool = False
    use_background: bool = True
    text: SlideText = SlideText.NONE
    seconds: int = 5
    object_key: str | None = None
    #: An animated slide's motion reference (§ request 2026-10-19: «en la galería los
    #: videos solo para referencia»): a video whose camera and rhythm Seedance follows
    #: — never shown itself. Upload-store, piece or stock key.
    reference_video_key: str | None = None
    #: An animated slide with the sound Seedance makes for it (§ request 2026-10-23:
    #: «generar el clip con audio, igual la galería») — ambience and voices, kept through
    #: the fitter and the draft's final. Off: silent, as every slide was before. On a
    #: Galería video slide (CM-6): the video's own sound kept — the owner's choice
    #: («Usar el sonido de tus videos», off by default, D6), never for a product's video.
    audio: bool = False
    #: A Galería slide (CM-6, m-24955927): whose medium it is (`GALLERY_ORIGINS`) and its
    #: id — `object_key` is that medium's file as it was chosen; the producer checks the
    #: medium is still this brand's and live before reading it.
    gallery_origin: str | None = None
    gallery_media_id: UUID | None = None
    #: A Galería VIDEO slide: the stretch of the video it shows, in ms from its start,
    #: chosen by `qualify_api.creative.gallery_piece.select_segment` (D2) and kept with
    #: the piece (provenance). None on a photo and on every other slide.
    segment_start_ms: int | None = Field(default=None, ge=0)
    segment_end_ms: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _source_has_its_inputs(self) -> CarouselSlide:
        if self.guide_product_index is not None and self.product_index is None:
            raise ValueError("a guide's product photo goes with the slide's guide photo")
        if self.guide_alone and (
            self.product_index is None
            or self.guide_product_index is not None
            or self.source not in (SlideSource.GENERATED, SlideSource.ANIMATED)
        ):
            raise ValueError(
                "a guide-alone slide is a generated or animated slide with its guide photo"
                " and no product photo"
            )
        if self.reference_video_key and self.source is not SlideSource.ANIMATED:
            raise ValueError("only an animated slide takes a reference video")
        if self.audio and self.source not in (SlideSource.ANIMATED, SlideSource.GALLERY):
            raise ValueError("only an animated or a Galería slide has sound of its own")
        gallery_fields = (
            self.gallery_origin is not None
            or self.gallery_media_id is not None
            or self.segment_start_ms is not None
            or self.segment_end_ms is not None
        )
        if gallery_fields and self.source is not SlideSource.GALLERY:
            raise ValueError("only a Galería slide names a Galería medium")
        if self.source is SlideSource.GALLERY:
            self._gallery_slide_is_whole()
        elif self.source is SlideSource.EXISTING:
            if not self.object_key:
                raise ValueError("an existing slide needs the piece's file")
            if self.text is not SlideText.NONE or self.scene_prompt.strip():
                raise ValueError("an existing slide is reused as it is: no text, no scene")
        elif self.source is SlideSource.STOCK:
            if not self.object_key:
                raise ValueError("a stock slide needs the stock video's file")
            if self.text is SlideText.NONE:
                # the words (and the logo) are what make it a new work, not stock alone
                raise ValueError("a stock slide always carries the hook or the CTA")
            if self.scene_prompt.strip():
                raise ValueError("a stock slide has no scene to describe")
        elif self.object_key:
            raise ValueError("only an existing slide points at a piece's file")
        if self.seconds not in SLIDE_SECONDS:
            raise ValueError(f"an animated slide lasts one of {SLIDE_SECONDS} seconds")
        return self

    def _gallery_slide_is_whole(self) -> None:
        """A Galería slide (CM-6) is the owner's medium as it is: its file, whose it is,
        its id; the stretch of a video both ends or neither; no words, scene or photo."""
        if not self.object_key:
            raise ValueError("a Galería slide needs the medium's file")
        if self.gallery_origin not in GALLERY_ORIGINS or self.gallery_media_id is None:
            raise ValueError(f"a Galería slide names its medium: one of {GALLERY_ORIGINS}")
        if (
            self.text is not SlideText.NONE
            or self.scene_prompt.strip()
            or self.product_index is not None
            or self.guide_product_index is not None
        ):
            raise ValueError("a Galería slide is used as it is: no text, no scene, no photo")
        if (self.segment_start_ms is None) != (self.segment_end_ms is None):
            raise ValueError("a Galería video's stretch has both ends or neither")
        if self.segment_start_ms is not None and self.segment_end_ms is not None:
            if self.segment_end_ms <= self.segment_start_ms:
                raise ValueError("a Galería video's stretch ends after it starts")
            if self.segment_end_ms - self.segment_start_ms > GALLERY_SEGMENT_MAX_MS:
                raise ValueError("a carousel plays at most 60 s of a video")
        if self.audio and self.gallery_origin == GALLERY_ORIGIN_PRODUCT:
            raise ValueError("a product's video always goes without sound (D3)")


#: A clip's references (§ request 2026-10-14) — Seedance 2.x takes up to 9 images (the
#: frames count among them once there are references), 3 videos and 3 audio files.
CLIP_MAX_IMAGES = 9
CLIP_MAX_VIDEOS = 3
CLIP_MAX_AUDIOS = 3


PRODUCT_SOURCE_CATALOG = "catalog"
PRODUCT_SOURCE_STOCK = "stock"
PRODUCT_SOURCES = (PRODUCT_SOURCE_CATALOG, PRODUCT_SOURCE_STOCK)


class SourceReelProvenance(BaseModel):
    """m-24820837: the reel a «copiar» replica was made from, as the brief keeps it. The
    discovery card lives only in the browser session and the original reel can be forgotten
    from one week's list to the next; stored with the brief, the piece still names its
    origin later. `platform` is the network value of the card (`instagram`, `tiktok`,
    `facebook`), `post_id` the network's own id, `handle` the account's with its `@`,
    `analysis_version` the replication pipeline that read the reel (raised when the
    pipeline changes, so a piece records the analysis that made it)."""

    model_config = ConfigDict(frozen=True)

    platform: str = Field(max_length=20)
    post_id: str = Field(max_length=120)
    url: str = Field(default="", max_length=500)
    handle: str = Field(default="", max_length=120)
    analysis_version: int = Field(default=1, ge=1)


class SourcePinProvenance(BaseModel):
    """The explicitly selected Pin behind one imported image, never its CDN URL.

    `board_owner` identifies the account owning the selected board; Pinterest does not
    establish that it created the image. Provenance stays with the brief's own image.
    """

    model_config = ConfigDict(frozen=True)

    image_key: str = Field(min_length=1, max_length=1024)
    pin_id: str = Field(pattern=r"^[0-9]+$", max_length=120)
    board_id: str = Field(pattern=r"^[0-9]+$", max_length=120)
    url: str = Field(max_length=500)
    board_owner: str = Field(default="", max_length=120)
    import_version: int = Field(default=1, ge=1, le=1)

    @model_validator(mode="after")
    def _canonical_origin(self) -> SourcePinProvenance:
        if self.url != f"https://www.pinterest.com/pin/{self.pin_id}/":
            raise ValueError("a Pinterest reference names its canonical Pin URL")
        return self


# ---------------------------------------------------------------------------
# EF-02 (ADR 50): the recipe of a video with effects — what the owner chose, kept in the
# brief's JSON so the final is composed again exactly as the preview he approved. Pure
# data: frozen, JSON round-trips, nothing computed that is not in the JSON. The rules
# that need the effects library (`qualify_creative.effects`) are NOT checked here — a
# stored brief must always read even if an effect stops being offered — but by the pure
# `qualify_api.creative.video_pipeline.validate_recipe` on every new request.

#: Why a recipe is refused (`RecipeProblem.code`, and the `type` of the brief's own
#: `ValidationError` for the structural ones). Codes, never client text: the screen
#: chooses the words (`qualify-copy-es`). Stable: `test_recipe_refusals_are_pinned` fixes
#: the list, so a rename is a deliberate change.
RecipeRefusal = Literal[
    "unknown_effect",  # the effect id is not in the library
    "unknown_version",  # the effect exists, not at that version
    "unknown_param",  # a parameter the effect does not take
    "param_out_of_range",  # a parameter outside its range, or of the wrong type
    "not_offered",  # an effect the library does not offer (`offered` false; D5 for «Con IA»)
    "too_many_ai_effects",  # more than one `seedance_prompt` effect in one part
    "too_many_of_effect",  # the same effect more times than its `max_per_part`
    "effect_needs_own_video",  # an effect that works on the owner's video, without one
    "transition_on_clip",  # a transition in a normal Clip outside a block's `transition_in`
    "transition_in_effects",  # a transition among a part's effects, not `transition_in`
    "transition_not_a_transition",  # `transition_in` names an effect that is not one
    "transition_on_first_part",  # the first part has no part before it to blend with
    "local_needs_own_video",  # `local` without a stretch of the owner's video
    "segments_length_mismatch",  # a `local` part whose stretches do not last its `seconds`
    "local_length_out_of_range",  # a `local` Clip whose stretches last under 3 s or over 60 s
    "local_with_ai_effect",  # `local` makes no Seedance call: no `seedance_prompt` effect
    "local_unavailable",  # `local` cannot be made here: the dispatcher is `inline` (EF-06)
    "recipe_unavailable",  # effects, video text, stretches or a transition: not composed yet
    "effects_not_for_kind",  # effects, video text or stretches on a piece that is no video
    "span_outside_part",  # an effect's or a text's times fall outside its part (or Clip)
    "unknown_layout",  # the video text names an ADR 49 design not in 9:16 with a title
    "malformed_key",  # a stretch's file key is not a tenant-rooted path
    "foreign_key",  # a stretch's file is another business's
    # ED-15 (contract v2): appended, never reordered
    "too_many_texts",  # more than `TEXT_LAYERS_MAX` texts over one part, Clip or video
    "texts_overlap",  # two texts in the same `place` show at the same time
    "effect_uses_overlap",  # two uses of the same effect cover the same seconds
    "photo_with_speed",  # a still photo played at a speed other than 1
    "photo_length_out_of_range",  # a still photo shown under 1 s or over 5 s
    "photo_not_from_start",  # a still photo's stretch does not start at 0
    # m-25042483: appended, never reordered
    "segment_source_too_long",  # a video stretch takes over `SEGMENT_SOURCE_MAX_S` of source
    # EF-16 (m-25026594): appended, never reordered
    "transitions_longer_than_part",  # a part shorter than the transitions eating into it
    # m-25026592 (decision 2026-11-23): appended, never reordered
    "text_bottom_with_subtitles",  # a Clip's subtitles on and an owner's text at the bottom
    # ED-13 (m-25029108): appended, never reordered
    "unknown_text_motion",  # a text's entrance or exit animation is not one of the closed ones
    "typewriter_text_too_long",  # «Letra por letra» on a text over the typewriter's limit
    # ED-13 (m-25029108): appended, never reordered
    "bad_text_box_color",  # a text's background colour is not a `#RRGGBB` hex in capitals
    # ED-13 round 3 (m-25029108): appended, never reordered
    "bad_text_color",  # a text's letters colour is not a `#RRGGBB` hex in capitals
    # ED-13 round 4 (m-25029108): appended, never reordered
    "unknown_text_size",  # a text's size is not «Pequeña», «Mediana» or «Grande»
    "text_too_long_for_large",  # «Grande» on a text over `VIDEO_TEXT_LARGE_MAX_CHARS`
    # m-25114465: appended, never reordered
    "transition_on_first_block",  # a Clip's first block has no block before it to blend with
    "transitions_longer_than_block",  # a Clip's block shorter than the transitions eating it
    # m-25129405 (ADR 50 §13.2, the «parte con IA» block): appended, never reordered
    "switched_off",  # an AI block while `QUALIFY_CLIP_AI_PARTS` is off
    "too_many_blocks",  # more than `SEGMENTS_MAX` blocks, own and AI together
    "too_many_ai_children",  # more than `PARTS_MAX` AI parts and character scenes together
    "extend_needs_block_before",  # «Sigue a la anterior» with no video or AI part right before
    "edit_needs_reel_window",  # «Igual al original» without the reel's cuts it copies
    "ai_part_with_speed",  # an AI block played at a speed other than 1
    "own_media_too_short",  # AI blocks with scenes or avatars and under 3 s of own material
    "ai_parts_mismatch",  # an AI block and the `ai_parts` entries do not match one to one
    "ai_part_length_mismatch",  # an AI block that does not last its entry's `seconds`
    "ai_part_outside_clip",  # an AI block outside a Clip made of blocks (`local`)
    "ai_part_local",  # an entry of `ai_parts` in mode `local`: that is own blocks
    "ai_part_own_recipe",  # an entry with its own effects, texts, stretches or join
    "ai_part_guide_type",  # «Video o audio tuyo» that is not an MP4/MOV video or MP3/WAV audio
    "extend_after_own_media",  # «Sigue a la anterior» right after the owner's video or photo
    "extend_not_same_moment",  # «Sigue a la anterior» not split from the same take as before
    # m-25129406 (ADR 50 §13, PR 2): appended, never reordered
    "extend_own_video_speed",  # «Sigue a la anterior» after an own video not at ×1
    "extend_own_video_short",  # «Sigue a la anterior» after an own video under 2 s
    # m-25142725 (reference tracks of the single editor): appended, never reordered
    "too_many_references",  # an AI part under more photos, videos or audios than its model takes
    "reference_type",  # a reference that is no JPG/PNG photo, MP4/MOV video or MP3/WAV audio
    "reference_out_of_clip",  # a reference whose seconds fall outside the Clip
    "references_and_old_fields",  # reference tracks together with the old per-part keys
    # m-25143472 (Deivid, 2026-11-14): appended, never reordered
    "reference_not_for_video",  # a stock file or a Pin's image used as a block of the video
    # m-25143472 (the sound of a piece, 2026-11-30): appended, never reordered
    "reference_audio_too_short",  # an audio reference under the model's minimum seconds
    "reference_audio_too_long",  # an audio reference over the model's seconds for one audio
    "reference_audios_too_long",  # an AI part's audio references over the model's total
    # m-25188613: appended, never reordered — said by the producer before any spend
    "extend_own_video_past_end",  # «Sigue a la anterior» after an own video marked past its end
    # m-25454614 (the Clip editor's logo): appended, never reordered
    "logo_without_file",  # `clip_logo` with no `brand_logo_key` to draw
    "logo_not_of_brand",  # the logo's file is not in this brand's Brand Kit folder
    "logo_unreadable",  # the logo's file name says it cannot be drawn (SVG, a font)
]
RECIPE_REFUSALS: tuple[str, ...] = get_args(RecipeRefusal)

#: At most this many effects in one part or Clip, and stretches of own video.
EFFECTS_MAX = 8
SEGMENTS_MAX = 8
#: The owner's text over the video (D1: drawn later by the compose step, not here).
VIDEO_TEXT_MAX = 120
#: ED-15 (D-T2): at most this many texts over one part, one Clip or the whole video.
TEXT_LAYERS_MAX = 3
#: EF-05 (Deivid, 2026-11-16: «Que el dueño elija»): how long a text takes to appear, in
#: seconds — the owner picks it, from 0.3 to 1.0 s (both included); 0.5 s when not chosen
#: (and for every text stored before the field existed). Applied by the compose step
#: (`video_pipeline.compose`): a text on screen for less than twice it fades for half its time.
VIDEO_TEXT_FADE_MIN_S = 0.3
VIDEO_TEXT_FADE_MAX_S = 1.0
VIDEO_TEXT_FADE_DEFAULT_S = 0.5
#: ED-15 (D-T1): a still photo among the stretches lasts 1 to 5 s of the video.
PHOTO_SECONDS_MIN = 1.0
PHOTO_SECONDS_MAX = 5.0
#: What a stretch is made from: a stretch of a video, or a still photo held on screen —
#: the owner's own material (`SEGMENT_KINDS`: the kinds the Clip editor writes today).
#: m-25129405 (ADR 50 §13.2): or `ai_part`, a block made by AI — see `SourceSegment`.
SegmentKind = Literal["video", "photo", "ai_part"]
SEGMENT_KINDS: tuple[str, ...] = ("video", "photo")
AI_PART_KIND = "ai_part"
#: m-25129405: an `ai_part` block's `key` names its entry of `MediaInputs.ai_parts` —
#: `ai_part:<n>`, `n` its position in that tuple from 0 (`ai_part_key`). Never a file.
AI_PART_KEY_PREFIX = "ai_part:"
_AI_PART_KEY = re.compile(r"^ai_part:([0-9])$")


def ai_part_key(at: int) -> str:
    """The `key` of the `ai_part` block that points to `MediaInputs.ai_parts[at]`."""
    return f"{AI_PART_KEY_PREFIX}{at}"


VideoTextPlace = Literal["top", "middle", "bottom"]
VIDEO_TEXT_PLACES: tuple[str, ...] = get_args(VideoTextPlace)
#: ED-13 (m-25029108; Deivid, 2026-11-23): the backgrounds a video text is drawn on — the
#: SAME text block in all four, only what is behind it changes (ADR 50 D1, amended):
#: `scrim` «Sombra» (the default, None), `band` «Franja» (a full-width strip hugging the
#: text, the fixed dark neutral `VIDEO_TEXT_BAND_COLOR`), `brand_fill` «Recuadro de tu
#: color» (a rounded box just behind the letters, `palette.accent`) and `shadow`
#: «Sin fondo» (clean white letters: no shadow, no outline — Deivid, 2026-11-23).
#: `shadow` is not an ADR 49 design: it names the catalog version like the other three.
VideoTextLayoutId = LayoutId | Literal["shadow"]
VIDEO_TEXT_LAYOUTS: tuple[str, ...] = ("scrim", "band", "brand_fill", "shadow")
#: `band`/`brand_fill`: the margin around the text block, px of the 1080-wide canvas, and the
#: box's corner radius (`brand_fill` only).
VIDEO_TEXT_BOX_PAD_PX = 48
VIDEO_TEXT_BOX_RADIUS_PX = 24
#: «Sombra» on a moved text is a soft spot behind the letters only: their box
#: grown by `SPREAD`, blurred by `BLUR` (two sigmas of margin). The render's `layout.ts`
#: `SHADE_SPREAD` / `SHADE_BLUR` copy these, pinned by the parity test.
VIDEO_TEXT_SHADE_SPREAD_PX = 72
VIDEO_TEXT_SHADE_BLUR_PX = 36
#: ED-13: how a text enters («Aparece», «Sube», «Crece», «Letra por letra») and leaves
#: («Desaparece», «Baja», «Se encoge», «De golpe»). The type's defaults are what a text
#: stored before them looks like (fades in, cut at the end); the editor writes `fade`/`fade`.
VideoTextMotionIn = Literal["fade", "slide", "zoom", "typewriter"]
VideoTextMotionOut = Literal["none", "fade", "slide", "zoom"]
VIDEO_TEXT_MOTIONS_IN: tuple[str, ...] = get_args(VideoTextMotionIn)
VIDEO_TEXT_MOTIONS_OUT: tuple[str, ...] = get_args(VideoTextMotionOut)
#: `slide`: how far the text travels, as a fraction of the 1920-high canvas (96 px) — it
#: enters from below rising and leaves going down, wherever it is.
VIDEO_TEXT_SLIDE_FRACTION = 0.05
#: `zoom`: the scale it enters from (and leaves to), centred on the text block.
VIDEO_TEXT_ZOOM_FROM = 0.9
#: `typewriter` («Letra por letra», entrance only): texts up to this many characters, each
#: character appearing after this many seconds (the whole text within a third of its time).
VIDEO_TEXT_TYPEWRITER_MAX_CHARS = 40
VIDEO_TEXT_TYPEWRITER_S_PER_CHAR = 0.06
#: Each animation takes at most this share of the text's time on screen.
VIDEO_TEXT_MOTION_MAX_SHARE = 1 / 3
#: `band` («Franja»; Deivid, 2026-11-23: «oscura y neutra»): a FIXED near-black strip with
#: white letters, whatever the brand — never `palette.surface`, which is white on brands
#: like Polette (the strip came out white). White on #111111 is 18.9:1 (≥ 4.5).
VIDEO_TEXT_BAND_COLOR = "#111111"
VIDEO_TEXT_BAND_INK = "#FFFFFF"
#: ED-13 (Deivid, 2026-11-23): the owner may pick the colour of «Franja» and «Recuadro de tu
#: color» (`VideoTextLayer.box_color`, a `#RRGGBB` hex in capitals; None = the default,
#: `VIDEO_TEXT_BAND_COLOR` / `palette.accent`). Only those two backgrounds take it.
VIDEO_TEXT_BOX_COLOR_PATTERN = r"^#[0-9A-F]{6}$"
_BOX_COLOR = re.compile(VIDEO_TEXT_BOX_COLOR_PATTERN)
VIDEO_TEXT_BOX_COLOR_LAYOUTS: tuple[str, ...] = ("band", "brand_fill")
#: ED-13 round 3 (Deivid, 2026-11-23): with «Sin fondo» the owner picks the letters' colour
#: (`VideoTextLayer.text_color`, the same `#RRGGBB` in capitals; None = white). Only
#: `shadow` takes it: the other backgrounds choose their letters for contrast.
VIDEO_TEXT_TEXT_COLOR_PATTERN = VIDEO_TEXT_BOX_COLOR_PATTERN
VIDEO_TEXT_TEXT_COLOR_LAYOUTS: tuple[str, ...] = ("shadow",)
#: On a colour the owner picked, the letters are white or near-black, whichever contrasts
#: more (the render's `layout.ts` `boxInk`, mirrored by the screen's
#: `editor_preview_contract.box_ink`; both read `packages/render/server/box-ink-vectors.json`).
VIDEO_TEXT_INK_LIGHT = "#FFFFFF"
VIDEO_TEXT_INK_DARK = "#111111"
#: ED-13 round 4 (Deivid, 2026-11-23: «3 tamaños»): the letters' size the owner picks —
#: «Pequeña», «Mediana» (the default: every text stored before it) and «Grande». Each one
#: scales the catalog's 9:16 title range (112 → 76 px) by its factor; the safe zone, the
#: width and the lines allowed do not change. The render's `layout.ts` `SIZE_SCALE` and the
#: screen's `editor_preview_contract` copy these, pinned by the parity test.
VideoTextSize = Literal["small", "medium", "large"]
VIDEO_TEXT_SIZES: tuple[str, ...] = get_args(VideoTextSize)
VIDEO_TEXT_SIZE_SCALE: dict[str, float] = {"small": 0.75, "medium": 1.0, "large": 1.25}
#: «Grande» takes texts up to this many characters (Deivid, 2026-11-23, option A: longer,
#: «Grande» is off and says why) — measured with the render's own layout on the widest
#: bold faces, three places, four backgrounds (ADR 50 §2.3).
VIDEO_TEXT_LARGE_MAX_CHARS = 40
#: How fast a stretch plays (D-T3: «Cámara rápida» is this speed): 1 = as recorded, up
#: to 30×. The SAME bounds as `qualify_creative.video.speed.MIN_SPEED`/`MAX_SPEED`, which
#: applies it (EF-04) — copied, not imported: importing `video` pulls PyAV and the whole
#: video package into the schemas; `test_segment_speed_bounds_match_the_speed_step` pins
#: that they agree. Checked by the type itself (no library needed).
SEGMENT_SPEED_MIN = 1.0
SEGMENT_SPEED_MAX = 30.0
#: How long a `local` Clip made of stretches may last, at their speed: the SAME bounds as
#: `video.speed.MIN_TOTAL_S`/`MAX_TOTAL_S` (copied for the same reason, pinned by the same
#: test).
LOCAL_TOTAL_MIN_S = 3.0
LOCAL_TOTAL_MAX_S = 60.0
#: m-25042483 (Deivid, 2026-11-17: «Bajarlos a 4K 8 bits»): one video stretch takes at
#: most this many seconds of its SOURCE (`end_s - start_s`, before its speed) — what the
#: local assembly's memory and time were measured for (`docs/armado-local-medicion.md`).
#: At ×30, 60 s of output could otherwise read 30 minutes of a 4K video.
SEGMENT_SOURCE_MAX_S = 60.0
SegmentRotation = Literal[0, 90, 180, 270]
#: An effect id as the library writes it (`effects_data/vN.json`).
EFFECT_ID_PATTERN = r"^[a-z][a-z0-9_]{0,39}$"
#: The library's hard cut (`corte`): no transition at all — a block's `transition_in`
#: naming it reads as None (m-25114465).
CUT_EFFECT_ID = "corte"
EffectParamValue = bool | int | float | str


def _span_problem(start: float | None, end: float | None, what: str) -> str | None:
    if (start is None) != (end is None):
        return f"{what} has its start and its end"
    if start is not None and end is not None and end <= start:
        return f"{what} ends after it starts"
    return None


class EffectUse(BaseModel):
    """One effect the owner chose (EF-02): the library entry it is (`effect_id` at
    `version`, `qualify_creative.effects`) and its parameters.

    `start_s`/`end_s`, both or neither, are SECONDS OF THAT PART'S OWN OUTPUT, counted
    from its start, speed already applied — in a normal Clip the part is the whole video.
    None = the whole of the part (or Clip). What crosses parts, in seconds of the whole
    video, belongs to the parent's recipe (ED-15), not here. This type checks only what
    does not depend on the part (not negative, start before end); whether the times fall
    in `[0, part length]` is `validate_recipe`'s.

    `params` is stored as sorted `(name, value)` pairs — immutable and hashable, like
    every field of a frozen part — and serialized as a JSON object, so it round-trips
    either way. Whether the effect exists, is offered and its parameters are in range is
    `validate_recipe`'s, against the library: this type only holds the choice."""

    model_config = ConfigDict(frozen=True)

    effect_id: str = Field(pattern=EFFECT_ID_PATTERN)
    version: int = Field(ge=1)
    params: tuple[tuple[str, EffectParamValue], ...] = Field(default=(), max_length=16)
    start_s: float | None = Field(default=None, ge=0)
    end_s: float | None = Field(default=None, gt=0)

    @field_validator("params", mode="before")
    @classmethod
    def _params_from_mapping(cls, value: object) -> object:
        if isinstance(value, dict):
            return tuple(sorted(value.items()))
        if isinstance(value, list | tuple):
            pairs = [tuple(pair) if isinstance(pair, list) else pair for pair in value]
            return tuple(sorted(pairs, key=lambda pair: str(pair[0]) if pair else ""))
        return value

    @field_serializer("params")
    def _params_as_object(self, params: tuple[tuple[str, EffectParamValue], ...]) -> dict:
        return dict(params)

    @property
    def param_values(self) -> dict[str, EffectParamValue]:
        """The parameters as a fresh dict (a copy: the use itself never changes)."""
        return dict(self.params)

    @model_validator(mode="after")
    def _coherent(self) -> EffectUse:
        names = [name for name, _ in self.params]
        if len(set(names)) != len(names):
            raise ValueError("an effect's parameter is given once")
        problem = _span_problem(self.start_s, self.end_s, "an effect's span")
        if problem:
            raise ValueError(problem)
        return self


class VideoTextPosition(BaseModel):
    """Where the owner dragged a text: the CENTRE of its block of letters, as fractions of
    the 1080×1920 canvas, to 4 decimals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)

    @field_validator("x", "y")
    @classmethod
    def _rounded(cls, value: float) -> float:
        return round(value, 4)


#: m-25454614: how narrow and how wide a Clip's logo may be, as fractions of the canvas width.
CLIP_LOGO_WIDTH_MIN = 0.08
CLIP_LOGO_WIDTH_MAX = 0.88


class ClipLogo(BaseModel):
    """m-25454614: where a Clip's logo sits and how big it is: its CENTRE and its width, as
    fractions of the 1080×1920 canvas (as `VideoTextPosition`), to 4 decimals. The height
    follows the file's own proportion (`video.logo_layer.logo_box`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(ge=CLIP_LOGO_WIDTH_MIN, le=CLIP_LOGO_WIDTH_MAX, allow_inf_nan=False)

    @field_validator("x", "y", "width")
    @classmethod
    def _rounded(cls, value: float) -> float:
        return round(value, 4)


class VideoTextLayer(BaseModel):
    """The owner's text over the video (EF-02; drawn by the compose step, D1): what it
    says, where (`top`/`middle`/`bottom`, inside the safe zones) and when it shows.

    Times (`start_s`, `end_s`) are SECONDS OF THAT PART'S OWN OUTPUT, counted from its
    start, speed already applied — in a normal Clip the part is the whole video. `start_s`
    0 = the part's start; `end_s` None = until its end. The PARENT's texts
    (`MediaInputs.text_layers` of a video by parts' parent, and `VideoRecipe.text_layers`,
    ED-15) are of the whole joined video, from its start. Whether the times fall in
    `[0, part length]` is `validate_recipe`'s.

    D1 (ADR 50): the text is drawn with ADR 49's closed designs, never with styles of its
    own. `layout_id`/`layout_version` name the design of `qualify_creative.layer_spec`
    (`LayoutId`, `catalog_v1.json`) it is drawn with — both or neither; None = the compose
    step's default design (EF-05/EF-19 decide it). Whether that design exists in 9:16
    with a title is `validate_recipe`'s (`unknown_layout`), against the catalog: a stored
    brief keeps reading whatever the catalog becomes."""

    model_config = ConfigDict(frozen=True)

    text: str = Field(min_length=1, max_length=VIDEO_TEXT_MAX)
    place: VideoTextPlace = "bottom"
    start_s: float = Field(default=0.0, ge=0)
    end_s: float | None = Field(default=None, gt=0)
    #: ED-13: `VideoTextLayoutId` — an ADR 49 design or `shadow` («Sin fondo»).
    layout_id: VideoTextLayoutId | None = None
    layout_version: int | None = Field(default=None, ge=1)
    #: m-25367364: the owner accepted a «Mejorar con IA» suggestion for this text (a light
    #: provenance mark — accepting counts as manual input) and the prompt version that wrote
    #: it. Not serialized while unset, so a stored text keeps its shape (and every digest).
    suggested: bool = False
    prompt_version: str | None = Field(default=None, max_length=60)
    model_id: str | None = Field(default=None, max_length=60)
    #: EF-05: the fade in the owner chose (`VIDEO_TEXT_FADE_MIN_S`-`VIDEO_TEXT_FADE_MAX_S`);
    #: a stored text without it reads as `VIDEO_TEXT_FADE_DEFAULT_S`. ED-13: how long its
    #: entrance and its exit take («Tarda en entrar y salir»; «Letra por letra» times its own).
    fade_s: float = Field(
        default=VIDEO_TEXT_FADE_DEFAULT_S, ge=VIDEO_TEXT_FADE_MIN_S, le=VIDEO_TEXT_FADE_MAX_S
    )
    #: ED-13 (m-25029108): how it enters and leaves. Defaults = a text stored before them.
    motion_in: VideoTextMotionIn = "fade"
    motion_out: VideoTextMotionOut = "none"
    #: ED-13 (m-25029108; Deivid, 2026-11-23): the colour the owner picked for «Franja» /
    #: «Recuadro de tu color» (`VIDEO_TEXT_BOX_COLOR_PATTERN`); None = that background's
    #: default. Ignored with `scrim`/`shadow`. Not serialized while None, so a stored text
    #: keeps its shape (and every digest over it).
    box_color: str | None = None
    #: ED-13 round 3 (Deivid, 2026-11-23): the letters' colour the owner picked for «Sin
    #: fondo» (`VIDEO_TEXT_TEXT_COLOR_PATTERN`); None = white. Ignored with the other
    #: backgrounds. Not serialized while None, as `box_color`.
    text_color: str | None = None
    #: ED-13 round 4 (Deivid, 2026-11-23): the letters' size (`VIDEO_TEXT_SIZES`); «Mediana»
    #: is what every text looked like before. Not serialized while `medium`, as `box_color`.
    text_size: VideoTextSize = "medium"
    #: Where the owner moved the text (None = it sits at its `place`). `place` does NOT change
    #: when a text is moved: it is where it came from and still decides the letters' size and
    #: line breaks (the room for `bottom` is smaller than for `top`, so a `place` that
    #: followed the drag would resize the text). Not serialized while None, as `box_color`.
    position: VideoTextPosition | None = None

    @field_validator("text_size", mode="before")
    @classmethod
    def _known_size(cls, value: object) -> object:
        if value not in VIDEO_TEXT_SIZES:
            raise PydanticCustomError(
                "unknown_text_size", "a text's size is one of {known}", {"known": VIDEO_TEXT_SIZES}
            )
        return value

    @field_validator("box_color", mode="before")
    @classmethod
    def _box_color_hex(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str) or not _BOX_COLOR.match(value):
            raise PydanticCustomError(
                "bad_text_box_color", "a text's background colour is a #RRGGBB hex in capitals"
            )
        return value

    @field_validator("text_color", mode="before")
    @classmethod
    def _text_color_hex(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str) or not _BOX_COLOR.match(value):
            raise PydanticCustomError(
                "bad_text_color", "a text's letters colour is a #RRGGBB hex in capitals"
            )
        return value

    @model_serializer(mode="wrap")
    def _without_unset_box_color(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            if self.box_color is None:
                data.pop("box_color", None)
            if self.text_color is None:
                data.pop("text_color", None)
            if self.text_size == "medium":
                data.pop("text_size", None)
            if not self.suggested:
                data.pop("suggested", None)
            if self.prompt_version is None:
                data.pop("prompt_version", None)
            if self.model_id is None:
                data.pop("model_id", None)
            if self.position is None:
                data.pop("position", None)
        return data

    @property
    def effective_position(self) -> VideoTextPosition | None:
        """Where a moved text is drawn: `position`, except that «Franja» (`band`) spans the
        width and only goes up and down, so its x is the centre (the stored one is kept)."""
        if self.position is None or self.layout_id != "band":
            return self.position
        return VideoTextPosition(x=0.5, y=self.position.y)

    @property
    def nearest_place(self) -> str:
        """The place the text is closest to: `place`, or for a moved one the third of the
        canvas its centre is in."""
        if self.position is None:
            return self.place
        if self.position.y < 1 / 3:
            return "top"
        return "bottom" if self.position.y > 2 / 3 else "middle"

    @property
    def effective_box_color(self) -> str | None:
        """`box_color` where it counts (`band`, `brand_fill`); None elsewhere."""
        return self.box_color if self.layout_id in VIDEO_TEXT_BOX_COLOR_LAYOUTS else None

    @property
    def effective_text_color(self) -> str | None:
        """`text_color` where it counts (`shadow`, «Sin fondo»); None elsewhere."""
        return self.text_color if self.layout_id in VIDEO_TEXT_TEXT_COLOR_LAYOUTS else None

    @field_validator("motion_in", "motion_out", mode="before")
    @classmethod
    def _known_motion(cls, value: object, info: ValidationInfo) -> object:
        known = VIDEO_TEXT_MOTIONS_IN if info.field_name == "motion_in" else VIDEO_TEXT_MOTIONS_OUT
        if value not in known:
            raise PydanticCustomError(
                "unknown_text_motion", "a text moves in one of {known}", {"known": known}
            )
        return value

    @model_validator(mode="after")
    def _coherent(self) -> VideoTextLayer:
        if not self.text.strip():
            raise ValueError("a video's text says something")
        if (self.layout_id is None) != (self.layout_version is None):
            raise ValueError("a video text's design names its layout and its version")
        if self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("a video's text disappears after it appears")
        if (
            self.motion_in == "typewriter"
            and len(self.text.strip()) > VIDEO_TEXT_TYPEWRITER_MAX_CHARS
        ):
            raise PydanticCustomError(
                "typewriter_text_too_long",
                "«Letra por letra» takes texts up to {limit} characters",
                {"limit": VIDEO_TEXT_TYPEWRITER_MAX_CHARS},
            )
        if self.text_size == "large" and len(self.text.strip()) > VIDEO_TEXT_LARGE_MAX_CHARS:
            raise PydanticCustomError(
                "text_too_long_for_large",
                "«Grande» takes texts up to {limit} characters",
                {"limit": VIDEO_TEXT_LARGE_MAX_CHARS},
            )
        return self


class SourceSegment(BaseModel):
    """A stretch of the owner's own video (EF-02, «Preparar»/«Cortar»): the file
    (`key`, checked to be the business's by `owned_by` before any read), from `start_s`
    to `end_s` seconds of it, played at `speed` (1 = as recorded; «Cámara rápida» more)
    and turned upright by `rotate` degrees clockwise (EF-03's «Girar»). Order in the
    tuple = order in the video.

    ED-15 (D-T1): `kind` says what the file is. `video` (the default: every stretch
    stored before it) is the above. `photo` is a still photo held on screen: the SAME
    tuple, in the same order as the videos — no type of its own —, from `start_s` 0 to
    `end_s` = how long it shows (`PHOTO_SECONDS_MIN`-`PHOTO_SECONDS_MAX`), at `speed` 1,
    `rotate` allowed. Those rules need no library and never change, so the type checks
    them, each with its `RecipeRefusal` code as the error's `type`.

    m-25114465 (ADR 50 §10, proposed): `transition_in` is how this block blends with the
    block BEFORE it in a normal Clip — a `transition` effect of the library (`fundido`,
    `barrido`) with no span of its own. None is the hard cut (`corte`), and a `corte`
    given explicitly is read as None: a cut is the absence of a transition, so a Clip
    whose joins are all cuts serializes — and digests — exactly as before the field
    existed (`transition_in` None is never dumped). Whether it is offered, built, not on
    the first block and short enough for its blocks is `validate_recipe`'s.

    m-25129405 (ADR 50 §13.2): `kind="ai_part"` is a block made by AI — a «parte con
    IA», a child Clip made by Seedance. Its `key` is not a file but `ai_part:<n>`
    (`ai_part_key`), the entry `n` (from 0) of `MediaInputs.ai_parts` that says how it is
    made (a `VideoPartPlan`, unchanged). It lasts `end_s` from `start_s` 0, upright; its
    `transition_in` is its join as any block's. Every other rule (×1, its length = its
    entry's `seconds`, the switch) is `validate_recipe`'s, each with its code."""

    model_config = ConfigDict(frozen=True)

    key: str = Field(min_length=1, max_length=1024)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    speed: float = Field(default=1.0, ge=SEGMENT_SPEED_MIN, le=SEGMENT_SPEED_MAX)
    rotate: SegmentRotation = 0
    kind: SegmentKind = "video"
    transition_in: EffectUse | None = None

    @field_validator("transition_in", mode="after")
    @classmethod
    def _a_cut_is_no_transition(cls, value: EffectUse | None) -> EffectUse | None:
        return None if value is not None and value.effect_id == CUT_EFFECT_ID else value

    @model_serializer(mode="wrap")
    def _without_a_cut(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        if isinstance(data, dict) and self.transition_in is None:
            data.pop("transition_in", None)
        return data

    @property
    def output_seconds(self) -> float:
        """How long the stretch lasts in the video, at its speed (derived, never stored)."""
        return (self.end_s - self.start_s) / self.speed

    @property
    def ai_part_at(self) -> int | None:
        """m-25129405: the entry of `MediaInputs.ai_parts` an `ai_part` block points to
        (from 0); None for the owner's own video or photo."""
        found = _AI_PART_KEY.match(self.key) if self.kind == AI_PART_KIND else None
        return int(found.group(1)) if found else None

    @model_validator(mode="after")
    def _coherent(self) -> SourceSegment:
        if self.end_s <= self.start_s:
            raise ValueError("a stretch of video ends after it starts")
        if self.kind == AI_PART_KIND and (
            self.ai_part_at is None or self.start_s != 0 or self.rotate != 0
        ):
            raise ValueError("an AI block names its entry (ai_part:<n>) and starts at 0, upright")
        if self.kind == "photo":
            if self.start_s != 0:
                raise PydanticCustomError(
                    "photo_not_from_start", "a photo is shown from its start (start_s 0)"
                )
            if self.speed != 1:
                raise PydanticCustomError("photo_with_speed", "a photo has no speed of its own")
            if not PHOTO_SECONDS_MIN <= self.end_s <= PHOTO_SECONDS_MAX:
                raise PydanticCustomError(
                    "photo_length_out_of_range",
                    "a photo shows {low} to {high} seconds",
                    {"low": PHOTO_SECONDS_MIN, "high": PHOTO_SECONDS_MAX},
                )
        if self.transition_in is not None and (
            self.transition_in.start_s is not None or self.transition_in.end_s is not None
        ):
            raise ValueError("a transition between blocks has no span of its own")
        return self


def _at_most_three_texts(layers: tuple[VideoTextLayer, ...]) -> tuple[VideoTextLayer, ...]:
    if len(layers) > TEXT_LAYERS_MAX:
        raise PydanticCustomError(
            "too_many_texts", "at most {limit} texts over the video", {"limit": TEXT_LAYERS_MAX}
        )
    return layers


#: ED-15 (D-T2): the texts over one part, one Clip or the whole video, in order — at most
#: `TEXT_LAYERS_MAX` (`too_many_texts`, the error's `type`). Whether two of them in the
#: same place overlap needs the part's length (`end_s` None = until its end): that is
#: `validate_recipe`'s (`texts_overlap`).
TextLayers = Annotated[tuple[VideoTextLayer, ...], AfterValidator(_at_most_three_texts)]


def _text_layers_from_legacy(value: object) -> object:
    """ED-15 compatibility: a recipe stored (or sent by the screen) with EF-02's single
    `text_layer` reads as `text_layers` of one. Both keys may come together (the screen
    while it moves to v2): the old one is kept first unless `text_layers` already holds
    it; null is «no text». Any other input is left for the field to validate."""
    if not isinstance(value, dict) or "text_layer" not in value:
        return value
    data = dict(value)
    legacy = data.pop("text_layer")
    layers = data.get("text_layers")
    if legacy is None:
        if layers is None and "text_layers" in data:
            data["text_layers"] = ()
        return data
    current = tuple(layers or ())
    try:
        already = VideoTextLayer.model_validate(legacy) in {
            VideoTextLayer.model_validate(layer) for layer in current
        }
    except ValidationError:
        already = False  # the field reports what is wrong with either
    data["text_layers"] = current if already else (legacy, *current)
    return data


def _local_problem(mode: str, segments: tuple[SourceSegment, ...]) -> PydanticCustomError | None:
    """«Video propio» (EF-02): a `local` part or Clip is made from the owner's OWN video,
    which means at least one `SourceSegment` — a stretch of a file the business uploaded
    (`owned_by`, checked with the other keys before any read). A reference video
    (`clip_video_keys`) or a reel's window is something Seedance follows, never «own
    video»: `local` sends nothing to a vendor."""
    if mode == "local" and not segments:
        return PydanticCustomError(
            "local_needs_own_video", "a local part is made from a stretch of the owner's video"
        )
    return None


PartMode = Literal["reference", "edit", "extend", "local"]
#: The child clip's `clip_reference_mode` for each part mode: the ONE table the brief's
#: validator and `parts._child_brief` share (a new mode is a new row here, never a
#: default that falls into a Seedance call).
CLIP_MODE_OF_PART: dict[str, str] = {
    "reference": "motion",
    "edit": "edit",
    "extend": "extend",
    "local": "local",
}
#: What the plan learned about a part that the owner should read before creating it
#: (VE-08, from the VE-04c UX review; UI-3 renders them, `qualify_api.creative.parts`
#: holds the Spanish text): `people_unclear` — the analysis could not tell whether a
#: person is in it, so it is made new and never «Igual al original»; `describe_it` — the
#: analysis could not see what happens in it, so the owner says it.
PartNotice = Literal["people_unclear", "describe_it"]
PART_NOTICES = ("people_unclear", "describe_it")


class _PartSource(BaseModel):
    """What a part of a video by parts is made from (ADR 44): its mode and, when it comes
    from an analysed reel, the consecutive cuts it covers and the interval kept at the
    join. Shared by the parent's plan entry and the child's reference to it."""

    model_config = ConfigDict(frozen=True)

    mode: PartMode = "reference"
    #: The mode originally assigned by the plan; retained on children as provenance.
    #: A converted split tail remains identifiable after an explicit mode change.
    original_mode: PartMode | None = None
    #: The part's length IN THE JOINED VIDEO, whole seconds (`PART_SECONDS`, 1-10): what
    #: the owner plans and sees. What Seedance is asked for is `generation_seconds`.
    seconds: int = 5
    #: The reel analysis the part comes from (`public_reel_analyses.id`); None without one.
    analysis_id: UUID | None = None
    #: The analysed cuts it covers, consecutive (P2: a part joins cuts up to 4-10 s).
    shot_indexes: tuple[int, ...] = Field(default=(), max_length=32)
    #: The interval of the generated clip the join keeps, in seconds from its start; both
    #: or neither (a 2 s part generated at 4 s keeps 2 of them). Without it the join keeps
    #: the first `seconds`.
    trim_start_s: float | None = Field(default=None, ge=0)
    trim_end_s: float | None = Field(default=None, gt=0)
    #: What the part shows, in the owner's words or the plan's (VE-08). On the child it
    #: is the description THIS version was made from: a new one is a new brief, so an
    #: earlier version keeps showing its own (`piece_versions.brief_id`).
    description: str = Field(default="", max_length=PART_DESCRIPTION_MAX)
    #: VE-08 (UX review of VE-04c): someone seems to talk to the camera in the original
    #: cuts (speech in the cut and a face seen) — the voice family itself is always
    #: `unknown` in the analysis, so this is derived, never read from it.
    talks_to_camera: bool = False
    #: VE-08: what the owner should read about this part (`PartNotice`), in order.
    notices: tuple[PartNotice, ...] = Field(default=(), max_length=len(PART_NOTICES))
    #: UI-4: None inherits the parent's photos; an empty tuple deliberately uses none.
    #: Videos and audio are always this part's own selection, never inherited.
    clip_image_keys: tuple[str, ...] | None = Field(default=None, max_length=CLIP_MAX_IMAGES)
    clip_image_roles: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_IMAGES)
    clip_video_keys: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_VIDEOS)
    clip_audio_keys: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_AUDIOS)
    #: EF-02 (ADR 50): the part's recipe — its effects, its texts over the video (ED-15:
    #: up to `TEXT_LAYERS_MAX`; a stored `text_layer` reads as one) and the stretches of
    #: the owner's own video or photos it is made from, in order. Empty on every part
    #: stored before them: made byte for byte as before.
    effects: tuple[EffectUse, ...] = Field(default=(), max_length=EFFECTS_MAX)
    text_layers: TextLayers = ()
    segments: tuple[SourceSegment, ...] = Field(default=(), max_length=SEGMENTS_MAX)
    #: EF-02/EF-09: what the mode rule proposed — its version (0 = no rule, every part
    #: before it), its reason as a code (never client text) — and whether the owner
    #: changed the mode afterwards (the golden set's free label).
    mode_rule_version: int = Field(default=0, ge=0)
    mode_reason: str = Field(default="", max_length=40, pattern=r"^[a-z0-9_]*$")
    mode_changed_by_owner: bool = False

    @model_validator(mode="before")
    @classmethod
    def _legacy_text_layer(cls, value: object) -> object:
        return _text_layers_from_legacy(value)

    @property
    def generation_seconds(self) -> int:
        """The length the part's child clip asks Seedance for: the part's own, or 4 for a
        part of 1-3 s (Seedance's minimum) — trimmed back to `seconds` at the join."""
        return max(self.seconds, PART_GENERATION_MIN_SECONDS)

    @model_validator(mode="after")
    def _coherent_source(self) -> _PartSource:
        if self.seconds not in PART_SECONDS:
            raise ValueError(
                f"a part lasts {PART_SECONDS.start} to {PART_SECONDS.stop - 1} whole seconds"
            )
        if self.shot_indexes and self.analysis_id is None:
            raise ValueError("a part's cuts belong to a reel analysis")
        if any(index < 0 for index in self.shot_indexes):
            raise ValueError("a cut index is not negative")
        if any(b != a + 1 for a, b in zip(self.shot_indexes, self.shot_indexes[1:], strict=False)):
            raise ValueError("a part covers consecutive cuts, in order")
        if len(set(self.notices)) != len(self.notices):
            raise ValueError("a part's notice is said once")
        if self.clip_image_roles and (
            self.clip_image_keys is None or len(self.clip_image_roles) != len(self.clip_image_keys)
        ):
            raise ValueError("a part's image roles must match its explicit images")
        if any(role not in CLIP_IMAGE_ROLES for role in self.clip_image_roles):
            raise ValueError("a part's image role must be product, place or style")
        if "people_unclear" in self.notices and self.mode == "edit" and not self.clip_video_keys:
            # unknown people = maybe someone of the original: never «Igual al original»
            raise ValueError("a part that may show someone of the original is made new")
        if self.mode == "edit" and self.analysis_id is None and not self.clip_video_keys:
            # `edit` changes a window of the original reel: without one there is nothing
            raise ValueError("an edit part needs the reel it edits")
        if self.mode == "edit" and (len(self.clip_video_keys) > 1 or self.clip_audio_keys):
            raise ValueError("an edit part takes one original video and no reference audio")
        if self.mode == "extend" and (self.clip_video_keys or self.clip_audio_keys):
            raise ValueError("an extend part cannot use its own reference video or audio")
        if self.original_mode == "extend" and self.mode != "extend":
            if self.analysis_id is None or len(self.shot_indexes) != 1:
                raise ValueError("a converted split part identifies its original reel cut")
            if self.mode == "edit" and not self.clip_video_keys:
                raise ValueError(
                    "a converted split part cannot edit the public source without offsets"
                )
        if (self.trim_start_s is None) != (self.trim_end_s is None):
            raise ValueError("a part's trim has its start and its end")
        if (
            self.trim_start_s is not None
            and self.trim_end_s is not None
            and self.trim_end_s <= self.trim_start_s
        ):
            raise ValueError("a part's trim ends after it starts")
        if self.trim_end_s is not None and self.trim_end_s > self.generation_seconds:
            raise ValueError("a part's trim ends within the clip it is cut from")
        if (
            self.trim_start_s is not None
            and self.trim_end_s is not None
            and abs((self.trim_end_s - self.trim_start_s) - self.seconds) > PART_TRIM_TOLERANCE_S
        ):
            # the join keeps the trim: a «2 s» part must not put 4 s in the video
            raise ValueError("a part's trim lasts the part's seconds")
        local = _local_problem(self.mode, self.segments)
        if local is not None:
            raise local
        return self


class VideoPartPlan(_PartSource):
    """One entry of a parent's plan (`MediaInputs.parts`, ADR 44 / VE-06): what the part
    shows, how it is made and how long it lasts in the joined video. Its position in the
    plan is its `part_index` (1-based, as `content_drafts.part_index`)."""

    #: EF-02 (ADR 50): how this part blends with the part BEFORE it at the join (a
    #: `transition` effect of the library: corte, fundido, barrido). Only here: a normal
    #: Clip and a child's `PartRef` have no part before them to blend with. None = the
    #: hard cut of today's join.
    transition_in: EffectUse | None = None

    @model_validator(mode="after")
    def _transition_is_only_a_choice(self) -> VideoPartPlan:
        if self.transition_in is not None and (
            self.transition_in.start_s is not None or self.transition_in.end_s is not None
        ):
            raise ValueError("a transition between parts has no span of its own")
        return self

    #: m-24984421: the mode the plan first gave this entry (`plan_from_analysis` sets
    #: it). The screen may make an orphan «Sigue a la anterior» new and later put it
    #: back; only an entry born `extend` may become `extend` again. None on entries
    #: stored before it existed or built without a reel: none of them may.


class PartsProvenance(BaseModel):
    """Who proposed a parent's plan without a reel (VE-14, «Proponerme las partes»): the
    model that answered, the prompt it was asked with and what the call cost. Stored on
    the parent (`MediaInputs.parts_provenance`) so the plan the owner started from stays
    traceable after he edits it. None on a plan from a reel or one the owner built.
    m-25026636: a local Clip whose AI parts «Pedir una idea» proposed keeps it too."""

    model_config = ConfigDict(frozen=True)

    model_id: str = Field(min_length=1)
    model_revision: str | None = None
    prompt_version: str = Field(min_length=1)
    prompt_fingerprint: str = ""
    pricing_version: str = ""
    cost_usd: Decimal = Field(default=Decimal(0), ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    #: Paid turns the proposal took: 2 means the first answer broke a rule (a price, an
    #: English or film word, too few parts) and was corrected once. 0 on rows stored before
    #: the count existed.
    turns: int = Field(default=0, ge=0)
    #: m-25026636: the id `propose_parts` gave this proposal, to tell two ideas apart.
    #: None on rows stored before it existed.
    proposal_id: UUID | None = None


#: What the owner asked for the parts of a video by parts when he created it (UI-6,
#: m-24921081): `all` its parts, or only the `first` («Probar solo la parte 1»: 1 vista
#: previa, the others stay «Sin crear» until he creates them).
PartsScope = Literal["all", "first"]
#: Why the last attempt to create parts made none (`PartsRequest.refused`). Codes, never
#: client text: the screen chooses the words (`qualify-copy-es`).
PartsRefusal = Literal[
    "unavailable",  # the generation queue is off
    "extend_unavailable",  # VE-13 continuity is not implemented
    "local_unavailable",  # a `local` part could not be made (stored before EF-06)
    "recipe_unavailable",  # EF-02: a part with effects or text — not composed yet
    "effects_invalid",  # EF-02: a part's effects or stretches were refused (`RecipeRefused`)
    "text_missing",  # the video's text did not come out (or is not there yet)
    "needs_description",  # `part` still has to be described
    "needs_previous",  # `part` continues a part that is not created
    "removed",  # `part` was taken out of the video («Quitar parte»)
    "extend_invalid",  # a «Sigue a la anterior» part the reel cannot hold
    "over_budget",  # the team's dollar cap of the business
    "not_enough_previews",  # the month's vistas previas: `missing` short
    "plan_busy",  # the plan kept changing; asking again is safe
    "purged",  # the video's files were purged
    "brand_not_ready",  # the brand kit or the voice is missing
    "error",  # anything else (logged); asking again is safe
    # EF-06 (option A): appended, never reordered
    "local_length_out_of_range",  # a `local` part lasting under 3 s or over 60 s
    # EF-15 (m-25026575): appended, never reordered
    "local_daily_cap_reached",  # today's local builds of the business are spent
    # m-25042483: appended, never reordered
    "segment_source_too_long",  # a video stretch of a `local` part takes over 60 s of source
    "transitions_longer_than_part",  # EF-16: a part shorter than its transitions
]
PARTS_REFUSALS: tuple[str, ...] = get_args(PartsRefusal)


class PartsRequest(BaseModel):
    """The owner's ask for the parts of a video by parts, kept ON THE PARENT
    (`MediaInputs.parts_request`, m-24921081). The screen sets it when it creates the
    parent; the creative worker creates the parts as soon as the parent's text passes,
    with no screen open (`qualify_api.creative.part_request`), and writes here the outcome
    of the last attempt: `refused` None = nothing refused (pending while no part exists,
    done once they do); a code = why nothing was made, `part` the part it is about and
    `missing` the vistas previas short. `attempted_parts` = the parts that attempt asked
    for, always spelled out (m-24993031): scope `all` keeps every part of the plan not
    removed, as `create_parts` reads «all». Empty only before any attempt — or on an
    outcome kept before m-24993031, where empty meant «every part not created yet»."""

    model_config = ConfigDict(frozen=True)

    scope: PartsScope = "all"
    refused: PartsRefusal | None = None
    part: int | None = Field(default=None, ge=1, le=PARTS_MAX)
    missing: int = Field(default=0, ge=0)
    attempted_parts: tuple[int, ...] = Field(default=(), max_length=PARTS_MAX)
    #: When the last outcome was written — the DATABASE's clock, never a process's.
    attempted_at: datetime | None = None
    #: How many attempts were started (0 = none yet). Each attempt takes the next number
    #: before it creates anything and writes its outcome only while it is still the last
    #: one started: a late, older outcome never overwrites a newer attempt's.
    attempt: int = Field(default=0, ge=0)
    #: EF-06 (option A): with `local_length_out_of_range`, how long the part's photos and
    #: videos last at their speed, rounded to 0.1 s — so the screen can say it. None
    #: otherwise.
    duration_s: float | None = None


#: m-25142725: at most this many items on the Clip's reference tracks, photos, videos
#: and audios together.
CLIP_REFERENCES_MAX = 40
ReferenceKind = Literal["photo", "video", "audio"]
REFERENCE_KINDS: tuple[str, ...] = get_args(ReferenceKind)
#: m-25143472: where an item of the reference tracks came from. `owner`: anything the
#: owner chose (every reference stored before the other values); `product`: a photo of a
#: Catálogo product (`product_id`); `piece`: a picture or video of one of the business's
#: pieces; `gallery`: a file of the Galería; `stock`: an «Inspiración» file imported from
#: a stock bank (its key is a stock key); `pinterest`: an image imported from a Pin
#: (`MediaInputs.source_pins` names it).
ReferenceOrigin = Literal["owner", "product", "piece", "gallery", "stock", "pinterest"]
REFERENCE_ORIGINS: tuple[str, ...] = get_args(ReferenceOrigin)
#: m-25143472: the origins whose `source_id` must be given; `gallery` may carry one.
_SOURCE_REQUIRED: frozenset[str] = frozenset({"piece", "stock", "pinterest"})
_SOURCE_ALLOWED: frozenset[str] = _SOURCE_REQUIRED | {"gallery"}
#: m-25143472: what each origin may be — audio is the owner's or a piece's (the sound of
#: one of the business's videos, cut by `qualify_api.creative.piece_sounds`); a Pin is
#: an image.
REFERENCE_ORIGIN_KINDS: dict[str, frozenset[str]] = {
    "owner": frozenset({"photo", "video", "audio"}),
    "product": frozenset({"photo"}),
    "piece": frozenset({"photo", "video", "audio"}),
    "gallery": frozenset({"photo", "video"}),
    "stock": frozenset({"photo", "video"}),
    "pinterest": frozenset({"photo"}),
}


def is_stock_reference_key(key: str | None) -> bool:
    """`t/<tenant>/stock/…` — the same test as `qualify_api.stock.keys.is_stock_key`
    (this package cannot import the API's); a test pins them equal."""
    if not key:
        return False
    parts = key.split("/")
    return len(parts) >= 5 and parts[0] == "t" and parts[2] == "stock"


class ClipReference(BaseModel):
    """m-25142725: one item of a Clip's reference tracks in the single editor — a photo,
    video or audio the AI parts under it follow. `start_s`/`end_s` are seconds of the
    FINAL video; `row` is only the screen's (which track line it sits on, also the
    tie-break of the order).

    m-25143472: `origin` says where it came from (`ReferenceOrigin`). `product` names
    its Catálogo product (`product_id`); `piece`, `stock` and `pinterest` name their
    source (`source_id`, free text as the screen has it: the piece's id, the stock
    file's, the Pin's) and `gallery` may (the Galería file's id); `owner` names neither,
    as every reference stored before. A stock key is only ever `origin` `stock`, so a
    stock file cannot pass as the owner's. Audio is the owner's or a piece's sound; a Pin
    is a photo.
    Which part takes it is `video_pipeline.ai_parts.references_for_parts`'."""

    model_config = ConfigDict(frozen=True)

    kind: ReferenceKind
    key: str = Field(min_length=1, max_length=500)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    row: int = Field(default=0, ge=0, le=CLIP_REFERENCES_MAX)
    origin: ReferenceOrigin = "owner"
    product_id: UUID | None = None
    #: m-25143472: the id of what it came from, as the screen has it (no fixed format).
    source_id: str | None = Field(default=None, min_length=1, max_length=500)

    @model_serializer(mode="wrap")
    def _without_unset_source(self, handler: SerializerFunctionWrapHandler) -> Any:
        """A reference without `source_id` dumps exactly as one stored before the field."""
        data = handler(self)
        if isinstance(data, dict) and self.source_id is None:
            data.pop("source_id", None)
        return data

    @model_validator(mode="after")
    def _coherent(self) -> ClipReference:
        if self.end_s <= self.start_s:
            raise ValueError("a reference ends after it starts")
        if self.kind not in REFERENCE_ORIGIN_KINDS[self.origin]:
            raise ValueError(f"a reference of origin {self.origin} cannot be a {self.kind}")
        if self.origin == "product" and self.product_id is None:
            raise ValueError("a product's reference is a photo of a named product")
        if self.origin != "product" and self.product_id is not None:
            raise ValueError("only a product's reference names a product")
        if self.origin in _SOURCE_REQUIRED and self.source_id is None:
            raise ValueError(f"a reference of origin {self.origin} names its source")
        if self.origin not in _SOURCE_ALLOWED and self.source_id is not None:
            raise ValueError(f"a reference of origin {self.origin} names no source")
        if is_stock_reference_key(self.key) != (self.origin == "stock"):
            raise ValueError("a stock file is a reference of origin stock, and only it")
        return self


class PartRef(_PartSource):
    """A child draft's link to its place in the parent's plan (`MediaInputs.part`): the
    part's 1-based index, its length and how it is made. The child is a `CLIP` whose own
    `duration_seconds` — what Seedance is asked for — is `generation_seconds`. That it
    matches the parent's plan entry (seconds, mode, index) is checked by the service that
    creates the children (VE-08): a brief alone does not see its parent."""

    index: int = Field(ge=1, le=PARTS_MAX)
    #: m-25129406 (ADR 50 §13, PR 2; Deivid: «Sigue a la anterior» after the owner's OWN
    #: video): the owner's video stretch right before this part in its Clip, which
    #: «Sigue a la anterior» continues instead of a previous part's vendor file. Only on
    #: an `extend` child of a Clip, written by the server (`clip_ai_parts`), behind
    #: `QUALIFY_CLIP_EXTEND_OWN_VIDEO` (off) until a paid measurement Deivid approves.
    extend_own: SourceSegment | None = None
    #: m-25205601 (D13): the loose try of the AI part right before this one that a «Sigue a la
    #: anterior» try continues (`DbPreviousParts` reads its file while neither has a Clip).
    #: Written only by the server, only on an `extend` part, and only on a try.
    follows_try: UUID | None = None
    #: m-25142725 (PR B): the items of its Clip's reference tracks this part took when it
    #: was created (`video_pipeline.ai_parts.references_for_parts`), as provenance. Its
    #: `clip_*_keys` are derived from them; empty on every part before the tracks.
    references: tuple[ClipReference, ...] = Field(default=(), max_length=CLIP_REFERENCES_MAX)

    @model_serializer(mode="wrap")
    def _without_empty_references(self, handler: SerializerFunctionWrapHandler) -> Any:
        """A part without references (or a try to follow) dumps exactly as one stored
        before the fields."""
        data = handler(self)
        if isinstance(data, dict):
            if not self.references:
                data.pop("references", None)
            if self.follows_try is None:
                data.pop("follows_try", None)
        return data

    @model_validator(mode="after")
    def _follows_try_only_extends(self) -> PartRef:
        if self.follows_try is not None and self.mode != "extend":
            raise ValueError("only «Sigue a la anterior» follows the try of another part")
        return self

    @model_validator(mode="after")
    def _extend_own_only_extends(self) -> PartRef:
        own = self.extend_own
        if own is None:
            return self
        if self.mode != "extend":
            raise ValueError("only «Sigue a la anterior» continues the owner's own video")
        if own.kind != "video" or own.speed != 1:
            raise ValueError("an own video continued by a part is a video at normal speed")
        return self


class PartRecipe(BaseModel):
    """One part of the engine's work (a Clip is a recipe of one): its 1-based `index`
    in the video, how it is made (`mode`), its length in the video (`seconds`), its
    effects, its texts over the video and the stretches of own video (or photos) it uses,
    how it blends with the part before it (`transition_in`, None in a Clip) and what the
    mode rule said. Pure data: frozen, JSON round-trips, nothing derived is stored.

    Its times are seconds of THE PART'S own output, from its start, speed applied (as
    `EffectUse`/`VideoTextLayer` say). Defined here (ED-15) so a parent's `VideoRecipe`
    can hold it; `qualify_api.creative.video_pipeline` re-exports it under the same name.
    A stored `text_layer` reads as `text_layers` of one."""

    model_config = ConfigDict(frozen=True)

    index: int = Field(ge=1, le=PARTS_MAX)
    mode: PartMode = "reference"
    seconds: float = Field(gt=0)
    effects: tuple[EffectUse, ...] = Field(default=(), max_length=EFFECTS_MAX)
    text_layers: TextLayers = ()
    segments: tuple[SourceSegment, ...] = Field(default=(), max_length=SEGMENTS_MAX)
    transition_in: EffectUse | None = None
    mode_rule_version: int = Field(default=0, ge=0)
    mode_reason: str = ""
    mode_changed_by_owner: bool = False

    @model_validator(mode="before")
    @classmethod
    def _legacy_text_layer(cls, value: object) -> object:
        return _text_layers_from_legacy(value)

    @property
    def has_own_video(self) -> bool:
        """«Video propio»: at least one stretch of a file the owner uploaded."""
        return bool(self.segments)


class VideoRecipe(BaseModel):
    """The recipe of a whole video by parts (ED-15), kept on the parent
    (`MediaInputs.video_recipe`): its parts in video order (`PartRecipe`, indexes 1..N)
    and what crosses them — `text_layers` (up to `TEXT_LAYERS_MAX`) and `effects` (up to
    `EFFECTS_MAX`) whose times are SECONDS OF THE WHOLE VIDEO, from its start (`end_s`
    None = until its end; an effect with no span = the whole video). What lives inside a
    part stays relative to that part, as in EF-02.

    The type checks only what needs no library; `validate_video_recipe` checks the rest
    (spans inside `[0, seconds]`, overlaps, `max_per_part`). When the parts are reordered
    or trimmed, `refit_video_recipe` keeps each block at its absolute time."""

    model_config = ConfigDict(frozen=True)

    parts: tuple[PartRecipe, ...] = Field(min_length=1, max_length=PARTS_MAX)
    text_layers: TextLayers = ()
    effects: tuple[EffectUse, ...] = Field(default=(), max_length=EFFECTS_MAX)

    @model_validator(mode="before")
    @classmethod
    def _legacy_text_layer(cls, value: object) -> object:
        return _text_layers_from_legacy(value)

    @model_validator(mode="after")
    def _parts_in_order(self) -> VideoRecipe:
        if [part.index for part in self.parts] != list(range(1, len(self.parts) + 1)):
            raise ValueError("a video's parts are numbered 1 to N in video order")
        return self

    @property
    def seconds(self) -> float:
        """How long the whole video lasts: its parts' lengths, joined (derived)."""
        return float(sum(part.seconds for part in self.parts))


class RefitVideoRecipe(NamedTuple):
    """What `refit_video_recipe` gives back: the recipe on its new parts, and every block
    of the whole video it had to take out because it would start at or after the new end
    (in their original order) — returned, never lost in silence: the screen tells the
    owner which texts and effects no longer fit."""

    recipe: VideoRecipe
    dropped_text_layers: tuple[VideoTextLayer, ...]
    dropped_effects: tuple[EffectUse, ...]


def refit_video_recipe(recipe: VideoRecipe, parts: Sequence[PartRecipe]) -> RefitVideoRecipe:
    """The whole video's recipe after its parts were reordered, added, removed or trimmed
    (pure): `parts` is the new order (renumbered 1..N here). Each part's own effects and
    texts move with it untouched — their times are the part's. Each block of the WHOLE
    video (`text_layers`, `effects`) keeps its ABSOLUTE time: a block ending past the new
    end is cut at it; one that would START at or after it is taken out and returned in
    `dropped_*` (the decision of ED-15: dropped and reported, not refused — reordering
    must always be possible). A block with no end (a text's `end_s` None, an effect with
    no span) still runs to the end, whatever it is now. An empty `parts` is a
    `ValueError`: a video by parts has at least one part."""
    if not parts:
        raise ValueError("a video by parts keeps at least one part")
    renumbered = tuple(
        part if part.index == at else part.model_copy(update={"index": at})
        for at, part in enumerate(parts, 1)
    )
    total = float(sum(part.seconds for part in renumbered))
    texts: list[VideoTextLayer] = []
    dropped_texts: list[VideoTextLayer] = []
    for layer in recipe.text_layers:
        if layer.start_s >= total:
            dropped_texts.append(layer)
        elif layer.end_s is not None and layer.end_s > total:
            texts.append(layer.model_copy(update={"end_s": total}))
        else:
            texts.append(layer)
    effects: list[EffectUse] = []
    dropped_effects: list[EffectUse] = []
    for use in recipe.effects:
        if use.start_s is None or use.end_s is None:
            effects.append(use)
        elif use.start_s >= total:
            dropped_effects.append(use)
        elif use.end_s > total:
            effects.append(use.model_copy(update={"end_s": total}))
        else:
            effects.append(use)
    refit = VideoRecipe(parts=renumbered, text_layers=tuple(texts), effects=tuple(effects))
    return RefitVideoRecipe(refit, tuple(dropped_texts), tuple(dropped_effects))


#: m-25119867: a refusal code a plan entry may carry (`ClipAvatarSlot.refused`).
_PLAN_REFUSAL = r"^[a-z0-9_]*$"


class ClipAvatarSlot(BaseModel):
    """m-25119867 (option B of m-25112920): one avatar block a `local` Clip waits for,
    chosen at its first «Crear». `slot` is the block's `part_index` under the Clip (1 to
    `PARTS_MAX`, migration 0119's range); `at` the index of the owner's stretch it goes
    BEFORE (`len(segments)` = at the end; equal `at` keep slot order); `seconds_estimate`
    its script read aloud, the length the screen drew it with. `refused` is the server's
    code when the block cannot go into the Clip as it came out (`clip_too_long`): the
    owner retries or removes it (m-25119867 PR 2). Pure data, server-owned, in
    `content_briefs.media`."""

    model_config = ConfigDict(frozen=True)

    slot: int = Field(ge=1, le=PARTS_MAX)
    at: int = Field(ge=0, le=SEGMENTS_MAX)
    seconds_estimate: int = Field(ge=1, le=int(LOCAL_TOTAL_MAX_S))
    refused: str | None = Field(default=None, max_length=40, pattern=_PLAN_REFUSAL)
    #: When the server first saw this block failed (or refused it): the Clip waits for the
    #: owner `CLIP_AVATAR_OWNER_WAIT` (72 h, ADR 50 §11 P2) from the latest one. None while
    #: the block is fine; a retry clears it.
    failed_at: datetime | None = None


def _plan_slots_unique(plan: tuple[ClipAvatarSlot, ...]) -> tuple[ClipAvatarSlot, ...]:
    if len({entry.slot for entry in plan}) != len(plan):
        raise ValueError("each avatar block of a Clip has its own slot")
    return plan


# -- m-25128784 (ADR 50 §12): the «Personajes» track of a Clip ----------------------------

#: A scene lasts 5 to 10 whole seconds (ADR 50 §12.1).
CHARACTER_SCENE_MIN_S = 5
CHARACTER_SCENE_MAX_S = 10
#: At most 3 scenes in one video (§12.2) — they never overlap.
CHARACTER_SCENES_MAX = 3
#: The line fits in its scene: at most `15 × (duration − 2.5)` characters — 37 at 5 s,
#: 82 at 8 s, 112 at 10 s. `[H]` from AVESC-001: the character started speaking between
#: second 2.0 and 5.9 and read about 14 characters a second.
CHARACTER_LINE_CHARS_PER_SECOND = 15
CHARACTER_LINE_LEAD_S = 2.5
#: Two scenes touch, never overlap: a tolerance for the editor's float seconds.
_SCENE_EPSILON_S = 1e-6


def character_line_max_chars(duration: int) -> int:
    """How many characters the line of a `duration`-second scene may have (§12.2)."""
    import math  # noqa: PLC0415

    return math.floor(CHARACTER_LINE_CHARS_PER_SECOND * (duration - CHARACTER_LINE_LEAD_S))


class CharacterSceneProduct(BaseModel):
    """The product the character shows: a Catálogo product and one of its photos, sent
    as a reference — never drawn again (ADR 50 §12.3)."""

    model_config = ConfigDict(frozen=True)

    product_id: UUID
    photo_key: str = Field(min_length=1, max_length=500)


class CharacterSceneBackground(BaseModel):
    """Where the scene happens: a photo of the place the owner uploaded (`photo`) or a
    background Seedream drew from the owner's description, already kept (`drawn`, its
    prompt asks for no signs nor letters — R6). Either way a file of this business."""

    model_config = ConfigDict(frozen=True)

    key: str = Field(min_length=1, max_length=500)
    source: Literal["photo", "drawn"] = "photo"


class CharacterSceneItem(BaseModel):
    """One appearance of the brand's saved character in a Clip (ADR 50 §12.2): its own
    scene, `duration` whole seconds from `start` of the Clip's output, that REPLACES what
    the owner had there (the Clip does not get longer). `line` is what the character
    says — written by the owner or suggested and approved by them (`line_suggested`,
    with the suggestion's prompt version, m-25129386). `transition_in` is how the scene
    comes in (any library transition, §12.6 — refused by the server until the assembly
    draws it, m-25128784 PR 2); it always leaves with «Corte». Written by
    the editor; the server checks the whole track before writing or paying."""

    model_config = ConfigDict(frozen=True)

    character_id: UUID
    product: CharacterSceneProduct
    background: CharacterSceneBackground
    line: str = Field(min_length=1, max_length=500)
    start: float = Field(ge=0, le=LOCAL_TOTAL_MAX_S)
    duration: int
    line_suggested: bool = False
    line_prompt_version: str | None = Field(default=None, max_length=60)
    #: The scene's own stable key, minted by the editor when the scene is added and kept
    #: while it is edited (m-25129386): what «Sugerir con IA» counts its daily cap by.
    #: Never part of the scene's digest (`character_scene.scene_inputs`): moving or
    #: re-keying a scene changes nothing that is paid.
    key: UUID | None = None
    transition_in: EffectUse | None = None
    #: Server-owned (m-25128784 PR 2): when the Clip's wait first saw this scene failed —
    #: its failure email goes out with it and the Clip waits for the owner 72 h from the
    #: latest one (ADR 50 §12.1, §11 P2). None while the scene is fine; never sent by the
    #: editor (a «Crear» with it is refused) and never part of the scene's digest.
    failed_at: datetime | None = None

    @field_validator("line")
    @classmethod
    def _line_said(cls, value: str) -> str:
        line = " ".join(value.split())
        if not line:
            raise PydanticCustomError("character_line_empty", "the character has to say something")
        return line

    @field_validator("transition_in")
    @classmethod
    def _cut_is_none(cls, value: EffectUse | None) -> EffectUse | None:
        return None if value is not None and value.effect_id == CUT_EFFECT_ID else value

    @model_validator(mode="after")
    def _fits(self) -> CharacterSceneItem:
        if not CHARACTER_SCENE_MIN_S <= self.duration <= CHARACTER_SCENE_MAX_S:
            raise PydanticCustomError(
                "character_scene_duration",
                "a scene lasts {low} to {high} whole seconds, not {duration}",
                {
                    "low": CHARACTER_SCENE_MIN_S,
                    "high": CHARACTER_SCENE_MAX_S,
                    "duration": self.duration,
                },
            )
        limit = character_line_max_chars(self.duration)
        if len(self.line) > limit:
            raise PydanticCustomError(
                "character_line_too_long",
                "the line has {chars} characters; a {duration}-second scene takes {limit}",
                {"chars": len(self.line), "duration": self.duration, "limit": limit},
            )
        return self

    @property
    def end(self) -> float:
        return self.start + self.duration


def _scenes_apart(scenes: tuple[CharacterSceneItem, ...]) -> tuple[CharacterSceneItem, ...]:
    """ADR 50 §12.2: at most `CHARACTER_SCENES_MAX` scenes, one at a time."""
    if len(scenes) > CHARACTER_SCENES_MAX:
        raise PydanticCustomError(
            "too_many_character_scenes",
            "a video has at most {cap} scenes, not {count}",
            {"cap": CHARACTER_SCENES_MAX, "count": len(scenes)},
        )
    ordered = sorted(scenes, key=lambda scene: scene.start)
    for before, after in zip(ordered, ordered[1:], strict=False):
        if after.start < before.end - _SCENE_EPSILON_S:
            raise PydanticCustomError(
                "character_scenes_overlap", "two scenes cannot play at the same time"
            )
    return scenes


class TrimBefore(BaseModel):
    """The interval a part's file kept before its owner's trim (`params.part`), to put back
    if the Clip's new version does not come out; None = that end was not set."""

    model_config = ConfigDict(frozen=True)

    asset_id: UUID
    start_s: float | None = None
    end_s: float | None = None


class CopiedFrom(BaseModel):
    """m-25388360, server-owned (provenance): the piece an edited copy was made from, as it
    was when it was copied."""

    model_config = ConfigDict(frozen=True)

    draft_id: UUID
    revision: int = Field(ge=1)
    version_id: UUID


class OwnerRebuild(BaseModel):
    """m-25388633, server-owned: a change its owner made to a made Clip. ONE revision (the
    one it starts) keeps the text of the version shown instead of writing a new one."""

    model_config = ConfigDict(frozen=True)

    revision: int = Field(ge=1)
    #: A trim, a rearrangement or a placed block: if the new version does not come out, the
    #: brief and the intervals go back to what there was just before the change
    #: (`previous_brief_id`, `trims`).
    restore_on_failure: bool = False
    previous_brief_id: UUID | None = None
    trims: tuple[TrimBefore, ...] = ()


class MediaInputs(BaseModel):
    """What the operator hands the generator besides the words — per `ContentKind`,
    every image optional unless the kind cannot work without it. Keys are the upload
    store's keys (`uploads/<tenant>/…`), never vendor URLs."""

    model_config = ConfigDict(frozen=True)

    background_key: str | None = None
    product_keys: tuple[str, ...] = Field(default=(), max_length=MAX_PRODUCT_IMAGES)
    #: Where the product's photos come from (stock plan R2, 2026-10-16): the brand's own
    #: (`catalog`: the catalog or an upload), or a stock image the operator chose to
    #: ILLUSTRATE the product (`stock`). Provenance only since 2026-10-19: the licence
    #: guard lets a `t/{tenant}/stock/…` key into `product_keys` either way.
    resource_plan_version: int = 0
    brand_application_version: int = 0
    #: Server-owned (m-24820842, 2026-11-02): which prompt compiler a NEW execution was
    #: stamped with (`MediaProducer.prepare_new_brief`). 0 = every brief before it, compiled
    #: byte for byte as before; 1 = edit clips without the duplicated replication guidance,
    #: with the brand identity's hard floor and the clip routes' per-route budget; 2
    #: (2026-11-03, audit `auditoria-prompts-clip-20261103.md` §7) = the Seedance 2.x clip
    #: routes (motion clip, reel replica, animated gallery slide) in plain full sentences,
    #: no written text on screen, no per-field caps. 0 and 1 stay byte for byte as they were.
    #: 3 = a gallery slide's scene in plain sentences; 4 (m-25017275) = Seedream scenes with
    #: no new text or overlays; 5 (m-24985141) = general wording for any business and pieces
    #: without a product (`media.PROMPT_COMPILER_VERSION`).
    prompt_compiler_version: int = 0
    #: Server-owned (m-24820842): the words a GENERATED script may have on a Seedance 2.x
    #: talking video (`MediaProducer.talking_script_word_budget`), set for the copy call
    #: only; and how many times the copy was asked to rewrite a script over it.
    script_word_budget: int | None = None
    script_rewrites: int = 0
    product_image_roles: tuple[str, ...] = ()
    product_source: str = PRODUCT_SOURCE_CATALOG
    #: Flyer only: one slide per product instead of a single composed image.
    carousel: bool = False
    #: Target length of a script / video.
    duration_seconds: int = 30
    #: Avatar video: the voice that reads the script — `"brand"` (the brand's own cloned
    #: voice, resolved server-side) or a public Seed Speech voice id (§ 2026-10-16).
    #: `avatar_look_id` is the retired HeyGen library look, kept so old briefs still read.
    avatar_look_id: str | None = None
    voice_id: str | None = None
    #: Animated avatar: generated from `avatar_prompt`, or animated from
    #: `avatar_image_key`.
    avatar_source: AvatarSource | None = None
    avatar_prompt: str = Field(default="", max_length=AVATAR_PROMPT_MAX)
    avatar_image_key: str | None = None
    #: The operator confirmed they may animate the uploaded image (it is not a photo of
    #: a real person used without consent — HeyGen's photo mode asks nobody).
    avatar_rights_confirmed: bool = False
    #: The operator's own script for a video — read word for word instead of Claude's.
    own_script: str = Field(default="", max_length=SCRIPT_MAX)
    #: m-25367364: `own_script` is a «Mejorar con IA» version as it came, with its prompt
    #: version and model (not serialized while unset).
    own_script_suggested: bool = False
    own_script_prompt_version: str | None = Field(default=None, max_length=60)
    own_script_model_id: str | None = Field(default=None, max_length=60)
    #: Avatar video (m-24828920): burn in subtitles of what the presenter says, in the
    #: brand's font and colours. The operator's choice when creating the video; off for
    #: a brief from before it existed.
    subtitles: bool = False
    #: The retired HeyGen avatar engine (avatar_iv/iii) — kept so old briefs still read.
    engine: str = "avatar_iv"
    #: Which vendor renders the avatar kinds (§ request 2026-10-07; OmniHuman since
    #: 2026-10-16). HeyGen stays the default so a brief stored before then reads exactly
    #: as it was asked — and is refused as retired; the generator always sends the
    #: platform's engine (`QUALIFY_VIDEO_ENGINE`). With Seedance and OmniHuman there is no
    #: library look: the presenter is described (`avatar_prompt`) or animated from
    #: `avatar_image_key`, and Seedream composes it with the products and the background.
    video_engine: VideoEngine = VideoEngine.HEYGEN
    #: Advertising image only: what it is built from, and the scene the image model is
    #: asked for — Seedream renders it with those photos as references (2026-10-07).
    ad_mode: AdImageMode | None = None
    scene_prompt: str = Field(default="", max_length=SCENE_PROMPT_MAX)
    #: Advertising image only (m-25192166): what the owner typed of the topic, word for word
    #: (`qualify_api.creative.topic_source`); () = nothing, a model proposed it. None = a
    #: brief that does not say, such as every one stored before this. `topic_unsure`:
    #: sentences of a proposal that the owner changed in part, so they are of both.
    topic_typed: tuple[str, ...] | None = None
    topic_unsure: tuple[str, ...] = ()
    #: «Usar mi foto» (`AdImageMode.OWN_PHOTO`, m-25017286): server-owned — the reference
    #: (`p:<product_media id>` / `n:<business_media id>`) of the catalog or Galería photo in
    #: `product_keys[0]`, resolved by `ContentService.create_draft` and locked there
    #: (`piece_media_refs`, ADR 49 §2.6). None when that file is the piece's own copy (an
    #: upload): nothing to lock.
    own_photo_ref: str | None = Field(
        default=None,
        pattern=r"^[np]:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    )
    #: The price the composition PRINTS (a pill on the advertising image, the template's
    #: `price_line`) — ticket 24803289: in the catalog's format, set by the caller,
    #: never a model's words. "" prints nothing.
    price_line: str = Field(default="", max_length=PRICE_LINE_MAX)
    #: m-25042541: `price_line` is what the owner typed in «Datos clave» for this piece,
    #: not the catalog's price: it is printed as it is, never replaced by the catalog's.
    price_edited: bool = False
    #: Template kind: the recipe the operator picked when they overrode the router's
    #: suggestion (plan-mvp-plantillas-remotion.md §3). Empty = let the router choose.
    template_id: str | None = None
    template_version: int | None = Field(default=None, ge=1)
    #: Template kind: render the template's VIDEO in the brief's format («Video
    #: publicitario», § 2026-10-13) rather than its still («Con plantilla»). A Reel is
    #: always the video, so a brief stored before this field existed reads the same.
    template_video: bool = False
    #: Resources of the Brand Kit chosen for THIS piece (§ request 2026-10-06) — apart
    #: from the background and the products: the logo goes where the brand mark goes (the
    #: template's and the flyer's logo slot, a corner of the avatar's scene), and each
    #: element is used as its own usage note says. R2 keys of the brand's assets.
    brand_logo_key: str | None = None
    #: m-25454614: the Clip editor's logo, drawn over the video from `brand_logo_key` where
    #: and as wide as this says. Only when set: a Clip with the key alone is made as before.
    #: Not serialized while unset.
    clip_logo: ClipLogo | None = None
    #: Additional logo variants integrated into the scene, never extra local signatures.
    #: The shared resource allowance covers these plus `brand_element_keys`.
    brand_logo_reference_keys: tuple[str, ...] = ()
    #: False: local signature as before. True: the selected logo is part of the
    #: generated scene, without a second local signature of the same mark.
    brand_logo_in_scene: bool = True
    #: m-24820842 (UX review B7): the owner's answer to «¿Dónde lo ponemos?», as a field
    #: instead of a sentence appended to the topic. None (every brief stored before it,
    #: and a request that does not say): today's behaviour, where the topic's own words
    #: (`LOGO_SIGNATURE_REQUEST` included) decide. "scene": the logo goes inside the
    #: image or video. "signature": the main logo (`brand_logo_key`) is the corner
    #: signature, laid locally after the image model; the resource selector and the
    #: preflight treat it so (`qualify_api.creative.resource_selection`). Frozen with the
    #: brief like every other media input.
    brand_logo_placement: Literal["scene", "signature"] | None = None
    brand_element_keys: tuple[str, ...] = Field(default=(), max_length=MAX_BRAND_ELEMENTS)
    #: Clip and Ad (§ request 2026-10-14): a video the operator gives as the piece's
    #: reference — its pace, framing and structure to follow. An upload-store key; kept
    #: on the brief so the draft records it. No engine reads it yet (Seedance 1.0 takes
    #: only a first frame; HeyGen, a look), so it changes nothing rendered today.
    reference_video_key: str | None = None
    #: Clip (§ request 2026-10-14): the frame the video starts on and the one it ends
    #: on, and what it follows — images, videos and audio. Upload-store or catalog keys.
    #: With any reference the clip goes to a Seedance 2.x model, which takes the frames
    #: only as described references (the API does not mix `first_frame` with them);
    #: with frames alone Seedance animates from the first towards the last.
    clip_first_frame_key: str | None = None
    clip_last_frame_key: str | None = None
    #: On the PARENT of a video by parts (m-24984421) these are the owner's images for
    #: its parts, with their roles below; each part takes what its mode admits
    #: (`qualify_api.creative.parts.part_images`).
    clip_image_keys: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_IMAGES)
    #: What each of `clip_image_keys` is (§ request 2026-10-14), in the same order:
    #: `CLIP_IMAGE_ROLES` — the client's product, its place, or a look to borrow. Empty
    #: means every one is the product (a brief from before the roles).
    clip_image_roles: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_IMAGES)
    clip_video_keys: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_VIDEOS)
    #: Ordinary clips borrow motion; a reel replica edits one original video in place;
    #: a part of a video by parts may continue the previous part (`extend`, ADR 44);
    #: `local` (EF-02, ADR 50) = the owner's own video with local effects, no Seedance —
    #: refused before anything is written or paid until EF-05/EF-06 produce it.
    clip_reference_mode: Literal["motion", "edit", "extend", "local"] = "motion"
    #: EF-02 (ADR 50): a Clip's recipe, as `_PartSource` keeps a part's — on a CHILD it
    #: is copied from its `part`; on the PARENT of a video by parts `text_layers` are the
    #: whole video's texts and `effects`/`segments` stay empty (each part has its own).
    #: ED-15: up to `TEXT_LAYERS_MAX` texts; a stored `text_layer` reads as one.
    effects: tuple[EffectUse, ...] = Field(default=(), max_length=EFFECTS_MAX)
    text_layers: TextLayers = ()
    segments: tuple[SourceSegment, ...] = Field(default=(), max_length=SEGMENTS_MAX)
    mode_rule_version: int = Field(default=0, ge=0)
    mode_reason: str = Field(default="", max_length=40, pattern=r"^[a-z0-9_]*$")
    mode_changed_by_owner: bool = False
    #: Server-owned (EF-02, like `prompt_compiler_version`): which effects pipeline a NEW
    #: execution was stamped with. 0 = every brief before it — and every brief until
    #: EF-06 —, produced byte for byte by today's `_clip`; ≥ 1 delegates to
    #: `qualify_api.creative.video_pipeline`. `create_draft` resets what a caller sends.
    effects_pipeline_version: int = Field(default=0, ge=0)
    #: Server-owned (m-25112920, ADR 50 amendment [PROPUESTO]): this avatar brief is a
    #: BLOCK of a Clip — a child `AVATAR_VIDEO` / `ANIMATED_AVATAR_VIDEO` draft under the
    #: Clip (`parent_draft_id`), whose talking video enters the Clip's recipe as a video
    #: stretch. Only `qualify_api.creative.clip_avatar` sets it; `create_draft` refuses a
    #: brief that carries it (`check_part_link`: a block never exists loose). Kept in
    #: `content_briefs.media` (no migration); False for
    #: every brief stored before it, which reads exactly as it did.
    clip_avatar_block: bool = False
    #: Server-owned (m-25119867, option B): the avatar blocks a `local` Clip chosen at
    #: its first «Crear» waits for, before it is assembled once
    #: (`qualify_api.creative.clip_avatar.create_clip_with_blocks`). Only that service sets
    #: it; `create_draft` refuses a brief that carries it. When every block is made, the
    #: Clip gets a new brief with their videos as stretches and this plan empty. Empty on
    #: every brief stored before it, which reads exactly as it did.
    clip_avatar_plan: Annotated[tuple[ClipAvatarSlot, ...], AfterValidator(_plan_slots_unique)] = (
        Field(default=(), max_length=PARTS_MAX)
    )
    #: m-25128784 (ADR 50 §12): the «Personajes» track of a `local` Clip — each item a
    #: scene of the brand's saved character that replaces the owner's video in its
    #: window. On a `CHARACTER_SCENE` child it holds exactly that scene. Empty on every
    #: brief stored before it, which reads exactly as it did.
    character_scenes: Annotated[tuple[CharacterSceneItem, ...], AfterValidator(_scenes_apart)] = ()
    #: Server-owned (m-25119867, provenance): the brief the owner sent that the server
    #: derived this one from (`content_briefs.id`) — a Clip's brief with its avatar blocks'
    #: videos put in its recipe (option B, `ContentService._replace_clip_brief`) or with a
    #: block placed (option A, `ClipAvatarService.place_block`); a brief derived from a
    #: derived one keeps pointing to the owner's. `create_draft` clears it. None on every
    #: brief the owner sent and on every one stored before it.
    derived_from_brief_id: UUID | None = None
    #: m-25388633, server-owned (`OwnerRebuild`): never the caller's (`new_draft_inputs`
    #: clears it). None on every brief «Crear» stores.
    owner_rebuild: OwnerRebuild | None = None
    #: m-25388360, server-owned (provenance): the piece this one is an edited copy of
    #: (`CopiedFrom`). Never the caller's (`new_draft_inputs` clears it); a part's own brief
    #: carries its own source part, never the Clip's.
    copied_from: CopiedFrom | None = None

    @model_serializer(mode="wrap")
    def _without_unset_server_marks(self, handler: SerializerFunctionWrapHandler) -> Any:
        """A brief without these marks dumps exactly as one stored before the fields."""
        data = handler(self)
        if isinstance(data, dict):
            for name in (
                "owner_rebuild",
                "copied_from",
                "own_script_prompt_version",
                "own_script_model_id",
                "clip_logo",
            ):
                if getattr(self, name) is None:
                    data.pop(name, None)
            if not self.own_script_suggested:
                data.pop("own_script_suggested", None)
        return data

    #: m-24820842 (founder, 2026-11-02): a reel replica may put the Brand Kit's approved
    #: CTAs on the text surfaces the original reel ALREADY shows (never new ones). Off by
    #: default; read only by the edit-clip prompt compiler 1 (`prompt_compiler_version`).
    replication_brand_text: bool = False
    #: m-24820837: the reel a replica was made from — kept on the brief (in
    #: `content_briefs.media`, no migration) so the piece shows its origin even after the
    #: original reel is gone. Only a replica has it: an ordinary clip never carries one.
    source_reel: SourceReelProvenance | None = None
    #: Explicitly imported Pinterest images; source records travel only with a selected
    #: image or frame, and are not prompt instructions or a catalogue of fetched Pins.
    source_pins: tuple[SourcePinProvenance, ...] = Field(
        default=(), max_length=MAX_PRODUCT_IMAGES + CLIP_MAX_IMAGES + 3
    )
    clip_audio_keys: tuple[str, ...] = Field(default=(), max_length=CLIP_MAX_AUDIOS)
    #: Clip (§ request 2026-10-23): the sound Seedance makes with the video. On by
    #: default — what every clip had before the switch; a model without audio (1.0)
    #: makes it silent either way.
    clip_audio: bool = True
    #: Clip (founder, 2026-11-03: «como subtítulos»): the approved copy's hook and CTA burnt
    #: in over the finished clip in the brand's type and colours, AFTER Seedance (which
    #: garbles lettering) — the video prompt stays free of written text either way. Off by
    #: default and for every brief stored before it existed; part of the frozen inputs.
    clip_subtitles: bool = False
    #: A carousel made from Galería (CM-6, m-24955927): what the owner chose on /create
    #: for the sound of their business videos (D1; off by default, D6) — each slide's
    #: `audio` is what it actually keeps — and the version of the assembly that laid the
    #: slides out (provenance). False / "" on every other piece.
    gallery_audio: bool = False
    gallery_assembly_version: str = ""

    @property
    def clip_has_references(self) -> bool:
        return bool(self.clip_image_keys or self.clip_video_keys or self.clip_audio_keys)

    #: Carousel kind (§ request 2026-10-09): the slides in order, and whether a closing
    #: slide with the CTA on the brand gradient ends it (it counts toward the ten).
    slides: tuple[CarouselSlide, ...] = Field(default=(), max_length=CAROUSEL_MAX_SLIDES)
    closing_slide: bool = False
    #: Video by parts (ADR 44, VE-06), the PARENT (`ContentKind.SHOT_VIDEO`): the plan,
    #: parts in order (1 to `PARTS_MAX`, checked by the brief). Empty on any other piece.
    parts: tuple[VideoPartPlan, ...] = ()
    #: Video by parts, the PARENT (m-24984421): the parts the owner took out of the plan
    #: in «Orden del clip», kept so the screen can offer them back. Never made: `parts`
    #: alone is what `create_parts` turns into children, in its order. Bounded (UI-4):
    #: at most the `PARTS_MAX` parts a plan can start with plus `PARTS_MAX` parts the
    #: owner added («Añadir parte») and took out again, so the kept history cannot grow
    #: without limit through repeated add-and-remove.
    parts_removed: tuple[VideoPartPlan, ...] = Field(default=(), max_length=PARTS_REMOVED_MAX)
    #: Video by parts, a CHILD (a `CLIP` draft with `parent_draft_id`): its place in the
    #: parent's plan. Its `duration_seconds` is then the part's `generation_seconds`.
    part: PartRef | None = None
    #: m-25129405 (ADR 50 §13.2): a normal `local` Clip's «partes con IA» — what each
    #: `ai_part` block of `segments` is made from (its `key` is `ai_part:<n>`, `n` the
    #: position here from 0), one entry per block, each a `VideoPartPlan` unchanged. Its
    #: join is the block's `transition_in`, never the entry's. Empty on every other brief
    #: and on every one stored before it. Checked by `validate_recipe`.
    ai_parts: tuple[VideoPartPlan, ...] = Field(default=(), max_length=PARTS_MAX)
    #: m-25142725: a normal `local` Clip's reference tracks (`ClipReference`), in seconds
    #: of the final video, and which contract they follow: 0 = every brief before them
    #: (the old per-part `clip_*_keys` are read as today); 1 = the tracks, and the old
    #: fields are refused (`references_and_old_fields`). Checked by `validate_recipe`.
    clip_references: tuple[ClipReference, ...] = Field(default=(), max_length=CLIP_REFERENCES_MAX)
    references_version: int = Field(default=0, ge=0, le=1)
    #: Video by parts, the PARENT: who proposed its plan without a reel (VE-14); None
    #: when the plan came from a reel or the owner built it himself. m-25026636: also a
    #: local Clip's (not a part's), when «Pedir una idea» proposed its `ai_parts`.
    parts_provenance: PartsProvenance | None = None
    #: Video by parts, the PARENT (m-24921081): what the owner asked to create of its
    #: parts and the outcome of the last attempt. None on a parent whose parts are
    #: created only on the screen's own ask, and on any other piece.
    parts_request: PartsRequest | None = None
    #: Video by parts, the PARENT (ED-15): the recipe of the whole video — its
    #: parts and what crosses them, in seconds of the WHOLE video (`VideoRecipe`). None
    #: on every brief stored before it and on any other piece (`effects_not_for_kind`).
    video_recipe: VideoRecipe | None = None

    @model_validator(mode="before")
    @classmethod
    def _legacy_text_layer(cls, value: object) -> object:
        return _text_layers_from_legacy(value)

    @model_validator(mode="before")
    @classmethod
    def _logo_mode_for_new_or_stored_input(cls, value: object, info: ValidationInfo) -> object:
        if isinstance(value, dict) and value.get("brand_logo_placement") == "signature":
            # the owner chose the corner: the main logo is the local signature, never also
            # an in-scene reference (the same rule `_known_duration` enforces)
            logo = value.get("brand_logo_key")
            refs = value.get("brand_logo_reference_keys") or ()
            return {
                **value,
                "brand_logo_in_scene": False,
                "brand_logo_reference_keys": tuple(k for k in refs if k != logo),
            }
        if isinstance(value, dict) and value.get("brand_logo_placement") == "scene":
            return {**value, "brand_logo_in_scene": True}
        if not isinstance(value, dict) or "brand_logo_in_scene" in value:
            return value
        stored = bool(info.context and info.context.get("preserve_stored_logo_mode"))
        # New requests default to integration without inventing a selected asset.
        # Missing historical flags mean the former implicit signature behavior.
        return {**value, "brand_logo_in_scene": not stored}

    @field_validator("brand_logo_reference_keys", mode="before")
    @classmethod
    def _distinct_logo_references(cls, value: object) -> object:
        if isinstance(value, list | tuple) and all(isinstance(item, str) for item in value):
            return tuple(dict.fromkeys(value))
        return value

    @property
    def pinterest_image_keys(self) -> frozenset[str]:
        """Only selected image inputs, not video, brand assets or fabricated gallery rows."""
        return frozenset(
            key
            for key in (
                *self.product_keys,
                self.background_key,
                *self.clip_image_keys,
                self.clip_first_frame_key,
                self.clip_last_frame_key,
                # m-25142725: a photo on a Clip's reference tracks
                *(ref.key for ref in self.clip_references if ref.kind == "photo"),
            )
            if key
        )

    @model_validator(mode="after")
    def _known_duration(self) -> MediaInputs:
        pin_keys = [source.image_key for source in self.source_pins]
        selected_images = self.pinterest_image_keys
        if len(set(pin_keys)) != len(pin_keys) or any(
            key not in selected_images for key in pin_keys
        ):
            raise ValueError("a Pinterest origin belongs to one selected image or frame")
        # m-25143472: a Pin's image on the tracks keeps its whole provenance — the Pin
        # behind it is in `source_pins` (the repo's provenance rule)
        if any(
            ref.origin == "pinterest" and ref.key not in pin_keys for ref in self.clip_references
        ):
            raise ValueError("a Pinterest reference names its Pin in source_pins")
        if self.brand_logo_key in self.brand_logo_reference_keys and not self.brand_logo_in_scene:
            raise ValueError("the same logo cannot be a signature and an in-scene reference")
        additional = set(self.brand_logo_reference_keys) | set(self.brand_element_keys)
        additional.discard(self.brand_logo_key)
        if len(additional) > MAX_BRAND_ELEMENTS:
            raise ValueError(f"at most {MAX_BRAND_ELEMENTS} additional brand resources are allowed")
        if self.product_source not in PRODUCT_SOURCES:
            raise ValueError(f"product_source must be one of {PRODUCT_SOURCES}")
        if self.part is not None:
            # ADR 44: a part's clip asks Seedance for the part's length, at least 4 s (a
            # 1-3 s part is generated at 4 and trimmed at the join) — never a length the
            # vendor refuses, nor one that disagrees with the plan
            if self.duration_seconds != self.part.generation_seconds:
                raise ValueError(
                    f"a {self.part.seconds} s part's clip is generated at"
                    f" {self.part.generation_seconds} s, not {self.duration_seconds}"
                )
        elif self.duration_seconds not in DURATIONS_SECONDS:
            raise ValueError(f"duration_seconds must be one of {DURATIONS_SECONDS}")
        if self.engine not in AVATAR_ENGINES:
            raise ValueError(f"engine must be one of {AVATAR_ENGINES}")
        local = _local_problem(self.clip_reference_mode, self.segments)
        if local is not None:
            raise local
        return self


#: The «Datos clave» name the price travels under (the screen's «Precio»,
#: `angles.PRICE_HIGHLIGHT`), compared ignoring case and surrounding spaces.
PRICE_FACT_NAME = "precio"


#: An amount said in thousands or millions (COP and UYU are written that way): «18 lucas»
#: always; «18 mil» / «2 millones» when a currency follows or nothing does (end of the text
#: or punctuation) — «20 mil seguidores» counts something else and is not a price.
_WORDED_AMOUNT = re.compile(
    r"\b\d[\d.,]*\s*lucas\b"
    r"|\b\d[\d.,]*\s*(?:mil|millones?)\s+(?:de\s+)?"
    r"(?:pesos|d[oó]lares|bol[ií]vares|soles|euros)\b"
    r"|\b\d[\d.,]*\s*(?:mil|millones?)\b(?!\s*(?:de\s+)?[^\W\d_])",
    re.IGNORECASE,
)


#: A number that is a discount — about cost, so an unaware piece drops it too: «18 mil
#: de descuento», «20% off», «15 % dto». «2x1» names no amount and stays.
_DISCOUNT_AMOUNT = re.compile(
    r"\b\d[\d.,]*\s*(?:%|mil\b|millones?\b)?\s*(?:de\s+)?(?:descuentos?\b|dto\b\.?|off(?![-\w]))",
    re.IGNORECASE,
)


def quotes_money(text: str) -> bool:
    """Whether `text` quotes an amount of money (`angles.price_mentions`, an amount said
    in words, or a discount amount)."""
    from qualify_creative.angles import price_mentions  # noqa: PLC0415 — angles imports us

    return (
        bool(price_mentions(text))
        or bool(_WORDED_AMOUNT.search(text or ""))
        or bool(_DISCOUNT_AMOUNT.search(text or ""))
    )


def is_price_fact(name: str, value: str) -> bool:
    """Whether a «Datos clave» row is a price: named «precio», or quoting an amount of
    money in its name or value («$18.000», «20 mil pesos»…)."""
    return name.strip().casefold() == PRICE_FACT_NAME or quotes_money(name) or quotes_money(value)


def strip_prices(
    constraints: BriefConstraints, media: MediaInputs
) -> tuple[BriefConstraints, MediaInputs]:
    """`constraints` and `media` without any price (`is_price_fact` rows, «must mention»
    entries that quote money, `price_line`); the same objects when there was none."""
    highlights = tuple(row for row in constraints.highlights if not is_price_fact(*row))
    must = tuple(item for item in constraints.must_mention if not quotes_money(item))
    if highlights != constraints.highlights or must != constraints.must_mention:
        constraints = constraints.model_copy(
            update={"highlights": highlights, "must_mention": must}
        )
    if media.price_line:
        media = media.model_copy(update={"price_line": ""})
    return constraints, media


class ContentBrief(BaseModel):
    """The operator's request. Short on purpose: the value sits in the brand substrate,
    not in making them fill twenty fields."""

    model_config = ConfigDict(frozen=True)

    brand_id: UUID
    objective: BriefObjective
    content_type: ContentType = ContentType.PRODUCT
    topic: str
    product_ref: str | None = None
    platform: Platform = Platform.INSTAGRAM
    format: ContentFormat = ContentFormat.FEED_4_5
    intent: BriefIntent = BriefIntent.ORGANIC
    image_route: ImageRoute = ImageRoute.FROM_UPLOAD
    source_media_key: str | None = None
    video_plan: VideoPlan | None = None
    constraints: BriefConstraints = BriefConstraints()
    variants_requested: int = Field(default=3, ge=1, le=5)
    kind: ContentKind = ContentKind.STATIC_FLYER
    media: MediaInputs = MediaInputs()
    #: The reader's awareness level the piece speaks to (from its angle); None = not set,
    #: and the copy prompt renders exactly as before the levels existed.
    awareness_level: AwarenessLevel | None = None

    @model_validator(mode="before")
    @classmethod
    def _stored_brief_without_media(cls, value: object, info: ValidationInfo) -> object:
        if (
            isinstance(value, dict)
            and "media" not in value
            and info.context
            and info.context.get("preserve_stored_logo_mode")
        ):
            return {**value, "media": {"brand_logo_in_scene": False}}
        return value

    @model_validator(mode="before")
    @classmethod
    def _template_logo_is_its_slot(cls, value: object) -> object:
        """A Remotion template never composes a scene: the chosen logo always fills the
        template's own logo slot (a signature). New media default to an in-scene logo
        (m-24820842), which a template cannot honour — so a template brief is normalized
        to the signature mode here, once, for every caller (preview, preflight, render)."""
        if not isinstance(value, dict):
            return value
        try:
            kind = ContentKind(value.get("kind", ContentKind.STATIC_FLYER))
        except ValueError:
            return value
        if kind is not ContentKind.TEMPLATE:
            return value
        media = value.get("media")
        if isinstance(media, MediaInputs):
            if not media.brand_logo_in_scene and media.brand_logo_placement is None:
                return value
            refs = tuple(k for k in media.brand_logo_reference_keys if k != media.brand_logo_key)
            fixed = media.model_copy(
                update={
                    "brand_logo_in_scene": False,
                    "brand_logo_reference_keys": refs,
                    # the slot is the only placement a template has: nothing to choose
                    "brand_logo_placement": None,
                }
            )
            return {**value, "media": fixed}
        if isinstance(media, dict):
            logo = media.get("brand_logo_key")
            refs = tuple(k for k in media.get("brand_logo_reference_keys", ()) if k != logo)
            return {
                **value,
                "media": {
                    **media,
                    "brand_logo_in_scene": False,
                    "brand_logo_reference_keys": refs,
                    "brand_logo_placement": None,
                },
            }
        if media is None:
            return {**value, "media": {"brand_logo_in_scene": False}}
        return value

    @model_validator(mode="after")
    def _unaware_carries_no_price(self) -> ContentBrief:
        """m-25026509: a piece for a reader who is not thinking about the product yet shows
        the place, not the price — on EVERY path (copy prompt, clip and part video
        prompts, what a composition prints, every part a parent hands its brief to),
        whatever the caller sent. Stripped here, once, so no consumer has to remember:
        `price_line`; a «Datos clave» row named «precio» (the name the screen and
        `angles.PRICE_HIGHLIGHT` give the price) or whose name or value quotes an amount
        of money; a «must mention» entry that quotes one. Every other level, and a brief
        with no level, is left exactly as sent."""
        if self.awareness_level is not AwarenessLevel.UNAWARE:
            return self
        constraints, media = strip_prices(self.constraints, self.media)
        if constraints is not self.constraints:
            object.__setattr__(self, "constraints", constraints)
        if media is not self.media:
            object.__setattr__(self, "media", media)
        return self

    @model_validator(mode="after")
    def _upload_routes_need_media(self) -> ContentBrief:
        """A route that treats the operator's own photo, without a photo, is a brief that
        cannot be executed. Caught at construction rather than three layers down inside
        the router, after a credential has been resolved."""
        if self.image_route.needs_source_media and not self.source_media_key:
            raise ValueError(f"image_route {self.image_route} requires source_media_key")
        return self

    @model_validator(mode="after")
    def _kind_has_its_inputs(self) -> ContentBrief:
        """Each kind's required inputs, checked before anything is stored or paid for."""
        media = self.media
        if not self.kind.enabled:
            raise ValueError(f"content kind {self.kind} is not available yet")
        if self.kind is ContentKind.TEMPLATE and not media.product_keys:
            # Rule 6 of the recipe router is "nothing applies → the product's main photo":
            # a template with zero real photos is a generated image, which is the one
            # thing this kind exists not to be.
            raise ValueError("a template needs at least one product photo")
        if media.template_video and self.kind is not ContentKind.TEMPLATE:
            raise ValueError("only a template renders a template video")
        # m-24984421: the parent of a video by parts carries the owner's images with
        # their roles (`clip_image_keys`/`clip_image_roles`) for its parts to take; any
        # other clip input stays the clip's own
        parent_images = self.kind is ContentKind.SHOT_VIDEO and not (
            media.clip_video_keys or media.clip_audio_keys
        )
        clip_inputs = (
            media.clip_first_frame_key
            or media.clip_last_frame_key
            or (media.clip_has_references and not parent_images)
            or media.clip_reference_mode != "motion"
        )
        if clip_inputs and self.kind is not ContentKind.CLIP:
            raise ValueError("frames and references are for a clip")
        if self.kind in (ContentKind.CLIP, ContentKind.SHOT_VIDEO):
            if media.clip_image_roles and len(media.clip_image_roles) != len(media.clip_image_keys):
                raise ValueError("a clip's image roles must match its images, one each")
            if any(role not in CLIP_IMAGE_ROLES for role in media.clip_image_roles):
                raise ValueError(f"a clip image's role is one of {CLIP_IMAGE_ROLES}")
        self._parts_are_coherent()
        self._recipe_is_for_a_video()
        if media.source_reel is not None:
            if self.kind is not ContentKind.CLIP or media.clip_reference_mode != "edit":
                raise ValueError("a source reel belongs to a reel replica")
        if self.kind is ContentKind.CLIP:
            if media.clip_reference_mode == "edit":
                # VE-09: an «Igual al original» part's window is cut by the creative worker
                # into the part's own folder (it needs the part's draft id), so its brief
                # may carry none yet; a pre-cut window is still exactly one video
                videos = len(media.clip_video_keys)
                needs_video = media.part is None or videos > 1
                if (needs_video and videos != 1) or not media.clip_image_keys:
                    raise ValueError("a reel edit needs one original video and product images")
                if media.clip_first_frame_key or media.clip_last_frame_key:
                    raise ValueError("a reel edit keeps the original video's frames")
                if media.clip_audio_keys:
                    raise ValueError("a reel edit does not borrow a reference soundtrack")
            if media.clip_last_frame_key and not media.clip_first_frame_key:
                raise ValueError("a clip's closing frame needs its opening frame")
            if media.clip_has_references:
                frames = int(bool(media.clip_first_frame_key)) + int(
                    bool(media.clip_last_frame_key)
                )
                if len(media.clip_image_keys) + frames > CLIP_MAX_IMAGES:
                    raise ValueError(
                        f"a clip takes at most {CLIP_MAX_IMAGES} images, frames included"
                    )
        heygen = media.video_engine is VideoEngine.HEYGEN
        if self.kind is ContentKind.AVATAR_VIDEO:
            if heygen and not media.voice_id:
                raise ValueError("an avatar video needs a voice")
            # A library look, or a custom synthetic person described by the operator. An
            # uploaded photo is not offered for a human presenter: that is a real person's
            # likeness, and HeyGen's photo mode asks nobody for consent.
            if media.avatar_source is AvatarSource.IMAGE:
                raise ValueError("a human avatar video cannot animate an uploaded photo")
            if media.avatar_source is AvatarSource.AI:
                if not media.avatar_prompt.strip():
                    raise ValueError("a custom human avatar needs a description")
            elif not heygen:
                # no library on Seedance nor OmniHuman: the presenter is always described
                raise ValueError("an avatar video needs the presenter's description")
            elif not media.avatar_look_id:
                raise ValueError("an avatar video needs an avatar look and a voice")
        if self.kind is ContentKind.ANIMATED_AVATAR_VIDEO:
            if heygen and not media.voice_id:
                raise ValueError("an animated avatar video needs a voice")
            if media.avatar_source is AvatarSource.AI and not media.avatar_prompt.strip():
                raise ValueError("an AI-generated avatar needs a description")
            if media.avatar_source is AvatarSource.IMAGE:
                if not media.avatar_image_key:
                    raise ValueError("an animated avatar from an image needs the image")
                if not media.avatar_rights_confirmed:
                    raise ValueError("animating an image needs the rights confirmation")
            if media.avatar_source is None:
                raise ValueError("an animated avatar needs its source: ai or image")
        if media.carousel and self.kind is not ContentKind.STATIC_FLYER:
            raise ValueError("only a flyer can be a carousel")
        if media.own_photo_ref and media.ad_mode is not AdImageMode.OWN_PHOTO:
            raise ValueError("a photo reference is for «Usar mi foto»")
        if self.kind is not ContentKind.STATIC_FLYER:
            if media.ad_mode is not None:
                raise ValueError("an ad mode is for the advertising image")
            # ticket 24803289: a template may also start from a generated scene (the
            # angle's), which becomes its first photo; any other kind has no scene
            if media.scene_prompt.strip() and self.kind is not ContentKind.TEMPLATE:
                raise ValueError("a scene is for the advertising image or a template")
        elif media.ad_mode is AdImageMode.OWN_PHOTO:
            # m-25017286: one photo, used as it is — nothing for an image model to combine
            if len(media.product_keys) != 1:
                raise ValueError("«Usar mi foto» uses exactly one photo")
            if media.background_key or media.carousel:
                raise ValueError("«Usar mi foto» takes no background and is one image")
        elif media.ad_mode is not None:
            if media.ad_mode.needs_product and not media.product_keys:
                raise ValueError(f"an ad image built from {media.ad_mode} needs a product photo")
            if media.ad_mode.needs_background and not media.background_key:
                raise ValueError(f"an ad image built from {media.ad_mode} needs a background")
        single = self.single_gallery_medium
        if single is not None:
            # founder, 2026-11-06 (CM-6): ONE Galería medium is a publication of its own —
            # a photo a single feed image, a video a Reel (9:16, the one way Instagram
            # publishes a lone video)
            is_video = single.segment_end_ms is not None
            if is_video and self.format is not ContentFormat.REELS_9_16:
                raise ValueError("a single Galería video is a Reel (9:16)")
            if not is_video and self.format not in self.kind.formats:
                raise ValueError("a single Galería photo is a feed image (4:5 or 1:1)")
        elif self.kind is ContentKind.CAROUSEL:
            total = len(media.slides) + int(media.closing_slide)
            if not CAROUSEL_MIN_SLIDES <= total <= CAROUSEL_MAX_SLIDES:
                raise ValueError(
                    f"a carousel has {CAROUSEL_MIN_SLIDES} to {CAROUSEL_MAX_SLIDES} slides,"
                    f" not {total}"
                )
            for slide in media.slides:
                if slide.product_index is not None and slide.product_index >= len(
                    media.product_keys
                ):
                    raise ValueError("a slide names a product photo the brief does not have")
                if slide.guide_product_index is not None and slide.guide_product_index >= len(
                    media.product_keys
                ):
                    raise ValueError("a slide names a product photo the brief does not have")
        elif media.slides or media.closing_slide:
            raise ValueError("slides are for the carousel")
        if media.own_script.strip() and not self.kind.is_video:
            raise ValueError("an own script is for the avatar videos")
        if media.carousel and not self.format.is_feed:
            raise ValueError("a carousel is a feed post (4:5 or 1:1)")
        if self.format not in self.kind.formats and single is None:
            raise ValueError(f"format {self.format} is not offered for {self.kind}")
        return self

    @property
    def single_gallery_medium(self) -> CarouselSlide | None:
        """The one slide of a publication made from ONE Galería medium (CM-6, founder
        2026-11-06): a `CAROUSEL` brief whose only item is a `GALLERY` slide, no closing
        slide. It is published as a single image (a photo) or a Reel (a video), never as a
        carousel. None for every other brief."""
        media = self.media
        if (
            self.kind is ContentKind.CAROUSEL
            and len(media.slides) == 1
            and not media.closing_slide
            and media.slides[0].source is SlideSource.GALLERY
        ):
            return media.slides[0]
        return None

    def _recipe_is_for_a_video(self) -> None:
        """EF-02: effects, a video text and stretches of own video belong to a Clip (or a
        part, which is a Clip); the parent of a video by parts keeps only the whole
        video's texts and (ED-15) its `video_recipe` — each part carries its own effects
        and stretches."""
        media = self.media
        if self.kind is ContentKind.CLIP:
            stray = media.video_recipe is not None  # a whole video's recipe is a parent's
        elif self.kind is ContentKind.SHOT_VIDEO:
            stray = bool(media.effects or media.segments)
        else:
            stray = bool(
                media.effects
                or media.segments
                or media.text_layers
                or media.video_recipe is not None
            )
        if stray:
            raise PydanticCustomError(
                "effects_not_for_kind", "effects and stretches of video are for a video"
            )
        if media.clip_avatar_plan and (
            self.kind is not ContentKind.CLIP
            or media.part is not None
            or media.clip_reference_mode != "local"
        ):
            # m-25119867: only a Clip of the owner's own photos and videos waits for blocks
            raise ValueError("avatar blocks are planned only in a local Clip")
        if self.kind is ContentKind.CHARACTER_SCENE:
            # m-25128784: a scene's brief carries exactly its own scene
            if len(media.character_scenes) != 1:
                raise ValueError("a character scene's brief holds exactly its scene")
        elif media.character_scenes and (
            self.kind is not ContentKind.CLIP
            or media.part is not None
            or media.clip_reference_mode != "local"
        ):
            # m-25128784: only a Clip of the owner's own photos and videos has scenes
            raise PydanticCustomError(
                "character_scene_not_local", "character scenes go only in a local Clip"
            )

    def _parts_are_coherent(self) -> None:
        """Video by parts (ADR 44, VE-06): the parent holds a plan of 1 to `PARTS_MAX`
        parts and, of the clip inputs, only the images its parts take (m-24984421); a
        child is a `CLIP` whose reference mode is its part's; `extend` continues a
        previous part, so never the first one."""
        media = self.media
        if self.kind is ContentKind.SHOT_VIDEO:
            if not 1 <= len(media.parts) <= PARTS_MAX:
                raise ValueError(
                    f"a video by parts has 1 to {PARTS_MAX} parts, not {len(media.parts)}"
                )
            if media.part is not None:
                raise ValueError("a video by parts is not itself a part")
            if media.parts[0].mode == "extend":
                raise ValueError("the first part cannot continue a previous one")
            if media.parts[0].transition_in is not None:
                raise PydanticCustomError(
                    "transition_on_first_part", "the first part has no part before it"
                )
            covered: dict[tuple[UUID, int], list[VideoPartPlan]] = {}
            previous: VideoPartPlan | None = None
            for plan in media.parts:
                shots = set(plan.shot_indexes)
                # a cut longer than 10 s is split into a part and the `extend` (or
                # several) right after it (design §3). An extend with reel cuts must
                # START on the previous part's last cut, of the same analysis, and share
                # no other cut. An extend without cuts (no reel) continues freely. That
                # the cut lasts > 10 s is not in the plan: VE-08 checks the analysis.
                if plan.mode == "extend" and plan.shot_indexes:
                    if (
                        previous is None
                        or previous.analysis_id != plan.analysis_id
                        or not previous.shot_indexes
                        or plan.shot_indexes[0] != previous.shot_indexes[-1]
                    ):
                        raise ValueError(
                            "an extend part starts on the last cut of the part before it"
                        )
                if plan.analysis_id is not None:
                    for cut in shots:
                        covered.setdefault((plan.analysis_id, cut), []).append(plan)
                previous = plan
            for (_, cut), origins in covered.items():
                ordinary = [
                    plan
                    for plan in origins
                    if not (
                        (plan.mode == "extend" and plan.shot_indexes[0] == cut)
                        or (
                            plan.original_mode == "extend"
                            and len(plan.shot_indexes) == 1
                            and (
                                plan.mode == "reference"
                                or (plan.mode == "edit" and bool(plan.clip_video_keys))
                            )
                        )
                    )
                ]
                if len(ordinary) > 1:
                    raise ValueError("two parts cannot cover the same cut of a reel")
        elif media.parts or media.parts_removed or media.parts_request is not None:
            raise ValueError("a plan of parts is for a video by parts")
        elif media.parts_provenance is not None and (
            self.kind is not ContentKind.CLIP
            or media.part is not None
            or media.clip_reference_mode != "local"
        ):
            # m-25026636: «Pedir una idea» also proposes a local Clip's AI parts
            raise ValueError("a proposal's provenance is for a video by parts or a local clip")
        part = media.part
        if part is None:
            if media.clip_reference_mode == "extend":
                raise ValueError("only a part of a video by parts continues a previous one")
            return
        if self.kind is not ContentKind.CLIP:
            raise ValueError("a part of a video by parts is a clip")
        if part.mode == "extend" and part.index == 1 and part.extend_own is None:
            # m-25129406: a Clip's first AI part may continue the owner's own video
            raise ValueError("the first part cannot continue a previous one")
        expected = CLIP_MODE_OF_PART[part.mode]
        if media.clip_reference_mode != expected:
            raise ValueError(f"the {part.mode} part uses the {expected} reference mode")

    @property
    def wants_template_video(self) -> bool:
        """A template brief asks for the template's video: a Reel always does, any other
        format when `template_video` says so."""
        return self.format is ContentFormat.REELS_9_16 or self.media.template_video

    @property
    def requires_ai_disclosure(self) -> bool:
        """Travels with the artifact to the ads module: forgetting the label is the
        third-largest cause of Meta ad rejections.

        This is the A PRIORI answer, from the brief alone. The draft's stored flag is
        recomputed after every generation from the media actually made (PR #100 review,
        `MediaWrite.ai_generated`): a flyer stored before `ad_mode` existed is still
        rendered by Seedream when it is wired — the producer infers the mode — and only
        the producer's output can say so."""
        if self.kind is ContentKind.CLIP and self.media.clip_reference_mode == "local":
            # EF-06: «Tu video, con efectos» is the owner's own video, cut and sped up
            # here with no model: not AI imagery (its asset says `ai_generated=False`)
            return False
        # an advertising image with a mode is GENERATED by Seedream since 2026-10-07: its
        # photograph is AI imagery even though the product in it is the operator's
        # — except «Usar mi foto» (m-25017286): the owner's photo with text on it
        generated_ad = (
            self.kind is ContentKind.STATIC_FLYER
            and self.media.ad_mode is not None
            and self.media.ad_mode.generates
        )
        # a carousel's generated and animated slides are Seedream / Seedance imagery
        generated_slides = any(slide.source.is_generated for slide in self.media.slides)
        return (
            self.image_route.requires_ai_disclosure
            or self.kind.requires_ai_disclosure
            or generated_ad
            or generated_slides
        )


class HardFailure(BaseModel):
    """A layer-1 rejection: deterministic, explainable, and not overridable by a human.
    A forbidden claim is not a matter of taste."""

    model_config = ConfigDict(frozen=True)

    rule: str
    detail: str


class FidelityVerdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    hard_failures: tuple[HardFailure, ...] = ()
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str = ""
    judged_by_model: str | None = None
