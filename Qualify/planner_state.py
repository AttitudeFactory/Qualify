"""State for `/planner` — the Planificador (QUA-108).

Reads the active tenant from `AuthState.session_tenant_id` and runs every blocking call
(`planner_provider`) off the event loop with `asyncio.to_thread`, inside
`background=True` handlers — the same shape as `publishing_state.load_active_connections`.

The page never publishes. "Elegir día y hora", "Reprogramar" and "Cancelar" only change planning
state; execution is QUA-111's.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import reflex as rx
from qualify_api.auth import NotAMember
from qualify_api.creative.fsm import InvalidTransition as CreativeInvalidTransition
from qualify_api.creative.image_pipeline.text_edit import HELD_TEXT, ApprovalUnseen
from qualify_api.creative.own_upload import OwnUpload, OwnUploadRefused
from qualify_api.planner.service import PlannerError
from qualify_api.publishing.client import IMAGE_MAX_BYTES
from qualify_creative.video import VideoStill

from .acting import acting_session
from .auth_state import AuthState
from .brand_answers_vm import lowercase_without_accents
from .campaign_provider import (
    COLOR_LABELS,
    CampaignOptionVM,
    apply_post_choice,
    suggested_color,
)
from .campaign_provider import (
    error_message as campaign_error_message,
)
from .creative_provider import acting_user_id
from .creative_state import _show_action_error
from .discard_dialog import rejected_text, seconds_notice
from .gallery_state import GalleryState
from .nav_url import (
    back_url_script,
    close_flow_script,
    close_flow_then_go_script,
    flow_param,
    push_url_script,
    scalar_param,
    uuid_param,
)
from .pending_state import PendingState
from .planner_provider import (
    ALL_CONNECTIONS,
    NoPassingVariant,
    PriceBlocked,
    approve_error_message,
    approve_post,
    cancel_event,
    create_tag,
    delete_tag,
    dismiss_season_notice,
    event_detail,
    load_week,
    planner_error_message,
    record_upload_piece,
    reject_post,
    remove_rejected_post,
    reschedule_event,
    schedule_post,
    set_event_goals,
    set_event_tags,
)
from .planner_upload_vm import (
    ADD_TILE_ID,
    IMAGE,
    NO_FILE_TEXT,
    PHOTO_BUSY_TEXT,
    PHOTO_TOO_BIG_TEXT,
    PHOTO_UNREADABLE_TEXT,
    SAVE_FAILED_TEXT,
    SAVING_WAIT_TEXT,
    STORY_MARK_LATER_TEXT,
    TOO_MANY_TEXT,
    UPLOAD_BUSY_REASON,
    UPLOAD_FAILED_TEXT,
    UPLOAD_MISSING_REASON,
    UPLOAD_READY_NOTE,
    VIDEO,
    VIDEO_CONTENT_TYPES,
    VIEW_TITLE_ID,
    WRONG_TYPE_TEXT,
    looks_like_video,
    media_kind,
    photo_saved_as_story,
    size_problem,
    video_story_choice,
)
from .planner_upload_vm import progress_text as own_upload_progress_text
from .planner_upload_vm import rejection_text as own_upload_rejection_text
from .planner_vm import (
    APPROVED_CHECK_TOAST,
    ASSIGN_STEPS,
    AUTO_PUBLISH_UNAVAILABLE,
    CAMPAIGN_NEW,
    CANCELLED_LABEL,
    DATE_CANCELLED_BY_TEXT_EDIT,
    EMPTY_SEASON_NOTICE,
    KIND_ICONS,
    OPEN_GROUPS_MAX,
    OPENING_HOUR,
    PLAN_GOAL_KEYS,
    PLAN_GOALS,
    REVIEW_EDIT_NOTE,
    REVIEW_ERROR_ID,
    STEP_LAST,
    STEP_POST,
    STEP_WHEN,
    SUBMIT_ASSIGN,
    SUBMIT_RESCHEDULE,
    TAG_SUGGESTIONS,
    URL_VIEW,
    URL_WEEK,
    VIEW_CALENDAR,
    VIEW_LIST,
    ConnectionChoiceVM,
    DayColumnVM,
    EventDetailVM,
    HourRowVM,
    PlanItem,
    PlanRowVM,
    PostOptionVM,
    SeasonNoticeVM,
    TagSuggestionVM,
    TagVM,
    TzOptionVM,
    approved_toast,
    assign_steps_done,
    build_plan_row,
    campaign_value,
    can_schedule_again,
    canonical_tz,
    join_es,
    menu_focus_script,
    now_slot,
    panel_focus_script,
    parse_view_param,
    parse_week_param,
    prune_open_groups,
    same_zone,
    scheduled_message,
    series_weeks,
    split_time,
    story_too_long_note,
    story_unknown_note,
    timezone_options,
    tz_option,
    waiting_copy,
    week_href,
    week_return_query,
)
from .promotion_unpublished_provider import story_ad_ready
from .promotion_vm import story_ad_href
from .story_mark_provider import set_story
from .story_mark_vm import STORY as STORY_CATEGORY
from .tenant import tenant_uuid
from .ui.route_history import history_ack_value, route_history_ready
from .ui.steps import settle_step, step_settle_script
from .upload_images import PhotoBusy, PhotoTooBig, PhotoUnreadable, normalize_photo_when_free
from .upload_names import safe_upload_name
from .upload_store import UploadNotKept, refusal_text, save_upload, save_upload_bytes
from .upload_video_still import video_still_when_free

logger = logging.getLogger(__name__)

_NO_TENANT = "No hay una sesión activa. Vuelve a iniciar sesión."
_LOAD_FAILED = "No se pudo cargar Tu semana. Inténtalo de nuevo."
_FORM_INCOMPLETE = "Elige al menos una publicación y completa su fecha, hora y cuenta."

#: m-25026384: where the planner's own uploads go, under `t/{tenant}/uploads/`.
_OWN_UPLOAD_FOLDER = "planner"
#: Instagram's caption limit: nothing longer is kept.
_CAPTION_MAX = 2200


def _suffix(name: str) -> str:
    return ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""


#: How many bytes of a video are read to check what it is (never the whole file).
_VIDEO_HEAD_BYTES = 12


#: The upload's fields `_clear_own_upload` resets — what the «Subir historia» dialog
#: keeps aside for a pending planner upload (m-25040496).
_OWN_UPLOAD_FIELDS: tuple[str, ...] = (
    "own_upload_view",
    "own_upload_key",
    "own_upload_media",
    "own_upload_name",
    "own_upload_caption",
    "own_upload_error",
    "own_upload_not_listed",
    "_own_upload_id",
    "_own_upload_content_type",
    "_own_upload_width",
    "_own_upload_height",
    "_own_upload_size",
    "_own_upload_duration",
    "own_upload_poster_key",
    "own_upload_story",
    "own_upload_story_can",
    "own_upload_story_reason",
    "own_upload_photo_story",
)


async def _mark_story(tenant_id: UUID, draft_id: UUID) -> bool:
    """m-25040496: the just-recorded video marked a historia (`story_mark_provider`).
    True when it is one now; False on any refusal or failure — never raises."""
    try:
        mark = await asyncio.to_thread(set_story, tenant_id, draft_id, story=True)
    except Exception as exc:  # noqa: BLE001 — the upload stands; the owner is told
        logger.warning("planner upload story mark failed: %s", type(exc).__name__)
        return False
    return mark.is_story


def _spooled_head(upload: Any) -> bytes:
    """The first bytes of the upload's spooled file; the position is put back."""
    fileobj = upload.file
    here = fileobj.tell()
    try:
        fileobj.seek(0)
        return bytes(fileobj.read(_VIDEO_HEAD_BYTES) or b"")
    finally:
        fileobj.seek(here)


def _focus_by_id(element_id: str) -> rx.event.EventSpec:
    """The focus on one element once React has painted the view that holds it (two
    animation frames, as `ui.steps.step_settle_script`)."""
    return rx.call_script(
        "window.requestAnimationFrame(() => window.requestAnimationFrame(() =>"
        f" document.getElementById('{element_id}')?.focus({{preventScroll: false}})));"
    )


def _spooled_size(upload: Any) -> int:
    """The upload's size, measured on its spooled file — never read into memory."""
    size = getattr(upload, "size", None)
    if isinstance(size, int):
        return size
    fileobj = upload.file
    here = fileobj.tell()
    size = fileobj.seek(0, 2)
    fileobj.seek(here)
    return int(size)


_CHECK_WEEKS = "Revisa cuántas semanas se repite."
_POST_REQUIRED = "Elige al menos una publicación."

MODE_ASSIGN = "assign"
UNSCHEDULED_OPEN = "open"
UNSCHEDULED_CLOSED = "closed"
# How often an open Planificador re-reads its week, so a publication the worker (which
# ticks every 60 s) settled shows on its own.
REFRESH_SECONDS = 30
SCROLL_ID = "q-planner-scroll"

# Opens the calendar at the start of the working day instead of midnight. Runs in the
# browser after the week renders; harmless when the list view is showing (no element).
_SCROLL_TO_OPENING_HOUR = (
    "setTimeout(() => {"
    f"const box = document.getElementById('{SCROLL_ID}');"
    f"const row = document.getElementById('q-hour-{OPENING_HOUR}');"
    "if (box && row) { box.scrollTop += row.getBoundingClientRect().top"
    " - box.getBoundingClientRect().top - 44; }"
    "}, 60)"
)
MODE_RESCHEDULE = "reschedule"
# m-24842985: `/planner?post=<id>&cuando=ahora` opens the drawer on «Ahora».
URL_WHEN = "cuando"
URL_WHEN_NOW = "ahora"

# The event panel's inline confirmations (no dialog on top of the panel).
CONFIRM_CANCEL = "cancel"
CONFIRM_REMOVE = "remove"


MINUTE_STEPS: tuple[str, ...] = tuple(f"{m:02d}" for m in range(0, 60, 5))


def to_24h(hour12: int, meridiem: str) -> int:
    """(12, "am") → 0, (12, "pm") → 12, (3, "pm") → 15."""
    return (hour12 % 12) + (12 if meridiem == "pm" else 0)


_TZ_RESULTS_LIMIT = 200


@lru_cache(maxsize=2)
def _timezones_for(day_iso: str) -> tuple[TzOptionVM, ...]:
    """All zones with that day's offsets, computed once per day (offsets move with DST)."""
    return tuple(timezone_options(datetime.fromisoformat(day_iso + "T12:00:00+00:00")))


def search_timezones(query: str, day_iso: str, current: str = "") -> list[TzOptionVM]:
    """The picker's filter (pure, tested directly): every word of the query must appear
    in the city, the IANA name or the GMT label, accents aside. ``current``, the zone in
    use, comes first whenever it matches, offered or not; an old name takes the place of
    its zone. The cap leaves room for every offered zone."""
    words = lowercase_without_accents(query).split()
    options = list(_timezones_for(day_iso))
    if current:
        mine = tz_option(current, datetime.fromisoformat(day_iso + "T12:00:00+00:00"))
        listed = (current, canonical_tz(current))
        same = next((o for o in options if o.value in listed), None)
        if same is not None:
            options.remove(same)
            mine = replace(mine, search=f"{same.search} {mine.search}")
        options.insert(0, mine)
    hits = [o for o in options if all(w in o.search for w in words)] if words else options
    return list(hits[:_TZ_RESULTS_LIMIT])


def shift_week(monday_iso: str, weeks: int) -> str:
    """The Monday `weeks` weeks away from `monday_iso` (pure — tested directly)."""
    return (date.fromisoformat(monday_iso) + timedelta(weeks=weeks)).isoformat()


def _starting_destination(post: PostOptionVM, output_port: str) -> str:
    """Where a piece starts: its output's default for a package, else the POST's."""
    if output_port:
        chip = next((c for c in post.outputs if c.port == output_port), None)
        return chip.default_destination if chip is not None else ""
    return post.default_destination


def rows_for_submit(rows: list[PlanRowVM], tz_name: str, now: datetime) -> list[PlanRowVM]:
    """The plan as «Programar» sends it, in the order it goes out. m-24842985: a piece on
    «Ahora» gets its instant only here, from `now` — the tap — as the next minutes in
    `tz_name` (`now_slot`), so the calendar worker takes it on its next pass and never
    earlier than the owner's tap."""
    day, at = now_slot(tz_name, now)
    return sorted(
        (replace(r, date=day, time=at) if r.now else r for r in rows),
        key=lambda r: (r.date, r.time),
    )


async def schedule_plan_rows(
    tenant_id,
    rows: list[PlanRowVM],
    *,
    mode: str,
    event_id: str,
    view_tz: str,
    goals: tuple[str, ...],
    login: str,
    schedule=None,
    reschedule=None,
    apply_campaign=None,
    resolve_user=None,
) -> tuple[int, list[str], str]:
    """«Confirmar»'s work, piece by piece, off the state (so it is testable without a live
    Reflex context): (publications created, POSTs planned, the failure message or "").
    `view_tz` is the zone the form showed: every day and hour is saved in it.

    Each piece is planned on its own (atomic within the piece: its accounts and its
    series, QUA-118 A4); the first refusal stops the loop. QUA-143 AC 21: a piece's
    campaign choice is applied to its POST ONLY AFTER that piece's publications were
    created — a refused schedule breaks out first, so the POST keeps its campaign and no
    campaign typed for it is created. The dependencies default to the real providers.
    Each piece is planned with `login` (the session's) acting, or refused.
    """
    apply_campaign = apply_campaign or apply_post_choice
    resolve_user = resolve_user or acting_user_id
    created, planned, failure = 0, [], ""
    user_id = None  # who creates a campaign typed in the drawer (resolved once, lazily)
    for row in rows:
        accounts = tuple(c.id for c in row.accounts)
        try:
            with acting_session(login):
                if mode == MODE_RESCHEDULE:
                    await asyncio.to_thread(
                        reschedule or reschedule_event,
                        tenant_id,
                        event_id,
                        row.date,
                        row.time,
                        accounts[0],
                        view_tz,
                        tuple(row.tag_ids),
                    )
                    created += 1
                else:
                    created += await asyncio.to_thread(
                        schedule or schedule_post,
                        tenant_id,
                        row.post_id,
                        row.date,
                        row.time,
                        accounts[0],
                        view_tz,
                        tuple(row.tag_ids),
                        row.output_port,
                        accounts,
                        "",
                        # A weekly series: its weeks and weekdays (`weekly_days_on`).
                        series_weeks(row.repeat_count) if row.series.enabled else 0,
                        row.destination,
                        tuple(row.repeat_days) if row.series.enabled else (),
                        goals,
                    )
        except Exception as exc:
            if not isinstance(exc, (PlannerError, NotAMember)):
                logger.error("planner %s failed: %s", mode, type(exc).__name__)
            failure = f"«{row.title}»: {planner_error_message(exc)}"
            break
        planned.append(row.post_id)
        if mode != MODE_RESCHEDULE and row.campaign_changed:
            try:
                if user_id is None:
                    user_id = await asyncio.to_thread(resolve_user, tenant_id)
                await asyncio.to_thread(
                    lambda r=row, u=user_id: apply_campaign(
                        tenant_id,
                        UUID(r.post_id),
                        r.campaign_value,
                        new_name=r.new_campaign_name,
                        new_color=r.new_campaign_color,
                        user_id=u,
                    )
                )
            except Exception as exc:
                logger.error("planner campaign apply failed: %s", type(exc).__name__)
                failure = (
                    f"«{row.title}»: quedó programado, pero no se pudo guardar su campaña. "
                    f"{campaign_error_message(exc)}"
                )
                break
    return created, planned, failure


