"""/brand/kit — the Brand Kit inside a session, from the sidebar's "Negocio" block.
Since 2026-10-02 it is the ONLY Brand Kit inside a session ("Marca" is the pre-login
entry). Since m-24842970 it opens on the summary of the brand by sections, each with
«Cambiar» and saved on its own; the referentes are one more section («Negocios parecidos
al tuyo») and a pending voice is a card of «Qualify te sugiere», not a notice over the page."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from . import brand_finish
from . import creative_wizard_pages as wiz
from .brand_kit_editor import SECTIONS, BrandEditState, brand_edit_index, needs_voice
from .creative_state import CreativeState
from .ui.layout import NAV_BUSINESS, NAV_ITEMS
from .voice_lab import VoiceLabState


def test_the_editor_is_in_the_business_block_before_settings() -> None:
    labels = [label for label, _icon, _route, _enabled in NAV_BUSINESS]
    assert ("Tu marca", "swatch-book", "/brand/kit", True) in NAV_BUSINESS
    assert labels.index("Tu marca") < labels.index("Configuración")


def test_marca_is_not_in_the_session_rail() -> None:
    assert "/brand" not in {route for _label, _icon, route, _enabled in NAV_ITEMS}


def _states() -> dict[type, Any]:
    return {
        BrandEditState: BrandEditState(),
        CreativeState: CreativeState(),
        wiz.BrandWizardState: wiz.BrandWizardState(),
        wiz.BrandConnectState: wiz.BrandConnectState(),
    }


def _bind(states: dict[type, Any], monkeypatch) -> BrandEditState:
    async def get_state(_self: Any, cls: type) -> Any:
        return states[cls]

    monkeypatch.setattr(BrandEditState, "get_state", get_state)
    return states[BrandEditState]


def test_the_page_is_one_view_of_sections_not_steps() -> None:
    rendered = str(brand_edit_index())
    # the page itself has no steps; the only «Paso N de M» are the drawers of «Crear para
    # esta temporada» (m-24976895), a flow of its own opened from its section
    page = rendered.replace(
        '("Paso "+reflex___state____state__qualify___seasonal_state____seasonal_state'
        '.flow_step_rx_state_+" de 3")',
        "",
    )
    # m-25017912: and the drawer of «Tu producto en sticker», five steps of its own
    page = page.replace(
        '("Paso "+reflex___state____state__qualify___product_sticker_state'
        '____product_sticker_state.flow_step_rx_state_+" de 5")',
        "",
    )
    assert "Paso" not in page and "Continuar" not in rendered
    for _key, title, _icon, _blurb in SECTIONS:
        assert json.dumps(title)[1:-1] in rendered
    assert "Editar mi marca" in rendered and "Ver resultados" not in rendered
    assert "Preparar mi voz" in rendered and "Ahora no" in rendered
    assert "Guardar voz" not in rendered
    # the stale "not saved yet" notice of the brandboard is gone: it IS saved since 10-01
    assert "todav\\u00eda no se guardan" not in rendered


def test_the_page_opens_on_the_summary_not_on_the_ranking() -> None:
    """m-24842970: /brand/kit opens on the brand by sections; the ranking of referentes is
    one folded section named «Negocios parecidos al tuyo», after the kit's own."""
    from . import brand_kit_editor as editor

    assert not hasattr(editor, "_results_view") and not hasattr(editor, "_voice_first_view")
    assert "editing" not in BrandEditState.__fields__
    rendered = str(editor._summary_view())
    titles = [json.dumps(title)[1:-1] for _key, title, _icon, _blurb in SECTIONS]
    referentes = json.dumps("Negocios parecidos al tuyo")[1:-1]
    assert all(rendered.index(t) < rendered.index(referentes) for t in titles)
    assert "referentes_open" in str(editor._referentes_section())
    logo = next(spec for spec in SECTIONS if spec[0] == "brandboard")
    closed = str(editor._section(*logo))  # Logo, the one the owner came to change
    assert "Cambiar" in closed and '"Editar"' not in closed


def test_the_kit_sections_use_the_owner_words() -> None:
    titles = {key: title for key, title, _icon, _blurb in SECTIONS}
    assert titles["brandboard"] == "Logo" and titles["paleta"] == "Colores"
    # one voice: the owner is «tú» everywhere, no designer or rulebook words
    assert titles["tipografia"] == "Tu letra"
    assert titles["habla"] == "Cómo hablas" and titles["nunca"] == "Lo que nunca dices"
    assert "vetadas" not in " ".join(blurb for *_rest, blurb in SECTIONS)
    blurbs = " ".join(blurb for *_rest, blurb in SECTIONS)
    assert "promesas que no puedes hacer" in blurbs


