"""m-25418625 — «Crear publicación» fits the room it has: the layout and the warnings
follow their container, not the window, and each step says its title once."""

import re
from pathlib import Path

from .content_generator import (
    _flag,
    _generator_body,
    _options_panel,
    _section_channel,
    _summary_view,
)
from .create_style_gate_ui import style_gate_block

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_CSS = (_ASSETS / "qualify-creative.css").read_text(encoding="utf-8")


def test_the_two_columns_follow_the_container_not_the_window() -> None:
    assert "container: q-cr / inline-size;" in _CSS
    assert "q-cr-host" in str(_generator_body())
    # no window query of this layout is left to disagree with the container's
    assert not re.search(r"@media[^{]*\((?:max-width: 899|min-width: 900)px\)", _CSS)
    panel = str(_options_panel())
    assert "900px" not in panel
    gate = str(style_gate_block())
    assert "900px" not in gate and "q-cr-gate-icon" in gate
    for name in ("q-cr-options-toggle", "q-cr-options-head", "q-cr-kinds--open"):
        assert name in panel
    assert "aria-expanded" in panel


def test_a_warning_puts_its_button_below_when_its_box_is_narrow() -> None:
    import reflex as rx

    out = str(_flag("palette", "Texto", rx.button("Ir")))
    assert "q-cr-flag-row" in out
    assert "container: q-cr-flag / inline-size;" in _CSS
    assert "@container q-cr-flag (min-width: 32rem)" in _CSS


def test_the_duration_is_not_cut_in_a_narrow_work_area() -> None:
    narrow = _CSS.split("@container q-cr (max-width: 40rem) {")[1]
    assert "q-seg-fit--nowrap" in narrow and "grid-auto-columns: minmax(0, 1fr);" in narrow


def test_the_step_title_is_not_repeated_on_the_card() -> None:
    channel = str(_section_channel())
    assert "¿Cómo la quieres?" not in channel and "Ya elegimos uno por ti" in channel
    summary = str(_summary_view())
    assert "Crear no publica nada" in summary
    assert 'as:"h3"' not in summary.split("Crear no publica nada")[0]