def _set_if_changed(state: rx.State, name: str, value: object) -> None:
    """Assign only a change: Reflex resends every assigned field, equal or not."""
    if getattr(state, name) != value:
        setattr(state, name, value)


class PlannerState(rx.State):
    history_ack: str = ""
    # -- week -----------------------------------------------------------------
    loading: bool = True
    load_error: str = ""
    monday_iso: str = ""
    today_iso: str = ""
    week_label: str = ""
    month_label: str = ""
    tz_name: str = ""
    days: list[DayColumnVM] = []
    rows: list[HourRowVM] = []
    total_events: int = 0
    #: the week on screen was read with an account or tag filter on: if it is empty, the
    #: filters may be why. What was read, not what was just tapped, so the notice never blinks.
    week_filtered: bool = False
    unscheduled: list[PostOptionVM] = []
    schedulable: list[PostOptionVM] = []
    connections: list[ConnectionChoiceVM] = []
    connection_filter: str = ALL_CONNECTIONS
    # Per-session view preferences (not tenant data; reset on logout like the rest).
    view_mode: str = VIEW_CALENDAR
    # Phone only: «Cómo leer las publicaciones» unfolded; closed at each opening.
    legend_open: bool = False
    # The «Por programar» panel: "" = automatic (m-24842982: open on a wide screen when
    # something is waiting, closed on a phone, where the empty week carries the button),
    # or the owner's own choice, UNSCHEDULED_OPEN / UNSCHEDULED_CLOSED, for every width.
    unscheduled_pref: str = ""
    # The zone picked for this session, "" = the business's own (`tenant_tz`). A view
    # choice, never written back to the tenant; what is on screen is `tz_name`.
    view_tz: str = ""
    tenant_tz: str = ""
    # The zone the open form shows its hours in, fixed when it opens: the week may change
    # zone behind it (a reload after the country changed), its hours may not.
    _form_tz: str = ""
    now_hhmm: str = ""  # the view zone's wall-clock time when the week was loaded
    auto_publish: str = AUTO_PUBLISH_UNAVAILABLE
    #: m-24976896: «{Temporada} está cerca: crea tus stickers y videos.» (or empty)
    season_notice: SeasonNoticeVM = EMPTY_SEASON_NOTICE
    tz_query: str = ""
    # Planning tags (0025): the tenant's labels and the calendar's tag filter.
    tags: list[TagVM] = []
    # QUA-143: the brand's campaigns — the drawer's «Campaña» selector.
    campaigns: list[CampaignOptionVM] = []
    tag_filter: list[str] = []
    tag_query: str = ""
    # m-24842987: «Filtros» (account, tags, zone) in a side panel, off the week's bar.
    filters_open: bool = False

    # -- assign / reschedule drawer ---------------------------------------------
    form_open: bool = False
    flow_ready: bool = False
    form_mode: str = MODE_ASSIGN
    #: m-25026350: the historia whose «Es un anuncio pagado…» notice is open ("" = none).
    story_ad_post: str = ""
    #: …and the pieces checked to be story ad sources (`story_ad_ready`).
    story_ad_ready: list[str] = []
    #: «Promocionar como anuncio» re-reads readiness before leaving: disabled meanwhile.
    story_ad_busy: bool = False
    form_event_id: str = ""
    form_tag_query: str = ""
    form_error: str = ""
    saving: bool = False
    # QUA-118 v2: the drawer plans several POSTs at once. `plan_items` is the plan, in
    # the order the POSTs were picked; each piece carries its own date, time, accounts
    # (AC 5: one event per account), tags, output (MP-11) and weekly repetition (A2).
    # A new piece starts on `form_default_date` / `form_default_time` (the clicked cell,
    # or today's next hour). `form_step` is the current step and `form_reached` the
    # furthest one visited. `form_goals` are the plan's goals (`PLAN_GOALS` keys).
    plan_items: list[PlanItem] = []
    form_default_date: str = ""
    form_default_time: str = "09:00"
    form_kind_filter: str = "all"
    form_goals: list[str] = []
    # m-25465482: closing the form with changes asks first. `_form_start` is what the owner
    # could lose (`plan_items`, `form_goals`) as the form was opened.
    form_leave_open: bool = False
    _form_start: tuple[list[PlanItem], list[str]] = ([], [])
    #: an address that was not read because the open form had changes (`close_form` reads it)
    _visit_waiting: bool = False
    form_step: int = 0
    form_reached: int = 0
    # m-24842985: the pieces whose «Más opciones» is open (POST ids). A piece whose
    # missing data sits there opens it ONCE on its own (`PlanRowVM.needs_more` turning
    # true, `_sync_more_open`); after that the owner opens and closes it.
    more_open: list[str] = []
    # The pieces whose `needs_more` was true at the last sync (to open only on the change).
    more_auto: list[str] = []
    # QUA-118 drag & drop: the POST being dragged from «Sin programar» (the browser
    # drags, this only remembers what), and the `?post=` already turned into an open
    # drawer so a reload or a week change does not reopen it.
    drag_post_id: str = ""
    _url_post_opened: str = ""

    # -- «Subir foto o video» in step 1 (m-25026384) -----------------------------
    # The view that replaces the grid while the owner uploads ONE photo or video. The
    # file is stored as soon as it is picked (so the view can show it); «Guardar y
    # continuar» turns it into a piece. A stored file survives closing the panel until
    # it becomes a piece or another file replaces it: a retry never asks for it again.
    own_upload_view: bool = False
    own_upload_key: str = ""  # `t/{tenant}/uploads/planner/…` — the preview's source
    own_upload_media: str = ""  # "image" / "video"
    own_upload_name: str = ""
    own_upload_caption: str = ""
    own_upload_busy: bool = False  # the file is going up / being stored
    own_upload_percent: int = 0
    own_upload_saving: bool = False  # «Guardar y continuar» in flight
    own_upload_error: str = ""
    # The piece was saved but the reload did not list it: «Mostrarla otra vez».
    own_upload_not_listed: bool = False
    # Minted ONCE per stored file: the backend's idempotency key, so a double tap or a
    # retry of «Guardar y continuar» always lands on the same piece.
    _own_upload_id: str = ""
    _own_upload_content_type: str = ""
    _own_upload_width: int = 0
    _own_upload_height: int = 0
    _own_upload_size: int = 0
    # m-25026481: a video's length and the key of its JPEG poster (under the same
    # `uploads/planner/` folder); 0 / "" when unknown — sent as None, never 0 or "".
    # The poster key is public (like `own_upload_key`): the view shows it on the video.
    _own_upload_duration: float = 0.0
    own_upload_poster_key: str = ""
    # m-25040496: a video's «Es una historia» (`video_story_choice`): on by default for a
    # 9:16 one; off and disabled, with its reason, when it lasts over 60 s.
    own_upload_story: bool = False
    own_upload_story_can: bool = False
    own_upload_story_reason: str = ""
    #: «Subir historia» in «Aprobados» (founder 2026-11-17): the same upload, in a
    #: dialog, saved as a historia and never scheduled (`save_story_upload`).
    story_upload_open: bool = False
    #: A file the owner left pending in «Programar publicación» while the dialog borrows the
    #: same upload fields: put back as it was when the dialog closes (backend-only).
    _planner_upload_stash: dict[str, Any] = {}
    #: A photo the backend will save as a historia (`own_upload.shape_for`, from the
    #: size read at upload): step 1 says so.
    own_upload_photo_story: bool = False

    # -- the event panel --------------------------------------------------------
    detail_open: bool = False
    #: m-25026241: the batches (m-25026486) the owner unfolded (`EventGroupVM.key`) — the
    #: grouping itself is the view model's; this only remembers which are open.
    open_groups: list[str] = []
    detail_loading: bool = False
    detail: EventDetailVM = EventDetailVM()
    detail_error: str = ""
    detail_confirm: str = ""  # CONFIRM_CANCEL / CONFIRM_REMOVE while the panel asks
    # m-24842984: «Aprobar» / «No la quiero» in flight — both buttons wait (no double tap).
    review_busy: bool = False
    # m-24842984: «Aprobar» refused for the text itself — kept on the panel with a link.
    review_error: str = ""
    # -- delete a tag (confirmed inline, in the filter's own row) ------------------
    delete_tag_id: str = ""
    delete_tag_name: str = ""

    # -- computed -------------------------------------------------------------

    @rx.var
    def is_current_week(self) -> bool:
        return self._week_contains_today()

    def _week_contains_today(self) -> bool:
        if not self.monday_iso or not self.today_iso:
            return False
        monday = date.fromisoformat(self.monday_iso)
        return monday <= date.fromisoformat(self.today_iso) < monday + timedelta(days=7)

    @rx.var
    def is_list_view(self) -> bool:
        return self.view_mode == VIEW_LIST

    @rx.var
    def week_return_query(self) -> str:
        """m-24842987: appended to every ficha opened from here, so the ficha's
        «‹ Tu semana» comes back to this week, in this view."""
        return week_return_query(self.monday_iso, self.view_mode)

    @rx.var
    def filters_active_count(self) -> int:
        """How many of «Filtros» hide publications: account and tags. The zone hides
        nothing, so it is not counted (it is said under the week's dates instead)."""
        return int(self.connection_filter != ALL_CONNECTIONS) + int(bool(self.tag_filter))

    @rx.var
    def unscheduled_count(self) -> int:
        return len(self.unscheduled)

    # -- «Por programar» (m-24842982) -------------------------------------------

    @rx.var
    def waiting_count(self) -> int:
        """Approved publications with no date yet that the drawer can plan."""
        return sum(1 for post in self.unscheduled if post.schedulable)

    @rx.var
    def has_waiting(self) -> bool:
        return self.waiting_count > 0

    @rx.var
    def waiting_body(self) -> str:
        return waiting_copy(
            self.waiting_count,
            # read only when nothing can be scheduled: all the panel holds is blocked
            blocked=self.unscheduled_count,
            has_approved=any(p.schedulable for p in self.schedulable),
            can_repeat=any(p.repeat_note and can_schedule_again(p) for p in self.schedulable),
        ).body

    @rx.var
    def waiting_action(self) -> str:
        return waiting_copy(self.waiting_count).action

    # -- «Qualify te sugiere» (m-25249767, docs/design-system.md §11.12-e) ----------

    @rx.var
    def assist_count(self) -> str:
        """How many suggestions the panel holds: the waiting publications and the
        season notice, one card each ("" when none, so no badge shows)."""
        count = int(self.has_waiting) + int(self.season_notice.season_key != "")
        return str(count) if count else ""

    @rx.var
    def assist_idle(self) -> bool:
        """Nothing to suggest: the desktop column starts closed (§11.12-c). Never during
        the first load: it would open late and shove the week."""
        if self.loading and not self.rows:
            return False
        return self.assist_count == ""

    @rx.var
    def unscheduled_auto(self) -> bool:
        return self.unscheduled_pref == ""

    @rx.var
    def unscheduled_open_wide(self) -> bool:
        """Is the panel open on a wide screen (≥ 80em, beside the week)?"""
        if self.unscheduled_pref == "":
            return self.waiting_count > 0
        return self.unscheduled_pref == UNSCHEDULED_OPEN

    @rx.var
    def unscheduled_open_narrow(self) -> bool:
        """Is the panel open below 80em? Never on its own: the week says it."""
        return self.unscheduled_pref == UNSCHEDULED_OPEN

    # -- timezone picker ------------------------------------------------------

    @rx.var
    def tz_city_label(self) -> str:
        return tz_option(self.tz_name, datetime.now(UTC)).city if self.tz_name else ""

    def _form_zone(self) -> str:
        """The one zone of the open form: what it shows, checks and saves."""
        return self._form_tz or self.tz_name

    def _form_clock(self) -> tuple[str, str]:
        """Today and the current time in the form's zone; the week's own unless it is in
        another zone by now."""
        zone = self._form_zone()
        if zone == self.tz_name:
            return self.today_iso, self.now_hhmm
        local = datetime.now(ZoneInfo(zone))
        return local.date().isoformat(), local.strftime("%H:%M")

    @rx.var
    def form_today_iso(self) -> str:
        """The first day the form's «Día» accepts."""
        return self._form_clock()[0]

    @rx.var
    def form_tz_city(self) -> str:
        """m-24842985: the city of the zone «Programar» plans in (`_form_zone`) — said in
        the drawer instead of the zone's technical name."""
        zone = self._form_zone()
        return tz_option(zone, datetime.now(UTC)).city if zone else ""

    @rx.var
    def tz_results(self) -> list[TzOptionVM]:
        today = datetime.now(UTC).date().isoformat()
        return search_timezones(self.tz_query, today, self.tz_name)

    @rx.var
    def tz_suggestions(self) -> list[TzOptionVM]:
        """The business's own zone first, then the one on screen if it is another."""
        names = [self.tenant_tz] if self.tenant_tz else []
        if self.tz_name and not (names and same_zone(self.tz_name, self.tenant_tz)):
            names.append(self.tz_name)
        return [tz_option(name, datetime.now(UTC)) for name in names]

    @rx.var
    def tz_suggestions_shown(self) -> bool:
        """A lone suggestion that «Todas las zonas horarias» also lists would be the same
        row twice: hidden. A search that leaves it out keeps it here."""
        suggested = [canonical_tz(o.value) for o in self.tz_suggestions]
        if len(suggested) != 1:
            return bool(suggested)
        return suggested[0] not in {canonical_tz(o.value) for o in self.tz_results}

    # -- tags -----------------------------------------------------------------

    @rx.var
    def tag_results(self) -> list[TagVM]:
        words = self.tag_query.lower().split()
        return [t for t in self.tags if all(w in t.name.lower() for w in words)]

    @rx.var
    def tag_suggestions(self) -> list[TagSuggestionVM]:
        """Recommended tags the tenant does not have yet."""
        existing = {t.name.lower() for t in self.tags}
        return [t for t in TAG_SUGGESTIONS if t.name.lower() not in existing]

    @rx.var
    def detail_available_tags(self) -> list[TagVM]:
        """Tags the open event does not carry yet — the detail's "+ Etiqueta" menu."""
        own = set(self.detail.tag_ids)
        return [t for t in self.tags if t.id not in own]

    @rx.var
    def tag_filter_count(self) -> int:
        return len(self.tag_filter)

    @rx.var
    def can_create_tag(self) -> bool:
        return self._creatable(self.tag_query)

    @rx.var
    def form_can_create_tag(self) -> bool:
        return self._creatable(self.form_tag_query)

    def _creatable(self, query: str) -> bool:
        name = " ".join(query.split())
        return 0 < len(name) <= 40 and all(t.name.lower() != name.lower() for t in self.tags)

    @rx.var
    def has_connections(self) -> bool:
        return len(self.connections) > 0

    @rx.var
    def form_title(self) -> str:
        return (
            "Reprogramar publicación"
            if self.form_mode == MODE_RESCHEDULE
            else "Programar publicación"
        )

    # -- the plan: several POSTs, each with its own date, time, accounts and tags ----

    @rx.var
    def form_is_reschedule(self) -> bool:
        return self.form_mode == MODE_RESCHEDULE

    def _post_for(self, post_id: str) -> PostOptionVM | None:
        """The POST behind a piece of the plan. A reschedule's POST may no longer be in
        the schedulable list (it is already planned), so it is read from the event."""
        if self.form_mode == MODE_RESCHEDULE and post_id == self.detail.post_id:
            return PostOptionVM(
                post_id=self.detail.post_id,
                title=self.detail.title,
                caption_excerpt=self.detail.caption_excerpt,
                thumbnail_url=self.detail.thumbnail_url,
                category_label=self.detail.category_label,
                approval_label=self.detail.approval_label,
                approval_tone=self.detail.approval_tone,
                detail_href=self.detail.detail_href,
                readiness_note=self.detail.publish_note,
                schedulable=True,
                video_url=self.detail.video_url,
                kind=self.detail.kind,
                kind_label=self.detail.kind_label,
            )
        for post in self.schedulable:
            if post.post_id == post_id:
                return post
        return None

    @rx.var
    def schedulable_ids(self) -> list[str]:
        """The pieces «Volver a programar» offers (m-25019224): the ones «Aprobados» would
        let the owner schedule — `schedulable` is the drawer's picker, which also lists a
        one-shot piece that already went out (m-25019220: a view-only upload)."""
        return [post.post_id for post in self.schedulable if can_schedule_again(post)]

    @rx.var
    def form_selected_ids(self) -> list[str]:
        return [item.post_id for item in self.plan_items]

    @rx.var
    def form_count(self) -> int:
        return len(self.plan_items)

    @rx.var
    def form_tiles(self) -> list[PostOptionVM]:
        """The «Contenido» grid: ready POSTs first (they are the ones to pick), then the
        rest, dashed and not selectable — filtered by format."""
        wanted = self.form_kind_filter
        posts = [p for p in self.schedulable if wanted in ("", "all") or p.kind == wanted]
        return sorted(posts, key=lambda p: not p.schedulable)

    @rx.var
    def form_kind_counts(self) -> dict[str, int]:
        counts = {key: 0 for key in KIND_ICONS}
        counts["all"] = len(self.schedulable)
        for post in self.schedulable:
            counts[post.kind] = counts.get(post.kind, 0) + 1
        return counts

    @rx.var
    def form_ready_count(self) -> int:
        return sum(1 for p in self.schedulable if p.schedulable)

    @rx.var
    def plan_rows(self) -> list[PlanRowVM]:
        reschedule = self.form_mode == MODE_RESCHEDULE
        today_iso, now_hhmm = self._form_clock()
        return [
            build_plan_row(
                item,
                post=self._post_for(item.post_id),
                connections=self.connections,
                tags=self.tags,
                today_iso=today_iso,
                now_hhmm=now_hhmm,
                reschedule=reschedule,
                campaigns=self.campaigns,
            )
            for item in self.plan_items
        ]

    @rx.var
    def plan_rows_by_time(self) -> list[PlanRowVM]:
        """«Confirmar» reads the plan as a day does: in the order it will go out."""
        return sorted(self.plan_rows, key=lambda r: (r.date, r.time))

    @rx.var
    def minute_options(self) -> list[str]:
        """Five-minute steps, plus any piece's own minute when it is not on a step (a
        rescheduled 3:47), so the picker never silently changes it."""
        return sorted({*MINUTE_STEPS, *(f"{split_time(i.time)[1]:02d}" for i in self.plan_items)})

    @rx.var
    def form_post_ok(self) -> bool:
        return bool(self.plan_items)

    @rx.var
    def form_when_ok(self) -> bool:
        rows = self.plan_rows
        return bool(rows) and all(row.error == "" for row in rows)

    @rx.var
    def form_steps_done(self) -> list[bool]:
        return assign_steps_done(
            post_ok=self.form_post_ok, when_ok=self.form_when_ok, reached=self.form_reached
        )

    @rx.var
    def form_step_error(self) -> str:
        """Why the current step cannot be left yet ("" when it can): the one message the
        «Siguiente» button is disabled over."""
        if self.form_step == STEP_POST:
            return "" if self.plan_items else _POST_REQUIRED
        if self.form_step == STEP_WHEN:
            pending = [row for row in self.plan_rows if row.error]
            if not pending:
                return ""
            if len(pending) == 1:
                row = pending[0]
                # The cap is written in full beside the stepper: here, only where to look.
                over = row.series.over_cap and row.error == row.series.error
                return f"«{row.title}»: {_CHECK_WEEKS if over else row.error}"
            return f"Revisa {len(pending)} publicaciones para seguir."
        return ""

    @rx.var
    def form_can_advance(self) -> bool:
        return self.form_step_error == "" and self.form_step < STEP_LAST

    @rx.var
    def form_foot_note(self) -> str:
        """What the foot says by «Siguiente»: why it is off, else on «Contenido» how many
        are chosen."""
        if self.form_step == STEP_POST:
            return self.form_step_error or self.form_selection_label
        return self.form_step_error

    @rx.var
    def form_is_last_step(self) -> bool:
        return self.form_step == STEP_LAST

    @rx.var
    def form_step_title(self) -> str:
        return ASSIGN_STEPS[self.form_step] if 0 <= self.form_step < len(ASSIGN_STEPS) else ""

    @rx.var
    def form_event_count(self) -> int:
        """How many `calendar_events` «Programar» will create: Σ occurrences × accounts."""
        if self.form_mode == MODE_RESCHEDULE:
            return 1
        return sum(row.event_count for row in self.plan_rows)

    @rx.var
    def form_selection_label(self) -> str:
        n = len(self.plan_items)
        if n == 0:
            return "Nada seleccionado"
        return "1 publicación seleccionada" if n == 1 else f"{n} publicaciones seleccionadas"

    @rx.var
    def form_plan_summary(self) -> str:
        """ "3 publicaciones · 4 fechas · lun 12 oct → mié 14 oct" for the confirm head."""
        rows = self.plan_rows_by_time
        if not rows:
            return ""
        pieces = "1 publicación" if len(rows) == 1 else f"{len(rows)} publicaciones"
        n = self.form_event_count
        events = "1 fecha" if n == 1 else f"{n} fechas"
        first, last = rows[0].when_label.split(" · ")[0], rows[-1].when_label.split(" · ")[0]
        span = first if first == last else f"{first} → {last}"
        return f"{pieces} · {events} · {span}"

    @rx.var
    def form_step_total(self) -> int:
        return len(ASSIGN_STEPS) - (1 if self.form_mode == MODE_RESCHEDULE else 0)

    @rx.var
    def form_step_name(self) -> str:
        return ASSIGN_STEPS[min(max(self.form_step, STEP_POST), STEP_LAST)]

    @rx.var
    def form_step_counter(self) -> str:
        """N6: «Paso 2 de 3» with the real count — a move has no «Contenido» to pick, so
        it walks «Paso 1 de 2»."""
        total = len(ASSIGN_STEPS)
        number = self.form_step + 1
        if self.form_mode == MODE_RESCHEDULE:
            total, number = total - 1, max(number - 1, 1)
        return f"Paso {number} de {total}"

    @rx.var
    def form_confirm_line(self) -> str:
        """m-24842985 (N13): «Confirmar» says it in one sentence — «Sale el jueves 30 a
        las 7:00 p. m. en Instagram @cuenta» for one piece; for several, the plan's
        summary (each piece carries its own sentence on the timeline)."""
        rows = self.plan_rows_by_time
        if len(rows) == 1 and rows[0].sale_line:
            return rows[0].sale_line
        return self.form_plan_summary

    @rx.var
    def form_submit_label(self) -> str:
        if self.form_mode == MODE_RESCHEDULE:
            return SUBMIT_RESCHEDULE
        n = self.form_event_count
        return SUBMIT_ASSIGN if n <= 1 else f"{SUBMIT_ASSIGN} {n} publicaciones"

    @rx.var
    def form_story_too_long_note(self) -> str:
        """m-25026481: «Confirmar» names the video story KNOWN to last over 60 s by its hour
        (with its day when the plan spans several), or counts several (their rows are
        tagged)."""
        rows = self.plan_rows
        days = {row.date for row in rows if not row.now}
        return story_too_long_note(
            [row for row in rows if row.story_too_long], several_days=len(days) > 1
        )

    @rx.var
    def form_story_unknown_note(self) -> str:
        """The video stories whose length could NOT be read (`story_length_unknown`),
        said once — never a known length (too long, or the 60.0–60.5 s caution)."""
        return story_unknown_note(sum(1 for row in self.plan_rows if row.story_length_unknown))

    @rx.var
    def form_goal_count(self) -> int:
        return len(self.form_goals)

    # -- loading --------------------------------------------------------------

    async def _tenant(self):
        async with self:
            auth = await self.get_state(AuthState)
            return tenant_uuid(auth.session_tenant_id)

    async def _tenant_login(self) -> tuple[UUID | None, str]:
        """The session's business and login, read together."""
        async with self:
            auth = await self.get_state(AuthState)
            return tenant_uuid(auth.session_tenant_id), auth._auth_user_id

    @rx.event(background=True)
    async def load(self, restore: bool = True):
        """Load (or reload) the week currently in `monday_iso` ("" → this week). `restore`
        off: the address still names a flow that just ended, so nothing is reopened."""
        async for update in self._load_week(quiet=False, restore=restore):
            yield update

    @rx.event(background=True)
    async def refresh_week(self, _tick: str = ""):
        """The calendar's own clock (every `REFRESH_SECONDS` while the page is open):
        reload the week quietly so what the worker published — or failed — shows
        without a manual reload. No spinner, no scroll jump, and never while a panel is
        being filled or saved."""
        async with self:
            busy = self.form_open or self.saving or self.loading
        if busy:
            return
        async for update in self._load_week(quiet=True):
            yield update

    @rx.event(background=True)
    async def dismiss_season_notice(self) -> None:
        """«Ahora no»: hidden at once; the backend keeps it from coming back."""
        async with self:
            key = self.season_notice.season_key
            self.season_notice = EMPTY_SEASON_NOTICE
        tenant_id = await self._tenant()
        if not key or tenant_id is None:
            return
        try:
            await asyncio.to_thread(dismiss_season_notice, tenant_id, key)
        except Exception as exc:  # noqa: BLE001 — at worst it shows again next week
            logger.warning("planner season dismiss failed: %s", type(exc).__name__)

    async def _load_week(self, *, quiet: bool, restore: bool = True):
        async with self:
            if not quiet:
                _set_if_changed(self, "loading", True)
            # `load_error` stays until a read succeeds: a quiet refresh does not blink, and
            # «Reintentar» stays on screen, busy, while it reads.
            monday_iso, connection_filter = self.monday_iso, self.connection_filter
            view_tz, tag_filter = self.view_tz, tuple(self.tag_filter)
        tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                _set_if_changed(self, "loading", False)
                _set_if_changed(self, "load_error", _NO_TENANT)
            return
        try:
            data = await asyncio.to_thread(
                load_week, tenant_id, monday_iso, connection_filter, view_tz, tag_filter
            )
        except PlannerError as exc:
            async with self:
                _set_if_changed(self, "loading", False)
                _set_if_changed(self, "load_error", planner_error_message(exc))
            return
        except Exception as exc:
            logger.error("planner load_week failed: %s", type(exc).__name__)
            async with self:
                _set_if_changed(self, "loading", False)
                _set_if_changed(self, "load_error", _LOAD_FAILED)
            return
        async with self:
            _set_if_changed(self, "load_error", "")
            _set_if_changed(self, "monday_iso", data.monday_iso)
            _set_if_changed(self, "today_iso", data.today_iso)
            _set_if_changed(self, "week_label", data.week_label)
            _set_if_changed(self, "month_label", data.month_label)
            # A tab from before the form kept its zone: what is filled in (open, or left
            # with «Atrás») and the loaded detail have their hours in the zone replaced now.
            if not self._form_tz and (self.form_open or self.plan_items):
                self._form_tz = self.tz_name or data.tz_name
            if self.detail.event_id and not self.detail.tz_name and self.tz_name:
                self.detail = replace(self.detail, tz_name=self.tz_name)
            _set_if_changed(self, "tz_name", data.tz_name)
            # The business's own zone (or no zone at all) is no pick: an old session's
            # override is dropped — unless another was picked while this week was read.
            if view_tz and self.view_tz == view_tz and same_zone(data.tz_name, data.tenant_tz):
                self.view_tz = ""
            _set_if_changed(self, "days", data.days)
            _set_if_changed(self, "rows", data.rows)
            # m-25026241: forget the open groups of this week that no longer exist
            open_groups = prune_open_groups(
                self.open_groups,
                (g.key for day in data.days for g in day.groups if g.is_group),
                date.fromisoformat(data.monday_iso),
            )
            _set_if_changed(self, "open_groups", open_groups)
            _set_if_changed(self, "total_events", data.total_events)
            _set_if_changed(
                self, "week_filtered", connection_filter != ALL_CONNECTIONS or bool(tag_filter)
            )
            _set_if_changed(self, "unscheduled", data.unscheduled)
            _set_if_changed(self, "schedulable", data.schedulable)
            _set_if_changed(self, "connections", data.connections)
            _set_if_changed(self, "tenant_tz", data.tenant_tz)
            _set_if_changed(self, "now_hhmm", data.now_hhmm)
            _set_if_changed(self, "auto_publish", data.auto_publish)
            _set_if_changed(self, "season_notice", data.season_notice)
            _set_if_changed(self, "tags", data.tags)
            _set_if_changed(self, "campaigns", data.campaigns)
            known = {t.id for t in data.tags}
            _set_if_changed(self, "tag_filter", [t for t in self.tag_filter if t in known])
            _set_if_changed(self, "loading", False)
            # `/planner?post=<id>` (the gallery's «Elegir día y hora»): the same drawer, opened on
            # that POST once the week — and the POST list — is here. Once per id.
            wanted = self._url_post()
            if wanted and wanted != self._url_post_opened:
                self._url_post_opened = wanted
                self._open_assign(post_id=wanted, now=self._url_now())
        if not quiet:
            yield rx.call_script(_SCROLL_TO_OPENING_HOUR)
            async with self:
                address = self._sync_address()
            yield address
            if restore and (self._url_param("ficha") or self._url_param("flujo")):
                yield PlannerState.restore_address

    def _url_param(self, name: str) -> str:
        try:
            return str(self.router.url.query_parameters.get(name, "") or "")
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return ""

    def _url_post(self) -> str:
        return self._url_param("post")

    def _planner_address(self, *, ficha: str | None = None) -> str:
        from urllib.parse import parse_qsl, urlencode

        path, _, query = week_href(self.monday_iso, self.view_mode).partition("?")
        values = dict(parse_qsl(query))
        for key in (
            "revisar",
            "pieza",
            "evento",
            "fallos",
            "post",
            "cuando",
            "flujo",
            "paso",
            "objeto",
        ):
            value = self._url_param(key)
            if value:
                values[key] = value
        selected = self._url_param("ficha") if ficha is None else ficha
        if selected:
            selected = uuid_param({"ficha": selected}, "ficha")
            if selected:
                values["ficha"] = selected
        return path + ("?" + urlencode(values) if values else "")

    def _sync_address(self) -> rx.event.EventSpec:
        """Update week/view while preserving an open detail or drawer's identity."""
        from .nav_url import replace_url_script

        return rx.call_script(replace_url_script(self._planner_address()))

    @rx.event
    def enter_history(self, lease: dict) -> list[rx.event.EventSpec | rx.event.EventHandler]:
        self.flow_ready = False
        event = self.restore_address()
        events = [event] if event is not None else []
        self.history_ack = history_ack_value(lease)
        # `load` writes the week and view into the address while this is on its way
        return [*events, route_history_ready("/planner", lease, own=(URL_WEEK, URL_VIEW))]

    @rx.event
    def restore_address(self) -> rx.event.EventSpec | None:
        """POP/initial entry: only a tenant-scoped provider can resolve an event ID."""
        if self._url_param("flujo") in ("programar", "reprogramar"):
            return PlannerState.restore_flow
        if self._form_would_lose():
            # «Atrás» out of the flow: the form stays, asks, and goes back to its own entry
            # (whose `restore_flow` re-arms `flow_ready`).
            self.form_leave_open = True
            self.flow_ready = False
            return rx.call_script("window.history.forward()")
        self.form_open = False
        self.flow_ready = False
        wanted = uuid_param({"ficha": self._url_param("ficha")}, "ficha")
        if not wanted:
            self.detail_open = False
            self.detail_confirm = ""
            return None
        if self.detail_open and self.detail.event_id == wanted:
            return None
        return PlannerState.open_detail(wanted)

    @rx.var
    def form_flow_name(self) -> str:
        return "reprogramar" if self.form_mode == MODE_RESCHEDULE else "programar"

    @rx.var
    def form_flow_step(self) -> int:
        return self.form_step if self.form_mode == MODE_RESCHEDULE else self.form_step + 1

    @rx.event
    def leave_flow(self) -> None:
        """The page itself is gone: nothing left to ask."""
        self.flow_ready = False
        self.form_open = False
        self.form_leave_open = False
        self._visit_waiting = False

    @rx.event
    def restore_flow(self) -> rx.event.EventSpec | None:
        params = self.router.url.query_parameters
        moving = scalar_param(params, "flujo") == "reprogramar"
        name = "reprogramar" if moving else "programar"
        requested = flow_param(params, name, 2 if moving else 3)
        if not requested:
            self.form_open = False
            self.flow_ready = False
            return None
        target_id = uuid_param(params, "objeto")
        if moving and (not target_id or target_id != self.form_event_id):
            self.form_open = False
            self.flow_ready = False
            return PlannerState.open_reschedule(target_id) if target_id else None
        self.form_mode = MODE_RESCHEDULE if moving else MODE_ASSIGN
        target = requested if moving else requested - 1
        if not self.plan_items:
            self._form_tz = self.tz_name  # nothing has an hour yet: start in the week's zone
            target = STEP_WHEN if moving else STEP_POST
        elif target >= STEP_LAST and any(row.error for row in self.plan_rows):
            target = STEP_WHEN
        self._go_to(target)
        self.form_open = True
        self.flow_ready = True
        self._visit_waiting = False
        return None

    def _url_now(self) -> bool:
        """`/planner?post=<id>&cuando=ahora` (the «Publicar ahora» of the approved card,
        m-24842985): the drawer opens with «Ahora» already chosen."""
        try:
            value = self.router.url.query_parameters.get(URL_WHEN, "") or ""
        except Exception:  # noqa: BLE001 — no router outside a page (tests)
            return False
        return str(value) == URL_WHEN_NOW

    @rx.event
    def load_current_week(self):
        """on_load: open on the week (and view) the address names — `?semana=` and
        `?vista=`, what «‹ Tu semana» sends back (m-24842987) — or on the current week,
        always with no dialog left open.

        State outlives the route: leaving through «Ver POST» with the detail open used to
        bring the same (stale) dialog back on the next visit."""
        requested_week = parse_week_param(self._url_param(URL_WEEK))
        view = parse_view_param(self._url_param(URL_VIEW))
        # A step's history entry is still the same open form, not a new visit.
        # Browser Back invokes the page's on_load as well as restore_address.
        # Closing here used to unmount the drawer, fetch the week and reopen it,
        # replaying its entrance animation while the owner pressed Atrás.
        if (
            self.form_open
            and self._url_param("flujo") == self.form_flow_name
            and (
                self.form_mode != MODE_RESCHEDULE
                or uuid_param({"objeto": self._url_param("objeto")}, "objeto") == self.form_event_id
            )
            # With changes, the entry's week, view and POST may already be old ones.
            and (
                self._form_would_lose()
                or (
                    (not requested_week or requested_week == self.monday_iso)
                    and (not view or view == self.view_mode)
                    and (not self._url_post() or self._url_post() in self.form_selected_ids)
                )
            )
        ):
            self._visit_waiting = False
            return PlannerState.restore_flow
        # «Atrás» out of a form with changes runs this too: `restore_address` asks. A new
        # visit waits the same way, and is read once the form closes.
        if not self._url_param("flujo") and self._form_would_lose():
            self._visit_waiting = True
            return None
        self._visit_waiting = False
        self.form_leave_open = False
        # A new visit does not show the last one's error while it reads (`loading` too, so
        # the no-accounts notice does not show in between).
        if self.load_error:
            self.load_error = ""
            self.loading = True
        self.monday_iso = requested_week
        if view:
            self.view_mode = view
        self.form_open = False
        self.detail_open = False
        self.filters_open = False
        self.detail_confirm = ""
        self.delete_tag_id = ""
        return PlannerState.load

    @rx.event
    def previous_week(self):
        if self.monday_iso:
            self.monday_iso = shift_week(self.monday_iso, -1)
        return PlannerState.load

    @rx.event
    def next_week(self):
        if self.monday_iso:
            self.monday_iso = shift_week(self.monday_iso, 1)
        return PlannerState.load

    @rx.event
    def go_to_today(self):
        self.monday_iso = ""
        return PlannerState.load

    @rx.event
    def set_view_mode(self, value: str | list[str]):
        # The segmented control's on_change is typed `str | list[str]`; it sends a str.
        chosen = value[0] if isinstance(value, list) and value else value
        self.view_mode = chosen if chosen in (VIEW_CALENDAR, VIEW_LIST) else VIEW_CALENDAR
        if self.view_mode == VIEW_CALENDAR:
            return [rx.call_script(_SCROLL_TO_OPENING_HOUR), self._sync_address()]
        return self._sync_address()

    # -- timezone picker ------------------------------------------------------

    @rx.event
    def set_tz_query(self, value: str) -> None:
        self.tz_query = value

    @rx.event
    def choose_tz(self, value: str):
        # Stored as picked: `tenant_tz` may be stale here, and `_load_week` drops a pick
        # that turns out to be the business's own zone.
        self.view_tz = value
        self.tz_query = ""
        return PlannerState.load

    # -- tag filter -----------------------------------------------------------

    @rx.event
    def set_tag_query(self, value: str) -> None:
        self.tag_query = value

    @rx.event
    def toggle_tag_filter(self, tag_id: str):
        self.tag_filter = (
            [t for t in self.tag_filter if t != tag_id]
            if tag_id in self.tag_filter
            else [*self.tag_filter, tag_id]
        )
        return PlannerState.load

    @rx.event
    def clear_tag_filter(self):
        self.tag_filter = []
        self.tag_query = ""
        return PlannerState.load

    @rx.event(background=True)
    async def create_tag_from_filter(self):
        """The filter popover's "Crear etiqueta" row: create the label from the query."""
        async with self:
            name = self.tag_query
        tag = await self._create_tag(name)
        if tag is None:
            return
        async with self:
            self.tag_query = ""
        yield rx.toast.success("Etiqueta creada: " + tag.name)

    @rx.event(background=True)
    async def add_suggested_tag(self, name: str, color: str, post_id: str):
        """A suggested tag clicked on a piece of the plan: create it (with its colour)
        and put it on that piece."""
        tag = await self._create_tag(name, color)
        if tag is None:
            return
        async with self:
            item = self._item(post_id)
            if item is not None and tag.id not in item.tag_ids:
                self._update_item(post_id, tag_ids=[*item.tag_ids, tag.id])

    async def _create_tag(self, name: str, color: str = "") -> TagVM | None:
        tenant_id = await self._tenant()
        if tenant_id is None:
            return None
        try:
            tag = await asyncio.to_thread(create_tag, tenant_id, name, color)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner create_tag failed: %s", type(exc).__name__)
            async with self:
                self.form_error = planner_error_message(exc)
            return None
        async with self:
            if all(t.id != tag.id for t in self.tags):
                self.tags = sorted([*self.tags, tag], key=lambda t: t.name.lower())
        return tag

    # -- the POST's own review from the dialog ------------------------------------

    @rx.event(background=True)
    async def approve_post_from_detail(self):
        """m-24842984: «Aprobar» on the panel of a publication in review — the gallery's
        approval (creative FSM `generated → approved`), nothing more. It publishes
        nothing (N13): the event keeps the day and hour the owner chose and the calendar
        worker takes it only then. The panel is read again in place (no skeleton, no
        page reload), so its state turns to approved and its line says when it goes out."""
        async with self:
            if self.review_busy:
                return
            event_id = self.detail.event_id
            view_tz = self.view_tz
            # m-25384385: the picture the panel shows now, never one re-read at approval
            seen = self.detail.images_seen
            self.review_busy = True
            self.review_error = ""
        tenant_id, login = await self._tenant_login()
        if tenant_id is None or not event_id:
            async with self:
                self.review_busy = False
            return
        try:
            with acting_session(login):
                await asyncio.to_thread(approve_post, tenant_id, event_id, seen)
        except ApprovalUnseen as exc:
            try:
                current = await asyncio.to_thread(event_detail, tenant_id, event_id, view_tz)
            except Exception as read_exc:  # noqa: BLE001 — nothing was approved either way
                logger.warning("planner detail reread failed: %s", type(read_exc).__name__)
                current = None
            message = exc.detail
            # only a text edit leaves a cancelled date on the calendar; while it is still
            # being made (`HELD_TEXT`) the date may yet come back
            if (
                current is not None
                and current.status_label == CANCELLED_LABEL[0]
                and message != HELD_TEXT
            ):
                message = DATE_CANCELLED_BY_TEXT_EDIT
            async with self:
                self.review_busy = False
                if self.detail.event_id == event_id:
                    if current is not None:
                        self.detail = current
                    self.review_error = message
            # no floating notice: the reason stays in the panel, brought into sight
            for event in _show_action_error(REVIEW_ERROR_ID):
                yield event
            return
        except NotAMember as exc:
            async with self:
                self.review_busy = False
                on_panel = self.detail_open and self.detail.event_id == event_id
                if on_panel:
                    self.review_error = exc.message
            # said once: on the panel while it still shows this publication, else floating
            if on_panel:
                for event in _show_action_error(REVIEW_ERROR_ID):
                    yield event
            else:
                yield rx.toast.error(exc.message)
            return
        except Exception as exc:
            if not isinstance(exc, (PlannerError, CreativeInvalidTransition)):
                logger.error("planner approve_post failed: %s", type(exc).__name__)
            async with self:
                self.review_busy = False
                if isinstance(exc, (NoPassingVariant, PriceBlocked)):
                    self.review_error = (
                        REVIEW_EDIT_NOTE if isinstance(exc, NoPassingVariant) else exc.detail
                    )
            yield rx.toast.error(approve_error_message(exc))
            return
        try:
            detail = await asyncio.to_thread(event_detail, tenant_id, event_id, view_tz)
        except Exception as exc:  # noqa: BLE001 — the approval stands; `load` re-reads
            logger.warning("planner detail after approve failed: %s", type(exc).__name__)
            detail = None
        async with self:
            self.review_busy = False
            if detail is not None and self.detail.event_id == event_id:
                self.detail = detail
            auto_publish = self.auto_publish
        yield rx.toast.success(
            approved_toast(detail, auto_publish) if detail is not None else APPROVED_CHECK_TOAST
        )
        yield PlannerState.load

    @rx.event(background=True)
    async def reject_post_from_detail(self):
        """Reject the event's POST (creative FSM `generated → rejected`). The event stays
        scheduled; the worker will not publish a rejected POST."""
        async with self:
            if self.review_busy:
                return
            event_id = self.detail.event_id
            self.review_busy = True
        tenant_id = await self._tenant()
        if tenant_id is None or not event_id:
            async with self:
                self.review_busy = False
            return
        try:
            seconds = await asyncio.to_thread(reject_post, tenant_id, event_id)
        except Exception as exc:
            if not isinstance(exc, (PlannerError, CreativeInvalidTransition)):
                logger.error("planner reject_post failed: %s", type(exc).__name__)
            async with self:
                self.review_busy = False
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.review_busy = False
        yield rx.toast.success(rejected_text(seconds), **seconds_notice(seconds))
        yield PlannerState.load
        yield PlannerState.open_detail(event_id)

    @rx.event
    def ask_remove_rejected(self) -> None:
        self.detail_confirm = CONFIRM_REMOVE

    @rx.event(background=True)
    async def confirm_remove_rejected(self):
        async with self:
            event_id = self.detail.event_id
            self.detail_confirm = ""
        tenant_id = await self._tenant()
        if tenant_id is None or not event_id:
            return
        try:
            removed = await asyncio.to_thread(remove_rejected_post, tenant_id, event_id)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner remove_rejected failed: %s", type(exc).__name__)
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.detail_open = False
        yield rx.toast.success(
            "Publicación quitada de tu semana"
            + (f" ({removed} publicaciones)" if removed > 1 else "")
        )
        yield PlannerState.load

    # -- delete a tag ------------------------------------------------------------

    @rx.event
    def ask_delete_tag(self, tag_id: str, name: str) -> None:
        """The trash icon on a filter row: that row turns into «¿Eliminar?» in place."""
        self.delete_tag_id = tag_id
        self.delete_tag_name = name

    @rx.event
    def cancel_delete_tag(self) -> None:
        self.delete_tag_id = ""
        self.delete_tag_name = ""

    @rx.event(background=True)
    async def confirm_delete_tag(self):
        async with self:
            tag_id, name = self.delete_tag_id, self.delete_tag_name
        tenant_id = await self._tenant()
        if tenant_id is None or not tag_id:
            return
        try:
            await asyncio.to_thread(delete_tag, tenant_id, tag_id)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner delete_tag failed: %s", type(exc).__name__)
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.tags = [t for t in self.tags if t.id != tag_id]
            self.tag_filter = [t for t in self.tag_filter if t != tag_id]
            self.plan_items = [
                replace(item, tag_ids=[t for t in item.tag_ids if t != tag_id])
                for item in self.plan_items
            ]
            self.delete_tag_id = ""
        yield rx.toast.success("Etiqueta eliminada: " + name)
        yield PlannerState.load

    # -- tags in the detail dialog (saved right away) -------------------------

    @rx.event(background=True)
    async def remove_detail_tag(self, tag_id: str):
        async with self:
            event_id = self.detail.event_id
            tag_ids = tuple(t for t in self.detail.tag_ids if t != tag_id)
        async for update in self._save_detail_tags(event_id, tag_ids):
            yield update
        async with self:
            removed = self.detail.event_id == event_id and tag_id not in self.detail.tag_ids
        if removed:  # its ✕ is gone with it
            yield rx.call_script(panel_focus_script(".q-tag-add"))

    @rx.event(background=True)
    async def add_detail_tag(self, tag_id: str):
        async with self:
            event_id = self.detail.event_id
            tag_ids = (*self.detail.tag_ids, tag_id)
        async for update in self._save_detail_tags(event_id, tag_ids):
            yield update

    async def _save_detail_tags(self, event_id: str, tag_ids: tuple[str, ...]):
        async with self:
            view_tz = self.view_tz
        tenant_id = await self._tenant()
        if tenant_id is None or not event_id:
            return
        try:
            await asyncio.to_thread(set_event_tags, tenant_id, event_id, tag_ids)
            detail = await asyncio.to_thread(event_detail, tenant_id, event_id, view_tz)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner set_event_tags failed: %s", type(exc).__name__)
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.detail = detail
        yield PlannerState.load

    # -- goals of a planned publication (saved right away) -----------------------------

    @rx.event(background=True)
    async def toggle_detail_goal(self, key: str):
        """A goal on or off for the open event (0042) — the same goals as «Programar
        publicación», editable afterwards for the later analysis."""
        if key not in PLAN_GOAL_KEYS:
            return
        async with self:
            event_id = self.detail.event_id
            current = list(self.detail.goal_keys)
            view_tz = self.view_tz
        goals = tuple(g for g in current if g != key) if key in current else (*current, key)
        tenant_id = await self._tenant()
        if tenant_id is None or not event_id:
            return
        try:
            await asyncio.to_thread(set_event_goals, tenant_id, event_id, goals)
            detail = await asyncio.to_thread(event_detail, tenant_id, event_id, view_tz)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner set_event_goals failed: %s", type(exc).__name__)
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.detail = detail

    # -- tags in the form -----------------------------------------------------

    @rx.event
    def set_form_tag_query(self, value: str) -> None:
        self.form_tag_query = value

    @rx.event(background=True)
    async def create_tag_in_form(self):
        async with self:
            name = self.form_tag_query
        tag = await self._create_tag(name)
        if tag is None:
            return
        async with self:
            self.form_tag_query = ""

    @rx.event
    def toggle_unscheduled(self, was_open: bool) -> None:
        """The toolbar's «Por programar»: the button knows whether the panel is open at
        its width (the automatic default differs between a phone and a wide screen), and
        the owner's choice then holds for every width."""
        self.unscheduled_pref = UNSCHEDULED_CLOSED if was_open else UNSCHEDULED_OPEN

    @rx.event
    def close_unscheduled(self) -> None:
        self.unscheduled_pref = UNSCHEDULED_CLOSED

    @rx.event
    def open_assign_waiting(self) -> None:
        """«Programar mis {n} publicaciones»: the drawer with every waiting approved
        publication already picked, straight to its date and time."""
        self._open_assign()
        added = [self._add_post(post.post_id) for post in self.unscheduled if post.schedulable]
        if any(added):
            self._go_to(STEP_WHEN)
        self._mark_form_start()

    @rx.event
    def open_filters(self) -> None:
        self.filters_open = True

    @rx.event
    def set_filters_open(self, value: bool) -> None:
        self.filters_open = bool(value)
        if not value:
            self.tz_query = ""
            self.delete_tag_id = ""

    @rx.event
    def set_connection_filter(self, value: str):
        self.connection_filter = value or ALL_CONNECTIONS
        return PlannerState.load

    @rx.event
    def clear_week_filters(self):
        """«Quitar filtros»: account and tags together, with one reload — two would race,
        and the older one could land last with the tags still on."""
        self.connection_filter = ALL_CONNECTIONS
        self.tag_filter = []
        self.tag_query = ""
        return PlannerState.load

    # -- assign / reschedule --------------------------------------------------

    def _reset_form(self) -> None:
        self.form_error = ""
        self.saving = False
        self.form_event_id = ""
        self._form_tz = self.tz_name
        self.plan_items = []
        self.form_goals = []
        self.form_leave_open = False
        self._form_start = ([], [])
        self._visit_waiting = False
        self.form_tag_query = ""
        self.form_kind_filter = "all"
        self.form_default_date = ""
        self.form_default_time = "09:00"
        self.form_step = STEP_POST
        self.form_reached = STEP_POST
        self.more_open = []
        self.more_auto = []
        self.legend_open = False
        self.own_upload_view = False
        self.own_upload_error = ""
        self.own_upload_saving = False  # never a stale lock from an earlier visit
        self.story_ad_post = ""  # never a notice left open from an earlier visit
        self.story_ad_busy = False  # a restart mid-check never leaves the button disabled

    def _first_account(self) -> list[str]:
        """The first compatible account is preselected: one account is the common case."""
        first = next((c.id for c in self.connections if c.compatible), "")
        return [first] if first else []

    def _new_item(self, post: PostOptionVM) -> PlanItem:
        """A piece just picked: the drawer's default day and time, the first account,
        — for a template package (MP-11) — its next output without a live event, and
        the destination it publishes as today (QUA-118 v2), changeable in the step."""
        return PlanItem(
            post_id=post.post_id,
            date=self.form_default_date,
            time=self.form_default_time,
            connection_ids=self._first_account(),
            output_port=post.next_port,
            destination=_starting_destination(post, post.next_port),
        )

    def _add_post(self, post_id: str) -> bool:
        post = self._post_for(post_id)
        if post is None or not post.schedulable or post_id in self.form_selected_ids:
            return False
        self.plan_items = [*self.plan_items, self._new_item(post)]
        self._sync_more_open()
        return True

    def _update_item(self, post_id: str, **changes) -> None:
        self.plan_items = [
            replace(item, **changes) if item.post_id == post_id else item
            for item in self.plan_items
        ]
        self._sync_more_open()

    def _sync_more_open(self) -> None:
        """m-24842985: open «Más opciones» on its own when what a piece is missing sits
        in there — once, when that becomes true; closing it afterwards stays closed."""
        needing = [row.post_id for row in self.plan_rows if row.needs_more]
        fresh = [p for p in needing if p not in self.more_auto]
        if fresh:
            self.more_open = [*self.more_open, *(p for p in fresh if p not in self.more_open)]
        self.more_auto = needing

    def _item(self, post_id: str) -> PlanItem | None:
        return next((item for item in self.plan_items if item.post_id == post_id), None)

    def _open_assign(
        self, post_id: str = "", day_iso: str = "", hour: int | None = None, now: bool = False
    ) -> None:
        """Open «Programar publicación», optionally with a POST (the card's «Elegir día y
        hora», a drag) and/or a day and hour (a calendar cell) already chosen — or, with
        `now`, that POST on «Ahora» (m-24842985)."""
        self._reset_form()
        self.form_mode = MODE_ASSIGN
        default_day = self.today_iso if self._week_contains_today() else self.monday_iso
        self.form_default_date = day_iso or default_day
        if hour is not None:
            self.form_default_time = f"{int(hour):02d}:00"
        elif self.form_default_date == self.today_iso and self.now_hhmm:
            # Today: the next full hour, never a time already gone (09:00 at 21:00 was a
            # refusal waiting at the last step).
            self.form_default_time = f"{min(split_time(self.now_hhmm)[0] + 1, 23):02d}:00"
        self.form_open = True
        self.flow_ready = True
        # A POST already chosen skips straight to its programming.
        if post_id and self._add_post(post_id):
            if now:
                self._update_item(post_id, now=True)
            self._go_to(STEP_WHEN)
        self._mark_form_start()

    def _mark_form_start(self) -> None:
        """What the form holds as it opens: only a change from this is worth asking about."""
        self._form_start = (copy.deepcopy(self.plan_items), copy.deepcopy(self.form_goals))

    def _form_would_lose(self) -> bool:
        """The open form holds changes that closing it would drop (never while saving)."""
        now = (self.plan_items, self.form_goals)
        # a new plan with nothing picked and no goal has nothing to drop
        empty = self.form_mode == MODE_ASSIGN and not self.plan_items and not self.form_goals
        return self.form_open and not self.saving and not empty and now != self._form_start

    @rx.event
    def open_assign_for_post(self, post_id: str) -> None:
        self._open_assign(post_id=post_id)

    @rx.event
    def toggle_group(self, key: str) -> None:
        """Unfold or fold one batch group (m-25026241, m-25026486). Reset with the rest of this
        state on logout and on a business switch (`auth_state.business_state_classes`)."""
        if key in self.open_groups:
            self.open_groups = [k for k in self.open_groups if k != key]
        else:
            self.open_groups = [*self.open_groups, key][-OPEN_GROUPS_MAX:]

    @rx.event
    def schedule_again(self, post_id: str) -> rx.event.EventSpec | None:
        """«Volver a programar» (m-25019224): a publication that already went out, back
        into the assistant with that piece chosen — the same flow as «Elegir día y hora». Closes
        the event's panel first when it is open."""
        was_open = self.detail_open
        self.detail_open = False
        self.detail_confirm = ""
        self._open_assign(post_id=post_id)
        if was_open:
            return rx.call_script(back_url_script(self._planner_address(ficha="")))
        return None

    @rx.event
    def open_assign_for_day(self, day_iso: str) -> None:
        self._open_assign(day_iso=day_iso)

    @rx.event
    def open_assign_for_slot(self, day_iso: str, hour: int) -> None:
        """A click on an empty calendar cell: that day, that hour. A past day does
        nothing — there is nothing to plan there."""
        if self.today_iso and day_iso < self.today_iso:
            return
        self._open_assign(day_iso=day_iso, hour=int(hour))

    @rx.event
    def open_assign_blank(self) -> None:
        self._open_assign()

    # -- drag & drop from «Sin programar» to a day × hour cell --------------------

    @rx.var
    def dragging(self) -> bool:
        return self.drag_post_id != ""

    @rx.event
    def start_drag(self, post_id: str) -> None:
        self.drag_post_id = post_id

    @rx.event
    def end_drag(self) -> None:
        self.drag_post_id = ""

    @rx.event
    def drop_on_slot(self, day_iso: str, hour: int) -> None:
        """A card dropped on a cell: the drawer opens prefilled with that POST, day and
        hour — exactly what a click on the cell does, with the POST already chosen.
        Nothing is created here; only «Programar» creates. A past day takes nothing."""
        post_id, self.drag_post_id = self.drag_post_id, ""
        if not post_id or (self.today_iso and day_iso < self.today_iso):
            return
        self._open_assign(post_id=post_id, day_iso=day_iso, hour=int(hour))

    @rx.event
    def close_form(self) -> rx.event.EventSpec | list[rx.event.EventSpec | rx.event.EventHandler]:
        self.form_open = False
        self.form_leave_open = False
        self.legend_open = False
        self.form_error = ""
        self.story_ad_post = ""
        self.flow_ready = False
        close = rx.call_script(close_flow_script(self.form_flow_name))
        if not self._visit_waiting:
            return close
        self._visit_waiting = False
        return [close, PlannerState.load_current_week]

    @rx.event
    def set_form_open(
        self, value: bool
    ) -> rx.event.EventSpec | list[rx.event.EventSpec | rx.event.EventHandler] | None:
        if not value:
            if self._form_would_lose():
                self.form_leave_open = True
                return None
            return self.close_form()
        self.form_open = True
        self.flow_ready = True
        return None

    @rx.event
    def set_form_leave_open(self, value: bool) -> rx.event.EventSpec | None:
        """«Seguir aquí» (or Esc). Also fires after the confirm, with the form closed."""
        self.form_leave_open = bool(value)
        if value or not self.form_open:
            return None
        self.flow_ready = True
        return rx.call_script(panel_focus_script(".q-drawer-head h2"))

    @rx.event
    def confirm_leave_form(
        self,
    ) -> rx.event.EventSpec | list[rx.event.EventSpec | rx.event.EventHandler]:
        return self.close_form()

    # «Subir foto o video» (m-25026384)

    @rx.var
    def own_upload_text(self) -> str:
        """«Subiendo tu archivo… 45 %», then «Preparando tu archivo…»."""
        return own_upload_progress_text(self.own_upload_percent)

    @rx.event
    def toggle_legend(self) -> None:
        self.legend_open = not self.legend_open

    @rx.event
    def open_own_upload(self) -> rx.event.EventSpec:
        """The «+» card: step 1's body becomes «Sube tu foto o video» (same panel); the
        focus goes to that title."""
        self.own_upload_view = True
        self.own_upload_error = ""
        # a flag a killed save left behind (a restart while the state lives on) must not
        # outlive the visit; a save still running finishes under its id guard
        self.own_upload_saving = False
        return _focus_by_id(VIEW_TITLE_ID)

    @rx.event
    def close_own_upload(self) -> rx.event.EventSpec | None:
        """«Volver a elegir»: the grid again, the focus back on the «+» card. A stored
        file is kept. Not while «Guardar y continuar» runs (the button is disabled)."""
        if self.own_upload_saving:
            return None
        self.own_upload_view = False
        self.own_upload_error = ""
        return _focus_by_id(ADD_TILE_ID)

    @rx.event
    def set_own_upload_caption(self, value: str) -> None:
        if self.own_upload_saving:
            return  # the field is disabled while saving: the saved text is what was sent
        self.own_upload_caption = str(value or "")[:_CAPTION_MAX]

    @rx.event
    def begin_own_upload(self) -> None:
        """A file was picked: the zone says «Subiendo…» until `handle_own_upload` ends."""
        if self.own_upload_saving:
            return  # the zone is disabled while saving; `handle_own_upload` refuses it
        self.own_upload_error = ""
        self.own_upload_busy = True
        self.own_upload_percent = 0

    @rx.event
    def own_upload_progress(self, progress: dict[str, Any]) -> None:
        """The browser's own count of bytes sent; only while a file is going up."""
        if not self.own_upload_busy:
            return
        try:
            fraction = float(progress.get("progress", 0) or 0)
        except (TypeError, ValueError, AttributeError):
            return
        percent = min(100, max(0, int(fraction * 100)))
        if percent > self.own_upload_percent:
            self.own_upload_percent = percent

    @rx.event
    def own_upload_rejected(self, rejected: list[dict[str, Any]]) -> None:
        """What the picker refused before sending: the owner's sentence, nothing sent."""
        self.own_upload_busy = False
        self.own_upload_percent = 0
        self.own_upload_error = own_upload_rejection_text(rejected)

    @rx.event
    async def handle_own_upload(self, files: list[rx.UploadFile]) -> None:
        """The picked file to R2 (`t/{tenant}/uploads/planner/…`). A photo is checked and
        converted to a JPEG of at most 8 MB (Meta's rule) through the serialized
        normaliser; a video is streamed from the upload's spooled file, never read into
        memory, after its optional still (size, length, JPEG poster — m-25026481,
        `upload_video_still`). Every refusal is decided BEFORE any storage call. Foreground: Reflex
        refuses uploads in background handlers."""
        try:
            await self._store_own_upload(files)
        finally:
            self.own_upload_busy = False
            self.own_upload_percent = 0

    async def _store_own_upload(self, files: list[rx.UploadFile]) -> None:
        if self.own_upload_saving:
            # the zone is disabled while «Guardar y continuar» runs; a file sent anyway
            # never replaces the one being saved
            self.own_upload_error = SAVING_WAIT_TEXT
            return
        if not files:
            # the picker refused the only file: react-dropzone still calls `on_drop` with
            # nothing, and `own_upload_rejected` (same drop) says why — this upload, which
            # may arrive after it, must not replace that sentence (m-25026481, E2E race)
            if not self.own_upload_error:
                self.own_upload_error = NO_FILE_TEXT
            return
        if len(files) != 1:
            self.own_upload_error = TOO_MANY_TEXT
            return
        upload = files[0]
        # the client's name reduced to a safe basename: it names the key's last segment
        name = safe_upload_name(upload.name or "archivo")
        kind = media_kind(name)
        if not kind:
            self.own_upload_error = WRONG_TYPE_TEXT
            return
        size = _spooled_size(upload)
        problem = size_problem(kind, size)
        if problem:
            self.own_upload_error = problem
            return
        if kind != IMAGE and not looks_like_video(_spooled_head(upload)):
            # the name says MP4/MOV; its first bytes must too (a photo is opened anyway)
            self.own_upload_error = WRONG_TYPE_TEXT
            return
        tenant_id = await self._tenant()
        if tenant_id is None:
            self.own_upload_error = _NO_TENANT
            return
        width = height = 0
        duration = 0.0
        poster_key = ""
        # m-25026481: a video's still (size, length, poster) is read BEFORE anything is
        # stored, so the slow, queued part — waiting for the heavy-media slot, copying,
        # ffmpeg — leaves nothing in R2 if the owner leaves meanwhile; the two storage
        # calls then run back to back. Optional: any failure leaves it unknown.
        still = await self._video_still(upload, name) if kind != IMAGE else None
        try:
            if kind == IMAGE:
                upload.file.seek(0)
                photo = await normalize_photo_when_free(
                    upload.file, name, jpeg_max_bytes=IMAGE_MAX_BYTES
                )
                name, content_type = photo.name, photo.content_type
                width, height, size = photo.width, photo.height, len(photo.data)
                key = await save_upload_bytes(
                    tenant_id, photo.data, name, folder=_OWN_UPLOAD_FOLDER
                )
            else:
                content_type = VIDEO_CONTENT_TYPES[_suffix(name)]
                key = await save_upload(tenant_id, upload, name, folder=_OWN_UPLOAD_FOLDER)
                if still is not None:
                    width = still.facts.width or 0
                    height = still.facts.height or 0
                    duration = still.facts.duration_seconds or 0.0
                    poster_key = await self._save_poster(tenant_id, still.poster_jpeg, name)
        except PhotoUnreadable:
            self.own_upload_error = PHOTO_UNREADABLE_TEXT
            return
        except PhotoTooBig:
            self.own_upload_error = PHOTO_TOO_BIG_TEXT
            return
        except PhotoBusy:
            self.own_upload_error = PHOTO_BUSY_TEXT
            return
        except UploadNotKept as exc:
            self.own_upload_error = refusal_text(exc, name)
            return
        except Exception as exc:  # noqa: BLE001 — the owner retries; never a trace
            logger.error("planner own upload failed: %s", type(exc).__name__)
            self.own_upload_error = UPLOAD_FAILED_TEXT
            return
        self.own_upload_key = key
        self.own_upload_media = kind
        self.own_upload_name = name
        self.own_upload_error = ""
        self.own_upload_not_listed = False
        self._own_upload_id = str(uuid4())  # a new file is a new piece
        self._own_upload_content_type = content_type
        self._own_upload_width = width
        self._own_upload_height = height
        self._own_upload_size = size
        self._own_upload_duration = duration
        self.own_upload_poster_key = poster_key
        self.own_upload_photo_story = kind == IMAGE and photo_saved_as_story(width, height)
        if kind == IMAGE:  # a 9:16 photo becomes a historia by itself (`shape_for`)
            story, can, reason = False, False, ""
        else:
            story, can, reason = video_story_choice(width, height, duration)
        self.own_upload_story = story
        self.own_upload_story_can = can
        self.own_upload_story_reason = reason

    @rx.event
    def set_own_upload_story(self, value: bool) -> None:
        """Step 1's «Es una historia» for the stored video (never while saving)."""
        if self.own_upload_saving or not self.own_upload_story_can:
            return
        self.own_upload_story = bool(value)

    @staticmethod
    async def _video_still(upload: Any, name: str) -> VideoStill | None:
        """The picked video's still, or None — never raises (gate busy, ffmpeg missing or
        failing, anything else): the video is kept without it."""
        try:
            return await video_still_when_free(upload.file, _suffix(name))
        except Exception as exc:  # noqa: BLE001 — optional: the upload goes on without it
            logger.warning("planner video still failed: %s", type(exc).__name__)
            return None

    @staticmethod
    async def _save_poster(tenant_id: UUID, jpeg: bytes | None, video_name: str) -> str:
        """The poster to `t/{tenant}/uploads/planner/…`, named after the video; "" when
        there is none or it could not be kept (the piece is created without it)."""
        if not jpeg:
            return ""
        stem = video_name.rsplit(".", 1)[0] or "video"
        try:
            return await save_upload_bytes(
                tenant_id, jpeg, f"{stem}.jpg", folder=_OWN_UPLOAD_FOLDER
            )
        except Exception as exc:  # noqa: BLE001 — optional: the video is stored already
            logger.warning("planner video poster not kept: %s", type(exc).__name__)
            return ""

    def _stash_planner_upload(self) -> None:
        """Keep a pending planner upload aside (nothing when there is none)."""
        pending = self.own_upload_key != "" or self.own_upload_view
        self._planner_upload_stash = (
            {name: getattr(self, name) for name in _OWN_UPLOAD_FIELDS} if pending else {}
        )

    def _restore_planner_upload(self) -> None:
        """The dialog is done: the planner's pending upload is back exactly as it was."""
        stash, self._planner_upload_stash = self._planner_upload_stash, {}
        for name, value in stash.items():
            setattr(self, name, value)

    def _clear_own_upload(self) -> None:
        self.own_upload_view = False
        self.own_upload_key = ""
        self.own_upload_media = ""
        self.own_upload_name = ""
        self.own_upload_caption = ""
        self.own_upload_error = ""
        self.own_upload_not_listed = False
        self._own_upload_id = ""
        self._own_upload_content_type = ""
        self._own_upload_width = 0
        self._own_upload_height = 0
        self._own_upload_size = 0
        self._own_upload_duration = 0.0
        self.own_upload_poster_key = ""
        self.own_upload_story = False
        self.own_upload_story_can = False
        self.own_upload_story_reason = ""
        self.own_upload_photo_story = False

    def _own_upload_request(self) -> OwnUpload:
        return OwnUpload(
            upload_id=UUID(self._own_upload_id),
            object_key=self.own_upload_key,
            media_type=self.own_upload_media,
            content_type=self._own_upload_content_type,
            caption=self.own_upload_caption.strip(),
            width=self._own_upload_width or None,
            height=self._own_upload_height or None,
            size_bytes=self._own_upload_size or None,
            duration_seconds=self._own_upload_duration or None,
            poster_object_key=self.own_upload_poster_key or None,
        )

    # «Subir historia» in «Aprobados» (m-25040496, founder 2026-11-17) ---------------

    @rx.var
    def own_upload_foot_note(self) -> str:
        """What the upload's foot says: why «Guardar y continuar» is off
        (`own_upload_blocked`), or that the file is ready and may still get its text."""
        if self.own_upload_busy:
            return UPLOAD_BUSY_REASON
        if not self.own_upload_key:
            return UPLOAD_MISSING_REASON
        if (
            self.own_upload_saving  # the text cannot be written any more
            or self.own_upload_caption.strip()
            or self.own_upload_not_listed
        ):
            return ""
        return UPLOAD_READY_NOTE

    @rx.var
    def own_upload_blocked(self) -> bool:
        return self.own_upload_busy or not self.own_upload_key

    @rx.var
    def story_upload_too_long(self) -> bool:
        """A video known to last over 60 s: it cannot be a historia (said before saving)."""
        return self.own_upload_media == VIDEO and self.own_upload_story_reason != ""

    @rx.event
    def open_story_upload(self) -> None:
        """The entry: a fresh upload in the dialog (one decision: the file)."""
        if self.own_upload_saving or self.story_upload_open:
            return
        # the planner's own pending file (same fields) is kept aside, never lost
        self._stash_planner_upload()
        self._clear_own_upload()
        self.story_upload_open = True

    @rx.event
    def set_story_upload_open(self, value: bool) -> None:
        """Closing the dialog drops the stored file's form (never while saving)."""
        if value:
            self.story_upload_open = True
            return
        self._close_story_upload()

    def _close_story_upload(self) -> None:
        """The dialog's ONE close path (idempotent): its file's form is dropped and the
        planner's pending upload put back exactly once. Never while a save is in flight
        — that save closes the dialog and restores the stash itself when it ends."""
        if not self.story_upload_open or self.own_upload_saving:
            return
        self.story_upload_open = False
        self._clear_own_upload()
        self._restore_planner_upload()

    @rx.event
    def leave_story_upload(self) -> None:
        """On_load of «Aprobados» and of «Tu semana»: a dialog left open by leaving the
        page (back, a menu link) is closed, so the drawer never shows — or saves as a
        planner piece — the dialog's file, and coming back never reopens it."""
        self._close_story_upload()

    @rx.event(background=True)
    async def save_story_upload(self):
        """«Guardar historia»: the stored file becomes an approved own piece (the
        planner's `record_upload_piece`, idempotent on the file's id), marked a historia
        when THIS save created it and it is not one already; then the dialog closes and
        «Aprobados» reads again on «Historias». Nothing is scheduled. A refusal keeps the
        file and says why; a failed mark keeps the piece and says where to finish."""
        async with self:
            if self.own_upload_saving or self.own_upload_busy:
                return
            if not self.own_upload_key or not self._own_upload_id:
                self.own_upload_error = NO_FILE_TEXT
                return
            if self.story_upload_too_long:
                self.own_upload_error = self.own_upload_story_reason
                return
            self.own_upload_saving = True
            self.own_upload_error = ""
            request = self._own_upload_request()
        try:
            tenant_id = await self._tenant()
            if tenant_id is None:
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = _NO_TENANT
                return
            try:
                piece = await asyncio.to_thread(record_upload_piece, tenant_id, request)
            except OwnUploadRefused as exc:
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = exc.text
                return
            except PlannerError as exc:
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = planner_error_message(exc)
                return
            except Exception as exc:  # noqa: BLE001 — the same id retries onto the same piece
                logger.error("story upload piece failed: %s", type(exc).__name__)
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = SAVE_FAILED_TEXT
                return
            # The owner chose «historia» by choosing this entry: whatever piece the file
            # landed on (a retry finds the same one) is marked unless it already is one;
            # `marked` is what it IS now, never assumed.
            marked = str(piece.category) == STORY_CATEGORY or await _mark_story(
                tenant_id, piece.draft_id
            )
            async with self:
                self.own_upload_saving = False
                self.story_upload_open = False
                self._clear_own_upload()
                self._restore_planner_upload()
            yield GalleryState.show_saved_story(marked)
        except Exception as exc:  # noqa: BLE001 — the file and its id stay for a retry
            logger.error("story upload save broke: %s", type(exc).__name__)
            async with self:
                self.own_upload_saving = False
                self.own_upload_error = SAVE_FAILED_TEXT
        except BaseException:  # cancelled: never leave the dialog locked
            try:
                async with self:
                    self.own_upload_saving = False
            except BaseException:  # noqa: BLE001
                pass
            raise

    @rx.event(background=True)
    async def save_own_upload(self):
        """«Guardar y continuar» (and «Mostrarla otra vez»): the stored file becomes an
        approved piece (idempotent on the file's own id: a second call finds the same
        piece), the candidates are read again — the 30 s refresh skips while the panel
        is open — and the piece is selected on «Cuándo sale», exactly like «Elegir día y
        hora», with the focus on that step's title. A refusal keeps the file and says
        what to do. The zone, the text and the buttons are disabled meanwhile."""
        async with self:
            if self.own_upload_saving or self.own_upload_busy:
                return  # a double tap, or the file is still going up
            if not self.own_upload_key or not self._own_upload_id:
                self.own_upload_error = NO_FILE_TEXT
                return
            self.own_upload_saving = True
            self.own_upload_error = ""
            self.own_upload_not_listed = False
            request = self._own_upload_request()
            # m-25040496: decided on screen now; marked right after the piece exists
            as_story = (
                self.own_upload_media == VIDEO
                and self.own_upload_story
                and self.own_upload_story_can
            )
            week = (self.monday_iso, self.connection_filter, self.view_tz, tuple(self.tag_filter))
        # m-25026384 re-review: every exit clears the flag, even one nobody planned —
        # a stuck flag would lock the whole view (zone, text, both buttons).
        try:
            tenant_id = await self._tenant()
            if tenant_id is None:
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = _NO_TENANT
                return
            try:
                piece = await asyncio.to_thread(record_upload_piece, tenant_id, request)
            except OwnUploadRefused as exc:
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = exc.text
                return
            except PlannerError as exc:
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = planner_error_message(exc)
                return
            except Exception as exc:  # noqa: BLE001 — the same id retries onto the same piece
                logger.error("planner own upload piece failed: %s", type(exc).__name__)
                async with self:
                    self.own_upload_saving = False
                    self.own_upload_error = SAVE_FAILED_TEXT
                return
            post_id = str(piece.draft_id)
            # m-25040496: the mark goes BEFORE the week is read (step 2 then proposes
            # «Historia») and before step 2 can create an event (which would block it).
            # A mark that fails never costs the upload: the piece exists, the owner is
            # told where to finish, and the flow goes on.
            # Only a piece THIS save created: «Mostrarla otra vez» (same upload id, same
            # piece) never marks again one the owner may have unmarked or scheduled since.
            story_failed = (
                as_story and piece.created and not await _mark_story(tenant_id, piece.draft_id)
            )
            try:
                data = await asyncio.to_thread(load_week, tenant_id, *week)
            except Exception as exc:  # noqa: BLE001 — said below: the piece exists anyway
                logger.warning("planner reload after upload failed: %s", type(exc).__name__)
                data = None
            if story_failed:  # said even when another file replaced this one meanwhile
                yield rx.toast.warning(STORY_MARK_LATER_TEXT)
            async with self:
                self.own_upload_saving = False
                if data is not None:
                    self.schedulable = data.schedulable
                    self.unscheduled = data.unscheduled
                if self._own_upload_id != str(request.upload_id):
                    # another file replaced this one meanwhile (a browser that sent it
                    # despite the disabled zone): that file stays on screen; the saved piece
                    # is simply listed in the grid
                    return
                advanced = post_id in self.form_selected_ids or self._add_post(post_id)
                if advanced:
                    self._clear_own_upload()
                    self._go_to(STEP_WHEN)
                else:
                    self.own_upload_not_listed = True
            if advanced:
                yield rx.call_script(step_settle_script("drawer"))
        except Exception as exc:  # noqa: BLE001 — the file and its id stay for a retry
            logger.error("planner own upload save broke: %s", type(exc).__name__)
            async with self:
                self.own_upload_saving = False
                self.own_upload_error = SAVE_FAILED_TEXT
        except BaseException:  # cancelled: still never leave the view locked
            try:
                async with self:
                    self.own_upload_saving = False
            except BaseException:  # noqa: BLE001 — the visit's own reset covers the rest
                pass
            raise

    # «Contenido»

    @rx.event
    def toggle_plan_post(self, post_id: str) -> None:
        """A tile clicked: in the plan or out of it. Only a ready POST (D1) gets in; a
        reschedule's piece is fixed."""
        if self.form_mode == MODE_RESCHEDULE:
            return
        if post_id in self.form_selected_ids:
            self.plan_items = [i for i in self.plan_items if i.post_id != post_id]
        else:
            self._add_post(post_id)

    @rx.event
    def set_form_kind_filter(self, value: str | list[str]) -> None:
        chosen = value[0] if isinstance(value, list) and value else value
        self.form_kind_filter = chosen if isinstance(chosen, str) and chosen else "all"

    # «Programación» — every handler names the piece by its POST id

    @rx.event
    def set_item_now(self, post_id: str, value: bool) -> None:
        """m-24842985: «Ahora» or «Elegir día y hora». «Ahora» plans nothing yet: the
        instant is taken when «Programar» is tapped (`submit_form`)."""
        self._update_item(post_id, now=bool(value))

    @rx.event
    def set_item_more(self, post_id: str, value: str | list[str]) -> None:
        """«Más opciones» of a piece opened («more») or closed («»)."""
        chosen = value[0] if isinstance(value, list) and value else value
        others = [p for p in self.more_open if p != post_id]
        self.more_open = [*others, post_id] if chosen else others

    @rx.event
    def set_item_date(self, post_id: str, value: str) -> None:
        self._update_item(post_id, date=value)

    @rx.event
    def set_item_time(self, post_id: str, value: str) -> None:
        self._update_item(post_id, time=value)

    @rx.event
    def set_item_hour12(self, post_id: str, value: str) -> None:
        item = self._item(post_id)
        if item is None:
            return
        hour, minute = split_time(item.time)
        meridiem = "am" if hour < 12 else "pm"
        self._update_item(post_id, time=f"{to_24h(int(value), meridiem):02d}:{minute:02d}")

    @rx.event
    def set_item_minute(self, post_id: str, value: str) -> None:
        item = self._item(post_id)
        if item is None:
            return
        hour, _ = split_time(item.time)
        self._update_item(post_id, time=f"{hour:02d}:{int(value):02d}")

    @rx.event
    def set_item_meridiem(self, post_id: str, value: str) -> None:
        item = self._item(post_id)
        if item is None:
            return
        hour, minute = split_time(item.time)
        new_hour = to_24h(hour % 12 or 12, "pm" if value == "pm" else "am")
        self._update_item(post_id, time=f"{new_hour:02d}:{minute:02d}")

    @rx.event
    def set_item_output(self, post_id: str, value: str | list[str]) -> None:
        """Another output of a package: its file decides where it may go, so the
        destination starts again on that output's own."""
        chosen = value[0] if isinstance(value, list) and value else value
        port = chosen if isinstance(chosen, str) else ""
        post = self._post_for(post_id)
        destination = _starting_destination(post, port) if post is not None else ""
        self._update_item(post_id, output_port=port, destination=destination)

    @rx.event
    def set_item_destination(self, post_id: str, destination: str) -> rx.event.EventSpec | None:
        """«¿Dónde quieres publicarlo?»: only an available destination is taken — a
        disabled button never changes the piece. A move keeps its destination."""
        if self.form_mode == MODE_RESCHEDULE:
            return None
        row = next((r for r in self.plan_rows if r.post_id == post_id), None)
        if row is None or not any(d.key == destination and d.available for d in row.destinations):
            return None
        self._update_item(post_id, destination=destination)
        self.story_ad_post = ""
        return PlannerState.check_story_ad if destination == "story" else None

    @rx.var
    def story_ad_offered(self) -> bool:
        """m-25026350: «Agregar un botón con enlace» is offered on a lone historia being
        planned (leaving for the ad would drop the other pieces of a bigger plan)."""
        return self.form_mode != MODE_RESCHEDULE and len(self.plan_items) == 1

    def _story_row_ok(self, post_id: str) -> bool:
        row = next((r for r in self.plan_rows if r.post_id == post_id), None)
        return self.story_ad_offered and row is not None and row.destination == "story"

    @rx.event(background=True)
    async def check_story_ad(self) -> None:
        """On showing «Cuándo sale» (and on choosing Historia): is the lone historia a
        story ad source at all (approved, unpublished, a 9:16 file, an ad account)? Only
        then is the option drawn."""
        async with self:
            rows = [r.post_id for r in self.plan_rows if r.destination == "story"]
            post_id = rows[0] if self.story_ad_offered and rows else ""
        tenant_id, draft_id = await self._tenant(), tenant_uuid(post_id)
        if tenant_id is None or draft_id is None:
            return
        try:
            ready = await asyncio.to_thread(story_ad_ready, tenant_id, draft_id)
        except Exception as exc:  # noqa: BLE001 — no option is better than a dead end
            logger.warning("story ad readiness read failed: %s", type(exc).__name__)
            ready = False
        async with self:
            self._mark_story_ad(post_id, ready)

    def _mark_story_ad(self, post_id: str, ready: bool) -> None:
        others = [p for p in self.story_ad_ready if p != post_id]
        self.story_ad_ready = [*others, post_id] if ready else others
        if not ready and self.story_ad_post == post_id:
            self.story_ad_post = ""

    @rx.event
    def ask_story_ad(self, post_id: str) -> None:
        """«Agregar un botón con enlace»: first the one-line notice that it is a paid ad,
        never the wizard straight away."""
        if self._story_row_ok(post_id) and post_id in self.story_ad_ready:
            self.story_ad_post = post_id

    @rx.event
    def dismiss_story_ad(self) -> None:
        """«Dejar la historia sin botón»: the historia stays planned as it was."""
        self.story_ad_post = ""

    @rx.event(background=True)
    async def continue_story_ad(self):
        """«Promocionar como anuncio»: the readiness is read again first; only then the ad
        REPLACES the historia (see `_leave_for_story_ad`)."""
        async with self:
            if self.story_ad_busy or self.saving:
                return
            post_id = self.story_ad_post
            self.story_ad_busy = True  # «Promocionar como anuncio» is disabled meanwhile
        try:
            tenant_id, draft_id = await self._tenant(), tenant_uuid(post_id)
            ready = False
            if tenant_id is not None and draft_id is not None:
                try:
                    ready = await asyncio.to_thread(story_ad_ready, tenant_id, draft_id)
                except Exception as exc:  # noqa: BLE001 — never leave the plan on a doubt
                    logger.warning("story ad readiness read failed: %s", type(exc).__name__)
            async with self:
                events = self._leave_for_story_ad(post_id, ready)
        finally:
            async with self:
                self.story_ad_busy = False
        for event in events:
            yield event

    def _leave_for_story_ad(self, post_id: str, ready: bool) -> list[rx.event.EventSpec]:
        """The plan is closed without scheduling anything (no organic story goes out)
        and the ad wizard opens on the piece's 9:16 file, which itself launches nothing
        without preview and consent. Not ready (or not this notice): the plan stays.
        Nor while «Programar» runs or after the drawer closed during the read: the
        historia must never both be scheduled and replaced by the ad."""
        if not self.form_open or self.saving:
            return []
        if not post_id or post_id != self.story_ad_post or not self._story_row_ok(post_id):
            return []
        if not ready:
            self._mark_story_ad(post_id, False)
            return []
        flow = self.form_flow_name
        self.story_ad_post = ""
        self.form_open = False
        self.flow_ready = False
        self.plan_items = []
        self._form_start = ([], [])
        self._form_tz = ""
        # Close the drawer's own history entries first, so «atrás» never reopens it empty.
        href = story_ad_href(post_id, self.week_return_query)
        return [rx.call_script(close_flow_then_go_script(flow, href))]

    @rx.event
    def toggle_item_connection(self, post_id: str, connection_id: str) -> None:
        """An account chip: an incompatible account can never be chosen (the service
        would refuse it anyway). A reschedule moves one event, so there the choice
        replaces instead of accumulating."""
        item = self._item(post_id)
        if item is None or not any(
            c.id == connection_id and c.compatible for c in self.connections
        ):
            return
        if self.form_mode == MODE_RESCHEDULE:
            ids = [connection_id]
        elif connection_id in item.connection_ids:
            ids = [c for c in item.connection_ids if c != connection_id]
        else:
            ids = [*item.connection_ids, connection_id]
        self._update_item(post_id, connection_ids=ids)

    @rx.event
    def toggle_item_tag(self, post_id: str, tag_id: str) -> None:
        item = self._item(post_id)
        if item is None:
            return
        ids = (
            [t for t in item.tag_ids if t != tag_id]
            if tag_id in item.tag_ids
            else [*item.tag_ids, tag_id]
        )
        self._update_item(post_id, tag_ids=ids)

    @rx.event
    def set_item_repeat(self, post_id: str, value: bool) -> None:
        """Turning the weekly series on starts on the date's own weekday; the operator
        then adds or removes days (`toggle_item_repeat_day`)."""
        item = self._item(post_id)
        if item is None:
            return
        days = list(item.repeat_days)
        if value and not days:
            try:
                days = [date.fromisoformat(item.date).weekday()]
            except ValueError:
                days = []
        self._update_item(post_id, repeat=bool(value), repeat_days=days)

    @rx.event
    def toggle_item_repeat_day(self, post_id: str, day: int) -> None:
        """A weekday of the series on or off — never the last one (a series needs a day)."""
        item = self._item(post_id)
        if item is None or not 0 <= int(day) <= 6:
            return
        day = int(day)
        days = list(item.repeat_days)
        if day in days:
            if len(days) == 1:
                return
            days.remove(day)
        else:
            days.append(day)
        self._update_item(post_id, repeat_days=sorted(days))

    @rx.event
    def step_item_repeat_count(self, post_id: str, step: int) -> None:
        """One week more or less, counted from what the state holds (quick taps never
        lose one) and kept within 1..`SERIES_CAP`; only the sign of `step` is read."""
        item = self._item(post_id)
        if item is None:
            return
        weeks = series_weeks(item.repeat_count) + (1 if step > 0 else -1)
        self._update_item(post_id, repeat_count=series_weeks(weeks))

    @rx.event
    def apply_to_all(self, post_id: str) -> None:
        """«Usar en todas»: this piece's accounts, tags and campaign (QUA-143) on every
        piece of the plan — the common case is one brand account and one campaign for the
        whole day. The campaign copied is the one the piece SHOWS (its pick, or its POST's
        own), so every other POST is put in it on «Confirmar»."""
        source = self._item(post_id)
        if source is None:
            return
        chosen = campaign_value(source, self._post_for(post_id))
        self.plan_items = [
            replace(
                item,
                connection_ids=list(source.connection_ids),
                tag_ids=list(source.tag_ids),
                campaign=chosen,
                new_campaign_name=source.new_campaign_name,
                new_campaign_color=source.new_campaign_color,
            )
            for item in self.plan_items
        ]
        self._sync_more_open()

    # QUA-143 — the piece's campaign: the POST's, applied only on «Confirmar».

    @rx.event
    def set_item_campaign(self, post_id: str, value: str) -> None:
        """The selector: a campaign id, «Sin campaña» or «Nueva campaña» (which opens the
        name and the four colours, the suggested one preselected)."""
        item = self._item(post_id)
        if item is None:
            return
        if value == CAMPAIGN_NEW:
            self._update_item(
                post_id,
                campaign=CAMPAIGN_NEW,
                new_campaign_color=item.new_campaign_color or suggested_color(self.campaigns),
            )
        else:
            self._update_item(post_id, campaign=value)

    @rx.event
    def set_item_new_campaign_name(self, post_id: str, value: str) -> None:
        self._update_item(post_id, new_campaign_name=value)

    @rx.event
    def set_item_new_campaign_color(self, post_id: str, color: str) -> None:
        if color in COLOR_LABELS:  # the closed list of four, never a state colour
            self._update_item(post_id, new_campaign_color=color)

    # «Confirmar»

    @rx.event
    def edit_plan_item(self, post_id: str) -> rx.event.EventSpec | None:
        """✎ on a preview: back to «Programación», where that piece is edited."""
        if self._item(post_id) is None:
            return None
        return self._show_step(STEP_WHEN)

    @rx.event
    def remove_plan_item(self, post_id: str) -> None:
        """🗑 on a preview: the piece leaves the plan (nothing was created yet). With the
        plan empty, back to «Contenido» to pick something."""
        if self.form_mode == MODE_RESCHEDULE:
            return
        self.plan_items = [i for i in self.plan_items if i.post_id != post_id]
        if not self.plan_items:
            self.form_reached = STEP_POST
            self._go_to(STEP_POST)

    @rx.event
    def toggle_goal(self, key: str) -> None:
        if key not in PLAN_GOAL_KEYS:
            return
        self.form_goals = (
            [g for g in self.form_goals if g != key]
            if key in self.form_goals
            else [*self.form_goals, key]
        )

    def _go_to(self, step: int) -> None:
        self.form_step = max(STEP_POST, min(step, STEP_LAST))
        self.form_reached = max(self.form_reached, self.form_step)
        self.form_error = ""

    def _show_step(self, step: int) -> rx.event.EventSpec:
        """A step the owner asked for: the panel back to its top, the focus on its title."""
        self._go_to(step)
        return settle_step("drawer")

    @rx.event
    def next_step(self) -> rx.event.EventSpec | None:
        """«Siguiente»: only past a valid step — the step's own message says otherwise."""
        if not self.form_can_advance:
            return None
        return self._show_step(self.form_step + 1)

    @rx.event
    def prev_step(self) -> rx.event.EventSpec | None:
        if self.form_mode == MODE_RESCHEDULE and self.form_step <= STEP_WHEN:
            return None  # a move's piece is fixed: there is no «Contenido» to go back to
        return self._show_step(self.form_step - 1)

    @rx.event
    def go_to_step(self, step: int) -> rx.event.EventSpec | None:
        """The stepper: back to any step (to fix something); forward only while every
        step before the target is completed — at most one past the current step, since a
        step counts as done only once reached (`assign_steps_done`)."""
        if self.form_mode == MODE_RESCHEDULE and step == STEP_POST:
            return None
        if step <= self.form_step or all(self.form_steps_done[:step]):
            return self._show_step(step)
        return None

    @rx.event(background=True)
    async def submit_form(self):
        """«Programar» / «Guardar cambios» from «Confirmar». Everything the steps
        validated is re-validated by the service. Each piece is planned on its own
        (atomic within the piece: its accounts and its series, QUA-118 A4); if one is
        refused, the pieces already planned leave the drawer — so a retry never plans
        them twice — and the refused one stays, with the service's reason."""
        async with self:
            if self.saving:
                return
            mode, event_id = self.form_mode, self.form_event_id
            zone = self._form_zone()
            if not zone:  # no week was ever read: no hour was shown, so none is guessed
                self.form_error = _LOAD_FAILED
                return
            # m-24842985: «Ahora» becomes an instant only here, on the owner's tap — the
            # next minutes in the zone the form shows; the worker takes it next pass.
            rows = rows_for_submit(self.plan_rows, zone, datetime.now(UTC))
            all_now = bool(rows) and all(r.now for r in rows)
            plan_goals = tuple(self.form_goals)
            if not rows:
                self.form_error = _FORM_INCOMPLETE
                return
            pending = next((row for row in rows if row.error), None)
            if pending is not None:
                self.form_error = f"«{pending.title}»: {pending.error}"
                return
            self.saving = True
            self.form_error = ""
        tenant_id, login = await self._tenant_login()
        if tenant_id is None:
            async with self:
                self.saving = False
                self.form_error = _NO_TENANT
            return
        created, planned, failure = await schedule_plan_rows(
            tenant_id,
            rows,
            mode=mode,
            event_id=event_id,
            view_tz=zone,
            goals=plan_goals,
            login=login,
        )
        if failure:
            async with self:
                self.saving = False
                self.plan_items = [i for i in self.plan_items if i.post_id not in planned]
                self.form_error = failure + (
                    " Las publicaciones anteriores ya quedaron programadas." if planned else ""
                )
            if planned:
                yield PlannerState.load
            return
        async with self:
            self.saving = False
            self.form_open = False
            self.form_leave_open = False
            self.flow_ready = False
            self.detail_open = False
            goals = [g.label for g in PLAN_GOALS if g.key in self.form_goals]
            # Spent: kept, it is resent every tick and «Adelante» (or «Atrás», if the pop never
            # ran) shows it again; with no event id, a move's address reads the event afresh.
            self.plan_items = []
            self._form_start = ([], [])
            self._form_tz = ""
            self.form_event_id = ""
            self.form_goals = []
            self.form_reached = STEP_POST
            # Jump to the week the first piece lands in, so the operator sees it appear.
            self.monday_iso = rows[0].date
        message = scheduled_message(
            created=created,
            day_iso=rows[0].date,
            at=rows[0].time,
            reschedule=mode == MODE_RESCHEDULE,
            now=all_now,
        )
        if goals:
            message += (
                ("" if message.endswith(".") else ".")
                + " Buscas: "
                + join_es([g.lower() for g in goals])
                + "."
            )
        if self._url_param("flujo") in ("programar", "reprogramar"):
            yield rx.call_script(close_flow_script(self.form_flow_name))
        yield rx.toast.success(message)
        yield PlannerState.load(False)  # this event's URL still names the closed flow
        yield PendingState.refresh_now  # m-24842963: the menu's count drops now

    # -- detail (a side panel, never a modal) -------------------------------------

    @rx.event(background=True)
    async def open_detail(self, event_id: str):
        """Open the event's panel."""
        wanted = uuid_param({"ficha": event_id}, "ficha")
        if not wanted:
            return
        async with self:
            address = self._planner_address(ficha=wanted)
        yield rx.call_script(push_url_script(address))
        if review := await self._load_detail(wanted, ""):
            yield review

    @rx.event(background=True)
    async def open_detail_asking(self, event_id: str, confirm: str):
        """Open the event's panel with an inline confirmation already armed («cancel»
        from a card's ⋯ menu) — the panel asks, no dialog on top of it."""
        wanted = uuid_param({"ficha": event_id}, "ficha")
        if not wanted:
            return
        async with self:
            address = self._planner_address(ficha=wanted)
        yield rx.call_script(push_url_script(address))
        if review := await self._load_detail(wanted, confirm):
            yield review

    async def _load_detail(self, event_id: str, confirm: str) -> list[rx.event.EventSpec] | None:
        async with self:
            self.detail_open = True
            self.detail_loading = True
            self.detail_error = ""
            self.review_error = ""
            self.detail_confirm = confirm if confirm in (CONFIRM_CANCEL, CONFIRM_REMOVE) else ""
            self.detail = EventDetailVM()
            view_tz = self.view_tz
        tenant_id = await self._tenant()
        if tenant_id is None:
            async with self:
                self.detail_loading = False
                self.detail_error = _NO_TENANT
            return
        try:
            detail = await asyncio.to_thread(event_detail, tenant_id, event_id, view_tz)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner event_detail failed: %s", type(exc).__name__)
            async with self:
                self.detail_loading = False
                self.detail_error = planner_error_message(exc)
            return
        async with self:
            self.detail = detail
            self.detail_loading = False
            if detail.final_review and not confirm:
                self.detail_open = False
        if detail.final_review and not confirm:
            from .final_review_state import FinalReviewState
            from .nav_url import replace_url_script

            async with self:
                address = self._planner_address(ficha="")
            return [
                # first: with `ficha` left there, closing the review would reopen this card
                rx.call_script(replace_url_script(address)),
                # its own event, never `_read`: opening a piece leaves the failed-only walk
                FinalReviewState.open_piece(detail.post_id),
            ]
        return None

    @rx.event
    def set_detail_open(self, value: bool) -> list[rx.event.EventSpec] | None:
        self.detail_open = value
        if not value:
            self.detail_confirm = ""
            return [
                rx.call_script(back_url_script(self._planner_address(ficha=""))),
                # review m-25026241 (4): focus goes back to the card's «⋯» it was opened
                # from (Radix sometimes left it on <body>, in a group or not)
                rx.call_script(menu_focus_script(self.detail.event_id)),
            ]
        return None

    @rx.var
    def detail_post(self) -> PostOptionVM:
        """The open event's POST as the gallery knows it (its format and Cold/Hot), or an
        empty option when it is not listed."""
        for post in self.schedulable:
            if post.post_id == self.detail.post_id:
                return post
        return PostOptionVM(
            post_id="",
            title="",
            caption_excerpt="",
            thumbnail_url="",
            category_label="",
            approval_label="",
            approval_tone="neutral",
            detail_href="",
            temperature="",
        )

    @rx.event
    def reschedule_from_detail(self) -> None:
        self._reset_form()
        self.form_mode = MODE_RESCHEDULE
        self.form_event_id = self.detail.event_id
        self._form_tz = self.detail.tz_name or self.tz_name  # its day and hour are in it
        self.plan_items = [
            PlanItem(
                post_id=self.detail.post_id,
                date=self.detail.local_date,
                time=self.detail.local_time,
                connection_ids=[self.detail.connection_id] if self.detail.connection_id else [],
                tag_ids=list(self.detail.tag_ids),
                output_port=self.detail.output_port,  # shown, never changed by a move
                destination=self.detail.destination,  # likewise: a move keeps it
            )
        ]
        self.detail_open = False
        self.detail_confirm = ""
        self.form_open = True
        self.flow_ready = True
        self._go_to(STEP_WHEN)  # the POST is fixed: a move starts at its programming
        self._mark_form_start()
        if self._url_param("flujo") == "reprogramar":
            self.restore_flow()

    @rx.event(background=True)
    async def open_reschedule(self, event_id: str):
        """From a card's ⋯ menu: load the event, then open the reschedule form."""
        async with self:
            view_tz = self.view_tz
        tenant_id = await self._tenant()
        if tenant_id is None:
            return
        try:
            detail = await asyncio.to_thread(event_detail, tenant_id, event_id, view_tz)
        except Exception as exc:
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.detail = detail
        yield PlannerState.reschedule_from_detail

    # -- cancel (confirmed inside the panel) ------------------------------------------

    @rx.event
    def ask_cancel(self, event_id: str):
        """A card's ⋯ «Cancelar publicación»: the event's panel opens asking."""
        return PlannerState.open_detail_asking(event_id, CONFIRM_CANCEL)

    @rx.event
    def ask_cancel_from_detail(self) -> None:
        self.detail_confirm = CONFIRM_CANCEL

    @rx.event
    def dismiss_confirm(self) -> None:
        self.detail_confirm = ""

    @rx.event(background=True)
    async def confirm_cancel(self):
        async with self:
            event_id = self.detail.event_id
            self.detail_confirm = ""
        tenant_id = await self._tenant()
        if tenant_id is None or not event_id:
            return
        try:
            await asyncio.to_thread(cancel_event, tenant_id, event_id)
        except Exception as exc:
            if not isinstance(exc, PlannerError):
                logger.error("planner cancel failed: %s", type(exc).__name__)
            yield rx.toast.error(planner_error_message(exc))
            return
        async with self:
            self.detail_open = False
        yield rx.toast.success("Publicación cancelada: salió del calendario")
        yield PlannerState.load
        yield PendingState.refresh_now  # m-24842963: the menu's count drops now