def test_a_pending_voice_is_a_panel_card_not_a_notice_over_the_page() -> None:
    """m-24842970 / m-25249767: without a voice the page works the same — every section is
    there — and «Mejora tu marca (opcional)» is a card of the panel, not of the work."""
    from . import brand_kit_editor as editor

    rendered = str(editor._summary_view())
    panel = str(editor.brand_assistant()).encode().decode("unicode_escape")
    assert "Mejora tu marca (opcional)" in panel and "Preparar mi voz" in panel
    assert "Mejora tu marca" not in rendered and not hasattr(editor, "_voice_row")
    for _key, title, _icon, _blurb in SECTIONS:
        assert json.dumps(title)[1:-1] in rendered
    assert "Te falta preparar tu voz" not in str(brand_edit_index())


def test_preparar_mi_voz_opens_voz_y_tono_and_scrolls_to_it(monkeypatch) -> None:
    states = _states()
    editor = _bind(states, monkeypatch)

    async def run() -> list[Any]:
        return [spec async for spec in BrandEditState.open_voice.fn(editor)]

    fired = asyncio.run(run())
    assert editor.open_section == "voz"
    assert "seccion-voz" in str(fired)


def test_the_referentes_section_folds_and_unfolds() -> None:
    editor = BrandEditState()
    assert editor.referentes_open is False
    assert BrandEditState.toggle_referentes.fn(editor) is None
    assert editor.referentes_open is True
    folded = BrandEditState.toggle_referentes.fn(editor)
    assert editor.referentes_open is False
    # closing brings the section's title back into view (a long list on a phone)
    assert "seccion-referentes" in str(folded)


def test_editar_mi_marca_opens_marca_and_scrolls_to_it(monkeypatch) -> None:
    """UX review: on a phone «Marca» sits below the avatar, so the header button must
    bring the opened section into view."""
    states = _states()
    editor = _bind(states, monkeypatch)

    async def run() -> list[Any]:
        return [spec async for spec in BrandEditState.open_and_show.fn(editor, "marca")]

    fired = asyncio.run(run())
    assert editor.open_section == "marca"
    assert "seccion-marca" in str(fired)
    assert "open_and_show" in str(brand_edit_index())


def test_the_header_says_what_the_owner_gains() -> None:
    rendered = str(brand_edit_index())
    assert "para que todo lo que crees salga con tu" in rendered
    assert "Tu marca por partes" not in rendered


def test_the_folded_referentes_count_follows_the_same_rule_as_the_body() -> None:
    """UX review: sorted accounts with an empty discovered list must not read «Todavía no
    hay negocios guardados» over a list — the summary uses the body's condition."""
    from . import brand_kit_editor as editor

    summary = str(editor._referentes_summary())
    assert "has_sorted" in summary and "account_buckets" in summary


def test_the_panel_is_wired_with_its_handlers_and_the_work_loses_the_detection() -> None:
    """m-25249767 §11.12-g: panel and toggle only with a card; a dead button fails here; the
    wizards keep «Detectar desde tu logo» and «Tu marca»'s work area does not."""
    from . import brand_kit_editor as editor

    page = Path(editor.__file__).read_text(encoding="utf-8")
    assert "assistant=rx.cond(_assist_shown(), brand_assistant())" in page
    assert "rx.cond(_assist_shown(), assistant_toggle(**_ASSIST))" in page
    panel = str(editor.brand_assistant()).encode().decode("unicode_escape")
    for handler in ("open_voice", "skip_voice", "detect_fonts", "fold_assist_sheet"):
        assert handler in panel, handler
    assert "Tu letra" in panel and "Detectar desde tu logo" in panel and "Ahora no" in panel
    assert "Detectar desde tu logo" not in str(editor._editor("tipografia"))
    assert "Detectar desde tu logo" in str(wiz._step_typography())


