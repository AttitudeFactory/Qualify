"""Order-form spec and Flow JSON compiler (m-25379644). Offline, pure."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from qualify_api.whatsapp import flow_builder as fb
from qualify_api.whatsapp.orders import FLOW_DELIVERY_LABELS, MAX_FLOW_PRODUCT_CHARS

FIXTURES = Path(__file__).parent / "fixtures" / "whatsapp"
#: Built from the m-25362552 capture's keys and option ids: no live Flow JSON was stored.
EXPECTED = FIXTURES / "flow_default_order_v1.json"
CAPTURE = Path(__file__).parents[2] / "shared/tests/fixtures/whatsapp_nfm_reply_doc.json"
ALL_KINDS = "product quantity delivery address datetime name phone text choice checkbox".split()


def _field(kind: str, **extra: Any) -> dict[str, Any]:
    options = {"options": ["Uno", "Dos"]} if kind == "choice" else {}
    return {"kind": kind, "label": "Dato", "required": True, **options, **extra}


def _draft(*screens: list[dict[str, Any]]) -> dict[str, Any]:
    return {"screens": [{"title": "Pedido", "fields": fields} for fields in screens]}


BASE = [_field("product"), _field("quantity")]


def _complete_payload(flow: dict[str, Any]) -> dict[str, str]:
    return flow["screens"][-1]["layout"]["children"][-1]["on-click-action"]["payload"]


def test_default_form_compiles_to_the_expected_flow_json() -> None:
    flow = fb.compile_spec(fb.load_default_spec())
    assert flow == json.loads(EXPECTED.read_text(encoding="utf-8"))


def test_default_form_answers_with_the_live_verified_keys_and_ids() -> None:
    capture = json.loads(CAPTURE.read_text(encoding="utf-8"))
    reply = capture["entry"][0]["changes"][0]["value"]["messages"][0]["interactive"]["nfm_reply"]
    flow = fb.compile_spec(fb.load_default_spec())
    captured = set(json.loads(reply["response_json"])) - {"flow_token"}
    assert set(_complete_payload(flow)) == captured | {"direccion"}  # added after the capture
    delivery = flow["screens"][0]["layout"]["children"][2]["data-source"]
    assert [o["id"] for o in delivery] == list(FLOW_DELIVERY_LABELS)
    assert [o["title"] for o in delivery] == list(FLOW_DELIVERY_LABELS.values())


def test_a_draft_of_the_default_form_gets_the_same_keys_and_hash() -> None:
    draft = fb.load_default_spec().to_dict()
    del draft["spec_version"]
    for screen in draft["screens"]:
        del screen["id"]
        for item in screen["fields"]:
            del item["key"]
    assert fb.build_spec(draft) == fb.load_default_spec()


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_every_kind_compiles_to_a_component(kind: str) -> None:
    fields = BASE if kind in ("product", "quantity") else [*BASE, _field(kind)]
    spec = fb.build_spec(_draft(fields))
    children = fb.compile_spec(spec)["screens"][0]["layout"]["children"]
    by_name = {c["name"]: c for c in children[:-1]}
    item = next(f for f in spec.screens[0].fields if f.kind == kind)
    assert by_name[item.key]["type"] in {
        "TextInput",
        "TextArea",
        "RadioButtonsGroup",
        "DatePicker",
        "OptIn",
    }
    assert ("data-source" in by_name[item.key]) == (kind in ("delivery", "choice"))
    assert fb.parse_spec(spec.to_dict()) == spec


def test_keys_are_assigned_and_later_screens_carry_earlier_values() -> None:
    spec = fb.build_spec(_draft(BASE, [_field("address"), _field("text"), _field("checkbox")]))
    assert [f.key for s in spec.screens for f in s.fields] == [
        "producto",
        "cantidad",
        "direccion",
        "extra_1",
        "extra_2",
    ]
    flow = fb.compile_spec(spec)
    first, last = flow["screens"]
    assert first["layout"]["children"][-1]["on-click-action"]["next"]["name"] == last["id"]
    assert "terminal" not in first and last["terminal"] is True
    assert _complete_payload(flow) == {
        "producto": "${screen.PASO_A.form.producto}",
        "cantidad": "${screen.PASO_A.form.cantidad}",
        "direccion": "${form.direccion}",
        "extra_1": "${form.extra_1}",
        "extra_2": "${form.extra_2}",
    }


@pytest.mark.parametrize(
    ("field", "code"),
    [
        (_field("signature"), "unknown_kind"),
        (_field("text", key="notas"), "owner_key_not_allowed"),
        (_field("text", label="x" * 21), "label_too_long"),
        (_field("text", label="${data.x}"), "label_reserved_chars"),
        (_field("text", label=" "), "label_missing"),
        (_field("text", required="yes"), "required_not_boolean"),
        (_field("text", options=["a"]), "options_not_allowed"),
        (_field("text", color="red"), "unknown_attribute"),
        (_field("choice", options=[]), "options_missing"),
        (_field("choice", options=["a"] * 2), "duplicate_option"),
        (_field("choice", options=[str(i) for i in range(21)]), "too_many_options"),
        (_field("choice", options=["x" * 31]), "option_too_long"),
        (_field("product"), "duplicate_kind"),
        (_field("text", label="a\nb"), "label_reserved_chars"),
        (_field("text", label="a\x00b"), "label_reserved_chars"),
        (_field("text", label="a\ud800b"), "label_reserved_chars"),
        (_field("text", label="a\u202eb"), "label_reserved_chars"),
        (_field("text", label="a\u200bb"), "label_reserved_chars"),
        (_field("text", label="a\u200db"), "label_reserved_chars"),
        (_field("text", label="\u200b\ufeff"), "label_missing"),
        (_field("choice", options=["\ud800"]), "option_missing"),
        (_field("choice", options=["Limón", "LIMO\u0301N"]), "duplicate_option"),
    ],
)
def test_a_bad_field_is_rejected_with_its_position(field: dict[str, Any], code: str) -> None:
    with pytest.raises(fb.FlowSpecError) as error:
        fb.build_spec(_draft(BASE, [field]))
    assert (error.value.code, error.value.screen, error.value.field) == (code, 1, 0)


@pytest.mark.parametrize(
    ("draft", "code"),
    [
        (_draft([_field("quantity")]), "product_missing"),
        (_draft([_field("product")]), "quantity_missing"),
        (_draft([_field("product", required=False)]), "must_be_required"),
        (_draft([*BASE, *[_field("checkbox")] * 6]), "too_many_checkboxes"),
        (_draft([*BASE, *[_field("text")] * 48]), "too_many_fields"),
        (_draft([]), "no_fields"),
        ({"screens": []}, "no_screens"),
        ({"screens": [{"title": "x" * 31, "fields": BASE}]}, "title_too_long"),
    ],
)
def test_a_bad_form_is_rejected(draft: dict[str, Any], code: str) -> None:
    with pytest.raises(fb.FlowSpecError) as error:
        fb.build_spec(draft)
    assert error.value.code == code


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"key": "extra_1"}, "invalid_key"),
        ({"key": None}, "invalid_key"),
        ({"kind": "name"}, "invalid_key"),
    ],
)
def test_a_stored_spec_with_a_wrong_key_is_rejected(patch: dict[str, Any], code: str) -> None:
    data = fb.load_default_spec().to_dict()
    data["screens"][0]["fields"][0] |= patch
    with pytest.raises(fb.FlowSpecError) as error:
        fb.parse_spec(data)
    assert error.value.code == code


@pytest.mark.parametrize("screen_id", ["SUCCESS", "PASO_1", "", None])
def test_a_stored_spec_with_a_bad_screen_id_is_rejected(screen_id: Any) -> None:
    data = fb.load_default_spec().to_dict()
    data["screens"][0]["id"] = screen_id
    with pytest.raises(fb.FlowSpecError, match="invalid_screen_id"):
        fb.parse_spec(data)


def test_spec_hash_ignores_json_key_order_and_follows_the_pipeline_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = fb.load_default_spec()
    reordered = json.loads(json.dumps(spec.to_dict(), sort_keys=True))
    before = fb.spec_hash(spec)
    assert fb.spec_hash(fb.parse_spec(reordered)) == before and len(before) == 64
    monkeypatch.setattr(fb, "PIPELINE_VERSION", "wa-flow-builder-9")
    assert fb.spec_hash(spec) != before


def test_text_is_normalised_and_emoji_sequences_survive() -> None:
    family = "\U0001f468\u200d\U0001f469\U0001f3fd\u200d\U0001f4bb"
    spec = fb.build_spec(_draft([*BASE, _field("text", label=f" Limo\u0301n {family}\n")]))
    assert spec.screens[0].fields[-1].label == f"Lim\u00f3n {family}"


def test_the_number_of_screens_is_capped() -> None:
    screens = [BASE, *[[_field("text")]] * (fb.MAX_SCREENS - 1)]
    spec = fb.build_spec(_draft(*screens))
    for build in (
        lambda: fb.build_spec(_draft(*screens, [_field("text")])),
        lambda: fb.parse_spec({**spec.to_dict(), "screens": spec.to_dict()["screens"] * 2}),
    ):
        with pytest.raises(fb.FlowSpecError, match="too_many_screens"):
            build()


def test_the_product_input_admits_what_the_order_parser_keeps() -> None:
    flow = fb.compile_spec(fb.load_default_spec())
    product = flow["screens"][0]["layout"]["children"][0]
    assert product["max-chars"] == fb.MAX_PRODUCT_CHARS == MAX_FLOW_PRODUCT_CHARS
