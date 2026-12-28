"""«Mejorar con IA» the words of a Clip (m-25367364) over a fake Claude client and an in-memory
ledger, on a FICTIONAL business: the three targets, the length and the approaches that fit,
invented figures, every refusal and its Spanish words, the caps, the double tap, the switch,
what is given back and what counts, and the schema's provenance fields. No real call: the
only client is the fake one, so the network is never reached."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from qualify_creative.schemas import BrandKit, ToneAxes, VideoTextLayer

from qualify_api import claude_tools
from qualify_api.claude_tools import PRICES
from qualify_api.creative import character_line_ai as cl
from qualify_api.creative import clip_text_ai as ct
from qualify_api.creative.clip_avatar import AvatarBlockRequest, ClipAvatarRefused
from qualify_api.creative.suggestion_ledger import MemorySuggestionLedger

TENANT = UUID("c0000000-0000-4000-8000-000025367364")
BRAND = uuid4()
USER = uuid4()
DRAFT = uuid4()
PRODUCT = uuid4()
SUBJECT = UUID("5ce0e000-0000-4000-8000-000025367364")
ON = {ct.SWITCH: "on"}
NOW = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)

#: Texts of a known size for the avatar at 5 s (at most 75 characters).
FITS = "Pasa hoy por tu copa de mango fresquita."
FITS_TOO = "Hoy tenemos copas de mango, pasa y pruébalas."
TOO_LONG = "Pasa hoy por tu copa de mango fresquita, " + "muy rica y cremosa " * 8
CAPTION_OK = (
    "Nuestra copa de mango está hecha cada mañana con fruta fresca y crema suave. "
    "Pasa por la heladería y cuéntanos cuál es tu favorita."
)
CAPTION_OK_2 = (
    "Mango fresco, crema suave y una tarde tranquila: así se disfruta la copa de mango "
    "de La Nube. Te esperamos con una sonrisa."
)
CAPTION_OK_3 = (
    "¿Se te antojó algo fresco? La copa de mango de La Nube se prepara cada mañana, "
    "con fruta de verdad. Ven a probarla con tu familia."
)


def response(target: ct.ClipTextTarget, a: str, b: str, c: str, facts: list[str] | None = None):
    keys = [key for key, _ in ct.APPROACHES[target]]
    tool_input = dict(zip(keys, (a, b, c), strict=True)) | {"added_facts": facts or []}
    return SimpleNamespace(
        id="msg_fixture",
        model="claude-haiku-5-5-20261008",
        stop_reason="tool_use",
        usage=SimpleNamespace(
            input_tokens=900,
            output_tokens=200,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
        content=[
            SimpleNamespace(
                type="tool_use", id="tu_1", name=ct.TOOL_NAMES[target], input=tool_input
            )
        ],
    )


def refusal_response() -> Any:
    return SimpleNamespace(
        id="msg_fixture",
        model="claude-haiku-5-5-20261008",
        stop_reason="refusal",
        usage=SimpleNamespace(
            input_tokens=900,
            output_tokens=5,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
        content=[],
    )


class FakeMessages:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        reply = self._responses.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class FakeFactory:
    def __init__(self, *responses: Any) -> None:
        self.messages = FakeMessages(list(responses))

    def __call__(self, api_key: str) -> Any:
        return SimpleNamespace(messages=self.messages)


class FakeReads:
    def __init__(self, *, product: bool = True, draft: bool = True) -> None:
        self.has_product = product
        self.has_draft = draft
        self.calls: list[str] = []

    def product(self, *, tenant_id: UUID, brand_id: UUID, product_id: UUID) -> Any:
        self.calls.append("product")
        if not self.has_product:
            return None
        return cl.LineProduct(
            name="Copa de mango", category="Helados", description="Mango fresco con crema."
        )

    def draft_title(self, *, tenant_id: UUID, brand_id: UUID, draft_id: UUID) -> str | None:
        self.calls.append("draft")
        return "Copas de la tarde" if self.has_draft else None

    def kit(self, *, tenant_id: UUID, brand_id: UUID) -> BrandKit:
        self.calls.append("kit")
        return BrandKit(
            brand_id=brand_id,
            positioning="Helados de fruta hechos cada mañana.",
            audience="Familias del barrio.",
            tone_axes=ToneAxes(
                formal_casual=70, sober_enthusiastic=60, technical_plain=80, brief_elaborate=30
            ),
            banned_words=("barato",),
            forbidden_claims=("el mejor helado del país",),
        )

    def brand_name(self, *, tenant_id: UUID, brand_id: UUID) -> str:
        self.calls.append("brand_name")
        return "Heladería La Nube"


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(claude_tools.API_KEY_ENV, "test-key")
    monkeypatch.setattr(claude_tools, "_consumption_sink", lambda row: None)


def _service(
    factory: FakeFactory,
    *,
    ledger: MemorySuggestionLedger | None = None,
    reads: FakeReads | None = None,
    env: dict[str, str] | None = None,
) -> tuple[ct.ClipTextService, MemorySuggestionLedger, FakeReads]:
    ledger = ledger or MemorySuggestionLedger(
        subject_cap=ct.SUBJECT_DAILY_SUGGESTIONS, business_cap=ct.BUSINESS_DAILY_SUGGESTIONS
    )
    reads = reads or FakeReads()
    service = ct.ClipTextService(
        reads=reads,
        ledger=ledger,
        client_factory=factory,
        clock=lambda: NOW,
        env=ON if env is None else env,
    )
    return service, ledger, reads


def _avatar(**kw: Any) -> ct.ClipTextAsk:
    base: dict[str, Any] = {
        "target": ct.ClipTextTarget.AVATAR_SCRIPT,
        "about": "Copa de mango, hoy 2 por 1",
        "seconds": 5,
    }
    return ct.ClipTextAsk(**(base | kw))


def _suggest(
    service: ct.ClipTextService,
    ask: ct.ClipTextAsk | None = None,
    *,
    subject: UUID | None = None,
    request: str | None = None,
) -> ct.ClipTextSuggestion:
    return service.suggest(
        tenant_id=TENANT,
        brand_id=BRAND,
        user_id=USER,
        subject_key=subject or SUBJECT,
        request_key=str(uuid4()) if request is None else request,
        ask=ask or _avatar(),
    )


def _code(service: ct.ClipTextService, ask: ct.ClipTextAsk | None = None, **kw: Any) -> str:
    with pytest.raises(ct.ClipTextRefused) as refused:
        _suggest(service, ask, **kw)
    return refused.value.code


def _avatar_response(a: str = FITS, b: str = FITS_TOO, c: str = "") -> Any:
    return response(ct.ClipTextTarget.AVATAR_SCRIPT, a, b, c)


# -- the model, the versions and the tool ---------------------------------------------------


def test_the_model_is_haiku_5_5_and_the_reservation_covers_the_worst_turn() -> None:
    assert ct.TEXT_MODEL.model_id == "claude-haiku-5-5"
    assert ct.TEXT_MODEL.effort == "low"
    assert PRICES["claude-haiku-5-5"] == (0.10, 0.50)
    assert ct.TEXT_MAX_USD == Decimal("0.02")
    assert ct.PROMPT_VERSIONS == {
        ct.ClipTextTarget.AVATAR_SCRIPT: "clip-guion-v3",
        ct.ClipTextTarget.ON_SCREEN: "clip-texto-pantalla-v3",
        ct.ClipTextTarget.CAPTION: "clip-caption-v3",
    }
    price_in, price_out = PRICES[ct.TEXT_MODEL.model_id]
    worst = (20_000 * price_in + ct.MAX_TOKENS * price_out) / 1_000_000
    assert Decimal(str(worst)) < ct.TEXT_MAX_USD


@pytest.mark.parametrize("target", list(ct.ClipTextTarget))
def test_each_tool_is_strict_with_three_approaches_and_the_facts(
    target: ct.ClipTextTarget,
) -> None:
    tool = ct.text_tool(target)
    props = tool["input_schema"]["properties"]
    assert tool["strict"] is True and tool["name"] == ct.TOOL_NAMES[target]
    assert [k for k in props if k != "added_facts"] == [k for k, _ in ct.APPROACHES[target]]
    assert len(ct.APPROACHES[target]) == 3
    assert set(tool["input_schema"]["required"]) == set(props)


# -- the avatar's script and its length ---------------------------------------------------------


def test_the_avatar_keeps_only_the_approaches_that_fit_its_seconds() -> None:
    factory = FakeFactory(_avatar_response(FITS, TOO_LONG, FITS_TOO))
    service, ledger, _ = _service(factory)
    got = _suggest(service)
    assert got.texts == (FITS, FITS_TOO)
    assert got.target is ct.ClipTextTarget.AVATAR_SCRIPT
    assert got.prompt_version == "clip-guion-v3"
    assert got.seconds_estimate == 3  # ceil(40 / 15)
    assert got.model_id.startswith("claude-haiku-5-5")
    assert len(factory.messages.calls) == 1  # asked once, never retried
    assert len(ledger.rows) == 1  # one tap counts once for three approaches


@pytest.mark.parametrize("seconds", [1, 5, 12, 30])
def test_a_kept_script_never_takes_longer_than_the_seconds(seconds: int) -> None:
    limit = ct.avatar_max_chars(seconds)
    exact = "a" * (limit - 1) + "."
    over = "a" * limit + "."
    factory = FakeFactory(_avatar_response(exact, over, ""))
    service, _, _ = _service(factory)
    got = _suggest(service, _avatar(seconds=seconds, about="algo"))
    assert got.texts == (exact,) and got.seconds_estimate == seconds


def test_no_approach_that_fits_fails_and_counts_for_the_day() -> None:
    service, ledger, _ = _service(FakeFactory(_avatar_response(TOO_LONG, TOO_LONG + "!", "")))
    assert _code(service) == ct.TEXT_SUGGESTION_FAILED
    (row,) = ledger.rows.values()
    assert row.cost_usd < ct.TEXT_MAX_USD  # settled to what was billed, but it stays counted
    assert row.input_tokens == 900


def test_the_prompt_aims_below_the_limit_in_characters_and_words_with_an_example() -> None:
    factory = FakeFactory(_avatar_response())
    service, _, _ = _service(factory)
    _suggest(service, _avatar(seconds=10))
    prompt = factory.messages.calls[0]["messages"][0]["content"]
    assert "El avatar habla 10 segundos." in prompt
    assert "135 caracteres y 22 palabras" in prompt  # 90 % of 150
    assert "Ejemplo de un texto de largo correcto" in prompt
    assert len(ct.length_example(135)) <= 135


@pytest.mark.parametrize("seconds", [0, 31, None, 2.5, True, -3])
def test_avatar_seconds_outside_one_to_thirty_are_refused_before_reading(
    seconds: Any,
) -> None:
    service, ledger, reads = _service(FakeFactory())
    assert _code(service, _avatar(seconds=seconds)) == ct.AVATAR_SECONDS
    assert reads.calls == [] and ledger.rows == {}


# -- the on-screen text ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "limit"), [(1, 25), (2, 25), (3, 36), (5, 60), (9, 108), (20, 120), (None, 120)]
)
def test_the_on_screen_limit_is_about_twelve_characters_a_second(
    seconds: float | None, limit: int
) -> None:
    assert ct.on_screen_max_chars(seconds) == limit


def test_the_on_screen_text_drops_what_does_not_fit_its_seconds() -> None:
    fits, too_long = "Pruébala hoy, ¡2 por 1!", "x" * 40
    factory = FakeFactory(response(ct.ClipTextTarget.ON_SCREEN, fits, too_long, ""))
    service, _, _ = _service(factory)
    ask = ct.ClipTextAsk(ct.ClipTextTarget.ON_SCREEN, about="Copa de mango, hoy 2 por 1", seconds=3)
    got = _suggest(service, ask)
    assert got.texts == (fits,)
    assert got.prompt_version == "clip-texto-pantalla-v3"
    assert got.seconds_estimate is None


def test_the_on_screen_text_never_carries_an_emoji_and_never_passes_120() -> None:
    with_emoji = "Copa de mango 🍨"
    long_one = "a" * 121
    factory = FakeFactory(response(ct.ClipTextTarget.ON_SCREEN, with_emoji, long_one, ""))
    service, _, _ = _service(factory)
    ask = ct.ClipTextAsk(ct.ClipTextTarget.ON_SCREEN, about="copa de mango")
    assert _code(service, ask) == ct.TEXT_SUGGESTION_FAILED


# -- the caption -----------------------------------------------------------------------------


def test_the_caption_goes_through_the_brands_hard_rules() -> None:
    barato = CAPTION_OK_2.replace("tranquila", "barata y barato")
    short = "Copa de mango fresca."
    factory = FakeFactory(response(ct.ClipTextTarget.CAPTION, barato, short, CAPTION_OK))
    service, _, _ = _service(factory)
    ask = ct.ClipTextAsk(ct.ClipTextTarget.CAPTION, about="copa de mango", draft_id=DRAFT)
    got = _suggest(service, ask)
    assert got.texts == (CAPTION_OK,)  # the banned word and the too-short one are dropped
    assert got.prompt_version == "clip-caption-v3"


def test_a_caption_without_a_brand_kit_still_keeps_the_default_length() -> None:
    assert ct.caption_range(None) == (80, 600)
    ask = ct.ClipTextAsk(ct.ClipTextTarget.CAPTION, about="copa de mango", draft_id=DRAFT)
    assert ct.check_text(CAPTION_OK, ask, kit=None, owner_material="") is None
    assert "outside 80-600" in str(ct.check_text("corta", ask, kit=None, owner_material=""))
    assert ct.check_text("a" * 5000, ask, kit=None, owner_material="")


def test_a_caption_never_carries_a_hashtag_or_a_mention() -> None:
    ask = ct.ClipTextAsk(ct.ClipTextTarget.CAPTION, about="copa de mango", draft_id=DRAFT)
    kit = FakeReads().kit(tenant_id=TENANT, brand_id=BRAND)
    for bad in (CAPTION_OK + " #mango", CAPTION_OK + " @heladerialanube"):
        assert ct.check_text(bad, ask, kit=kit, owner_material="")
        assert ct.check_text(bad, ask, kit=None, owner_material="")
    assert ct.check_text(CAPTION_OK, ask, kit=kit, owner_material="") is None


def test_the_usage_row_keeps_the_draft_of_the_tap() -> None:
    reply = response(ct.ClipTextTarget.CAPTION, CAPTION_OK, "", "")
    service, ledger, _ = _service(FakeFactory(reply))
    ask = ct.ClipTextAsk(ct.ClipTextTarget.CAPTION, about="copa de mango", draft_id=DRAFT)
    _suggest(service, ask)
    (row,) = ledger.rows.values()
    assert row.draft_id == DRAFT


def test_a_caption_without_a_known_draft_is_refused() -> None:
    service, ledger, _ = _service(FakeFactory(), reads=FakeReads(draft=False))
    ask = ct.ClipTextAsk(ct.ClipTextTarget.CAPTION, about="copa", draft_id=DRAFT)
    assert _code(service, ask) == ct.DRAFT_MISSING
    no_draft = ct.ClipTextAsk(ct.ClipTextTarget.CAPTION, about="copa")
    assert _code(service, no_draft) == ct.DRAFT_MISSING
    assert ledger.rows == {}


def test_the_caption_prompt_has_the_brand_voice_and_the_length_range() -> None:
    factory = FakeFactory(
        response(ct.ClipTextTarget.CAPTION, CAPTION_OK, CAPTION_OK_2, CAPTION_OK_3)
    )
    service, _, _ = _service(factory)
    ask = ct.ClipTextAsk(
        ct.ClipTextTarget.CAPTION, text="Copa de mango", about="de la tarde", draft_id=DRAFT
    )
    got = _suggest(service, ask)
    assert got.texts == (CAPTION_OK, CAPTION_OK_2, CAPTION_OK_3)
    prompt = factory.messages.calls[0]["messages"][0]["content"]
    for part in (
        "Heladería La Nube",
        "Helados de fruta hechos cada mañana.",
        "Familias del barrio.",
        "formal→casual 70",
        "breve→extenso 30",
        "Palabras prohibidas: barato",
        "Afirmaciones prohibidas: el mejor helado del país",
        "Política de emojis: sparse",
        "entre 80 y 540 caracteres (nunca más de 600)",
        "Título del video: Copas de la tarde",
    ):
        assert part in prompt, part


# -- the empty field and the prompt ----------------------------------------------------------


def test_an_empty_field_writes_from_what_the_owner_says_and_the_product() -> None:
    factory = FakeFactory(_avatar_response())
    service, _, reads = _service(factory)
    got = _suggest(service, _avatar(text="", product_id=PRODUCT))
    assert got.texts
    prompt = factory.messages.calls[0]["messages"][0]["content"]
    assert "De qué trata: Copa de mango, hoy 2 por 1" in prompt
    assert "TEXTO QUE ESCRIBIÓ EL DUEÑO" not in prompt
    assert "Nombre: Copa de mango" in prompt
    assert "product" in reads.calls


def test_an_improved_text_sends_the_owners_own_words() -> None:
    factory = FakeFactory(_avatar_response())
    service, _, _ = _service(factory)
    _suggest(service, _avatar(text="Ven por tu copa"))
    prompt = factory.messages.calls[0]["messages"][0]["content"]
    assert (
        "TEXTO QUE ESCRIBIÓ EL DUEÑO (mejóralo y conserva su intención)\nVen por tu copa" in prompt
    )


def test_the_prompt_never_carries_a_price_or_the_palette() -> None:
    factory = FakeFactory(_avatar_response())
    service, _, _ = _service(factory)
    _suggest(service)
    sent = factory.messages.calls[0]
    text = sent["messages"][0]["content"] + str(sent["system"])
    assert "precio:" not in text.lower() and "palette" not in text.lower()
    assert "Si el dueño no escribió un precio, no digas ninguno" in str(sent["system"])


@pytest.mark.parametrize("target", list(ct.ClipTextTarget))
def test_every_system_prompt_forbids_english_invented_facts_and_names_its_tool(
    target: ct.ClipTextTarget,
) -> None:
    system = ct.SYSTEM_PROMPTS[target]
    assert "sin palabras en inglés" in system
    assert "NO inventes hechos" in system
    assert ct.TOOL_NAMES[target] in system


@pytest.mark.parametrize(("seconds", "aim"), [(2, 22), (4, 43), (9, 60), (None, 60)])
def test_the_on_screen_prompt_never_asks_for_more_than_60_characters(
    seconds: float | None, aim: int
) -> None:
    ask = ct.ClipTextAsk(ct.ClipTextTarget.ON_SCREEN, about="copa de mango", seconds=seconds)
    prompt = ct.render_request(ask, kit=None, brand_name="", product=None, draft_title="")
    assert f"Largo máximo de cada versión: {aim} caracteres" in prompt


def test_the_length_examples_grow_and_the_longest_that_fits_is_shown() -> None:
    sizes = [len(text) for text in ct._LENGTH_EXAMPLES]
    assert sizes == sorted(sizes)
    for size, text in zip(sizes, ct._LENGTH_EXAMPLES, strict=True):
        assert ct.length_example(size) == text
    assert ct.length_example(sizes[2] - 1) == ct._LENGTH_EXAMPLES[1]
    assert ct.length_example(10) == ct._LENGTH_EXAMPLES[0]


# -- the brand's own figures ----------------------------------------------------------------------


def _kit(positioning: str, audience: str = "Vecinos.") -> BrandKit:
    kit = FakeReads().kit(tenant_id=TENANT, brand_id=BRAND)
    return kit.model_copy(update={"positioning": positioning, "audience": audience})


def _figure(text: str, positioning: str, owner: str = "pan de yuca") -> str:
    stated = ct.brand_texts(_kit(positioning), "Café 1900")
    return ct.invented_figure(text, owner, brand_texts=stated, names=("Café 1900",))


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("Pan fresco desde las seis.", "Pan fresco desde las seis de la mañana."),
        ("Pan fresco desde las 6.", "Pan fresco desde las seis de la mañana."),
        ("6 de la mañana y ya hay pan.", "Desde las seis de la mañana."),
        ("Si vienes a las seis ves el horno.", "Pan desde las seis."),
        ("De 6 a 8 hay pan caliente.", "De seis a ocho."),
        ("Pan caliente, 6 a 8.", "De seis a ocho."),
        ("Abrimos a las 6 p. m.", "Desde las seis."),
        ("Elige entre 20 sabores.", "Veinte sabores."),
        ("Ya son 20 años contigo.", "Más de veinte años."),
        ("Ya son veinte años contigo.", "Más de 20 años."),
        ("Ya son 15.000 clientes.", "15 mil clientes."),
        ("Más de 20 de sabores.", "Veinte sabores."),
        ("Llévate Café 1900.", "Pan de barrio."),
        ("Café 1900 te espera.", "Pan de barrio."),
    ],
)
def test_a_figure_used_as_the_brand_uses_it_is_accepted(text: str, positioning: str) -> None:
    assert _figure(text, positioning) == ""


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("Hoy 2x1", "Atendido por dos hermanos en una casa."),
        ("Hoy 2×1", "2 hornos y 1 local."),
        ("Hoy dos por uno", "Dos hornos y un local."),
        ("20% de descuento", "Más de 20 años."),
        ("20 porciento de descuento", "Más de 20 años."),
        ("Veinte por ciento menos", "Más de 20 años."),
        ("20 off", "Más de 20 años."),
        ("Cuesta 20", "Más de 20 años."),
        ("Te regalamos 20", "Más de 20 años."),
        ("Llévate 20 gratis", "Más de 20 años."),
        ("Lleva 3 y paga 2", "3 sedes y 2 hornos."),
        ("15.000 pesos", "Almuerzos desde $15.000."),
        ("Quince mil pesos", "Almuerzos desde $15.000."),
        ("Almuerza a 15 mil", "Almuerzos desde $15.000."),
        ("Almuerza a 15.000", "Almuerzos desde $15.000."),
        ("Almuerza a 15.000", "Ya van 15 mil clientes."),
        ("20 pesos", "Cumplimos 20 pesos de historia."),
        ("8 dólares", "Somos 8 dólares."),
        ("Ven a las 20", "Más de 20 años."),
        ("Tenemos 1900 sabores", "Pan de barrio."),
    ],
)
def test_a_figure_of_the_brand_used_another_way_is_refused(text: str, positioning: str) -> None:
    assert _figure(text, positioning).endswith(" used unlike the brand")


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("Contigo desde 1990.", "Desde 1990."),
        ("Contigo desde 1990", "Desde 1990. Pan de barrio."),
        ("Te esperamos en la Calle 10.", "Local en la calle 10, barrio centro."),
        ("Toma la línea 123.", "Junto a la línea 123."),
        ("Abierto 24/7.", "Atención 24/7."),
        ("Camisetas 100% algodón.", "Ropa 100% algodón."),
        ("Camisetas 100 por ciento de algodón.", "Ropa 100% algodón."),
        ("Prueba 20 sabores.", "Hay 20 deliciosos sabores."),
        ("Prueba 20 deliciosos sabores.", "Veinte sabores."),
        ("Abrimos a las 6 de la mañana.", "Desde las 6 am."),
        ("De 6 a 8 de la noche.", "De seis a ocho p. m."),
        ("Son 20 años de garantía.", "20 años de garantía."),
    ],
)
def test_an_identical_use_of_the_brands_figure_is_accepted(text: str, positioning: str) -> None:
    assert _figure(text, positioning) == ""


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("Almuerza a 15.000 cada uno", "Ya van 15 mil clientes."),
        ("Almuerza a 15.000 todos los días", "Ya van 15 mil clientes."),
        ("Almuerza a 15.000 diarios", "Ya van 15 mil clientes."),
        ("Desde 15.000", "Desde 15.000 clientes."),
        ("Cuesta 20", "Cuesta 20 años aprenderlo."),
        ("Calle 10 sabores", "Local en la calle 10."),
        ("20% algodón", "Más de 20 años."),
        ("100% de descuento", "100% de descuento."),
        ("100% menos", "100% algodón."),
        ("A las 6 de la tarde", "Desde las seis de la mañana."),
        ("A las 6 pm", "Desde las 6 am."),
        ("De 6 a 8 de la mañana", "De seis a ocho de la noche."),
        ("20 años gratis", "Más de 20 años."),
        ("20 años de garantía", "Más de 20 años."),
        ("20 sabores", "20 años. Sabores de siempre."),
        ("24/7 pesos", "Atención 24/7."),
    ],
)
def test_a_use_that_only_looks_alike_is_refused(text: str, positioning: str) -> None:
    assert _figure(text, positioning)


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("Contigo desde 1990", "Desde 1990."),
        ("Abrimos 6:30", "Abrimos 6:30."),
        ("A las 6:30 de la mañana", "Desde las 6:30 am."),
        ("De 6:30 a 8:00", "De 6:30 a 8:00."),
        ("Fundada en 1990", "Fundados en 1990."),
        ("Atención 24 / 7", "Atención 24/7."),
        ("Atención 24/7", "Atención 24 / 7."),
        ("Para niños de 5 y 6 años", "De 5 a 6 años."),
    ],
)
def test_years_times_and_same_expressions_of_the_brand_are_accepted(
    text: str, positioning: str
) -> None:
    assert _figure(text, positioning) == ""


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("Desde 5000", "Desde 5000 el almuerzo."),
        ("Desde 1500", "Desde 1500 el almuerzo."),
        ("Desde 2999", "Desde 2999 el almuerzo."),
        ("Abrimos 6:30", "Abrimos 6:00."),
        ("Abrimos a las 6", "Abrimos a las 6:30."),
        ("A las 6:30 de la tarde", "Desde las 6:30 de la mañana."),
        ("Cuesta 6:30", "6 sedes y 30 años."),
        ("Hornos en 1990", "Fundados en 1990."),
        ("Promo 24/7", "Atención 24/7."),
        ("24/7 gratis", "Atención 24/7."),
        ("Menú: 24/7", "Atención 24/7."),
        ("Combo de 10% algodón", "Ropa 10% algodón."),
        ("10% algodón gratis", "Ropa 10% algodón."),
        ("Ahorra 10% algodón", "Ropa 10% algodón."),
        ("Combo 15", "Combo 15 de la casa."),
        ("Ahorra 15", "Ahorra 15 minutos."),
    ],
)
def test_years_times_and_expressions_that_only_look_alike_are_refused(
    text: str, positioning: str
) -> None:
    assert _figure(text, positioning)


def test_a_time_the_owner_gave_is_not_judged() -> None:
    assert _figure("Abrimos 6:30", "Pan de barrio.", "abrimos 6:30") == ""


def test_a_one_word_name_with_digits_is_part_of_the_name() -> None:
    stated = ct.brand_texts(None, "Studio54")
    assert (
        ct.invented_figure("Ven a Studio54", "pan", brand_texts=stated, names=("Studio54",)) == ""
    )
    assert ct.invented_figure("Paga 54", "pan", brand_texts=stated, names=("Studio54",))


@pytest.mark.parametrize("answer", ["texto suelto", ["a"], None])
def test_an_answer_that_is_not_an_object_fails_and_counts(answer: Any) -> None:
    reply = _avatar_response()
    reply.content[0].input = answer
    service, ledger, _ = _service(FakeFactory(reply))
    assert _code(service) == ct.TEXT_SUGGESTION_FAILED
    assert len(ledger.rows) == 1


def test_a_figure_the_brand_never_writes_is_plainly_invented() -> None:
    assert _figure("Abrimos a las 7", "Desde las seis.") == "7"


def test_what_the_owner_gave_is_not_restricted() -> None:
    assert _figure("Hoy 20% de descuento", "Más de 20 años.", "20% de descuento") == ""
    assert _figure("Hoy 2x1", "Atendido por dos hermanos.", "dos por uno") == ""


def test_the_name_the_category_and_the_audience_count_as_the_brands() -> None:
    kit = _kit("Pan.", "Niños de 5 años.")
    ask = ct.ClipTextAsk(ct.ClipTextTarget.ON_SCREEN, about="pan")

    def check(text: str, **kw: str) -> str | None:
        return ct.check_text(text, ask, kit=kit, owner_material="pan", **kw)

    assert check("Para peques de 5 años") is None
    assert check("Café 1900", brand_name="Café 1900") is None
    assert check("Conoce la Línea 80", category="Línea 80") is None
    assert check("Café 1900") == "invented figure 1900"
    assert check("1900 gratis", brand_name="Café 1900")


def test_a_currency_symbol_only_the_brand_has_is_still_invented() -> None:
    assert _figure("Pan a $2", "Todo el pan a $2.") == "currency"
    assert _figure("Pan a $2", "Todo el pan a $2.", "vale $2") == ""


def test_the_brands_figure_keeps_the_approach_through_the_service() -> None:
    reads = FakeReads()
    reads.brand_name = lambda **_kw: "Café 1900"  # type: ignore[method-assign]
    text = "Café 1900: tu copa te espera."
    service, _, _ = _service(FakeFactory(_avatar_response(text, "", "")), reads=reads)
    assert _suggest(service, _avatar(about="copa de mango")).texts == (text,)


def test_the_prompts_keep_names_and_say_what_is_not_an_added_fact() -> None:
    for target in ct.ClipTextTarget:
        assert "Los nombres del negocio y de los productos se dejan" in ct.SYSTEM_PROMPTS[target]
        facts = ct.text_tool(target)["input_schema"]["properties"]["added_facts"]
        assert "datos de la marca no es un hecho agregado" in facts["description"]
    hook = dict(ct.APPROACHES[ct.ClipTextTarget.AVATAR_SCRIPT])["con_gancho"]
    assert "no empieces con «¿Sabes…?»" in hook


# -- invented figures and facts ------------------------------------------------------------------


def test_a_figure_that_is_not_in_the_owners_material_drops_the_approach() -> None:
    invented = "Hoy tu copa cuesta 15 mil pesos."
    ok = "Hoy es 2 por 1, ven ya."
    factory = FakeFactory(_avatar_response(invented, ok, ""))
    service, _, _ = _service(factory)
    got = _suggest(service)
    assert got.texts == (ok,)  # 2 is in what the owner said


def test_a_figure_the_owner_gave_is_allowed_and_a_currency_symbol_is_not() -> None:
    assert ct.invented_figure("Son 22.000 pesos", "La copa vale 22 000") == ""
    assert ct.invented_figure("Son 22 mil", "La copa vale 22000") == ""
    assert ct.invented_figure("Son $5", "Hay 5 copas") == "currency"
    assert ct.invented_figure("Son $5", "La copa vale 5") == ""  # «$» says no other currency
    assert ct.invented_figure("Abrimos a las 7", "Abrimos temprano") == "7"


def test_a_quantity_written_in_words_is_checked_by_value() -> None:
    invented = "Hoy tienes treinta por ciento de descuento."
    assert ct.invented_figure(invented, "Copa de mango") == "30"
    assert ct.invented_figure(invented, "Promoción: treinta por ciento de descuento") == ""
    assert ct.invented_figure("Cuesta veintidós mil pesos", "Copa de mango") == "22000"
    assert ct.invented_figure("Cuesta veintidós mil pesos", "valen 22 000") == ""
    assert ct.invented_figure("Ahora cuarenta y cinco por ciento", "descuento de 40%") == "45"
    factory = FakeFactory(_avatar_response(invented, FITS, ""))
    service, _, _ = _service(factory)
    assert _suggest(service).texts == (FITS,)


@pytest.mark.parametrize(
    ("text", "owner"),
    [
        ("Dos por uno los martes", "2x1 los martes"),
        ("Veinte por ciento de descuento", "Promoción 20% de descuento"),
        ("Abrimos a las seis de la mañana", "Abrimos a las 6"),
        ("Cuarenta y cinco por ciento", "descuento 45%"),
        ("Ven con tus dos amigos", "Copa de mango"),
        ("Entre los dos, escoge tu copa", "Copa de mango"),
        ("Ven con un amigo", "Copa de mango"),
        ("Mil gracias por venir", "Copa de mango"),
        ("Hoy, mil sabores", "Copa de mango"),
        ("Llévate las dos tortas", "Copa de mango"),
        ("Las tres recetas de la abuela", "Copa de mango"),
        ("Te regalamos dos copas", "regalamos 2 copas"),
        ("Listo en cuarenta y cinco minutos", "Listo en 45 min"),
        ("Los primeros diez clientes", "los primeros 10"),
    ],
)
def test_the_same_figure_in_words_or_digits_is_not_invented(text: str, owner: str) -> None:
    assert ct.invented_figure(text, owner) == ""


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Te regalamos dos copas", "2"),
        ("Listo en cuarenta y cinco minutos", "45"),
        ("Los primeros diez clientes", "10"),
        ("Dos mil quinientos pesos", "2500"),
        ("Por mil pesos te llevas la copa", "1000"),
        ("Abrimos desde las ocho", "8"),
        ("Cerramos a las ocho de la noche", "8"),
        ("Las ocho de la noche es nuestra hora", "8"),
    ],
)
def test_an_invented_figure_in_words_next_to_its_sign_is_found(text: str, value: str) -> None:
    assert ct.invented_figure(text, "Copa de mango") == value


@pytest.mark.parametrize(
    "text",
    [
        "Regálate un momento para ti",
        "Llévate una caja hoy",
        "Te regalamos una sonrisa",
        "Llévate uno",
    ],
)
def test_an_article_after_a_giving_word_is_not_a_figure(text: str) -> None:
    assert ct.invented_figure(text, "pan de yuca recién horneado") == ""


def test_one_with_a_sign_after_it_is_still_a_figure() -> None:
    assert ct.invented_figure("Llévate uno gratis", "pan de yuca recién horneado") == "1"


def test_figures_in_words_count_only_next_to_a_quantity_sign() -> None:
    assert ct.invented_figure("Dos por uno hoy", "Copa de mango") == "2"
    assert ct.invented_figure("Abrimos a las siete", "Copa de mango") == "7"
    assert ct.invented_figure("Ven con dos amigas y tres primos", "Copa de mango") == ""
    assert ct.invented_figure("Son quince pesos", "Copa de mango") == "15"


def test_every_figure_invented_fails_and_counts() -> None:
    bad = "Pagas 50 y llevas dos copas."
    service, ledger, _ = _service(FakeFactory(_avatar_response(bad, bad + "!", "")))
    assert _code(service) == ct.TEXT_SUGGESTION_FAILED
    assert len(ledger.rows) == 1


def test_a_listed_added_fact_fails_the_whole_tap() -> None:
    reply = response(ct.ClipTextTarget.AVATAR_SCRIPT, FITS, FITS_TOO, "", facts=["horario"])
    service, ledger, _ = _service(FakeFactory(reply))
    assert _code(service) == ct.TEXT_SUGGESTION_FAILED
    assert len(ledger.rows) == 1


def test_a_model_refusal_fails_and_the_billed_turn_stays() -> None:
    service, ledger, _ = _service(FakeFactory(refusal_response()))
    assert _code(service) == ct.TEXT_SUGGESTION_FAILED
    (row,) = ledger.rows.values()
    assert row.input_tokens == 900


def test_the_same_text_the_owner_wrote_or_a_repeat_is_not_a_suggestion() -> None:
    reply = _avatar_response(FITS, FITS, FITS_TOO)
    service, _, _ = _service(FakeFactory(reply))
    got = _suggest(service, _avatar(text=FITS_TOO))
    assert got.texts == (FITS,)


def test_the_answer_is_normalized_without_quotes_or_extra_spaces() -> None:
    assert ct.normalize_text("  «Pasa   hoy\npor   tu copa»  ", ct.ClipTextTarget.ON_SCREEN) == (
        "Pasa hoy por tu copa"
    )
    caption = ct.normalize_text("Hola   mundo\n\n\n\nAdiós ", ct.ClipTextTarget.CAPTION)
    assert caption == "Hola mundo\n\nAdiós"


# -- the refusals ---------------------------------------------------------------------------------


@pytest.mark.parametrize("env", [{}, {ct.SWITCH: "off"}, {ct.SWITCH: ""}, {ct.SWITCH: "no"}])
def test_the_switch_off_refuses_before_reading_anything(env: dict[str, str]) -> None:
    factory = FakeFactory(_avatar_response())
    service, ledger, reads = _service(factory, env=env)
    assert _code(service) == ct.SWITCHED_OFF
    assert reads.calls == [] and ledger.rows == {} and factory.messages.calls == []


def test_nothing_to_use_is_refused_before_reading_or_paying() -> None:
    service, ledger, reads = _service(FakeFactory())
    assert _code(service, _avatar(about="  ", text="")) == ct.TEXT_NOTHING_TO_USE
    assert reads.calls == [] and ledger.rows == {}


def test_a_draft_without_a_title_and_nothing_else_has_nothing_to_use() -> None:
    reads = FakeReads()
    reads.draft_title = lambda **_kw: ""  # type: ignore[method-assign]
    service, ledger, _ = _service(FakeFactory(), reads=reads)
    ask = ct.ClipTextAsk(ct.ClipTextTarget.ON_SCREEN, draft_id=DRAFT)
    assert _code(service, ask) == ct.TEXT_NOTHING_TO_USE
    assert ledger.rows == {}


def test_a_missing_product_or_draft_is_refused_before_any_spend() -> None:
    service, ledger, _ = _service(FakeFactory(), reads=FakeReads(product=False))
    assert _code(service, _avatar(product_id=PRODUCT)) == ct.PRODUCT_MISSING
    service, ledger, _ = _service(FakeFactory(), reads=FakeReads(draft=False))
    assert _code(service, _avatar(draft_id=DRAFT)) == ct.DRAFT_MISSING
    assert ledger.rows == {}


def test_no_key_refuses_before_any_reservation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(claude_tools.API_KEY_ENV)
    factory = FakeFactory(_avatar_response())
    service, ledger, _ = _service(factory)
    assert _code(service) == ct.TEXT_SUGGESTION_UNAVAILABLE
    assert ledger.rows == {} and factory.messages.calls == []


@pytest.mark.parametrize(
    "error",
    [
        type("APIStatusError", (Exception,), {})("500 from the API"),
        type("BadRequestError", (Exception,), {})("400"),
    ],
)
def test_an_unbilled_error_gives_the_reservation_back_and_the_tap_may_ask_again(
    error: Exception,
) -> None:
    factory = FakeFactory(error, _avatar_response())
    service, ledger, _ = _service(factory)
    assert _code(service, request="tap-1") == ct.TEXT_SUGGESTION_UNAVAILABLE
    assert ledger.rows == {} and ledger.spent_usd == 0
    assert _suggest(service, request="tap-1").texts  # the same tap is not «repeated»


def test_a_timeout_may_have_billed_so_the_bound_stays() -> None:
    connection = type("APIConnectionError", (Exception,), {})
    timeout = type("APITimeoutError", (connection,), {})("timed out")
    service, ledger, _ = _service(FakeFactory(timeout))
    assert _code(service) == ct.TEXT_SUGGESTION_UNAVAILABLE
    (row,) = ledger.rows.values()
    assert row.cost_usd == ct.TEXT_MAX_USD  # an overcount, never an undercount


def test_the_brand_dollar_cap_refuses_before_the_call() -> None:
    ledger = MemorySuggestionLedger(subject_cap=10, business_cap=30, remaining_usd=Decimal("0.01"))
    factory = FakeFactory(_avatar_response())
    service, ledger, _ = _service(factory, ledger=ledger)
    assert _code(service) == ct.TEXT_BUDGET_CAP
    assert factory.messages.calls == [] and ledger.rows == {}


def test_the_eleventh_suggestion_of_a_text_is_refused() -> None:
    service, ledger, _ = _service(FakeFactory(*[_avatar_response() for _ in range(11)]))
    for _ in range(10):
        _suggest(service)
    assert _code(service) == ct.TEXT_DAILY_CAP
    assert len(ledger.rows) == 10


def test_the_business_cap_is_shared_by_the_three_targets_and_made_up_keys() -> None:
    targets = list(ct.ClipTextTarget)
    replies = {
        ct.ClipTextTarget.AVATAR_SCRIPT: _avatar_response(),
        ct.ClipTextTarget.ON_SCREEN: response(
            ct.ClipTextTarget.ON_SCREEN, "Hola hoy", "Ven ya", ""
        ),
        ct.ClipTextTarget.CAPTION: response(ct.ClipTextTarget.CAPTION, CAPTION_OK, "", ""),
    }
    service, ledger, _ = _service(FakeFactory(*[replies[targets[i % 3]] for i in range(31)]))
    for i in range(30):
        target = targets[i % 3]
        ask = ct.ClipTextAsk(target, about="copa de mango", seconds=5, draft_id=DRAFT)
        _suggest(service, ask, subject=uuid4())
    ask = ct.ClipTextAsk(targets[0], about="copa de mango", seconds=5)
    assert _code(service, ask, subject=uuid4()) == ct.TEXT_BUSINESS_DAILY_CAP
    assert len(ledger.rows) == 30


def test_left_today_is_the_lower_of_both_caps_and_the_words_say_which() -> None:
    service, _, _ = _service(FakeFactory(*[_avatar_response() for _ in range(9)]))
    for _ in range(8):
        _suggest(service)
    got = _suggest(service)
    assert (got.left_today, got.subject_cap_binds) == (1, True)
    assert got.left_today_text == "Te queda 1 sugerencia para este texto hoy."
    assert (
        ct.left_today_text(0, subject=False)
        == "Ya no te quedan sugerencias hoy. Mañana tienes más."
    )
    assert "otro" in ct.left_today_text(0, subject=True)
    assert ct.left_today_text(5) == "Te quedan 5 sugerencias hoy."


def test_a_double_tap_calls_the_model_once() -> None:
    factory = FakeFactory(_avatar_response(), _avatar_response())
    service, ledger, _ = _service(factory)
    _suggest(service, request="tap")
    assert _code(service, request="tap") == ct.SUGGESTION_REPEATED
    assert len(factory.messages.calls) == 1 and len(ledger.rows) == 1


def test_the_row_id_is_one_per_business_text_and_tap() -> None:
    one = ct.usage_event_id(TENANT, SUBJECT, "a")
    assert one == ct.usage_event_id(TENANT, SUBJECT, "a")
    assert one != ct.usage_event_id(TENANT, SUBJECT, "b")
    assert one != ct.usage_event_id(TENANT, uuid4(), "a")
    assert one != ct.usage_event_id(uuid4(), SUBJECT, "a")
    assert one != cl.usage_event_id(TENANT, SUBJECT, "a")  # apart from the character's


@pytest.mark.parametrize("key", ["", "  ", "k" * 101])
def test_a_bad_request_key_is_a_programming_error(key: str) -> None:
    service, _, _ = _service(FakeFactory())
    with pytest.raises(ValueError, match="request_key"):
        _suggest(service, request=key)


def test_only_spanish_is_suggested() -> None:
    service, _, _ = _service(FakeFactory())
    with pytest.raises(ValueError, match="Spanish"):
        _suggest(service, _avatar(language="en"))


def test_a_failed_default_client_is_the_one_without_retries() -> None:
    assert ct.ClipTextService.__init__.__kwdefaults__["client_factory"] is cl.no_retry_client


# -- the Spanish words -----------------------------------------------------------------------------


def test_every_refusal_code_has_spanish_words_and_none_is_english_or_technical() -> None:
    codes = {
        ct.SWITCHED_OFF,
        ct.TEXT_NOTHING_TO_USE,
        ct.AVATAR_SECONDS,
        ct.PRODUCT_MISSING,
        ct.DRAFT_MISSING,
        ct.TEXT_DAILY_CAP,
        ct.TEXT_BUSINESS_DAILY_CAP,
        ct.TEXT_BUDGET_CAP,
        ct.SUGGESTION_REPEATED,
        ct.TEXT_SUGGESTION_FAILED,
        ct.TEXT_SUGGESTION_UNAVAILABLE,
    }
    assert set(ct.REFUSAL_TEXT) == codes and len(codes) == 11
    for code, words in ct.REFUSAL_TEXT.items():
        refused = ct.ClipTextRefused(code, "raw detail")
        assert isinstance(refused, ClipAvatarRefused)
        assert refused.owner_message == words and "raw detail" not in words
        for banned in ("token", "prompt", "error", "API", "HTTP", "draft", "Brand Kit"):
            assert banned not in words, (code, banned)
    assert ct.REFUSAL_TEXT[ct.TEXT_DAILY_CAP].startswith("Ya usaste las 10 sugerencias")
    assert ct.REFUSAL_TEXT[ct.TEXT_BUSINESS_DAILY_CAP].startswith("Ya usaste tus 30")
    assert "1 a 30 segundos" in ct.REFUSAL_TEXT[ct.AVATAR_SECONDS]


# -- the schema's provenance fields ---------------------------------------------------------------


def test_a_text_without_provenance_serializes_as_it_always_did() -> None:
    layer = VideoTextLayer(text="Hola")
    assert "suggested" not in layer.model_dump() and "prompt_version" not in layer.model_dump()
    assert VideoTextLayer.model_validate(layer.model_dump()) == layer


def test_a_suggested_text_keeps_its_light_provenance_mark() -> None:
    layer = VideoTextLayer(text="Hola", suggested=True, prompt_version="clip-texto-pantalla-v3")
    dumped = layer.model_dump()
    assert dumped["suggested"] is True and dumped["prompt_version"] == "clip-texto-pantalla-v3"
    assert VideoTextLayer.model_validate(dumped) == layer


def test_an_avatar_request_reads_as_before_and_may_carry_the_mark() -> None:
    old = AvatarBlockRequest(kind="animated", script="Hola, soy yo.")
    assert (old.script_suggested, old.script_prompt_version) == (False, None)
    marked = AvatarBlockRequest(
        kind="animated",
        script="Hola, soy yo.",
        script_suggested=True,
        script_prompt_version="clip-guion-v3",
    )
    assert marked.script_prompt_version == "clip-guion-v3"


# -- the owner's data is kept (v3) and the figure checks behind it ------------------------------


@pytest.mark.parametrize("target", list(ct.ClipTextTarget))
def test_every_prompt_asks_to_keep_the_owners_data_and_to_name_the_business(
    target: ct.ClipTextTarget,
) -> None:
    prompt = ct.SYSTEM_PROMPTS[target]
    screen = target is ct.ClipTextTarget.ON_SCREEN
    # one rule or the other, never both: an on-screen text has one order of what goes in
    assert ("consérvalo igual en las tres versiones" in prompt) is not screen
    named = "Cada versión nombra el producto, el servicio o lo que hace el negocio"
    assert (named in prompt) is not screen
    order = "primero el precio o la promoción, luego la fecha o el horario, luego el producto"
    assert (order in prompt) is screen
    assert "si no escribió ninguno, lo que cuenta de su video" in prompt


def _missing(owner: str, version: str) -> list[tuple[str, str]]:
    return [(d.kind.value, d.text) for d in ct.missing_owner_data(owner, version)]


@pytest.mark.parametrize(
    ("owner", "version"),
    [
        ("Almuerzo a 25.000", "Almuerza por $25.000"),
        ("Almuerzo a $25.000", "Almuerza por 25 mil"),
        ("Almuerzo a 25 mil", "Almuerza por veinticinco mil pesos"),
        ("Corte 8 dólares", "El corte vale ocho dólares"),
        ("Abrimos 6 pm", "Desde las 6:00 pm"),
        ("Abrimos 6:30", "Abrimos a las seis y media"),
        ("De 8 a 5:30", "De 8:00 a 5:30"),
        ("Hoy 2x1", "Hoy dos por uno"),
        ("Lleva 3 y paga 2", "Lleva tres, paga dos"),
        ("20% de descuento", "veinte por ciento menos"),
        ("Envío gratis", "El envío va gratis"),
        ("El sábado 15 de agosto", "Este sábado quince de agosto"),
        ("Los sábados hay música", "Música cada sábado"),
        ("Camisetas 100% algodón para 20 personas", "Ropa de algodón"),
        ("Ya van 15.000 clientes", "Ven a vernos"),
        ("Las hacemos una por una", "Ven a vernos"),
    ],
)
def test_the_same_datum_however_written_is_not_missing(owner: str, version: str) -> None:
    assert _missing(owner, version) == []


@pytest.mark.parametrize(
    ("owner", "lost"),
    [
        ("Almuerzo a $25.000 hoy", [("price", "$25.000")]),
        ("Corte por 8 dólares", [("price", "8 dólares")]),
        ("Solo por veinticinco mil", [("price", "veinticinco mil")]),
        ("Hoy 2x1 en copas", [("promo", "2x1")]),
        ("Lleva 3 y paga 2", [("promo", "Lleva 3 y paga 2")]),
        ("20% de descuento", [("promo", "20% de descuento")]),
        ("Envío GRATIS", [("promo", "GRATIS")]),
        ("Te esperamos el Sábado", [("date", "Sábado")]),
        ("Hasta el 15 de agosto", [("date", "15 de agosto")]),
        ("Promo 15/08", [("date", "15/08")]),
        ("Este fin de semana", [("date", "fin de semana")]),
        ("Abrimos a las seis y media", [("schedule", "seis y media")]),
        ("Atendemos 6 p. m.", [("schedule", "6 p. m.")]),
        ("De 8 a 5", [("schedule", "8 a 5")]),
    ],
)
def test_a_datum_a_version_does_not_say_is_listed_as_the_owner_wrote_it(
    owner: str, lost: list[tuple[str, str]]
) -> None:
    assert _missing(owner, "Ven a conocernos") == lost


def test_another_hour_or_part_of_the_day_is_not_the_owners() -> None:
    assert _missing("Abrimos 6 pm", "Desde las 6 de la mañana")
    assert _missing("Abrimos 6:30", "Abrimos a las 6")


def test_a_version_that_loses_data_is_kept_and_goes_after_the_complete_ones() -> None:
    lost, full = "Ven por tu copa hoy", "Tu copa de mango a 8 dólares"
    factory = FakeFactory(response(ct.ClipTextTarget.ON_SCREEN, lost, full, ""))
    service, _, _ = _service(factory)
    ask = ct.ClipTextAsk(ct.ClipTextTarget.ON_SCREEN, text="Copa de mango 8 dólares")
    got = _suggest(service, ask)
    assert got.texts == (full, lost)
    assert got.approaches == ("llamado", "corto")
    assert got.missing == ((), (ct.OwnerDatum(ct.OwnerDatumKind.PRICE, "8 dólares"),))


def test_data_of_about_is_missing_beside_the_text_too() -> None:
    factory = FakeFactory(response(ct.ClipTextTarget.ON_SCREEN, "Tu copa a 8 dólares", "", ""))
    service, _, _ = _service(factory)
    ask = ct.ClipTextAsk(
        ct.ClipTextTarget.ON_SCREEN, text="Copa de mango 8 dólares", about="Hoy 2x1"
    )
    assert _suggest(service, ask).missing == ((ct.OwnerDatum(ct.OwnerDatumKind.PROMO, "2x1"),),)


@pytest.mark.parametrize(
    "text",
    [
        "Almuerzo 15.000",
        "Almuerzo por 15 mil",
        "Almuerzo a quince mil",
    ],
)
def test_a_price_the_owner_did_not_write_is_dropped_even_when_the_brand_states_it(
    text: str,
) -> None:
    positioning = "Almuerzo 15.000 para todos."
    assert _figure(text, positioning).endswith(" used unlike the brand")
    assert _figure(text, positioning, "almuerzo a 15.000") == ""


@pytest.mark.parametrize(
    ("text", "positioning", "owner"),
    [
        ("Abrimos a las seis y media", "Abrimos a las 6:30.", ""),
        ("Abrimos a las 6:30", "Abrimos a las seis y media.", ""),
        ("Desde las seis y treinta de la mañana", "Desde las 6:30 am.", ""),
        ("De 8 a 5:30", "De 8:00 a 5:30.", ""),
        ("De seis y media a once", "De 6:30 a 11.", ""),
        ("De 8:00 a 5:30", "De ocho a cinco y media.", ""),
        ("Te esperamos 6:00 pm", "Pan de barrio.", "abrimos 6 pm"),
        ("A las seis y cuarto", "Pan de barrio.", "a las 6:15"),
        ("Menú 100% vegetal", "Cocina 100% vegetal.", ""),
        ("Solo 100% algodón", "Ropa 100% algodón.", ""),
        ("Contigo desde 2000", "Contigo desde 2000.", ""),
        ("Contigo desde 2000 en el barrio", "Contigo desde 2000.", ""),
    ],
)
def test_minutes_in_words_compositions_and_since_years_are_accepted(
    text: str, positioning: str, owner: str
) -> None:
    assert _figure(text, positioning, owner or "pan") == ""


@pytest.mark.parametrize(
    ("text", "positioning"),
    [
        ("A las seis y media", "Abrimos a las 6."),
        ("A las seis y cuarto", "Abrimos a las 6."),
        ("Oferta 24/7", "Atención 24/7."),
        ("Ofertas 24/7", "Atención 24/7."),
        ("Descuento 24/7", "Atención 24/7."),
        ("Bono 24/7", "Atención 24/7."),
        ("24/7 y gratis", "Atención 24/7."),
        ("Combos 24/7", "Atención 24/7."),
        ("Descuento de 100% algodón", "Ropa 100% algodón."),
        ("Oferta 15", "Oferta 15 de la casa."),
        ("Promo 6:30", "Abrimos 6:30."),
        ("Promo a las 6:30", "Abrimos 6:30."),
        ("Empanadas desde 2000", "Contigo desde 2000."),
        ("Desde 2000 el almuerzo", "Contigo desde 2000."),
        ("Desde 1990 el almuerzo", "Contigo desde 2000."),
    ],
)
def test_deals_other_minutes_and_prices_from_are_refused(text: str, positioning: str) -> None:
    assert _figure(text, positioning)
