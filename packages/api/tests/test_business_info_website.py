"""m-25396352 — the business's website: what is accepted, what is refused, and saving it."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest

from qualify_api.business_info import (
    BrandNotFound,
    BusinessInfoError,
    BusinessInfoService,
    MemoryBusinessInfoRepository,
    WebsiteEmpty,
    WebsiteInvalid,
    WebsiteIsFacebook,
    WebsiteIsInstagram,
    WebsiteIsWhatsApp,
    WebsiteTooLong,
    clean_website,
)
from qualify_api.business_info.stale import outdated_kinds
from qualify_api.creative.image_pipeline.layer import BusinessFacts
from qualify_api.creative.image_pipeline.style_layer import data_behind

from .test_style_layer import _request

TENANT, BRAND, USER = uuid4(), uuid4(), uuid4()
_SIXTY = "a" * 56 + ".com"


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        ("minegocio.com", "minegocio.com"),
        ("www.minegocio.com", "www.minegocio.com"),
        ("https://minegocio.com/", "minegocio.com"),
        ("HTTP://MiNegocio.com", "minegocio.com"),
        ("MiNegocio.com/menu", "minegocio.com/menu"),
        ("  minegocio.com/Carta/  ", "minegocio.com/Carta"),
        ("minegocio.com/?mesa=1", "minegocio.com/?mesa=1"),
        ("minegocio.com/a:b@c", "minegocio.com/a:b@c"),
        ("PanaderíaÑandú.com", "panaderíañandú.com"),
        ("tienda.minegocio.com.co", "tienda.minegocio.com.co"),
        ("mi-negocio.shop", "mi-negocio.shop"),
        ("miinstagram.com", "miinstagram.com"),
        ("tim.me", "tim.me"),
        ("minegocio.com/Menú-Ñoño", "minegocio.com/Menú-Ñoño"),
        ("minegocio.com/instagram.com", "minegocio.com/instagram.com"),
        ("https://" + _SIXTY + "/", _SIXTY),
    ],
)
def test_accepted_as_people_write_it(written: str, kept: str) -> None:
    assert clean_website(written) == kept
    assert clean_website(kept) == kept


@pytest.mark.parametrize(
    ("written", "refusal"),
    [
        ("", WebsiteEmpty),
        ("   ", WebsiteEmpty),
        ("minegocio", WebsiteInvalid),
        ("minegocio.c", WebsiteInvalid),
        ("minegocio.c0", WebsiteInvalid),
        ("minegocio.com.", WebsiteInvalid),
        (".com", WebsiteInvalid),
        ("-negocio.com", WebsiteInvalid),
        ("mi_negocio.com", WebsiteInvalid),
        ("hola@minegocio.com", WebsiteInvalid),
        ("192.168.0.1", WebsiteInvalid),
        ("https://usuario:clave@minegocio.com", WebsiteInvalid),
        ("minegocio.com:8080", WebsiteInvalid),
        ("?mesa=1", WebsiteInvalid),
        ("javascript:alert(1)", WebsiteInvalid),
        ("mailto:hola@minegocio.com", WebsiteInvalid),
        ("ftp://minegocio.com", WebsiteInvalid),
        ("https://", WebsiteInvalid),
        ("//minegocio.com", WebsiteInvalid),
        ("mi negocio.com", WebsiteInvalid),
        ("minegocio.com/mi menu", WebsiteInvalid),
        ("minegocio.com/a\x00b", WebsiteInvalid),
        ("mine\u200bgocio.com", WebsiteInvalid),
        ("minegocio.com/\u3164", WebsiteInvalid),
        ("minegocio.com/\u2800", WebsiteInvalid),
        ("minegocio.com/a\ufe0f", WebsiteInvalid),
        ("minegocio.com/a\U000e0100", WebsiteInvalid),
        ("minegocio.com/a\U000e01ef", WebsiteInvalid),
        ("minegocio.com/a\U000e0041", WebsiteInvalid),
        ("minegocio.com/a\u00a0b", WebsiteInvalid),
        ("minegocio.com/a\u2028b", WebsiteInvalid),
        ("minegocio.com/a\u2029b", WebsiteInvalid),
        ("minegocio.com/a\u200db", WebsiteInvalid),
        ("minegocio.com/a\ue000", WebsiteInvalid),
        ("minegocio.com/a\u0378", WebsiteInvalid),
        ("wa.link/abc", WebsiteIsWhatsApp),
        ("x.wa.link/abc", WebsiteIsWhatsApp),
        ("instagr.am/minegocio", WebsiteIsInstagram),
        ("ig.me/m/minegocio", WebsiteIsInstagram),
        ("www.ig.me/x", WebsiteIsInstagram),
        ("m.me/minegocio", WebsiteIsFacebook),
        ("fb.watch/abc", WebsiteIsFacebook),
        ("www.fb.watch/abc", WebsiteIsFacebook),
        ("a" + _SIXTY, WebsiteTooLong),
        ("instagram.com/minegocio", WebsiteIsInstagram),
        ("https://www.Instagram.com/minegocio/", WebsiteIsInstagram),
        ("m.instagram.com/x", WebsiteIsInstagram),
        ("wa.me/000000000", WebsiteIsWhatsApp),
        ("whatsapp.com/channel/x", WebsiteIsWhatsApp),
        ("https://api.whatsapp.com/send?phone=000", WebsiteIsWhatsApp),
        ("facebook.com/minegocio", WebsiteIsFacebook),
        ("m.facebook.com/minegocio", WebsiteIsFacebook),
        ("fb.com/minegocio", WebsiteIsFacebook),
        ("fb.me/minegocio", WebsiteIsFacebook),
    ],
)
def test_refused(written: str, refusal: type[BusinessInfoError]) -> None:
    with pytest.raises(refusal):
        clean_website(written)


def test_the_owner_reads_why() -> None:
    assert WebsiteIsWhatsApp().message == (
        "Ese enlace es de WhatsApp. Conéctalo en «Tus redes». Aquí va tu página web."
    )


def test_save_change_and_remove_leave_the_address_alone() -> None:
    service = BusinessInfoService(MemoryBusinessInfoRepository([(TENANT, BRAND)]))
    keys = {"tenant_id": TENANT, "brand_id": BRAND, "user_id": USER}
    assert service.get(tenant_id=TENANT, brand_id=BRAND).website == ""
    service.save_address(**keys, address="Calle 1")

    assert service.save_website(**keys, website="MiNegocio.com/").website == "minegocio.com"
    assert service.save_website(**keys, website="otro.com").website == "otro.com"
    with pytest.raises(WebsiteEmpty):
        service.save_website(**keys, website="")
    assert service.save_address(**keys, address="Calle 2").website == "otro.com"

    removed = service.remove_website(**keys)
    assert (removed.website, removed.address) == ("", "Calle 2")
    with pytest.raises(BrandNotFound):
        service.save_website(tenant_id=uuid4(), brand_id=BRAND, user_id=None, website="x.com")


@pytest.mark.parametrize(
    ("printed", "today", "stale"),
    [
        ("minegocio.com", "minegocio.com", set()),
        ("minegocio.com", "otro.com", {"website"}),
        ("minegocio.com", None, {"website"}),
        (None, "minegocio.com", set()),
    ],
)
def test_only_a_piece_that_printed_a_website_gets_old(
    printed: str | None, today: str | None, stale: set[str]
) -> None:
    blocks = [{"kind": "website", "value": printed}] if printed else []
    spec = {"info_blocks": blocks}
    assert outdated_kinds([spec], hours=None, location=None, website=today) == stale


def test_a_saved_website_leaves_the_styled_fingerprint_as_it_was() -> None:
    old = {
        "location": "Calle 1",
        "hours": "Lun a dom",
        "payment": None,
        "products": None,
        "contact": None,
    }
    request = _request()

    def digest(facts: object) -> str:
        return data_behind(replace(request, base=replace(request.base, facts=facts)))

    before = digest(SimpleNamespace(**old))  # the facts as they were before the website
    assert digest(BusinessFacts(**old)) == before
    assert digest(BusinessFacts(**old, website="minegocio.com")) == before
