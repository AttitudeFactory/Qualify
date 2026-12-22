"""The email of a round of brand style options that is ready (m-25389269). Pure assembly: the
sender (`creative.brand_style_mail`) passes in the business name and how many options there are.
The layout is the one of the Clip emails (`mail.clip_avatar.render_mail`)."""

from __future__ import annotations

from dataclasses import dataclass

from qualify_api.mail import OutgoingMail
from qualify_api.mail.clip_avatar import render_mail

OPTIONS_PATH = "/brand/kit/estilo"
#: Only for a brand with a style in use: without one, «Crear» asks to choose.
KEEPS_STYLE = "Mientras no elijas otra, tu estilo de ahora sigue en uso."


@dataclass(frozen=True)
class Words:
    subject: str
    heading: str
    preheader: str
    body: str
    button: str
    footer: str


ONE = Words(
    subject="{business}: tu opción de estilo está lista",
    heading="Tu opción de estilo está lista",
    preheader="Mírala y decide si te gusta.",
    body=(
        "Preparamos una opción para mostrarte cómo se vería {business}. Si te gusta, elígela: "
        "tus imágenes nuevas saldrán con ese estilo. Puedes cambiarlo cuando quieras."
    ),
    button="Ver mi opción",
    footer=(
        "Recibes este aviso porque hay una opción de estilo de {business} esperando en Qualify."
    ),
)
MANY = Words(
    subject="{business}: tus opciones de estilo están listas",
    heading="Tus opciones de estilo están listas",
    preheader="Míralas y elige la que más te guste.",
    body=(
        "Preparamos {n} opciones para mostrarte cómo se vería {business}. Elige la que más te "
        "guste: tus imágenes nuevas saldrán con ese estilo. Puedes cambiarlo cuando quieras."
    ),
    button="Ver mis opciones",
    footer="Recibes este aviso porque hay opciones de estilo de {business} esperando en Qualify.",
)


def options_ready_mail(
    *,
    to: str,
    business: str,
    count: int,
    base_url: str,
    idempotency_key: str,
    has_style: bool = False,
) -> OutgoingMail:
    words = ONE if count == 1 else MANY
    business = " ".join(business.split())  # no line break reaches the subject
    body = words.body.format(n=count, business=business)
    return render_mail(
        to=to,
        subject=words.subject.format(business=business),
        heading=words.heading,
        preheader=words.preheader,
        paragraphs=(f"{body} {KEEPS_STYLE}" if has_style else body,),
        footer=words.footer.format(business=business),
        url=base_url.rstrip("/") + OPTIONS_PATH,
        base_url=base_url,
        idempotency_key=idempotency_key,
        button=words.button,
    )
