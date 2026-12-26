"""m-25389576: a stored `failure_detail` as the owner may read it today
(`media.owner_failure_detail`): old wording becomes the new one, what names a vendor or a
technical thing is not shown, and everything else is left alone."""

from __future__ import annotations

import pytest

from qualify_api.creative import media
from qualify_api.creative.media import KEPT_PREVIOUS_PREFIX, owner_failure_detail
from qualify_api.creative.voice_access import NO_BRAND_VOICE

_UNAVAILABLE = "La generación no está disponible ahora mismo. Avisa al equipo."
_BAD_PATH = "Uno de los archivos de la pieza tiene una ruta que no es válida. Vuelve a elegirlo."


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        (_UNAVAILABLE, media.UNAVAILABLE_TEXT),
        (
            "El generador no puede descargar los videos o audios de referencia. "
            "La dirección pública de medios no está disponible o no está configurada. "
            "Restablece el servidor de medios y vuelve a intentarlo.",
            media.CLIP_NO_PUBLIC_URL,
        ),
        (
            "El video con avatar necesita una dirección pública desde la que el generador "
            "pueda descargar la foto y la voz, y no está configurada. Avisa al equipo.",
            media.AVATAR_NO_PUBLIC_URL,
        ),
        (
            "El modelo de video que hace falta no está activado todavía: avisa al equipo. "
            "Mientras tanto, un clip sin videos ni audios de referencia sí se puede generar.",
            media.MODEL_NOT_OPEN_TEXT,
        ),
        (
            "La pieza no pasó el filtro de contenido. Cambia la descripción o las fotos.",
            media.FILTERED_TEXT,
        ),
        ("Hay muchas generaciones en curso. Inténtalo en unos minutos.", media.RATE_LIMITED_TEXT),
        (
            "El generador no pudo descargar una referencia. Comprueba que el servidor "
            "público de medios esté disponible y vuelve a intentarlo.",
            media.REFERENCE_DOWNLOAD_TEXT,
        ),
        (
            "Este video se pidió con un motor de avatar que ya no usamos. Vuelve a crearlo "
            "desde Crear pieza.",
            media.RETIRED_ENGINE_TEXT,
        ),
        ("No se pudo terminar el video. Inténtalo de nuevo.", media.RESUMED_VIDEO_FAILED_TEXT),
        ("No hay una plantilla para esta pieza.", media.NO_TEMPLATE_TEXT),
        ("Uno de los archivos de la pieza no es de tu marca.", media._FOREIGN_FILE),
        (_BAD_PATH, media._BAD_KEY),
        (
            "La réplica fiel necesita Seedance 2.5 con edición de video.",
            media.FAITHFUL_COPY_UNAVAILABLE_TEXT,
        ),
        (
            "Tu voz clonada no está lista. Clónala en el Brand Kit (Tu voz) o elige otra voz.",
            NO_BRAND_VOICE,
        ),
        # the reason's own label says these better, and the budget one spoke of spending
        ("No se pudo generar la pieza. Inténtalo de nuevo.", ""),
        (media.GENERIC_FAILURE_TEXT, ""),
        ("Se alcanzó el límite de gasto del negocio.", ""),
        (media.BUDGET_TEXT, ""),
        # the angle sets' old details
        ("La clave de Anthropic no está configurada en este entorno.", ""),
        ("Anthropic no respondió (saturado o sin conexión). Inténtalo en unos minutos.", ""),
        ("Claude no propuso ángulos utilizables. Inténtalo de nuevo.", ""),
        (None, ""),
        ("", ""),
    ],
)
def test_every_old_text_comes_out_clean(stored: str | None, shown: str) -> None:
    assert owner_failure_detail(stored) == shown


@pytest.mark.parametrize(
    "stored",
    [
        "ARK said no: BytePlus ModelArk",
        "Seedream no respondió.",
        "seedance-2-0 is busy",
        "OmniHuman tardó",
        "Falló Seed Speech",
        "HeyGen ya no está",
        "OpenAI rechazó",
        "La API no respondió",
        "HTTP 429",
        "Falta QUALIFY_BYTEPLUS_ARK_API_KEY",
        "ArkAPIError: x",
        "ValueError",
        "Exception in thread",
        "Traceback (most recent call last)",
        "1 validation error for ContentBrief",
    ],
)
def test_a_text_with_vendor_or_technical_words_is_not_shown(stored: str) -> None:
    assert owner_failure_detail(stored) == ""


@pytest.mark.parametrize(
    "stored",
    [
        "Se cortó.",
        "Una foto de tu marca está en dos categorías. Arréglalo en Tu marca y vuelve a elegirlo.",
        f"{KEPT_PREVIOUS_PREFIX} algo falló de nuestro lado. Se mantiene la versión anterior.",
        "El video de terror no pasó.",
        "Rapidez y sabor",
    ],
)
def test_everything_else_is_unchanged(stored: str) -> None:
    assert owner_failure_detail(stored) == stored


def test_todays_texts_pass_as_they_are() -> None:
    texts = {
        name: value
        for name, value in vars(media).items()
        if name.endswith("_TEXT") and isinstance(value, str)
    }
    assert len(texts) > 20
    for name, value in texts.items():
        expected = "" if name in ("GENERIC_FAILURE_TEXT", "BUDGET_TEXT") else value
        assert owner_failure_detail(value) == expected, name


def test_an_old_text_inside_a_longer_note_is_reworded_too() -> None:
    slides = "Se guardaron 2 de 3 diapositivas."
    kept = owner_failure_detail(f"{_UNAVAILABLE} {slides}")
    assert kept == f"{media.UNAVAILABLE_TEXT} {slides}"
    note = owner_failure_detail(
        f"{KEPT_PREVIOUS_PREFIX} Se alcanzó el límite de gasto del negocio. "
        "Se mantiene la versión anterior."
    )
    assert note.startswith(KEPT_PREVIOUS_PREFIX) and "gasto" not in note


def test_a_kept_version_note_keeps_its_start_without_the_technical_words() -> None:
    note = f"{KEPT_PREVIOUS_PREFIX} ArkAPIError: HTTP 500. Se mantiene la versión anterior."
    assert owner_failure_detail(note) == (
        f"{KEPT_PREVIOUS_PREFIX} algo falló de nuestro lado. Se mantiene la versión anterior."
    )
