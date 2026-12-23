"""Refusals of the business data, each with the Spanish `message` the owner reads."""

from __future__ import annotations


class BusinessInfoError(ValueError):
    """A refusal the owner reads as it is (`message`)."""

    message: str = "No pudimos guardar los datos del negocio. Vuelve a intentarlo."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)
        if message:
            self.message = message


class BrandNotFound(BusinessInfoError):
    """No such brand in this tenant (another tenant's reads as missing)."""

    message = "No encontramos ese negocio. Vuelve a cargar la página."


class AddressTooLong(BusinessInfoError):
    message = "La dirección admite hasta 256 caracteres. Acórtala y vuelve a guardar."


class ReferenceTooLong(BusinessInfoError):
    message = "La referencia admite hasta 120 caracteres. Acórtala y vuelve a guardar."


class ReferenceWithoutAddress(BusinessInfoError):
    message = "Para guardar una referencia, escribe también la dirección."


class WebsiteEmpty(BusinessInfoError):
    message = "Escribe tu página web."


class WebsiteInvalid(BusinessInfoError):
    message = "No parece una página web. Escríbela así: minegocio.com"


class WebsiteTooLong(BusinessInfoError):
    message = "Es muy larga para una imagen. Usa 60 letras o menos."


class WebsiteIsInstagram(BusinessInfoError):
    message = "Ese enlace es de Instagram. Conéctalo en «Tus redes». Aquí va tu página web."


class WebsiteIsWhatsApp(BusinessInfoError):
    message = "Ese enlace es de WhatsApp. Conéctalo en «Tus redes». Aquí va tu página web."


class WebsiteIsFacebook(BusinessInfoError):
    message = "Ese enlace es de Facebook. Aquí va tu página web; si no tienes, déjalo así."


class HoursDayInvalid(BusinessInfoError):
    message = "No reconocimos uno de los días. Vuelve a elegirlo."


class HoursTimeInvalid(BusinessInfoError):
    message = "Revisa las horas: elige la hora y los minutos de apertura y de cierre."


class HoursSameOpenClose(BusinessInfoError):
    message = "La hora de apertura y la de cierre son iguales. Cambia una de las dos."


class HoursTooManyShifts(BusinessInfoError):
    message = "Puedes poner hasta 3 horarios por día. Quita uno para guardar."


class HoursOverlap(BusinessInfoError):
    """Two shifts share time; the message differs when one runs past midnight into the
    other's day."""

    message = "Ese horario se cruza con otro del mismo día. Cambia uno de los dos."

    def __init__(self, message: str | None = None, *, days: tuple[int, ...] = ()) -> None:
        super().__init__(message)
        #: The two weekdays of an overlap across midnight (1 = Monday), else empty.
        self.days = days
