"""m-24936836: step 2 «¿Qué te preguntan siempre?» — one ordered list of answers, the
WhatsApp limits always visible, and a gap never published. Pure tests over the VM."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from qualify_api.whatsapp.menus.examples import BIANKI_DEMO_MENU
from qualify_api.whatsapp.menus.schema import ButtonsNode, ListNode, MenuDefinition
from qualify_api.whatsapp.menus.starter import (
    PAYMENT_TEXT,
    StarterFacts,
    build_starter_menu,
    definition_gaps,
)

from .whatsapp_menu_vm import (
    ANSWER_NAME_TOO_LONG,
    ANSWER_TEXT_MISSING,
    PUBLISH_NEEDS_ANSWERS,
    SUGGESTION_CUSTOM,
    SUGGESTION_PRODUCTS,
    MenuForm,
    answer_set_label,
    answer_set_text,
    answers_add,
    answers_move_to,
    answers_remove,
    answers_summary,
    answers_view,
    answers_without_gaps,
    button_swap,
    button_swap_text,
    definition_to_form,
    empty_form,
    guided_view,
    publish_gaps,
    read_answers,
    template_definition,
    validate_form,
)


def _starter(**facts: str) -> MenuForm:
    return definition_to_form(build_starter_menu(StarterFacts(business_name="La Esquina", **facts)))


def _valid(form: MenuForm) -> MenuDefinition:
    result = validate_form(form)
    assert result.definition is not None, result.form
    return result.definition


def _view(form: MenuForm, catalog: int = 3):  # type: ignore[no-untyped-def]
    return answers_view(validate_form(form).form, catalog)


def _labels(form: MenuForm) -> list[str]:
    return [a.label for a in read_answers(form)]


def _layout(definition: MenuDefinition) -> tuple[list[str], list[str]]:
    start = definition.nodes[definition.start_node]
    assert isinstance(start, ButtonsNode)
    buttons = [o.label for o in start.options]
    rows: list[str] = []
    for o in start.options:
        target = definition.nodes[o.next]
        if isinstance(target, ListNode):
            rows = [r.title for s in target.sections for r in s.rows]
    return buttons, rows


# --- a new menu ------------------------------------------------------------------------


def test_a_new_menu_never_starts_from_the_invented_example() -> None:
    definition = template_definition("fast_food", StarterFacts(business_name="La Esquina"))
    assert definition is not None and definition != BIANKI_DEMO_MENU
    assert "Calle 10" not in definition.model_dump_json()
    assert template_definition("empty") is None


def test_step_two_reads_the_starter_as_one_ordered_list() -> None:
    view = _view(_starter())
    assert [a.label for a in view.buttons] == ["Ver menú y pedir", "Horario"]
    assert [a.label for a in view.rows] == [
        "Domicilio",
        "Dónde estamos",
        "Formas de pago",
        "Reservas",
        "Hablar con alguien",
    ]
    assert view.has_more and view.rows_count == "5 de 10" and view.count == 7
    by_name = {a.label: a for a in [*view.buttons, *view.rows]}
    assert by_name["Ver menú y pedir"].status_label == "Lista"
    assert by_name["Horario"].status_label == "Falta completar"
    assert by_name["Horario"].gaps_line == "Falta: qué días · hora de abrir · hora de cerrar"
    # a gap blocks publishing, so it never reads «Sugerida» (UX review)
    assert by_name["Formas de pago"].status_label == "Falta completar"
    assert by_name["Reservas"].status_label == "Falta completar"
    assert by_name["Reservas"].does == "Responde y te pasa el chat"
    assert by_name["Hablar con alguien"].does == "Te pasa el chat"
    assert by_name["Hablar con alguien"].status_label == "Lista"
    assert by_name["Horario"].label_count == "7 de 20"
    assert not view.blocking


def test_an_empty_catalog_marks_the_products_answer_missing() -> None:
    view = _view(_starter(), catalog=0)
    assert view.buttons[0].is_products and view.buttons[0].status_label == "Falta completar"
    assert not view.buttons[0].has_gaps  # not a gap: the customer gets the empty text


# --- order and the button limit -------------------------------------------------------


def test_moving_an_answer_keeps_its_id_and_re_lays_out_the_buttons() -> None:
    form = _starter()
    ids = {a.label: a.option_id for a in read_answers(form)}
    moved = answers_move_to(form, 2, 1)  # Domicilio up: swaps with Horario
    assert _labels(moved)[:3] == ["Ver menú y pedir", "Domicilio", "Horario"]
    assert {a.label: a.option_id for a in read_answers(moved)} == ids
    buttons, rows = _layout(_valid(moved))
    assert buttons == ["Ver menú y pedir", "Domicilio", "Más preguntas"]
    assert rows[0] == "Horario"
    assert answers_move_to(form, 0, -1) == form and answers_move_to(form, 6, 7) == form
    assert answers_move_to(form, 1, 1) == form


def test_the_list_is_one_order_and_a_move_into_the_buttons_says_who_left() -> None:
    """m-24955644: no more blocked «Subir» — the move happens, and the screen says
    which answer became a button and which one went to «Más preguntas»."""
    form = _starter()
    before = [(a.option_id, a.label) for a in read_answers(form)]
    after_form = answers_move_to(form, 2, 0)  # Domicilio to the top
    after = [(a.option_id, a.label) for a in read_answers(after_form)]
    assert button_swap(before, after) == ("Domicilio", "Horario")
    assert button_swap_text("Domicilio", "Horario") == (
        "Listo: «Domicilio» ahora es botón y «Horario» pasó a «Más preguntas»."
    )
    assert button_swap(before, before) is None
    assert answers_move_to(form, 0, 99) == form and answers_move_to(form, -1, 0) == form


def test_three_answers_are_three_buttons_and_more_brings_the_list_back() -> None:
    form = _starter()
    for _ in range(4):
        form = answers_remove(form, 2)
    assert _labels(form) == ["Ver menú y pedir", "Horario", "Hablar con alguien"]
    definition = _valid(form)
    assert _layout(definition) == (["Ver menú y pedir", "Horario", "Hablar con alguien"], [])
    assert "mas_preguntas" not in definition.nodes  # the list nothing opens is gone
    view = _view(form)
    assert not view.has_more and len(view.buttons) == 3
    form, index = answers_add(form, "promociones")
    assert index == 3
    buttons, rows = _layout(_valid(form))
    assert buttons == ["Ver menú y pedir", "Horario", "Más preguntas"]
    assert rows == ["Hablar con alguien", "Promociones"]


def test_the_list_holds_twelve_answers_at_most_and_says_why() -> None:
    form = _starter()
    for _ in range(5):
        form, _index = answers_add(form, SUGGESTION_CUSTOM)
    assert len(read_answers(form)) == 12
    view = _view(form)
    assert view.full and view.rows_count == "10 de 10"
    full, index = answers_add(form, "promociones")
    assert index == -1 and full == form


# --- edit, remove, add ---------------------------------------------------------------


def test_editing_an_answer_fills_its_gaps_and_keeps_its_step() -> None:
    form = _starter()
    form = answer_set_text(
        form, 1, "Abrimos de lunes a sábado, de 11:00 a. m. a 9:00 p. m. Escribe *menú*."
    )
    form = answer_set_label(form, 1, "Horario de hoy")
    view = _view(form)
    hours = view.buttons[1]
    assert hours.status_label == "Lista" and not hours.has_gaps and hours.gaps_line == ""
    definition = _valid(form)
    assert definition.nodes["horario"].title == "Horario de hoy"
    assert "horario" not in {g.node_id for g in definition_gaps(definition)}


def test_name_and_text_errors_say_what_to_do() -> None:
    form = answer_set_label(_starter(), 1, "Horario de atención al cliente")
    assert _view(form).buttons[1].label_error == ANSWER_NAME_TOO_LONG
    form = answer_set_label(_starter(), 2, "Horario")
    assert _view(form).rows[0].label_error == (
        "Ya tienes una respuesta llamada «Horario». Ponle otro nombre."
    )
    assert _view(form).blocking
    form = answer_set_text(_starter(), 1, "")
    assert _view(form).buttons[1].text_error == ANSWER_TEXT_MISSING


def test_removing_an_answer_removes_its_message_but_never_the_fallback() -> None:
    form = _starter()
    reservas = _labels(form).index("Reservas")
    form = answers_remove(form, reservas)
    definition = _valid(form)
    assert "reservas" not in definition.nodes and "Reservas" not in _labels(form)
    person = _labels(form).index("Hablar con alguien")
    form = answers_remove(form, person)
    definition = _valid(form)
    assert "persona" in definition.nodes and definition.entry.fallback_node == "persona"


def test_removing_every_answer_leaves_a_valid_greeting_and_adding_brings_buttons() -> None:
    form = _starter()
    while read_answers(form):
        form = answers_remove(form, 0)
    _valid(form)
    view = _view(form)
    assert view.count == 0
    assert answers_summary(view, has_fallback=True).startswith("Tu cliente solo verá tu saludo.")
    keys = [s.key for s in view.suggestions]  # every starter answer can come back
    assert keys[:7] == [
        "productos",
        "horario",
        "domicilio",
        "ubicacion",
        "pagos",
        "reservas",
        "persona",
    ]
    form, index = answers_add(form, SUGGESTION_PRODUCTS)
    assert index == 0
    buttons, _rows = _layout(_valid(form))
    assert buttons == ["Ver menú y pedir"]


def test_an_empty_menu_grows_its_first_answer() -> None:
    form, index = answers_add(empty_form(), "ingredientes")
    assert index == 0
    form = answer_set_text(form, 0, "Usamos pollo, pan árabe y vegetales frescos.")
    definition = _valid(form)
    assert _layout(definition) == (["Ingredientes"], [])


def test_the_suggestions_are_the_three_of_the_spec() -> None:
    labels = [s.label for s in _view(_starter()).suggestions]
    assert labels == ["Promociones", "Pedidos para eventos", "Ingredientes"]


# --- a gap never reaches a customer ----------------------------------------------------


def _gaps_vm(form: MenuForm):  # type: ignore[no-untyped-def]
    definition = _valid(form)
    stripped = validate_form(answers_without_gaps(form)).definition
    leaves = stripped is None or bool(definition_gaps(stripped))
    return publish_gaps(form, definition_gaps(definition), strip_leaves_gaps=leaves)


def test_step_four_names_the_answers_with_gaps_and_can_strip_them() -> None:
    form = _starter(address="Av. 5 #12-30")
    gaps = _gaps_vm(form)
    assert gaps.any and gaps.greeting == "" and not gaps.elsewhere
    assert gaps.answers_text == (
        "4 respuestas tienen datos por completar. Horario: falta qué días, hora de abrir y "
        "hora de cerrar · Domicilio: falta barrios o zona, precio del envío y minutos · "
        "Formas de pago: falta formas de pago: efectivo, transferencia… · Reservas: falta "
        "cuánto tardas en responder. Así no se las mostramos a tus clientes."
    )
    assert gaps.can_strip
    stripped = answers_without_gaps(form)
    assert _labels(stripped) == ["Ver menú y pedir", "Dónde estamos", "Hablar con alguien"]
    assert definition_gaps(_valid(stripped)) == []
    assert not _gaps_vm(stripped).any


def test_a_greeting_gap_cannot_be_stripped_away() -> None:
    form = definition_to_form(build_starter_menu(StarterFacts()))
    gaps = _gaps_vm(form)
    assert gaps.greeting == ("Tu saludo tiene datos por completar. Falta: nombre de tu negocio.")
    assert not gaps.can_strip


def test_one_gap_reads_in_the_singular() -> None:
    form = _starter(address="Av. 5")
    for label in ("Horario", "Domicilio", "Reservas"):
        form = answers_remove(form, _labels(form).index(label))
    assert _gaps_vm(form).answers_text == (
        "1 respuesta tiene datos por completar. Formas de pago: falta formas de pago: "
        "efectivo, transferencia… Así no se las mostramos a tus clientes."
    )


def test_a_suggested_answer_edited_is_no_longer_suggested() -> None:
    form = _starter()
    index = _labels(form).index("Formas de pago")
    form = answer_set_text(form, index, PAYMENT_TEXT.replace("Te confirmamos", "Confirmamos"))
    row = next(a for a in _view(form).rows if a.label == "Formas de pago")
    assert row.status_label == "Falta completar"


def test_summary_in_words() -> None:
    view = _view(_starter())
    assert answers_summary(view, has_fallback=True) == (
        "Tu cliente verá tu saludo, 2 botones y «Más preguntas» con 5 respuestas. Si escribe "
        "algo que el menú no entiende, te pasa el chat."
    )


def test_the_old_example_still_reads_with_its_sub_menu() -> None:
    form = definition_to_form(BIANKI_DEMO_MENU)
    view = _view(form)
    assert [a.label for a in view.buttons] == [
        "Ver menú y pedir",
        "Horario y ubicación",
        "Hablar con alguien",
    ]
    assert view.buttons[1].does == "Muestra otros botones"
    result = validate_form(form)
    assert guided_view(result.form, result.error_count).hidden_issues == 0


def test_guided_view_counts_row_errors_as_shown() -> None:
    form = _starter()
    form = answer_set_text(form, 3, "")  # «Dónde estamos», a row
    result = validate_form(form)
    view = guided_view(result.form, result.error_count)
    assert view.buttons_issue and view.hidden_issues == 0
    assert replace(view, buttons_issue=False) != view


def test_the_step_renders_the_list_the_panel_and_the_gap_exits() -> None:
    import json

    from . import whatsapp_tab_menu

    rendered = str(whatsapp_tab_menu.menu_tab().render())

    def present(text: str) -> bool:
        escaped = json.dumps(text)[1:-1].replace("\\", "\\\\")
        return text in rendered or escaped in rendered

    for text in (
        "Botones (WhatsApp muestra hasta 3)",
        "Más preguntas (lo pone Qualify)",
        "Abre la lista de abajo",
        "Agregar otra respuesta",
        "Escribir la mía",
        "Subir",
        "Bajar",
        "Editar",
        "Volver a tus respuestas",
        "Nombre (lo que ve tu cliente)",
        "Lo que le respondes",
        "Quitar esta respuesta",
        "Dejarla",
        "Mover al principio",
        "Completarlas",
        "Quitar las que faltan y publicar",
        "Agregar una respuesta",
        "Sí, publicar sin ellas",
        "Ir a la Galería",
        "Todavía no tienes productos: tu cliente verá",
    ):
        assert present(text), text
    for gone in ("Agregar un botón", "Mostrar más botones", "ejemplo de comida rápida"):
        assert not present(gone), gone


# --- the state: step 2 handlers and the publish gate ------------------------------------


def _state(definition: MenuDefinition | None = None):  # type: ignore[no-untyped-def]
    from uuid import uuid4

    from .whatsapp_menu_provider import MenuDetail
    from .whatsapp_menu_state import WhatsAppMenuState
    from .whatsapp_menu_vm import MenuSummaryVM, MenuVersionVM

    if definition is None:
        definition = build_starter_menu(StarterFacts(business_name="La Esquina", address="Av. 5"))
    menu_id, version_id = str(uuid4()), str(uuid4())
    summary = MenuSummaryVM(
        menu_id=menu_id,
        name="Menú principal",
        published_label="Sin publicar",
        is_published=False,
        is_paused=False,
        status_label="Sin publicar",
        status_tone="neutral",
        updated_at="hoy",
    )
    version = MenuVersionVM(
        version_id=version_id, label="Versión 1", created_at="hoy", published_at="", is_live=False
    )
    state = WhatsAppMenuState()
    state._scope = {"phone_row_id": str(uuid4()), "brand_id": "", "brand_name": "La Esquina"}
    state.menus = [summary]
    state._show_detail(
        MenuDetail(
            summary=summary,
            versions=[version],
            latest=definition,
            payloads={version_id: definition.model_dump(mode="json")},
        ),
        load_form=True,
    )
    return state


def test_a_gap_keeps_the_publish_button_off_until_it_is_completed_or_removed() -> None:
    state = _state()
    assert state.error_count == 0 and state.gap_count == 4
    assert not state.can_publish
    assert state.publish_gaps.can_strip
    state.strip_gaps_and_publish()  # first the confirmation that names them
    assert state.strip_confirm_open and state.gap_count == 4 and state.answers.count == 7
    assert state.publish_gaps.strip_text == (
        "Se quitan Horario, Domicilio, Formas de pago y Reservas. ¿Publicar sin ellas?"
    )
    state.set_strip_confirm_open(False)  # «Cancelar»: nothing was removed
    assert state.answers.count == 7 and state.gap_count == 4
    state.strip_gaps_and_publish()
    event = state.confirm_strip_and_publish()
    assert event is not None and not state.strip_confirm_open
    assert state.gap_count == 0 and state.can_publish
    assert [a.label for a in state.answers.buttons] == [
        "Ver menú y pedir",
        "Dónde estamos",
        "Hablar con alguien",
    ]


def test_the_panel_edits_the_answer_and_removing_asks_first() -> None:
    state = _state()
    state.open_answer_panel(1)
    assert state.open_answer.label == "Horario" and state.has_open_answer
    state.set_answer_text("Abrimos todos los días, de 11:00 a. m. a 10:00 p. m.")
    assert state.open_answer.status_label == "Lista" and state.dirty
    state.remove_answer()  # not confirmed: nothing happens
    assert state.answers.count == 7
    state.ask_remove_answer()
    assert state.remove_confirm_text.startswith("¿Quitar «Horario»?")
    state.remove_answer()
    assert state.answers.count == 6 and not state.has_open_answer
    state.open_answer_panel(99)  # over the wire: ignored
    assert not state.has_open_answer


def test_moving_into_the_buttons_pushes_the_second_one_down_and_says_so() -> None:
    state = _state()
    domicilio = state.answers.rows[0].option_id
    toast = state.move_answer_to(domicilio, 1)  # «Subir» on the first of «Más preguntas»
    assert [a.label for a in state.answers.buttons] == ["Ver menú y pedir", "Domicilio"]
    assert state.answers.rows[0].label == "Horario"
    note = "Listo: «Domicilio» ahora es botón y «Horario» pasó a «Más preguntas»."
    assert note in json.dumps(str(toast), ensure_ascii=False) and "Deshacer" in str(toast)
    assert note in state.answers_announce and state.dirty
    third = state.answers.rows[2]
    assert state.move_answer_to(third.option_id, 3) is None  # same buttons: no toast
    assert state.answers.rows[1].label == third.label


def test_adding_a_suggestion_opens_its_panel() -> None:
    state = _state()
    state.toggle_add_answer()
    assert state.add_open
    state.add_answer("promociones")
    assert not state.add_open and state.open_answer.label == "Promociones"
    assert state.open_answer.gaps_line == "Falta: tu promoción"
    state.add_answer("nope")
    assert state.answers.count == 8


def test_a_removed_starter_answer_comes_back_with_its_first_text() -> None:
    form = _starter()
    for label in ("Horario", "Reservas", "Hablar con alguien"):
        form = answers_remove(form, _labels(form).index(label))
    keys = [s.key for s in _view(form).suggestions]
    assert keys == ["horario", "reservas", "persona", "promociones", "eventos", "ingredientes"]
    form, index = answers_add(form, "horario")
    assert _view(form).rows[-1].text.startswith("Abrimos de [qué días]")
    form, index = answers_add(form, "reservas")
    row = _view(form).rows[-1]
    assert row.label == "Reservas" and row.does == "Responde y te pasa el chat"
    form, index = answers_add(form, "persona")
    definition = _valid(form)
    assert read_answers(form)[index].next == definition.entry.fallback_node


def test_an_older_menu_with_its_own_list_keeps_the_schema_rules() -> None:
    payload = BIANKI_DEMO_MENU.model_dump(mode="json")
    payload["nodes"]["inicio"]["options"][1] = {
        "id": "categorias",
        "label": "Ver categorías",
        "next": "categorias",
    }
    payload["nodes"]["categorias"] = {
        "kind": "list",
        "body": "Elige una categoría.",
        "button_label": "Ver",
        "sections": [
            {
                "title": "Categorías",
                "rows": [
                    {"id": "r1", "title": "Ensaladas de la casa xx", "next": "productos"},
                    {"id": "r2", "title": "Ver menú y pedir", "next": "productos"},
                ],
            }
        ],
    }
    form = definition_to_form(MenuDefinition.model_validate(payload))
    view = _view(form)
    # the hand-made list is one more answer, not «Más preguntas»: its 23-letter row and
    # its row named like a button do not block publishing
    assert [a.label for a in view.buttons] == [
        "Ver menú y pedir",
        "Ver categorías",
        "Hablar con alguien",
    ]
    assert not view.has_more and not view.blocking
    assert view.buttons[1].does == "Muestra otros botones"
    edited = answer_set_label(form, 0, "Ver la carta")  # a step-2 edit leaves the list alone
    assert _valid(edited).nodes["categorias"] == _valid(form).nodes["categorias"]


def test_a_row_name_too_long_says_why_twenty() -> None:
    from .whatsapp_menu_vm import ANSWER_ROW_NAME_TOO_LONG

    form = answer_set_label(_starter(), 3, "Dónde nos encuentras hoy")
    assert _view(form).rows[1].label_error == ANSWER_ROW_NAME_TOO_LONG
    assert "botón o en la lista" in ANSWER_ROW_NAME_TOO_LONG


def test_the_publish_reason_tells_names_from_missing_data() -> None:
    from .whatsapp_menu_vm import ANSWER_NAME_NEEDS_FIX, PUBLISH_NEEDS_ANSWERS

    state = _state()
    assert state.publish_block_reason == PUBLISH_NEEDS_ANSWERS
    state.strip_gaps_and_publish()
    state.confirm_strip_and_publish()
    assert state.publish_block_reason == ""
    state.add_answer(SUGGESTION_CUSTOM)  # a fourth answer: «Más preguntas» again
    state.set_answer_text("Hacemos tortas por encargo.")
    state.set_answer_label("Dónde estamos")  # repeats another answer's name
    assert state.error_count == 0 and state.gap_count == 0
    assert state.publish_block_reason == ANSWER_NAME_NEEDS_FIX and not state.can_publish
    state.set_answer_label("Tortas")
    assert state.publish_block_reason == "" and state.can_publish


def test_more_questions_is_found_by_its_generated_slug_ids() -> None:
    from qualify_api.whatsapp.menus.ids import new_node_id, new_option_id

    payload = build_starter_menu(StarterFacts(business_name="La Esquina")).model_dump(mode="json")
    node_id = new_node_id("Más preguntas", set(payload["nodes"]))
    option_id = new_option_id("mas_preguntas", {"mas_preguntas"})
    payload["nodes"][node_id] = payload["nodes"].pop("mas_preguntas")
    for option in payload["nodes"]["inicio"]["options"]:
        if option["id"] == "mas_preguntas":
            option.update(id=option_id, next=node_id)
    view = _view(definition_to_form(MenuDefinition.model_validate(payload)))
    assert view.has_more and view.count == 7, (node_id, option_id)


# --- m-24945866: say WHICH data is missing and WHERE ------------------------------------
# The shape of a real menu that could not be published: built from the starter, facts
# loaded from the business's website, and two gaps left at the END of long texts (an
# answer «Domicilio» and a hand-off «Reservas»). Business name and address anonymized.

_GAPS_AT_THE_END = Path(__file__).parent / "fixtures" / "whatsapp_menu_gaps_at_the_end.json"


def _gaps_at_the_end() -> MenuDefinition:
    return MenuDefinition.model_validate(json.loads(_GAPS_AT_THE_END.read_text(encoding="utf-8")))


def test_step_four_names_each_answer_and_its_gaps() -> None:
    form = definition_to_form(_gaps_at_the_end())
    gaps = _gaps_vm(form)
    # ONE notice: how many, then each answer with what it lacks (UX review U2).
    assert gaps.answers_text == (
        "2 respuestas tienen datos por completar. Domicilio: falta minutos · Reservas: falta "
        "cuánto tardas en responder. Así no se las mostramos a tus clientes."
    )
    assert gaps.detail == "Domicilio: falta minutos · Reservas: falta cuánto tardas en responder"
    assert gaps.greeting == ""
    assert gaps.block_reason == PUBLISH_NEEDS_ANSWERS
    assert not gaps.elsewhere and gaps.elsewhere_text == ""
    assert gaps.first_index == _labels(form).index("Domicilio")


def test_the_greeting_gap_is_named_like_the_answers() -> None:
    gaps = _gaps_vm(definition_to_form(build_starter_menu(StarterFacts(address="Av. 5"))))
    # «Mensaje de bienvenida», not «Saludo»: that is the start step's title (review C2).
    assert gaps.detail.startswith(
        "Mensaje de bienvenida: falta nombre de tu negocio · Horario: falta qué días, "
    )
    assert "bienvenida" not in gaps.answers_text


def test_a_greeting_only_gap_says_what_to_complete() -> None:
    from .whatsapp_menu_vm import PUBLISH_NEEDS_GREETING

    form = definition_to_form(build_starter_menu(StarterFacts(address="Av. 5")))
    gaps = _gaps_vm(answers_without_gaps(form))
    assert gaps.block_reason == PUBLISH_NEEDS_GREETING
    assert gaps.detail == "Mensaje de bienvenida: falta nombre de tu negocio"
    state = _state(_valid(answers_without_gaps(form)))
    assert state.publish_block_reason == ("Antes de publicar, completa tu mensaje de bienvenida.")
    assert state.publish_block_detail == "Mensaje de bienvenida: falta nombre de tu negocio"


def test_a_gap_outside_the_four_steps_names_its_step() -> None:
    definition = _gaps_at_the_end()
    confirmed = definition.nodes["pedido_confirmado"]
    nodes = {
        **definition.nodes,
        "pedido_confirmado": confirmed.model_copy(
            update={"message": "¡Gracias! Te llevamos tu pedido en [tiempo de entrega]."}
        ),
    }
    form = definition_to_form(definition.model_copy(update={"nodes": nodes}))
    gaps = _gaps_vm(form)
    assert gaps.elsewhere
    assert gaps.elsewhere_text == (
        "Hay datos por completar en partes del menú que no están en estos 4 pasos. "
        "En «Pedido confirmado» falta: tiempo de entrega."
    )
    assert gaps.detail.endswith(" · Pedido confirmado: falta tiempo de entrega")


def test_a_closed_card_says_what_is_missing() -> None:
    view = _view(definition_to_form(_gaps_at_the_end()))
    by_name = {a.label: a for a in [*view.buttons, *view.rows]}
    domicilio = by_name["Domicilio"]
    # The one-line preview cuts the text before the gap: the «Falta» line says it.
    assert "[minutos]" not in domicilio.preview
    assert domicilio.gaps_line == "Falta: minutos"
    assert domicilio.status_label == "Falta completar"
    assert by_name["Reservas"].gaps_line == "Falta: cuánto tardas en responder"


def test_the_list_renders_the_gaps_line_on_the_closed_card() -> None:
    from . import whatsapp_tab_menu

    row = str(whatsapp_tab_menu._answer_row(whatsapp_tab_menu.S.open_answer).render())
    assert "gaps_line" in row  # the card itself, not only the open panel


def test_completarlas_opens_the_first_answer_with_a_gap() -> None:
    state = _state(_gaps_at_the_end())
    state.guided_step = 4
    assert state.publish_block_reason.startswith("Antes de publicar")
    assert state.publish_block_detail == (
        "Domicilio: falta minutos · Reservas: falta cuánto tardas en responder"
    )
    events = state.complete_gaps()
    assert state.guided_step == 2
    assert state.open_answer.label == "Domicilio" and state.has_open_answer
    assert state.open_answer.gaps_line == "Falta: minutos"
    assert state.answer_from_gaps  # «Escribe el dato en lugar de lo marcado.»
    assert events is not None and len(events) == 2  # settle + focus on the gap
    assert '"[minutos]"' in str(events[1])  # the real gap is what gets selected
    state.set_answer_text(state.open_answer.text.replace("[minutos]", "40"))
    state.close_answer_panel()
    assert not state.answer_from_gaps
    assert state.publish_block_detail == "Reservas: falta cuánto tardas en responder"
    state.complete_gaps()
    assert state.open_answer.label == "Reservas"


def test_no_gap_no_detail() -> None:
    state = _state(build_starter_menu(StarterFacts(business_name="La Esquina", address="Av. 5")))
    for label in ("Horario", "Domicilio", "Formas de pago", "Reservas"):
        labels = [a.label for a in [*state.answers.buttons, *state.answers.rows]]
        state.open_answer_panel(labels.index(label))
        state.ask_remove_answer()
        state.remove_answer()
    assert state.gap_count == 0 and state.publish_block_detail == ""


def test_the_selected_gap_is_the_first_real_one() -> None:
    from .whatsapp_menu_vm import first_gap_literal

    text = "Ver [aquí](https://x.co) o [] y luego [ hora de abrir ] y [minutos]."
    assert first_gap_literal(text) == "[ hora de abrir ]"
    assert first_gap_literal("Sin datos por completar []") == ""
    assert first_gap_literal("") == ""


def test_quitar_las_que_faltan_leaves_the_draft_alone_while_the_choice_is_pending() -> None:
    state = _state()
    state.strip_gaps_and_publish()  # the confirmation was already open
    state.conflict_latest = 2
    assert state.confirm_strip_and_publish() is None
    state.strip_gaps_and_publish()
    state.set_strip_confirm_open(True)
    assert not state.strip_confirm_open
    assert state.answers.count == 7 and state.gap_count == 4
