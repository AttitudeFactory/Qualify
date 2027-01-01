"""m-25389196: what «Editar video» asks of the server besides reading the Clip — saving it
(`ClipAiPartActions.rearrange`: free, never a paid generation) with its refusals in the
owner's words, and where the browser loads its files from. Blocking; no database here."""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from qualify_api.creative.clip_ai_part_actions import SAVE_FAILED_TEXT, ClipFilesMissing
from qualify_api.creative.clip_ai_parts import ClipAiPartsRefused
from qualify_api.creative.local_cap import LocalDailyCapReached, check_local_daily_cap
from qualify_api.creative.parts import PartChangeRefused
from qualify_api.creative.service import UnknownDraft
from qualify_api.creative.video_pipeline.recipe import RecipeRefused

from . import clip_editor_vm
from . import clip_made_editor_rows_vm as rows_vm
from . import clip_made_editor_vm as vm
from .creative_provider import clip_ai_part_actions

logger = logging.getLogger(__name__)

SAVE_CAP_TEXT: Final = (
    "Ya usaste los {cap} cambios de hoy, así que no guardamos estos. "
    "Mañana podrás editar este video."
)
#: The same, said on opening: nothing was refused yet.
DAY_SPENT_TEXT: Final = "Hoy ya no quedan cambios. Mañana podrás editar este video."
#: `SaveOutcome.code`: the Clip has a newer version; the day's changes are spent; files are
#: gone; anything else.
MOVED: Final = "clip_moved"
DAY_SPENT: Final = "day_spent"
FILES_MISSING: Final = "files_missing"
OTHER: Final = "other"


@dataclass(frozen=True)
class SaveOutcome:
    """`text` "" = saved. `missing`: the blocks whose file is gone, by id. `seconds_back`:
    the seconds of video given back by what the save took out (m-25460119)."""

    text: str = ""
    code: str = ""
    missing: tuple[str, ...] = ()
    seconds_back: int = 0


def save_made_clip(
    tenant_id: UUID, user_id: UUID, clip_id: UUID, clip: vm.MadeClip, revision: int
) -> SaveOutcome:
    """Save the Clip as a new version of itself, only if it still is at `revision`."""
    try:
        done = clip_ai_part_actions().rearrange(
            tenant_id=tenant_id,
            user_id=user_id,
            clip_id=clip_id,
            expected_revision=revision,
            **vm.save_args(clip),
        )
    except LocalDailyCapReached as capped:
        return SaveOutcome(SAVE_CAP_TEXT.format(cap=capped.cap), DAY_SPENT)
    except ClipFilesMissing as gone:
        missing = tuple(clip.blocks[at].id for at in gone.blocks)
        return SaveOutcome(rows_vm.missing_text(rows_vm.media(clip), missing), gone.code, missing)
    except ClipAiPartsRefused as refused:
        if refused.code == "queue_off":
            return SaveOutcome(clip_editor_vm.LOCAL_UNAVAILABLE, OTHER)
        code = MOVED if refused.code == MOVED else OTHER
        return SaveOutcome(refused.owner_message, code)
    except RecipeRefused as refused:
        codes = [problem.code for problem in refused.problems]
        return SaveOutcome(rows_vm.codes_text(codes, clip, refused=True), OTHER)
    except PartChangeRefused as refused:
        return SaveOutcome(str(refused) or SAVE_FAILED_TEXT, OTHER)
    except UnknownDraft:
        return SaveOutcome(SAVE_FAILED_TEXT, OTHER)
    return SaveOutcome(seconds_back=getattr(done, "seconds_back", 0))


def file_paths(
    tenant_id: UUID, files: Sequence[tuple[str, str]], *, renew: Collection[str] = ()
) -> dict[str, str]:
    """`{key: path on the backend}` of `(key, "video" | "image")`, "" for one the browser
    cannot load. `renew`: the keys whose last path stopped working."""
    from .creative_state import upload_served  # noqa: PLC0415 — the screens' one rule
    from .r2_media import issue_view_path  # noqa: PLC0415

    paths: dict[str, str] = {}
    for key, kind in dict(files).items():
        if upload_served(key):
            paths[key] = clip_editor_vm.upload_path(key)
            continue
        try:
            paths[key] = issue_view_path(tenant_id, key, kind, renew=key in renew)
        except Exception as exc:  # noqa: BLE001 — the block shows as a card with its name
            logger.warning("made clip file path not issued: %s", type(exc).__name__)
            paths[key] = ""
    return paths


def preview_look(tenant_id: UUID, clip: vm.MadeClip) -> Any:
    """The brand's typography and colours for the preview (`ClipTextLook`); the default
    look when it cannot be read."""
    from .creative_provider import ClipTextLook, clip_text_look  # noqa: PLC0415

    try:
        return clip_text_look(tenant_id, clip.brief.brand_id)
    except Exception as exc:  # noqa: BLE001 — a plain look still shows the texts
        logger.warning("made clip look not read: %s", type(exc).__name__)
        return ClipTextLook()


def day_spent_text(tenant_id: UUID) -> str:
    """Why nothing can be saved today, by the count saving goes by ("" = it can, or it could
    not be read: saving decides)."""
    from .creative_provider import _plain_repository  # noqa: PLC0415

    try:
        check_local_daily_cap(_plain_repository(), tenant_id=tenant_id)
    except LocalDailyCapReached:
        return DAY_SPENT_TEXT
    except Exception as exc:  # noqa: BLE001 — an early notice, never what closes the editor
        logger.warning("made clip's changes left today not read (%s)", type(exc).__name__)
    return ""


def business_rubro(tenant_id: UUID, clip: vm.MadeClip) -> str:
    """The effects' category of the business ("" = none): its own are listed first."""
    from .creative_provider import business_kind  # noqa: PLC0415

    try:
        sector, rubro = business_kind(tenant_id, clip.brief.brand_id)
    except Exception as exc:  # noqa: BLE001 — every effect still shows
        logger.warning("made clip rubro not read: %s", type(exc).__name__)
        return ""
    return clip_editor_vm.business_category(sector=sector, rubro=rubro)
