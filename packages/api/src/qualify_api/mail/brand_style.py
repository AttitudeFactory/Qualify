"""The email of a round of brand style options that is ready (m-25389269). Pure assembly: the
sender (`creative.brand_style_mail`) passes in the business name and how many options there are.
The layout is the one of the Clip emails (`mail.clip_avatar.render_mail`)."""

from __future__ import annotations

from qualify_api.mail import OutgoingMail
from qualify_api.mail.clip_avatar import render_mail

SUBJECT = "Tus opciones de estilo están listas"
PREHEADER = "Míralas y elige la que más te guste."
BODY_ONE = (
    "Preparamos una opción para mostrarte cómo se vería tu marca. Si te gusta, elígela: tus "
    "imágenes nuevas saldrán con ese estilo. Puedes cambiarlo cuando quieras."
)
BODY_MANY = (
    "Preparamos {n} opciones para mostrarte cómo se vería tu marca. Elige la que más te guste: "
    "tus imágenes nuevas saldrán con ese estilo. Puedes cambiarlo cuando quieras."
)
BUTTON = "Ver mis opciones"
FOOTER = "Recibes este aviso porque hay opciones de estilo de {business} esperando en Qualify."
OPTIONS_PATH = "/brand/kit/estilo"


def options_ready_mail(
    *, to: str, business: str, count: int, base_url: str, idempotency_key: str
) -> OutgoingMail:
    return render_mail(
        to=to,
        subject=SUBJECT,
        heading=SUBJECT,
        preheader=PREHEADER,
        paragraphs=(BODY_ONE if count == 1 else BODY_MANY.format(n=count),),
        footer=FOOTER.format(business=business),
        url=base_url.rstrip("/") + OPTIONS_PATH,
        base_url=base_url,
        idempotency_key=idempotency_key,
        button=BUTTON,
    )