def test_the_panel_conditions_follow_the_page_state() -> None:
    """The panel waits for the details, the lettering card needs «Tu letra» open and a logo,
    the voice card hides in «voz» and locks with another section open."""
    from . import brand_kit_editor as editor

    shown = str(editor._assist_shown())
    assert "kit_loading" in shown and "details_loaded" in shown
    fonts = str(editor._fonts_card_shown())
    assert "tipografia" in fonts and "logo_versions" in fonts and "open_section" in fonts
    voice = str(editor._voice_card_shown())
    assert "open_section" in voice and '"voz"' in voice and "voice_configured" in voice
    assert "open_section" in shown and "logo_versions" in shown
    count = str(editor._ASSIST["count"])
    assert "logo_versions" in count and "voice_configured" in count and '"voz"' in count
    panel = str(editor.brand_assistant()).encode().decode("unicode_escape")
    assert "detecting_fonts" in panel and "Primero guarda o cancela" in panel
    # «Preparar mi voz» is disabled while any section is open (it would drop its edits)
    assert "disabled:!((reflex___state____state__qualify___brand_kit_editor" in panel
    assert 'open_section_rx_state_?.valueOf?.() === ""' in panel
    detect = panel[panel.index("Detectar desde tu logo") - 900 :]
    assert "detecting_fonts" in detect.split("Detectar desde tu logo")[0]


def test_tu_letra_says_where_the_detection_is_without_touching_the_wizards() -> None:
    from . import brand_kit_editor as editor

    def esc(text: str) -> str:
        return json.dumps(text)[1:-1]

    work = "".join(str(part) for part in editor._editor("tipografia"))
    assert esc(editor.FONTS_HINT_LOGO) in work and esc(editor.FONTS_HINT_NO_LOGO) in work
    assert esc(editor.FONTS_HINT_LOGO) not in str(wiz._step_typography())


def test_the_voice_comes_first_until_it_is_saved_or_cloned() -> None:
    expression = str(needs_voice())
    for part in ("voice_configured", "clone_status", "tone_saved_custom", "voice_skipped"):
        assert part in expression


def test_a_visit_starts_on_the_first_screen_and_waits_for_the_details(monkeypatch) -> None:
    states = _states()
    editor = _bind(states, monkeypatch)
    editor.referentes_open, editor.open_section, editor.voice_skipped = True, "marca", True
    states[wiz.BrandConnectState].details_loaded = True
    asyncio.run(BrandEditState.restart.fn(editor))
    assert (editor.referentes_open, editor.open_section, editor.voice_skipped) == (
        False,
        "",
        False,
    )
    assert states[wiz.BrandConnectState].details_loaded is False


def test_cancel_puts_back_what_the_section_had(monkeypatch) -> None:
    states = _states()
    editor = _bind(states, monkeypatch)
    creative, wizard = states[CreativeState], states[wiz.BrandWizardState]
    creative.kit_positioning = "Antes"
    wizard.logo_versions = {"isotipo": "uploads/t/iso.png"}
    asyncio.run(BrandEditState.open.fn(editor, "marca"))
    assert editor.open_section == "marca"
    creative.kit_positioning = "Después"
    wizard.logo_versions = {}
    asyncio.run(BrandEditState.cancel.fn(editor))
    assert creative.kit_positioning == "Antes"
    assert wizard.logo_versions == {"isotipo": "uploads/t/iso.png"}
    assert editor.open_section == ""


def test_opening_another_section_drops_the_unsaved_changes_of_the_first(monkeypatch) -> None:
    states = _states()
    editor = _bind(states, monkeypatch)
    creative = states[CreativeState]
    creative.kit_palette = "#111111"
    asyncio.run(BrandEditState.open.fn(editor, "paleta"))
    creative.kit_palette = "#111111,#222222"
    asyncio.run(BrandEditState.open.fn(editor, "tipografia"))
    assert creative.kit_palette == "#111111" and editor.open_section == "tipografia"
    asyncio.run(BrandEditState.open.fn(editor, "nope"))
    assert editor.open_section == "tipografia"


def test_the_voice_mark_is_saved_with_the_connect_answers() -> None:
    connect = wiz.BrandConnectState()
    connect.voice_configured = True
    document = brand_finish._connect_document(connect)
    assert document is not None and document["voice_configured"] is True


def test_skipping_the_voice_lasts_this_visit_only(monkeypatch) -> None:
    states = _states()
    editor = _bind(states, monkeypatch)
    BrandEditState.skip_voice.fn(editor)
    assert editor.voice_skipped is True
    asyncio.run(BrandEditState.restart.fn(editor))
    assert editor.voice_skipped is False
    assert VoiceLabState().clone_status == ""  # a brand without a clone is asked


