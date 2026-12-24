"""The one place the real creative implementations get wired together — same contract
as ``connections/composition.py``: one function to audit, cached because callers arrive
per request/event, and nothing here does network work at import or compose time.

D4 (design §4.1): only the PLATFORM credential path exists in the MVP — Qualify pays,
the key comes from the process environment: ``QUALIFY_ANTHROPIC_API_KEY`` for copy,
``QUALIFY_BYTEPLUS_ARK_API_KEY`` for Seedream and Seedance, and — the talking presenter
since 2026-10-16, HeyGen retired — ``QUALIFY_BYTEPLUS_SPEECH_API_KEY`` for Seed Speech (the
voice) and ``QUALIFY_BYTEPLUS_CV_API_KEY`` for OmniHuman (one env var per vendor product).
The resolver raises ``MissingPlatformKey`` at RESOLVE time, not at import or compose time, so a
process without the key can still serve every read path and fails loudly exactly when a
generation is attempted.

The DB-backed kit/voice readers below are interim wiring: they satisfy the
``BrandService`` / ``VoiceService`` Protocols by reading the MC-01 tables through
``tenant_session`` and mapping rows onto the pure ``qualify_creative`` schemas. When the
dedicated ``BrandKitService`` / ``VoiceProfileService`` land, they replace these here —
one file, no service change.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from qualify_creative.adapters.anthropic_copy import AnthropicCopyAdapter
from qualify_creative.adapters.byteplus_ark import (
    BASE_URL as ARK_BASE_URL,
)
from qualify_creative.adapters.byteplus_ark import (
    DEFAULT_SEEDANCE_MODEL,
    DEFAULT_SEEDREAM_MODEL,
    SeedanceVideoAdapter,
    SeedreamImageAdapter,
    seedance_family,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    API_KEY_ENV as OMNIHUMAN_KEY_ENV,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    DEFAULT_POLL_TIMEOUT_SECONDS as OMNIHUMAN_POLL_TIMEOUT_SECONDS,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    DEFAULT_QUEUE_TIMEOUT_SECONDS as OMNIHUMAN_QUEUE_TIMEOUT_SECONDS,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    DEFAULT_REQ_KEY as DEFAULT_OMNIHUMAN_REQ_KEY,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    MAX_AUDIO_SECONDS as OMNIHUMAN_MAX_AUDIO_SECONDS,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    REQ_KEY_ENV as OMNIHUMAN_REQ_KEY_ENV,
)
from qualify_creative.adapters.byteplus_omnihuman import (
    OmniHumanVideoAdapter,
)
from qualify_creative.adapters.byteplus_speech import API_KEY_ENV as SPEECH_KEY_ENV
from qualify_creative.adapters.byteplus_speech import SeedSpeechVoiceoverAdapter
from qualify_creative.adapters.fake_copy import FakeCopyAdapter, fake_copy_enabled
from qualify_creative.angles import AngleBrand, AnglePreset, AngleProduct, CreativeAngle
from qualify_creative.brand.fonts import google_font_file
from qualify_creative.enums import PaidBy
from qualify_creative.pricing import JsonPricingTable
from qualify_creative.providers import ResolvedKey
from qualify_creative.render.adapter import RemotionTemplateAdapter
from qualify_creative.render.client import RemotionRenderClient
from qualify_creative.render.registry import TemplateRegistry
from qualify_creative.router import CreativeRouter
from qualify_creative.schemas import BrandKit, BrandVoiceProfile
from qualify_creative.video import PyAvVideoFitter

from qualify_api.catalog.read import DbProductCatalog
from qualify_api.claude_tools import Attribution, CallStats
from qualify_api.creative.brand_context import DbBrandContextReader
from qualify_api.creative.brand_fonts import DbBrandFontFiles
from qualify_api.creative.brand_kit_store import BrandKitStore
from qualify_api.creative.brand_names import DbBrandNames
from qualify_api.creative.brand_service import BrandKitService
from qualify_api.creative.clip_avatar import db_generated_sources
from qualify_api.creative.creations import PostgresCreationsLedger
from qualify_api.creative.dispatch import InlineDispatcher, record_progress
from qualify_api.creative.gallery_media import DbGalleryMedia
from qualify_api.creative.media import (
    LocalMediaStore,
    MediaProducer,
    PartWindows,
    PreviousParts,
    R2ReadingMediaStore,
)
from qualify_api.creative.observed import traced_providers
from qualify_api.creative.pieces import DbPieceFiles
from qualify_api.creative.pipeline import CheckpointRouter, PipelineStore
from qualify_api.creative.queue_dispatch import QueueDispatcher, queue_enabled
from qualify_api.creative.service import ContentService
from qualify_api.creative.vendor_tasks import PostgresVendorTaskStore
from qualify_api.creative.voice_access import BrandVoiceResolver
from qualify_api.creative.voice_clone import VoiceCloneService
from qualify_api.creative.voice_service import VoiceProfileService

if TYPE_CHECKING:
    # `angle_sets` imports `catalog.service`, which imports this package: loaded at
    # call time in `production_angle_set_service`, like `CatalogService`
    from qualify_api.creative.angle_sets import AnglePriceGuard, AngleSetService
    from qualify_api.creative.part_join import PartJoinStore

logger = logging.getLogger(__name__)

#: The environment variable carrying the platform's Anthropic key (D4: Qualify pays).
PLATFORM_KEY_ENV = "QUALIFY_ANTHROPIC_API_KEY"
#: One platform key per provider. Before the video lane every provider got the Anthropic
#: key, which would have handed it to another vendor.
#: Seedream and Seedance are two router links over ONE BytePlus ModelArk key; Seed Speech
#: and OmniHuman are other BytePlus products, each with its own key (§ 2026-10-16).
ARK_KEY_ENV = "QUALIFY_BYTEPLUS_ARK_API_KEY"
PROVIDER_KEY_ENVS = {
    "anthropic": PLATFORM_KEY_ENV,
    "seedream": ARK_KEY_ENV,
    "seedance": ARK_KEY_ENV,
    "seed_speech": SPEECH_KEY_ENV,
    "omnihuman": OMNIHUMAN_KEY_ENV,
}
#: OmniHuman's output resolution (720 | 1080; 1.5 bills both the same per second).
OMNIHUMAN_RESOLUTION_ENV = "QUALIFY_OMNIHUMAN_RESOLUTION"
#: BytePlus ModelArk: the regional base URL and model overrides. Blank values use
#: Seedance 1.0 pro (silent video) and Seedream 5.0 pro. A 2.x Seedance model id
#: makes the avatar speak its script.
ARK_BASE_URL_ENV = "QUALIFY_BYTEPLUS_ARK_BASE_URL"
SEEDANCE_MODEL_ENV = "QUALIFY_SEEDANCE_MODEL"
SEEDREAM_MODEL_ENV = "QUALIFY_SEEDREAM_MODEL"
#: Seedance's output resolution: 720p by default (1.0 pro bills the same per token at
#: every resolution, so 1080p is ~2.4x the cost of 720p for the same seconds).
SEEDANCE_RESOLUTION_ENV = "QUALIFY_SEEDANCE_RESOLUTION"
#: The model a clip with references runs on (§ 2026-10-14): only Seedance 2.x takes
#: them, and 2.0 mini is the cheapest (docs read 2026-10-14). Activating 2.x on the
#: account needs a balance over USD 30.
SEEDANCE_REFERENCE_MODEL_ENV = "QUALIFY_SEEDANCE_REFERENCE_MODEL"
DEFAULT_SEEDANCE_REFERENCE_MODEL = "dreamina-seedance-2-0-mini-260615"


PUBLIC_MEDIA_BASE_URL_ENV = "QUALIFY_PUBLIC_MEDIA_BASE_URL"
#: How long a reference link stays fetchable. Meta's 15 min (`TOKEN_TTL_SECONDS`) is too
#: short here: OmniHuman runs one task at a time, so a queued presenter may download its
#: photo and voice long after it was submitted — its whole wait plus a margin. Since
#: m-24852495 the wait is the queue window (in `in_queue`) followed by the render window
#: (from `generating`), so the link outlives both.
REFERENCE_LINK_TTL_SECONDS = (
    int(OMNIHUMAN_QUEUE_TIMEOUT_SECONDS) + int(OMNIHUMAN_POLL_TIMEOUT_SECONDS) + 20 * 60
)
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})


def public_media_ready() -> bool:
    """Whether a vendor on the internet can fetch a reference link: an ``https`` public
    base URL (never localhost — a vendor cannot reach it) and R2 configured. Read before
    anything is paid for, so a missing tunnel fails as a setting, not after a spend."""
    from urllib.parse import urlparse

    from qualify_shared.objects.config import R2Settings

    parsed = urlparse(os.environ.get(PUBLIC_MEDIA_BASE_URL_ENV, "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return False
    if host in _LOCAL_HOSTS or host.endswith(".localhost"):
        return False
    try:
        R2Settings.from_env()
    except Exception:  # noqa: BLE001 — any missing R2 setting means "not ready"
        return False
    return True


#: Which vendor renders the two avatar kinds. HeyGen is retired (2026-10-16): the
#: talking presenter is OmniHuman (photo + Seed Speech voice, lips in sync), the scene
#: video Seedance. Read per call, like the keys: an env change, nothing else. Moved here
#: from `Qualify/creative_provider.py` (m-25121346) so the monthly post's job reads the
#: same engine «Crear pieza» shows.
VIDEO_ENGINE_ENV = "QUALIFY_VIDEO_ENGINE"
VIDEO_ENGINES = ("omnihuman", "seedance")
#: The two keys the talking presenter needs (Seed Speech reads, OmniHuman animates).
PRESENTER_KEY_ENVS = ("QUALIFY_BYTEPLUS_SPEECH_API_KEY", "QUALIFY_BYTEPLUS_CV_API_KEY")


def presenter_keys_ready() -> bool:
    return all(os.environ.get(name, "").strip() for name in PRESENTER_KEY_ENVS)


def configured_video_engine() -> str:
    """`QUALIFY_VIDEO_ENGINE` when it names a live engine; otherwise OmniHuman once both
    of its keys are set (§ request 2026-10-16: «dejar todo preparado para cuando tenga
    las api key»), Seedance until then. A stale `heygen` falls through the same way."""
    value = (os.environ.get(VIDEO_ENGINE_ENV) or "").strip().lower()
    if value in VIDEO_ENGINES:
        return value
    if not presenter_keys_ready():
        return "seedance"
    # OmniHuman downloads the photo and the voice: without a public URL (a local run, no
    # tunnel) every presenter would fail after its frame and voice were paid for
    return "omnihuman" if public_media_ready() else "seedance"


def _check_reference_url(url: str, *, content_type: str, size: int) -> None:
    """A configured but stopped local tunnel must fail before a paid vendor submission."""
    import httpx

    try:
        response = httpx.head(url, timeout=15, follow_redirects=False)
    except httpx.HTTPError:
        raise ValueError("The public media server is unreachable") from None
    actual_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
    if (
        response.status_code != 200
        or actual_type != content_type
        or response.headers.get("content-length") != str(size)
    ):
        # Never include the bearer token URL in the exception or the logs.
        raise ValueError("The public media server did not serve the reference file")


class PublicReferenceLinks:
    """A clip's reference video/audio, or the presenter's photo and voice, as a URL the
    vendor can fetch (neither ModelArk nor OmniHuman takes Base64 for them): the bytes go
    under the tenant's R2 prefix and a public-media token points at them — the same door
    QUA-68 opened for Meta's image fetcher, never a presigned R2 URL (ADR 28e). Built
    lazily: R2 and the public base URL are only required when a piece actually carries
    such a reference."""

    def __init__(self, *, ttl_seconds: int = REFERENCE_LINK_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds

    def ready(self) -> bool:
        return public_media_ready()

    def __call__(self, *, tenant_id: UUID, key: str, data: bytes, content_type: str) -> str:
        import hashlib
        import io

        import redis
        from qualify_shared.objects.config import R2Settings
        from qualify_shared.objects.gate import ObjectGate, ObjectNotFound
        from qualify_shared.objects.keys import reel_windows_root, tenant_prefix
        from qualify_shared.objects.s3 import R2ObjectStore

        from qualify_api.config import PublicMediaSettings, redis_url
        from qualify_api.publishing.media_token import MediaTokenStore

        settings = PublicMediaSettings.from_env()
        gate = ObjectGate(R2ObjectStore(R2Settings.from_env()))
        tokens = MediaTokenStore(
            redis.Redis.from_url(redis_url(), decode_responses=True), ttl_seconds=self._ttl
        )
        if key.startswith(reel_windows_root(tenant_id)):
            # VE-12 (m-24921060): a part's cut of a foreign reel is already in R2, in a
            # root the 30-day purge can delete. Copying it to `creative-refs/` under `t/`
            # would keep the foreign reel past F9, in a folder the bucket lock never lets
            # go, so the link points at the cut itself.
            token = tokens.issue(tenant_id=tenant_id, object_key=key, content_type=content_type)
            url = settings.public_media_url(token)
            _check_reference_url(url, content_type=content_type, size=len(data))
            return url
        digest = hashlib.sha256(data).hexdigest()[:32]
        suffix = key.rsplit(".", 1)[-1].lower() if "." in key else "bin"
        object_key = f"{tenant_prefix(tenant_id)}creative-refs/{digest}.{suffix}"
        # The key is content-addressed, so an object already there holds these same bytes.
        # Writing it again is not just waste: the bucket's object-lock retention refuses
        # an overwrite (`ObjectLockedByBucketPolicy`), which broke every reuse of a file.
        # Only a definite answer skips the write: when R2 cannot say (403, 503, a timeout)
        # the bytes are put as they always were.
        try:
            stored = gate.object_size(tenant_id, object_key)
        except ObjectNotFound:
            stored = None
        except Exception as exc:  # noqa: BLE001 — unknown: the put decides
            logger.warning(
                "reference %s: R2 size unknown: %s: %s", object_key, type(exc).__name__, exc
            )
            stored = None
        if stored != len(data):
            gate.put_media(tenant_id, object_key, io.BytesIO(data), content_type)
        token = tokens.issue(tenant_id=tenant_id, object_key=object_key, content_type=content_type)
        url = settings.public_media_url(token)
        _check_reference_url(url, content_type=content_type, size=len(data))
        return url


DEFAULT_SEEDANCE_RESOLUTION = "720p"
#: The Remotion render service (packages/render, CONTRACT.md §4). `just render-up` starts it
#: in compose on 3200; in the VPS it is the same container next to the app.
RENDER_URL_ENV = "QUALIFY_RENDER_URL"
DEFAULT_RENDER_URL = "http://localhost:3200"

#: v4 (2026-10-13) adds claude-opus-5-5 — the copy model from that day to 2026-12-21 — and
#: claude-opus-4-8, a server-side fallback target, to everything v3 had (v3 added the
#: BytePlus ModelArk rates). v5 (2026-10-16) adds OmniHuman and Seed Speech — the talking
#: presenter after HeyGen. v6 (2026-10-23) is the m-24849234 eval's table (Seedream 5.0
#: pro/flash), which production skips. v7 (2026-10-23) is v6 plus Seedance 2.5's «with
#: video input» rates (6.40/M at 480p/720p, 7.00/M at 1080p), measured on live drafts
#: with a reference video. v8 keeps those rates and enables size-tiered Seedream Pro
#: quotes in the production paths; Pro is the default when the override is blank. v9 and
#: v10 add the sticker character and the US$0 local video, v11 the product cutout, v12
#: the cap of a brand style round, and v13 (2026-12-22) the rows of claude-opus-5-6 (the
#: copy model since 2026-12-21) and claude-sonnet-5-6, keeping every earlier price. A
#: published version is never edited.
PRICING_VERSION = "v13"

#: Where uploads and generated media live — the app's upload directory, the same one
#: Reflex serves (`rx.get_upload_dir()`, overridable with `REFLEX_UPLOADED_FILES_DIR`).
MEDIA_DIR_ENV = "REFLEX_UPLOADED_FILES_DIR"


def media_root() -> Path:
    return Path(os.environ.get(MEDIA_DIR_ENV) or "uploaded_files")


class MissingPlatformKey(Exception):
    """The platform key is absent from the environment at resolve time."""


class PlatformKeyResolver:
    """``CredentialResolver`` for D4: every brand resolves to the ONE platform key, and
    every usage event it produces is marked ``paid_by=platform`` so the subsidy is
    measured rather than invisible. The env var is read per resolve, never cached at
    construction — rotating the key is an env change plus nothing."""

    def resolve(self, *, tenant_id: UUID, brand_id: UUID, provider: str) -> ResolvedKey:
        env = PROVIDER_KEY_ENVS.get(provider)
        if env is None:
            raise MissingPlatformKey(f"no platform key is configured for provider {provider!r}")
        raw = os.environ.get(env, "").strip()
        if not raw:
            raise MissingPlatformKey(
                f"{env} is not set. The MVP runs on the platform's {provider} key (D4 — "
                "Qualify pays for generation); export it in this process's environment "
                "to enable this kind of generation. Read paths work without it."
            )
        fingerprint = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
        return ResolvedKey(api_key=raw, paid_by=PaidBy.PLATFORM, fingerprint=fingerprint)


class DbBrandKitReader:
    """``BrandService`` adapter over the real ``BrandKitService`` (MC-02). The interim
    row-mapping that used to live here is gone: two rehydration implementations of the
    same kit is exactly the drift the integration pass kept catching, so the single
    mapping now lives in ``brand_service.kit_from_row`` and this class only bridges the
    method-name gap between the narrow ``BrandService`` Protocol (``kit``) and the full
    service (``get_kit``)."""

    def __init__(self) -> None:
        self._service = BrandKitService()

    def kit(self, *, tenant_id: UUID, brand_id: UUID) -> BrandKit | None:
        return self._service.get_kit(tenant_id=tenant_id, brand_id=brand_id)


class DbVoiceProfileReader:
    """``VoiceService`` adapter over the real ``VoiceProfileService`` — same rationale as
    ``DbBrandKitReader``."""

    def __init__(self) -> None:
        self._service = VoiceProfileService()

    def active(self, *, tenant_id: UUID, brand_id: UUID) -> BrandVoiceProfile | None:
        return self._service.active_profile(tenant_id=tenant_id, brand_id=brand_id)


def _check_seedance(model: str, resolution: str) -> None:
    """Refuse a Seedance model / resolution pair the family cannot render HERE, at wiring
    (PR #100 review): left to the pre-flight, a typo in the env var or `-fast` + `1080p`
    would fail every video while the service came up fine."""
    family = seedance_family(model)  # raises on an unknown family
    if resolution not in family.resolutions:
        raise ValueError(
            f"{SEEDANCE_RESOLUTION_ENV}={resolution!r} is not one {model} renders: "
            f"{sorted(family.resolutions)}"
        )


def _stamp_brand_voice(tenant_id: UUID, brand_id: UUID, voice_id: str) -> None:
    VoiceCloneService().mark_activated(tenant_id=tenant_id, brand_id=brand_id, voice_id=voice_id)


@cache
def production_content_service() -> ContentService:
    """Wire the real router (Anthropic copy adapter, v1 pricing, platform key), the
    Postgres repository (the service's default), the DB kit/voice readers and the
    ``InlineDispatcher``, once.

    The dispatcher is wired POST-construction because it wraps the service's own
    ``run_generation`` — the two-UUID seam §7.4 makes the whole Celery migration.
    """
    pricing = JsonPricingTable(PRICING_VERSION)
    credentials = PlatformKeyResolver()
    omnihuman = OmniHumanVideoAdapter(
        req_key=os.environ.get(OMNIHUMAN_REQ_KEY_ENV) or DEFAULT_OMNIHUMAN_REQ_KEY
    )
    ark_base_url = os.environ.get(ARK_BASE_URL_ENV) or ARK_BASE_URL
    seedream = SeedreamImageAdapter(
        model=os.environ.get(SEEDREAM_MODEL_ENV) or DEFAULT_SEEDREAM_MODEL,
        base_url=ark_base_url,
    )
    seedance_model = os.environ.get(SEEDANCE_MODEL_ENV) or DEFAULT_SEEDANCE_MODEL
    seedance_resolution = os.environ.get(SEEDANCE_RESOLUTION_ENV) or DEFAULT_SEEDANCE_RESOLUTION
    _check_seedance(seedance_model, seedance_resolution)
    seedance = SeedanceVideoAdapter(model=seedance_model, base_url=ark_base_url)
    # the brand's logo may live in R2 (Brand Kit, 2026-10-01): read it there
    store = R2ReadingMediaStore(LocalMediaStore(media_root()))
    # one client of our render service: the templates' and a local video's texts (EF-05)
    render_client = RemotionRenderClient(os.environ.get(RENDER_URL_ENV) or DEFAULT_RENDER_URL)
    remotion = RemotionTemplateAdapter(render_client, read_media=store.read)
    router = CreativeRouter(
        # the models under test are traced in Langfuse (Claude, Seedream, Seedance —
        # not Remotion, 2026-10-13); a no-op without LANGFUSE_* keys
        providers=traced_providers(
            {
                # TEST-ONLY seam (m-24955929): `QUALIFY_COPY_FAKE=1` writes a fixed copy
                # with no paid call (refused in production) — the E2E's generator
                "anthropic": FakeCopyAdapter() if fake_copy_enabled() else AnthropicCopyAdapter(),
                "seed_speech": SeedSpeechVoiceoverAdapter(),
                "omnihuman": omnihuman,
                "remotion": remotion,
                "seedream": seedream,
                "seedance": seedance,
            },
            pricing,
        ),
        pricing=pricing,
        credentials=credentials,
    )
    checkpoint_router = CheckpointRouter(router, PipelineStore(), store)
    service = ContentService(
        router=checkpoint_router,
        pricing=pricing,
        credentials=credentials,
        voice_service=DbVoiceProfileReader(),
        brand_service=DbBrandKitReader(),
        # what the Brand Kit saved beyond the kit (§ 2026-10-01): rubro, location,
        # hashtags, the account, the brandboard's elements, referentes, competitors
        context_reader=DbBrandContextReader(),
        # ticket 24803289: a variations piece approved anywhere (/drafts/{id} too) holds
        # the catalog price; every other draft passes untouched
        approval_guard=_angle_price_guard(),
        # CREAR-5: «creaciones del mes» — the owner's monthly quota, never money
        creations=production_creations_ledger(),
        # m-24852156: every file a run keeps stamps the draft, so the reaper measures
        # from the last progress (a long carousel is alive, a dead thread is not)
        progress=_record_progress,
        # m-24852154: every Seedance task kept by id the moment BytePlus accepts it, so
        # one that outlives the wait (its queue, a deploy) is resumed, never lost or redone
        vendor_tasks=PostgresVendorTaskStore(),
        media=MediaProducer(
            store=store,
            semantic_selection=True,
            brand_assets=lambda tenant, brand: BrandKitStore().list_assets(
                tenant_id=tenant, brand_id=brand
            ),
            router=checkpoint_router,
            download=checkpoint_router.download,
            credentials=credentials,
            pricing=pricing,
            # the talking presenter (§ 2026-10-16): a brand reads only in its own cloned
            # voice or a public one (§ 2026-10-05), and a clone's first real synthesis
            # is stamped — Seed Speech charges its slot then and fixes the voice
            voices=BrandVoiceResolver(),
            on_brand_voice_used=_stamp_brand_voice,
            omnihuman_resolution=int(os.environ.get(OMNIHUMAN_RESOLUTION_ENV) or 720),
            omnihuman_max_seconds=OMNIHUMAN_MAX_AUDIO_SECONDS[omnihuman.req_key],
            omnihuman_req_key=omnihuman.req_key,
            # the template engine (plan-mvp-plantillas-remotion.md §2): the published
            # manifests in packages/render/templates, the render service over HTTP, the
            # brand's name for the composition and the catalog's products
            remotion=remotion,
            templates=TemplateRegistry.from_dir(),
            brand_names=DbBrandNames(),
            # m-24828920: the generator's words in the brand's type — the Brand Kit's
            # font file, else its family from Google Fonts
            brand_fonts=DbBrandFontFiles(),
            google_fonts=google_font_file,
            catalog=DbProductCatalog(),
            # § 2026-10-07: the advertising image's scene by Seedream, the avatar videos
            # (VideoEngine.SEEDANCE) by Seedream + Seedance
            generated_ad_images=True,
            seedance_resolution=seedance_resolution,
            # m-24820142: a model with a draft mode (2.5) makes 480p drafts first
            seedance_model=seedance_model,
            seedream_model=seedream.model,
            # § 2026-10-09: a carousel reuses only THIS brand's pieces, and fits its
            # video slides to the feed with PyAV (no ffmpeg binary in the image)
            pieces=DbPieceFiles(),
            # CM-6: a carousel's Galería slides, re-checked live and of this brand
            gallery=DbGalleryMedia(),
            fitter=PyAvVideoFitter(),
            # § 2026-10-14: a clip with references runs on Seedance 2.x, and its
            # video/audio references reach ModelArk through a public-media token URL
            seedance_reference_model=(
                os.environ.get(SEEDANCE_REFERENCE_MODEL_ENV) or DEFAULT_SEEDANCE_REFERENCE_MODEL
            ),
            reference_links=PublicReferenceLinks(),
            # VE-09: an «Igual al original» part's window of the reel, cut by the
            # creative worker into the part's folder (refused in any other process)
            part_windows=_part_windows(),
            # VE-10a: the joined preview of a video by parts (the worker's `join` phase)
            part_joins=_part_joins(),
            # VE-13: the previous part a «Sigue a la anterior» part continues
            previous_parts=_previous_parts(),
            # EF-06 + EF-05: a `local` video's texts, drawn by the same render service
            render_client=render_client,
            # m-25112920: which stretches of a `local` Clip are its avatar blocks' videos
            clip_avatar_sources=db_generated_sources,
            # m-25128784: a character scene's saved character, byte for byte (m-25129385),
            # and a Clip's made scenes for its assembly — both behind
            # QUALIFY_CLIP_CHARACTER_SCENE (off: no scene exists, nothing is read)
            character_references=_character_references(),
            character_scene_videos=_character_scene_videos,
        ),
    )
    service.dispatcher = (
        QueueDispatcher(service._repo, pricing_version=pricing.version)
        if queue_enabled()
        else InlineDispatcher(service.run_generation, service.run_finalize)
    )
    return service


def _open_business_character(tenant_id: UUID, brand_id: UUID, key: str) -> Any:
    """A saved character's drawing, read through the business-bounded door — R2 is opened
    only when a scene really reads one (never at compose time)."""
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    gate = ObjectGate(R2ObjectStore(R2Settings.from_env()))
    return gate.open_business_character(tenant_id, brand_id, key)


def _character_references() -> Any:
    """m-25128784: the scene's `CharacterReferenceSource` over m-25129385's saved
    characters (`character_reference`, which refuses while the switch is off) and their
    drawings' bytes, never re-encoded."""
    from qualify_api.creative.business_characters import (  # noqa: PLC0415
        production_business_character_service,
    )
    from qualify_api.creative.character_scene import business_character_source  # noqa: PLC0415

    return business_character_source(
        production_business_character_service(), _open_business_character
    )


def _character_scene_videos(tenant_id: UUID, clip_id: UUID, brief: Any) -> Any:
    """m-25128784 PR 2: a Clip's made scenes as its assembly lays them (RLS reads)."""
    from qualify_api.creative.character_scene import (  # noqa: PLC0415
        PostgresCharacterSceneStore,
        clip_scene_sources,
    )

    return clip_scene_sources(
        PostgresCharacterSceneStore(), tenant_id=tenant_id, clip_id=clip_id, brief=brief
    )


def _part_windows() -> PartWindows:
    """VE-09's window cutter; R2 and the analysis store are only touched on first use."""
    from qualify_api.creative.part_windows import SourcePartWindows  # noqa: PLC0415

    return SourcePartWindows()


def _part_joins() -> PartJoinStore:
    """VE-10a's database side of the join (as the owning tenant, `tenant_session`)."""
    from qualify_api.creative.part_join import DbPartJoins  # noqa: PLC0415

    return DbPartJoins()


def _previous_parts() -> PreviousParts:
    """VE-13's lookup of the previous part (as the owning tenant, `tenant_session`)."""
    from qualify_api.creative.part_extend import DbPreviousParts  # noqa: PLC0415

    return DbPreviousParts()


def _record_progress(tenant_id: UUID, draft_id: UUID) -> None:
    record_progress(tenant_id=tenant_id, draft_id=draft_id)


# ---------------------------------------------------------------------------
# «10 variaciones» (ticket 24803289): the angle-set service over the content service


class _DbBrandFacts:
    """The brand as the angles prompt needs it: its name (tenancy), its positioning,
    audience, palette, type face and the owner's perks (the kit), its rubro and location
    (the context)."""

    def __init__(self) -> None:
        self._names = DbBrandNames()
        self._kits = DbBrandKitReader()
        self._context = DbBrandContextReader()

    def __call__(self, *, tenant_id: UUID, brand_id: UUID) -> AngleBrand:
        kit = self._kits.kit(tenant_id=tenant_id, brand_id=brand_id)
        try:
            context = self._context.context(tenant_id=tenant_id, brand_id=brand_id)
        except Exception as exc:  # noqa: BLE001 — the context is decoration for the prompt
            logger.info("brand context unreadable for %s: %s", brand_id, type(exc).__name__)
            context = None
        return AngleBrand(
            name=self._names(tenant_id=tenant_id, brand_id=brand_id),
            positioning=kit.positioning if kit is not None else "",
            audience=kit.audience if kit is not None else "",
            sector=context.sector if context is not None else "",
            location=context.location if context is not None else "",
            palette=tuple(kit.palette_rgb) if kit is not None else (),
            typeface=kit.typeface if kit is not None else "",
            perks=tuple(kit.business_perks) if kit is not None else (),
        )


class _PlatformAngleGenerator:
    """`angles_ai.generate_angles` on the platform's Anthropic key, resolved per call
    (`MissingAPIKey` surfaces as a failed set, never at import or compose time)."""

    def __call__(
        self,
        product: AngleProduct,
        brand: AngleBrand,
        preset: AnglePreset,
        *,
        count: int,
        attribution: Attribution,
        avoid: Sequence[CreativeAngle] = (),
    ) -> tuple[tuple[CreativeAngle, ...], CallStats, str]:
        from qualify_api.claude_tools import api_key_from_env
        from qualify_api.creative.angles_ai import generate_angles

        return generate_angles(
            product,
            brand,
            preset,
            api_key=api_key_from_env(),
            count=count,
            avoid=avoid,
            attribution=attribution,
        )


class _DbCampaignOps:
    def create(
        self, *, tenant_id: UUID, brand_id: UUID, name: str, created_by: UUID | None
    ) -> UUID:
        from qualify_api.creative.campaigns import create_campaign

        return create_campaign(tenant_id, brand_id, name, created_by=created_by).id

    def assign(self, *, tenant_id: UUID, draft_id: UUID, campaign_id: UUID) -> None:
        from qualify_api.creative.campaigns import set_post_campaign

        set_post_campaign(tenant_id, draft_id, campaign_id)


def _angle_price_guard() -> AnglePriceGuard:
    # loaded at call time for the same import cycle as `production_angle_set_service`
    from qualify_api.creative.angle_sets import AnglePriceGuard

    return AnglePriceGuard()


#: CREAR-5 kill switch: `off`/`0`/`false`/`no` lifts the monthly quota (nothing is
#: charged, the screens say nothing about creations). On by default.
CREATIONS_QUOTA_ENV = "QUALIFY_CREATIONS_QUOTA"


def production_creations_ledger() -> PostgresCreationsLedger | None:
    """The «creaciones del mes» ledger, or None when the quota is switched off."""
    if os.environ.get(CREATIONS_QUOTA_ENV, "").strip().lower() in ("off", "0", "false", "no"):
        return None
    return PostgresCreationsLedger()


@cache
def production_angle_set_service() -> AngleSetService:
    """The «10 variaciones» service over the composed content service: the catalog's
    read door, the platform Anthropic key for the angles, the Postgres repository and
    the campaigns module. The image rate shown before generating is Seedream's."""
    from qualify_api.catalog.service import CatalogService
    from qualify_api.creative.angle_sets import AngleSetService, PostgresAngleSetRepository

    return AngleSetService(
        repository=PostgresAngleSetRepository(),
        catalog=CatalogService(store=LocalMediaStore(media_root())),
        brand_facts=_DbBrandFacts(),
        kit_reader=DbBrandKitReader(),
        generator=_PlatformAngleGenerator(),
        drafts=production_content_service(),
        campaigns=_DbCampaignOps(),
        pricing=JsonPricingTable(PRICING_VERSION),
        image_model_id=os.environ.get(SEEDREAM_MODEL_ENV) or DEFAULT_SEEDREAM_MODEL,
        creations=production_creations_ledger(),
    )
