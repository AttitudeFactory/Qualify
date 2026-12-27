"""`variations_vm` (ticket 24803289, PR 4): the pure view models of «Variaciones» —
labels and design-system tones, what each tile may do, the «no price» note, the price
conflict text, the outcome of a generation and the Spanish message of every error."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from qualify_api.catalog.service import UnknownProduct
from qualify_api.creative.angle_sets import (
    _OUR_SIDE_FAILURE,
    ANGLE_DISCARDED,
    ANGLE_FAILED,
    ANGLE_PROPOSED,
    ANGLE_QUEUED,
    INTERRUPTED,
    SET_ANGLES_READY,
    SET_COMPLETED,
    SET_FAILED,
    SET_GENERATING,
    AngleGenerationFailed,
    AngleNotActionable,
    AngleRecord,
    AngleSetDetail,
    AngleSetRecord,
    AngleView,
    GenerationOutcome,
    PresetNotAvailable,
    UnknownAngle,
    UnknownAngleSet,
)
from qualify_api.creative.service import BrandNotReady, DraftExpired
from qualify_creative.angles import (
    PRESETS,
    AngleProduct,
    AngleSetPlan,
    UnknownPreset,
    price_problem,
)
from qualify_creative.creations import GivenBack
from qualify_creative.enums import DraftStatus

from .variations_vm import (
    NO_PRICE_TEXT,
    build_angle_vm,
    build_outcome_vm,
    build_plan_vm,
    build_preset_vms,
    build_product_check_vm,
    build_set_summary_vm,
    build_set_vm,
    money,
    summarize_warnings,
    variation_error_message,
)

TONES = {"ok", "warn", "error", "info", "neutral"}
_GENERIC = "No pudimos preparar tus ideas esta vez. Inténtalo de nuevo."


def _angle(status: str = ANGLE_PROPOSED, **fields: object) -> AngleRecord:
    base: dict[str, object] = {
        "id": uuid4(),
        "set_id": uuid4(),
        "position": 1,
        "title": "Mesa de cafetería",
        "scene": "sobre una tabla de madera",
        "composition": "plano medio",
        "hook": "Hoy se antoja",
        "cta": "Pide ya",
        "rationale": "vende",
        "status": status,
    }
    base.update(fields)
    return AngleRecord(**base)  # type: ignore[arg-type]


def _set(**fields: object) -> AngleSetRecord:
    base: dict[str, object] = {
        "id": uuid4(),
        "tenant_id": uuid4(),
        "brand_id": uuid4(),
        "product_id": uuid4(),
        "preset_key": "escena_producto",
        "requested_count": 10,
        "status": SET_ANGLES_READY,
        "product_name": "Shawarma mixto",
        "price_label": "$18.000",
        "price_missing": False,
        "created_at": datetime(2026, 10, 21, 9, 30, tzinfo=UTC),
    }
    base.update(fields)
    return AngleSetRecord(**base)  # type: ignore[arg-type]


def _no_url(key: str) -> str:
    return ""


def test_money_keeps_sub_cent_amounts_visible() -> None:
    assert money(Decimal("0.35")) == "$0.35"
    assert money(Decimal("0.004")) == "$0.0040"
    assert money(Decimal("0")) == "$0.00"


def test_presets_say_why_they_are_not_available() -> None:
    template = next(p for p in PRESETS if p.needs_render_service)
    scene = next(p for p in PRESETS if not p.needs_render_service)
    vms = build_preset_vms(
        [(scene, None), (template, "La plantilla necesita una foto.")], render_ready=True
    )
    assert vms[0].available and vms[0].reason == ""
    assert not vms[1].available and "foto" in vms[1].reason
    # with photos but no render service, the template still cannot be used
    (no_render,) = build_preset_vms([(template, None)], render_ready=False)
    assert not no_render.available and "servicio de plantillas" in no_render.reason
    assert no_render.format_label == template.format.aspect_ratio


def test_a_product_without_price_carries_the_note() -> None:
    priced = build_product_check_vm(
        AngleProduct(product_id=uuid4(), name="X", price_label="$18.000", photo_keys=("a",))
    )
    bare = build_product_check_vm(AngleProduct(product_id=uuid4(), name="X"))
    assert not priced.price_missing and priced.price_note == "" and priced.photo_count == 1
    assert bare.price_missing and bare.price_note == NO_PRICE_TEXT


def test_the_plan_says_creations_never_money() -> None:
    """CREAR-5 (decision 8): the owner reads creations of the month, never dollars."""
    plan = build_plan_vm(AngleSetPlan(count=10, image_unit_usd=Decimal("0.035")))
    assert plan.images_label == "10 publicaciones · usan hasta 10 de tus creaciones"
    assert "$" not in plan.images_label and "$" not in plan.note
    assert build_plan_vm(AngleSetPlan(count=10, image_unit_usd=Decimal(0))).images_label == (
        "10 publicaciones · usan hasta 10 de tus creaciones"
    )


def test_tile_permissions_follow_the_angle_and_its_draft() -> None:
    proposed = build_angle_vm(AngleView(angle=_angle(ANGLE_PROPOSED)), _no_url)
    assert proposed.can_discard and not proposed.can_restore and not proposed.can_approve
    discarded = build_angle_vm(AngleView(angle=_angle(ANGLE_DISCARDED)), _no_url)
    assert discarded.can_restore and not discarded.can_discard
    draft_id = uuid4()
    ready = build_angle_vm(
        AngleView(
            angle=_angle(ANGLE_QUEUED, draft_id=draft_id),
            draft_status=DraftStatus.GENERATED.value,
            variant_id=uuid4(),
            preview_key="uploads/t/p.jpg",
        ),
        _no_url,
    )
    assert ready.can_approve and not ready.can_retry and ready.draft_id == str(draft_id)
    assert ready.draft_label == "Listo para revisar" and ready.draft_tone == "warn"
    assert ready.preview_key == "uploads/t/p.jpg" and ready.preview_url == ""
    assert {proposed.status_tone, ready.status_tone, ready.draft_tone} <= TONES
    # a piece that landed may be looked at again: another take, new words, or out
    assert ready.can_regenerate and ready.can_edit and ready.can_discard
    assert proposed.can_edit and not proposed.can_regenerate
    assert not discarded.can_edit and not discarded.can_regenerate
    making = build_angle_vm(
        AngleView(angle=_angle(ANGLE_QUEUED, draft_id=uuid4()), draft_status="drafting"),
        _no_url,
    )
    assert not (making.can_edit or making.can_discard or making.can_regenerate)


def test_a_copy_quoting_another_price_cannot_be_approved_and_says_why() -> None:
    vm = build_angle_vm(
        AngleView(
            angle=_angle(ANGLE_QUEUED, draft_id=uuid4()),
            draft_status=DraftStatus.GENERATED.value,
            variant_id=uuid4(),
            price_conflicts=("$15.000",),
            price_problem=price_problem(("Hoy $15.000",), "$18.000"),
        ),
        _no_url,
    )
    assert not vm.can_approve and "$15.000" in vm.failure_text
    assert "($18.000)" in vm.failure_text


def test_a_tile_tells_an_invented_price_and_what_the_composition_left_out() -> None:
    vm = build_angle_vm(
        AngleView(
            angle=_angle(ANGLE_QUEUED, draft_id=uuid4()),
            draft_status=DraftStatus.GENERATED.value,
            variant_id=uuid4(),
            price_conflicts=("$9.900",),
            price_problem=price_problem(("Hoy $9.900",), ""),
            warnings=("El precio del catálogo no cabe completo en esta pieza.",),
        ),
        _no_url,
    )
    assert not vm.can_approve and "no tiene precio en el catálogo" in vm.failure_text
    assert vm.warnings == ("El precio del catálogo no cabe completo en esta pieza.",)


def _tile(**fields: object) -> object:
    base: dict[str, object] = {
        "angle": _angle(ANGLE_QUEUED, draft_id=uuid4()),
        "draft_status": DraftStatus.GENERATED.value,
        "variant_id": uuid4(),
        "price_conflicts": (),
        "price_problem": "",
        "warnings": (),
    }
    base.update(fields)
    return build_angle_vm(AngleView(**base), _no_url)  # type: ignore[arg-type]


def test_the_set_says_each_composition_warning_once() -> None:
    """Request 2026-10-22: the same font warning under ten tiles is noise."""
    font = "No pudimos usar la tipografía «Arial» de tu Brand Kit."
    price = "El precio del catálogo no cabe completo en esta pieza."
    tiles = [_tile(warnings=(font, price)), _tile(warnings=(font,)), _tile()]
    assert summarize_warnings(tiles) == (f"{font} (2 piezas)", price)  # type: ignore[arg-type]
    assert summarize_warnings([]) == ()


def test_a_tile_knows_when_its_piece_is_being_made() -> None:
    assert _tile(draft_status=DraftStatus.DRAFTING.value).in_flight  # type: ignore[attr-defined]
    assert not _tile().in_flight  # type: ignore[attr-defined]
    assert not _tile(angle=_angle(ANGLE_PROPOSED)).in_flight  # type: ignore[attr-defined]


def test_the_open_groups_header_counts_its_own_angles() -> None:
    """The record alone has no counts (they come with `list_sets`): the header counts the
    angles it shows, so an all-failed group never reads «Piezas listas»."""
    failed = AngleView(angle=_angle(ANGLE_FAILED), draft_status=None)
    detail = AngleSetDetail(set=_set(status=SET_COMPLETED), angles=(failed, failed))
    vm = build_set_vm(detail, _no_url)
    assert (vm.status_label, vm.status_tone) == ("Todas las piezas fallaron", "error")


def test_a_group_with_nothing_standing_is_not_listed() -> None:
    from qualify_api.creative.angle_sets import SET_DRAFTING

    from .variations_provider import worth_listing

    assert not worth_listing(_set(status=SET_COMPLETED, open_count=0))
    assert worth_listing(_set(status=SET_COMPLETED, open_count=3))
    assert worth_listing(_set(status=SET_COMPLETED))  # no counts known: shown
    assert worth_listing(_set(status=SET_DRAFTING, open_count=0))  # still proposing


def test_a_completed_set_row_says_what_failed() -> None:
    """Request 2026-10-22: a group whose pieces failed must not read «Piezas listas»."""
    ok = build_set_summary_vm(
        _set(status=SET_COMPLETED, ready_count=10, failed_count=0), ZoneInfo("UTC")
    )
    assert (ok.status_label, ok.status_tone) == ("Piezas listas", "ok")
    mixed = build_set_summary_vm(
        _set(status=SET_COMPLETED, ready_count=7, failed_count=3), ZoneInfo("UTC")
    )
    assert (mixed.status_label, mixed.status_tone) == ("7 piezas listas · 3 fallidas", "warn")
    none = build_set_summary_vm(
        _set(status=SET_COMPLETED, ready_count=0, failed_count=3), ZoneInfo("UTC")
    )
    assert (none.status_label, none.status_tone) == ("Todas las piezas fallaron", "error")
    # while it is still generating, the status speaks, not the partial counts
    running = build_set_summary_vm(
        _set(status=SET_GENERATING, ready_count=2, failed_count=1), ZoneInfo("UTC")
    )
    assert running.status_label == "Generando piezas"


def test_failures_read_in_spanish() -> None:
    interrupted = build_angle_vm(
        AngleView(angle=_angle(ANGLE_FAILED, failure_reason=INTERRUPTED)), _no_url
    )
    assert interrupted.can_retry and "interrumpió" in interrupted.failure_text
    failed_draft = build_angle_vm(
        AngleView(
            angle=_angle(ANGLE_QUEUED, draft_id=uuid4()),
            draft_status=DraftStatus.FAILED.value,
            draft_failure_reason="timeout",
        ),
        _no_url,
    )
    assert failed_draft.can_retry and failed_draft.failure_text
    assert failed_draft.draft_tone == "error"


def test_an_idea_stopped_before_its_charge_never_says_creations_came_back() -> None:
    """m-25419930: the only writer of `budget_exceeded` on an idea was the charge race."""
    stored = build_angle_vm(
        AngleView(angle=_angle(ANGLE_FAILED, failure_reason="budget_exceeded")), _no_url
    )
    assert "no alcanzó para crear" in stored.failure_text
    assert "No te descontamos nada" in stored.failure_text
    assert "devolvimos" not in stored.failure_text


@pytest.mark.parametrize(
    ("given_back", "said"),
    [
        (GivenBack(creations=1), "Te devolvimos tus creaciones."),
        (GivenBack(previews=1), "Te devolvimos tu vista previa."),
        (GivenBack(), "No te descontamos creaciones."),
    ],
)
def test_an_idea_whose_piece_hit_the_limit_says_what_the_ledger_shows(
    given_back: GivenBack, said: str
) -> None:
    view = AngleView(
        angle=_angle(ANGLE_QUEUED, draft_id=uuid4()),
        draft_status=DraftStatus.FAILED.value,
        draft_failure_reason="budget_exceeded",
        draft_given_back=given_back,
    )
    assert build_angle_vm(view, _no_url).failure_text.endswith(said)


@pytest.mark.parametrize(
    ("status", "stored", "shown", "failed"),
    [
        (SET_ANGLES_READY, None, "", False),
        (SET_ANGLES_READY, "Algunas ideas se parecen.", "Algunas ideas se parecen.", False),
        (SET_FAILED, "Algunas ideas se parecen.", "Algunas ideas se parecen.", True),
        (SET_FAILED, None, _GENERIC, True),
        (SET_FAILED, "Claude no propuso ángulos utilizables. Inténtalo de nuevo.", _GENERIC, True),
        (SET_FAILED, "La clave de Anthropic no está configurada en este entorno.", _GENERIC, True),
        (
            SET_FAILED,
            "Anthropic no respondió (saturado o sin conexión). Inténtalo en unos minutos.",
            _GENERIC,
            True,
        ),
        (SET_ANGLES_READY, "anthropic answered HTTP 529", "", False),
    ],
)
def test_the_set_view_says_whether_it_failed_and_hides_stored_technical_words(
    status: str, stored: str | None, shown: str, failed: bool
) -> None:
    record = _set(status=status, failure_detail=stored)
    vm = build_set_vm(AngleSetDetail(set=record, angles=()), _no_url)
    assert vm.failure_text == shown and vm.failed is failed
    assert vm.product_id == str(record.product_id) and vm.preset_key == record.preset_key


@pytest.mark.parametrize(
    ("status", "stored", "can_retry"),
    [
        (SET_FAILED, _GENERIC, True),
        (SET_FAILED, None, True),
        (SET_FAILED, _OUR_SIDE_FAILURE, False),  # ours: another try changes nothing
        (SET_ANGLES_READY, None, False),
    ],
)
def test_the_set_view_offers_another_try_only_where_it_can_help(
    status: str, stored: str | None, can_retry: bool
) -> None:
    record = _set(status=status, failure_detail=stored)
    vm = build_set_vm(AngleSetDetail(set=record, angles=()), _no_url)
    assert vm.can_retry is can_retry


def test_an_angles_stored_technical_detail_is_not_shown() -> None:
    angle = _angle(ANGLE_FAILED, failure_detail="ValueError: seedream refused")
    assert build_angle_vm(AngleView(angle=angle), _no_url).failure_text == ""
    plain = _angle(ANGLE_FAILED, failure_detail="Se cortó la conexión.")
    assert build_angle_vm(AngleView(angle=plain), _no_url).failure_text == "Se cortó la conexión."
    draft = AngleView(
        angle=_angle(ANGLE_QUEUED, draft_id=uuid4()),
        draft_status=DraftStatus.FAILED.value,
        draft_failure_detail="HTTP 500 from modelark",
    )
    assert build_angle_vm(draft, _no_url).failure_text == ""


def test_the_set_view_counts_and_tells_a_missing_price() -> None:
    record = _set(price_missing=True, price_label="")
    detail = AngleSetDetail(
        set=record,
        angles=(
            AngleView(angle=_angle(ANGLE_PROPOSED)),
            AngleView(angle=_angle(ANGLE_DISCARDED, position=2)),
        ),
    )
    vm = build_set_vm(detail, _no_url)
    assert vm.pending_count == 1 and vm.kept_count == 1 and len(vm.angles) == 2
    assert vm.price_missing and vm.price_note == NO_PRICE_TEXT
    assert vm.status_label == "Ángulos listos" and vm.status_tone == "ok"
    summary = build_set_summary_vm(record, ZoneInfo("UTC"))
    assert summary.created_label == "21/10 09:30" and summary.count == 10


def test_the_outcome_of_a_generation_in_one_line() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()
    all_ok = build_outcome_vm(GenerationOutcome(queued=(a, b)))
    assert all_ok.message == "2 en generación" and all_ok.tone == "ok"
    mixed = build_outcome_vm(
        GenerationOutcome(
            queued=(a,), failed=((b, "La marca necesita su Brand Kit"),), unresolved=(c,)
        )
    )
    assert mixed.tone == "warn" and "1 por confirmar" in mixed.message
    assert mixed.details == ("La marca necesita su Brand Kit",)
    assert build_outcome_vm(GenerationOutcome()).tone == "neutral"


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (
            AngleGenerationFailed(
                "No pudimos preparar tus ideas esta vez. Inténtalo de nuevo en unos minutos.",
                reason="provider_error",
            ),
            "en unos minutos",
        ),
        (AngleNotActionable("Esa propuesta ya se está generando."), "ya se está generando"),
        (PresetNotAvailable("La plantilla necesita una foto."), "foto"),
        (
            UnknownProduct("x"),
            "Ese producto ya no está disponible en tu Galería. Elige otro.",
        ),
        (UnknownPreset("x"), "Ese estilo ya no está disponible. Elige otro."),
        (UnknownAngleSet("x"), "No encontramos ese grupo. Vuelve a la lista y elige otro."),
        (
            UnknownAngle("x"),
            "No encontramos esa propuesta. Actualiza la página e inténtalo de nuevo.",
        ),
        (BrandNotReady(missing=("voice_profile",)), "Antes de crear, completa «Tu marca»."),
        (DraftExpired(), "Crea la publicación otra vez"),  # m-24820142
        (
            ValueError("badly formed hexadecimal UUID string"),
            "Algo de lo que elegiste no es válido. Revísalo e inténtalo de nuevo.",
        ),
        (
            RuntimeError("connection reset by peer"),
            "No pudimos hacerlo esta vez. Inténtalo de nuevo.",
        ),
    ],
)
def test_every_error_has_a_spanish_message(error: BaseException, words: str) -> None:
    message = variation_error_message(error)
    assert words in message
    assert "connection reset" not in message and "hexadecimal" not in message


def test_a_tile_says_when_its_new_version_did_not_come_out() -> None:
    """m-25192166: the picture on it is the previous one, still there to approve."""
    kept = "La nueva versión no se pudo generar: esta vez no pudimos usar el estilo de tu marca."
    view = AngleView(
        angle=_angle(ANGLE_QUEUED), draft_status="generated", draft_failure_detail=kept
    )
    assert build_angle_vm(view, _no_url).failure_text == kept
    priced = replace(view, price_problem="El precio no coincide.")
    assert build_angle_vm(priced, _no_url).failure_text == "El precio no coincide."
    other = replace(view, draft_failure_detail="un detalle de antes")
    assert build_angle_vm(other, _no_url).failure_text == ""
    # m-25389576: a note with a technical word is not shown as stored
    technical = replace(
        view, draft_failure_detail="La nueva versión no se pudo generar: ArkAPIError."
    )
    assert "ArkAPIError" not in build_angle_vm(technical, _no_url).failure_text