def test_no_side_index_and_the_results_take_accounts_by_hand() -> None:
    """§ request 2026-10-05: "quita los botones laterales" and a way to add referentes,
    competencia y detractores by hand on «Negocios parecidos al tuyo»."""
    from . import brand_kit_editor as editor

    assert not hasattr(editor, "_section_index")
    rendered = str(editor._referentes_body())
    assert json.dumps("¿Falta alguien? Agrégalo a mano")[1:-1] in rendered
    assert 'href:"#seccion-' not in str(editor._summary_view())


def test_a_tone_moved_off_its_defaults_counts_as_configured() -> None:
    """§ request 2026-10-05: cloning the voice is not required — a kit whose tone was
    moved off the defaults does not open on Voz y tono again."""
    from .creative_state import TONE_DEFAULT

    state = CreativeState()
    assert state.tone_is_custom() is False
    state.tone_sober_enthusiastic = TONE_DEFAULT + 20
    assert state.tone_is_custom() is True


def test_no_pills_over_the_manual_button_and_an_x_on_each_ranked_card() -> None:
    """§ request 2026-10-05: no pills above "Agrégalo a mano" in the Brand Kit; a ✕ on the
    ranking's cards takes an account out instead."""
    from . import brand_kit_editor as editor

    assert "remove_manual" not in str(wiz._manual_section(with_chips=False))
    assert "remove_manual" in str(wiz._manual_section())  # the wizard keeps its pills
    assert "Quitar del ranking" in str(wiz._ranking_panel())
    assert "with_chips=False" in Path(editor.__file__).read_text(encoding="utf-8")


def test_the_x_takes_a_searched_account_out_of_its_bucket() -> None:
    state = wiz.BrandConnectState()
    state.account_buckets = {"TikTok:@a": "referente", "TikTok:@b": "competencia"}
    fired = wiz.BrandConnectState.remove_manual.fn(state, "TikTok:@a")
    assert state.account_buckets == {"TikTok:@b": "competencia"}
    assert "sync_labels" in str(fired)


def test_ad_section_saves_submitted_url_after_invalid_value_and_can_clear(monkeypatch) -> None:
    """Save receives the field value even when server state still contains the last error."""
    creative = CreativeState()
    creative.kit_positioning = "Un café de barrio"
    connect = wiz.BrandConnectState()
    saved: list[str] = []

    class Editor:
        open_section = "anuncios"
        _before: dict = {}

        async def __aenter__(self) -> Editor:
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        async def get_state(self, cls: type) -> Any:
            return creative if cls is CreativeState else connect

    async def save(_state: Any, **_kw: Any) -> bool:
        saved.append(creative.kit_ads_destination_url)
        creative.kit_error = ""
        return True

    monkeypatch.setattr(brand_finish, "save_brand_kit", save)
    editor = Editor()

    async def submit(value: str) -> None:
        async for _ in BrandEditState.save_section.fn(editor, {"ads_destination_url": value}):
            pass

    asyncio.run(submit("http://cafe.example"))
    assert saved == [] and creative.kit_error
    assert editor.open_section == "anuncios"
    asyncio.run(submit("https://cafe.example/menu"))
    assert saved == ["https://cafe.example/menu"]
    assert not creative.kit_error and editor.open_section == ""
    editor.open_section = "anuncios"
    asyncio.run(submit(""))
    assert saved[-1] == ""
    assert creative.kit_positioning == "Un café de barrio"


def test_a_manual_add_says_what_happened_in_a_toast_only() -> None:
    """§ request 2026-10-05: "quita el mensaje… solo un pop up y ya"."""
    assert "manual_message" not in wiz.BrandConnectState.__fields__
    assert "Agregamos" not in str(wiz._manual_section())
    source = Path(wiz.__file__).read_text(encoding="utf-8")
    body = source.split("async def add_manual_account", 1)[1].split("@rx.event", 1)[0]
    assert "brand_documents.notify(message, tone)" in body


def test_voz_y_tono_is_never_pending_while_editing() -> None:
    """§ request 2026-10-05: past the first check, the section does not say "Pendiente"."""
    from . import brand_kit_editor as editor

    summary = str(editor._voice_summary())
    assert "Pendiente" not in summary and "Sin voz clonada" in summary
