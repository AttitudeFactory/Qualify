"""m-25367364: the words and the pure rules of «Mejorar con IA». Offline."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from . import clip_text_ai_vm as vm

SESSION = "7f3f1c1e-0000-4000-8000-000000000001"


def test_the_button_is_write_on_an_empty_field() -> None:
    assert vm.button_label("  ") == "Escribir con IA"
    assert vm.button_label("Arepas") == "Mejorar con IA"


def test_each_missing_datum_has_its_own_line() -> None:
    owner = "Arepas a $5, 2x1 este sábado de 8 a 12"
    lines = vm.missing_lines(owner, "", "Ven por tus arepas.")
    assert any(line.startswith("No incluye tu precio: ") for line in lines)
    assert any(line.startswith("No incluye tu promoción: «") for line in lines)
    assert any(line.startswith("No dice el día o la fecha: «") for line in lines)
    assert any(line.startswith("No dice el horario: «") for line in lines)


def test_nothing_missing_says_nothing() -> None:
    assert vm.missing_lines("Arepas a $5", "", "Arepas a $5 hoy.") == []


def test_with_no_text_the_data_comes_from_what_the_video_is_about() -> None:
    assert vm.missing_lines("", "Todo a $5", "Ven hoy.") == ["No incluye tu precio: $5."]


def test_one_key_per_text_and_session() -> None:
    other = "7f3f1c1e-0000-4000-8000-000000000002"
    t1 = vm.slot_of("clip-a", vm.ON_SCREEN, "t1")
    assert vm.subject_key(SESSION, t1) == vm.subject_key(SESSION, t1)
    assert vm.subject_key(SESSION, t1) != vm.subject_key(other, t1)
    assert vm.subject_key(SESSION, t1) != vm.subject_key(
        SESSION, vm.slot_of("clip-b", vm.ON_SCREEN, "t1")
    )


def test_the_versions_keep_the_servers_order_with_their_names_and_data() -> None:
    suggestion = SimpleNamespace(
        texts=("Uno a $5", "Dos"), approaches=("cercana", "directa"), missing=((), ())
    )
    one, two = vm.versions_of(suggestion, vm.CAPTION, "Arepas a $5", "")
    assert (one.label, two.label) == ("Más cercana", "Más directa")
    assert one.missing == [] and two.missing == ["No incluye tu precio: $5."]
    assert one.seconds == ""


def test_an_avatar_version_shows_how_long_it_takes() -> None:
    suggestion = SimpleNamespace(texts=("x" * 150,), approaches=("directo",), missing=((),))
    (version,) = vm.versions_of(suggestion, vm.AVATAR_SCRIPT, "", "")
    assert version.seconds == "Dura unos 10 segundos"


def test_the_day_ends_at_the_businesss_midnight() -> None:
    now = datetime(2026, 12, 27, 3, 0, tzinfo=UTC)  # still the 26th in Caracas
    ends = vm.next_midnight(now, ZoneInfo("America/Caracas"))
    assert datetime.fromtimestamp(ends, UTC) == datetime(2026, 12, 27, 4, 0, tzinfo=UTC)


def test_the_approved_names_of_the_versions() -> None:
    suggestion = SimpleNamespace(
        texts=("uno", "dos", "tres"), approaches=("descriptiva", "", "nuevo")
    )
    labels = [v.label for v in vm.versions_of(suggestion, vm.CAPTION, "", "")]
    assert labels == ["Con más detalles", "Versión 2", "Versión 3"]
    assert vm.THINKING == "Preparando tus versiones…"
    assert vm.CLOSE_LABEL == "Cerrar las versiones"
