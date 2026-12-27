"""The order form's spec and its compiler to Flow JSON (m-25379644, WA-22b F-1).

Pure: no DB, no Meta. Design: `docs/diseno-whatsapp-flows-produccion.md` §1 and §2.
`parse_spec` validates a stored/complete spec, `build_spec` turns an owner's draft (no
keys, no screen ids) into one, `compile_spec` emits the Flow JSON of a Flow without an
endpoint, `compile_live_spec` (m-25379653) the one that asks `flow_endpoint` for products,
prices and stock, and `spec_hash` identifies what is made at Meta. Errors are `FlowSpecError`
(stable `code` + 0-based position); the Spanish wording belongs to the caller.

No Flow JSON of the m-25362552 live test is stored in the repo: the default form was built
from its captured response keys and option ids, and the compiled JSON is unverified live.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Final

#: Bump on any change to what `compile_spec` emits (it is part of `spec_hash`).
PIPELINE_VERSION: Final = "wa-flow-builder-0.1.0"
#: The same for `compile_live_spec`.
LIVE_PIPELINE_VERSION: Final = "wa-flow-live-0.3.0"
SPEC_VERSION: Final = 1
FLOW_JSON_VERSION: Final = "7.3"
#: From 4.0 Meta signs the `flow_token` for the endpoint. Unverified live.
DATA_API_VERSION: Final = "4.0"
#: The screens `flow_endpoint` answers to. `CANTIDAD` only exists in forms made with 0.1.0.
SCREEN_PRODUCT: Final = "PRODUCTO"
SCREEN_QUANTITY: Final = "CANTIDAD"
#: Their titles, which the endpoint's messages name.
TITLE_PRODUCT: Final = "Tu producto"
TITLE_QUANTITY: Final = "Cantidad"
#: The live form's first screen, where the whole order is picked.
TITLE_ORDER: Final = "Elige tus productos"
#: Products one order of the live form takes.
MAX_ORDER_LINES: Final = 15
#: The quantity that takes a product out of the order; its option's title is «Quitar».
REMOVE_QUANTITY: Final = "0"
#: The most a row's quantity offers (and Meta's options per Dropdown).
MAX_QUANTITY: Final = 200
#: What one row of the live form offers: with «Quitar», Meta's 200 options per Dropdown.
MAX_ROW_QUANTITY: Final = 199
#: An owner's screen that lost its product or quantity: its own title may name them.
TITLE_REST: Final = "Datos de tu pedido"
CHOOSE_PRODUCT: Final = "Elige de la lista lo que quieres pedir."
#: The same for the live form, which takes one product at a time.
CHOOSE_AND_ADD: Final = (
    "Elige un producto y su cantidad. Si quieres más, toca «Agregar otro» antes de elegir el "
    "siguiente."
)

# --- Meta's limits (from the docs; none verified live yet, F-7 fixes them on the test WABA)
_COMPONENTS_DOC: Final = "https://developers.facebook.com/docs/whatsapp/flows/reference/components"
#: _COMPONENTS_DOC, intro: components per screen (the footer counts). Unverified live.
MAX_COMPONENTS_PER_SCREEN: Final = 50
#: _COMPONENTS_DOC#textinput / #textarea: label. Unverified live.
MAX_TEXT_LABEL_CHARS: Final = 20
#: _COMPONENTS_DOC#radio: label, option title, options per list. Unverified live.
MAX_RADIO_LABEL_CHARS: Final = 30
MAX_OPTION_TITLE_CHARS: Final = 30
MAX_OPTIONS: Final = 20
#: _COMPONENTS_DOC#dp: DatePicker label. Unverified live.
MAX_DATE_LABEL_CHARS: Final = 40
#: _COMPONENTS_DOC#opt: OptIn content and OptIns per screen. Unverified live.
MAX_OPTIN_LABEL_CHARS: Final = 120
MAX_OPTINS_PER_SCREEN: Final = 5
#: Our own cap: the docs state no limit for a screen title. Unverified live.
MAX_SCREEN_TITLE_CHARS: Final = 30
#: Our own cap on steps.
MAX_SCREENS: Final = 8
#: What the order parser keeps (`orders.MAX_FLOW_PRODUCT_CHARS`; importing it would cycle).
#: _COMPONENTS_DOC#textinput: `max-chars` defaults to 80, no upper bound. Unverified live.
MAX_PRODUCT_CHARS: Final = 200

#: The closed list of §2.2: kind → (component, label limit).
_KINDS: Final = {
    "product": ("TextInput", MAX_TEXT_LABEL_CHARS),
    "quantity": ("TextInput", MAX_TEXT_LABEL_CHARS),
    "delivery": ("RadioButtonsGroup", MAX_RADIO_LABEL_CHARS),
    "address": ("TextArea", MAX_TEXT_LABEL_CHARS),
    # Date only by decision: Meta has no time picker.
    "datetime": ("DatePicker", MAX_DATE_LABEL_CHARS),
    "name": ("TextInput", MAX_TEXT_LABEL_CHARS),
    "phone": ("TextInput", MAX_TEXT_LABEL_CHARS),
    "text": ("TextArea", MAX_TEXT_LABEL_CHARS),
    "choice": ("RadioButtonsGroup", MAX_RADIO_LABEL_CHARS),
    "checkbox": ("OptIn", MAX_OPTIN_LABEL_CHARS),
}
#: Kinds Qualify understands by key (one of each per form); the rest are `extra_<n>`.
_FIXED_KEYS: Final = {
    "product": "producto",
    "quantity": "cantidad",
    "delivery": "entrega",
    "address": "direccion",
    "datetime": "fecha",
    "name": "nombre",
    "phone": "telefono",
}
#: A `text` field labelled «Notas» is the order's note (the key the order parser reads).
NOTES_KEY: Final = "notas"
_REQUIRED_KINDS: Final = ("product", "quantity")
_INPUT_TYPES: Final = {"product": "text", "quantity": "number", "name": "text", "phone": "phone"}
#: Ids are the ones `orders.FLOW_DELIVERY_LABELS` reads.
_DELIVERY_OPTIONS: Final = (("retiro", "Paso a recogerlo"), ("envio", "Envío a domicilio"))


class FlowSpecError(ValueError):
    """`code` is stable; `screen` / `field` are 0-based positions, `None` when not one."""

    def __init__(self, code: str, screen: int | None = None, field: int | None = None) -> None:
        super().__init__(f"{code} (screen={screen}, field={field})")
        self.code = code
        self.screen = screen
        self.field = field


@dataclass(frozen=True)
class FormField:
    key: str
    kind: str
    label: str
    required: bool
    #: `choice` only; each string is both the option's id and what the customer reads.
    options: tuple[str, ...] | None = None


@dataclass(frozen=True)
class FormScreen:
    id: str
    title: str
    fields: tuple[FormField, ...]


@dataclass(frozen=True)
class FormSpec:
    spec_version: int
    screens: tuple[FormScreen, ...]

    def to_dict(self) -> dict[str, Any]:
        """The stored shape (`whatsapp_flows.spec`), the inverse of `parse_spec`."""
        return {
            "spec_version": self.spec_version,
            "screens": [
                {
                    "id": s.id,
                    "title": s.title,
                    "fields": [
                        {
                            "key": f.key,
                            "kind": f.kind,
                            "label": f.label,
                            "required": f.required,
                            **({"options": list(f.options)} if f.options is not None else {}),
                        }
                        for f in s.fields
                    ],
                }
                for s in self.screens
            ],
        }


# --- validation ------------------------------------------------------------------------


def _object(value: Any, allowed: set[str], s: int | None, f: int | None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FlowSpecError("not_an_object", s, f)
    if set(value) - allowed:
        raise FlowSpecError("unknown_attribute", s, f)
    return value


def _list(value: Any, code: str, s: int | None = None, f: int | None = None) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise FlowSpecError(code, s, f)
    return value


def _is_hidden(text: str, i: int) -> bool:
    """A category C* character (control, format, surrogate, unassigned), except a ZWJ
    that joins two emoji."""
    if not unicodedata.category(text[i]).startswith("C"):
        return False
    return not (
        text[i] == "\u200d"
        and 0 < i < len(text) - 1
        and (unicodedata.category(text[i - 1]) in ("So", "Sk") or text[i - 1] == "\ufe0f")
        and unicodedata.category(text[i + 1]) == "So"
    )


def _text(value: Any, what: str, limit: int | None, s: int, f: int | None = None) -> str:
    text = unicodedata.normalize("NFC", value).strip() if isinstance(value, str) else ""
    if all(c.isspace() or unicodedata.category(c).startswith("C") for c in text):
        raise FlowSpecError(f"{what}_missing", s, f)
    # Flow JSON reads `${...}` and backticks as dynamic expressions.
    if "${" in text or text.startswith("`") or any(_is_hidden(text, i) for i in range(len(text))):
        raise FlowSpecError(f"{what}_reserved_chars", s, f)
    if limit is not None and len(text) > limit:
        raise FlowSpecError(f"{what}_too_long", s, f)
    return text


def _field(raw: dict[str, Any], key: str, s: int, f: int, limits: bool = True) -> FormField:
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in _KINDS:
        raise FlowSpecError("unknown_kind", s, f)
    label = _text(raw.get("label"), "label", _KINDS[kind][1] if limits else None, s, f)
    required = raw.get("required")
    if not isinstance(required, bool):
        raise FlowSpecError("required_not_boolean", s, f)
    if kind in _REQUIRED_KINDS and not required:
        raise FlowSpecError("must_be_required", s, f)
    options = raw.get("options")
    if kind != "choice":
        if options is not None:
            raise FlowSpecError("options_not_allowed", s, f)
        return FormField(key, kind, label, required)
    items = _list(options, "options_missing", s, f)
    if limits and len(items) > MAX_OPTIONS:
        raise FlowSpecError("too_many_options", s, f)
    limit = MAX_OPTION_TITLE_CHARS if limits else None
    titles = tuple(_text(item, "option", limit, s, f) for item in items)
    if len({unicodedata.normalize("NFC", t.casefold()) for t in titles}) != len(titles):
        raise FlowSpecError("duplicate_option", s, f)
    return FormField(key, kind, label, required, titles)


def _screen(
    screen_id: str, title: Any, fields: list[FormField], s: int, limits: bool = True
) -> FormScreen:
    if limits and len(fields) + 1 > MAX_COMPONENTS_PER_SCREEN:  # + the footer
        raise FlowSpecError("too_many_fields", s)
    if limits and sum(f.kind == "checkbox" for f in fields) > MAX_OPTINS_PER_SCREEN:
        raise FlowSpecError("too_many_checkboxes", s)
    limit = MAX_SCREEN_TITLE_CHARS if limits else None
    return FormScreen(screen_id, _text(title, "title", limit, s), tuple(fields))


def _screen_list(value: Any, limits: bool = True) -> list[Any]:
    screens = _list(value, "no_screens")
    if limits and len(screens) > MAX_SCREENS:
        raise FlowSpecError("too_many_screens")
    return screens


def _check_form(screens: list[FormScreen]) -> None:
    """Rules across screens: unique ids and keys, and an order always has product + quantity."""
    ids: set[str] = set()
    keys: set[str] = set()
    for s, screen in enumerate(screens):
        if screen.id in ids:
            raise FlowSpecError("duplicate_screen_id", s)
        ids.add(screen.id)
        for f, item in enumerate(screen.fields):
            if item.key in keys:
                code = "duplicate_kind" if item.kind in _FIXED_KEYS else "duplicate_key"
                raise FlowSpecError(code, s, f)
            keys.add(item.key)
    for kind in _REQUIRED_KINDS:
        if _FIXED_KEYS[kind] not in keys:
            raise FlowSpecError(f"{kind}_missing")


def _valid_key(key: Any, kind: str) -> bool:
    if kind in _FIXED_KEYS:
        return key == _FIXED_KEYS[kind]
    if not isinstance(key, str):
        return False
    if kind == "text" and key == NOTES_KEY:
        return True
    number = key.removeprefix("extra_")
    return number != key and number.isascii() and number.isdigit()


def parse_spec(data: Any, *, limits: bool = True) -> FormSpec:
    """A complete spec (stored or shipped) → the validated model. `limits=False` reads a
    stored one: same structure, no length or count limits (they may shrink later)."""
    data = _object(data, {"spec_version", "screens"}, None, None)
    version = data.get("spec_version")
    if type(version) is not int or version != SPEC_VERSION:
        raise FlowSpecError("unsupported_spec_version")
    screens: list[FormScreen] = []
    for s, raw_screen in enumerate(_screen_list(data.get("screens"), limits)):
        raw_screen = _object(raw_screen, {"id", "title", "fields"}, s, None)
        screen_id = raw_screen.get("id")
        # Letters and underscores only; SUCCESS is reserved by Meta.
        if (
            not isinstance(screen_id, str)
            or not screen_id.isascii()
            or not screen_id.replace("_", "").isalpha()
            or screen_id == "SUCCESS"
        ):
            raise FlowSpecError("invalid_screen_id", s)
        fields: list[FormField] = []
        for f, raw in enumerate(_list(raw_screen.get("fields"), "no_fields", s)):
            raw = _object(raw, {"key", "kind", "label", "required", "options"}, s, f)
            item = _field(raw, raw.get("key"), s, f, limits)
            if not _valid_key(item.key, item.kind):
                raise FlowSpecError("invalid_key", s, f)
            fields.append(item)
        screens.append(_screen(screen_id, raw_screen.get("title"), fields, s, limits))
    _check_form(screens)
    return FormSpec(SPEC_VERSION, tuple(screens))


def build_spec(draft: Any) -> FormSpec:
    """An owner's draft `{"screens": [{"title", "fields": [{"kind", "label", "required",
    "options"?}]}]}` → a full spec: screen ids and field keys are assigned here."""
    draft = _object(draft, {"screens"}, None, None)
    screens: list[FormScreen] = []
    extras = 0
    notes_taken = False
    for s, raw_screen in enumerate(_screen_list(draft.get("screens"))):
        raw_screen = _object(raw_screen, {"title", "fields"}, s, None)
        fields: list[FormField] = []
        for f, raw in enumerate(_list(raw_screen.get("fields"), "no_fields", s)):
            if isinstance(raw, dict) and "key" in raw:
                raise FlowSpecError("owner_key_not_allowed", s, f)
            raw = _object(raw, {"kind", "label", "required", "options"}, s, f)
            item = _field(raw, "", s, f)
            key = _FIXED_KEYS.get(item.kind)
            if key is None and item.kind == "text" and not notes_taken:
                if item.label.casefold() == NOTES_KEY:
                    key, notes_taken = NOTES_KEY, True
            if key is None:
                extras += 1
                key = f"extra_{extras}"
            fields.append(FormField(key, item.kind, item.label, item.required, item.options))
        # PASO_A, PASO_AA, …: ids admit no digits.
        screen_id = "PASO_" + "A" * (s + 1)
        screens.append(_screen(screen_id, raw_screen.get("title"), fields, s))
    _check_form(screens)
    return FormSpec(SPEC_VERSION, tuple(screens))


def _shipped_spec(name: str) -> FormSpec:
    path = files("qualify_api.whatsapp") / "flow_forms" / name
    return parse_spec(json.loads(path.read_text(encoding="utf-8")))


def load_default_spec() -> FormSpec:
    """The standard «Hacer pedido» form: product, quantity, delivery, address, notes."""
    return _shipped_spec("default_order_v1.json")


def load_unstored_spec() -> FormSpec:
    """What a Flow row with no stored spec was published with: frozen, never edit its JSON."""
    return _shipped_spec("unstored_order_v1.json")


def draft_from_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """A stored spec as an editable draft: without the ids and keys `build_spec` assigns."""
    return {
        "screens": [
            {
                "title": screen["title"],
                "fields": [{k: v for k, v in f.items() if k != "key"} for f in screen["fields"]],
            }
            for screen in spec["screens"]
        ]
    }


# --- compiling -------------------------------------------------------------------------


def _component(item: FormField) -> dict[str, Any]:
    component: dict[str, Any] = {
        "type": _KINDS[item.kind][0],
        "name": item.key,
        "label": item.label,
        "required": item.required,
    }
    if item.kind in _INPUT_TYPES:
        component["input-type"] = _INPUT_TYPES[item.kind]
    if item.kind == "product":
        component["max-chars"] = MAX_PRODUCT_CHARS
    if item.kind == "delivery":
        component["data-source"] = [{"id": i, "title": t} for i, t in _DELIVERY_OPTIONS]
    elif item.options is not None:
        component["data-source"] = [{"id": o, "title": o} for o in item.options]
    return component


def compile_spec(spec: FormSpec) -> dict[str, Any]:
    """The Flow JSON. Earlier screens' answers reach the final `complete` payload through
    Meta's global references (`${screen.<id>.form.<name>}`, Flow JSON ≥ 4.0; unverified
    live), so `navigate` carries nothing."""
    screens: list[dict[str, Any]] = []
    last = len(spec.screens) - 1
    for index, screen in enumerate(spec.screens):
        if index < last:
            label = "Continuar"
            action: dict[str, Any] = {
                "name": "navigate",
                "next": {"type": "screen", "name": spec.screens[index + 1].id},
                "payload": {},
            }
        else:
            label = "Enviar pedido"
            payload = {
                f.key: f"${{screen.{s.id}.form.{f.key}}}"
                for s in spec.screens[:last]
                for f in s.fields
            }
            payload |= {f.key: f"${{form.{f.key}}}" for f in screen.fields}
            action = {"name": "complete", "payload": payload}
        footer = {"type": "Footer", "label": label, "on-click-action": action}
        screens.append(
            {
                "id": screen.id,
                "title": screen.title,
                **({"terminal": True} if index == last else {}),
                "layout": {
                    "type": "SingleColumnLayout",
                    "children": [*(_component(f) for f in screen.fields), footer],
                },
            }
        )
    return {"version": FLOW_JSON_VERSION, "screens": screens}


def _live_screen(
    screen_id: str,
    title: str,
    data: dict[str, Any],
    children: list[dict[str, Any]],
    action: dict[str, Any],
) -> dict[str, Any]:
    footer = {"type": "Footer", "label": "Continuar", "on-click-action": action}
    return {
        "id": screen_id,
        "title": title,
        "data": data,
        "layout": {"type": "SingleColumnLayout", "children": [*children, footer]},
    }


def _example(value: str) -> dict[str, Any]:
    return {"type": "string", "__example__": value}


def _options(**example: str) -> dict[str, Any]:
    return {
        "type": "array",
        "items": {"type": "object", "properties": {k: {"type": "string"} for k in example}},
        "__example__": [example],
    }


def live_screens(spec: FormSpec) -> tuple[FormScreen, ...]:
    """The screens of the live form after `PRODUCTO`: the owner's without product and quantity,
    or a confirmation. Never empty; `flow_endpoint` reads the same list."""
    own: list[FormScreen] = []
    for screen in spec.screens:
        rest = tuple(f for f in screen.fields if f.kind not in _REQUIRED_KINDS)
        if rest:
            title = screen.title if len(rest) == len(screen.fields) else TITLE_REST
            own.append(FormScreen(screen.id, title, rest))
    return tuple(own) or (FormScreen("CONFIRMAR", "Confirma tu pedido", ()),)


def compile_live_spec(spec: FormSpec) -> dict[str, Any]:
    """The Flow JSON of the live form: the contract in `flow_endpoint`'s docstring. The
    owner's screens follow `PRODUCTO`, without product and quantity; the last one ends with
    the order's summary. `FlowSpecError` when that summary does not fit."""
    labels = {f.kind: f.label for s in spec.screens for f in s.fields}
    for index, screen in enumerate(spec.screens):
        if screen.id in (SCREEN_PRODUCT, SCREEN_QUANTITY):
            raise FlowSpecError("invalid_screen_id", index)
    own = live_screens(spec)
    screens = compile_spec(FormSpec(spec.spec_version, own))["screens"]
    by_screen = [{c.get("name"): c for c in s["layout"]["children"]} for s in screens]
    delivery = next((parts["entrega"] for parts in by_screen if "entrega" in parts), None)
    for parts in by_screen:
        address = parts.get("direccion")
        if not (address and delivery):
            continue
        delivery["required"] = True
        if "entrega" in parts:
            # Picked up: no address to fill in. A hidden field must never be plainly required.
            address["visible"] = address["required"] = "`${form.entrega} == 'envio'`"
        else:
            # Global references inside expressions are not documented: the endpoint checks it.
            address["required"] = False
            address["helper-text"] = "Solo si elegiste envío a domicilio."
    screens[0]["data"] = {
        "pedido": _example("1 × Arepa — $ 6.000 COP\nTotal de los productos: $ 6.000 COP"),
        "carrito": _example("1|1|6000.00|COP"),
    }

    def from_first(name: str) -> str:
        if len(screens) == 1:
            return f"${{data.{name}}}"
        return f"${{screen.{screens[0]['id']}.data.{name}}}"

    children = screens[-1]["layout"]["children"]
    children[-1:-1] = [
        {"type": "TextSubheading", "text": "Revisa tu pedido"},
        {"type": "TextBody", "text": from_first("pedido")},
    ]
    if len(children) > MAX_COMPONENTS_PER_SCREEN:
        last_index = next(i for i, s in enumerate(spec.screens) if s.id == own[-1].id)
        raise FlowSpecError("too_many_fields", last_index)
    # The last button asks the endpoint, which checks the order again and closes the form.
    last = children[-1]
    last["on-click-action"] = {
        "name": "data_exchange",
        "payload": last["on-click-action"].get("payload", {}) | {"carrito": from_first("carrito")},
    }
    quantities = [{"id": str(n), "title": str(n)} for n in range(1, MAX_ROW_QUANTITY + 1)]
    sent = {name: f"${{form.{name}}}" for name in ("producto", "cantidad")}
    sent["carrito"] = "${data.carrito}"
    product = _live_screen(
        SCREEN_PRODUCT,
        TITLE_ORDER,
        {
            "mensaje": _example(CHOOSE_AND_ADD),
            "productos": _options(id="1", title="Arepa — $ 6.000", description="$ 6.000 COP"),
            "pedido": _example("1 × Arepa — $ 6.000 COP\nTotal de los productos: $ 6.000 COP"),
            "carrito": _example("1|1|6000.00|COP"),
        },
        [
            {"type": "TextBody", "text": "${data.mensaje}"},
            {
                "type": "Dropdown",
                "name": "producto",
                "label": labels["product"],
                "required": False,
                "data-source": "${data.productos}",
            },
            {
                "type": "Dropdown",
                "name": "cantidad",
                "label": labels["quantity"],
                "required": False,
                "data-source": [{"id": REMOVE_QUANTITY, "title": "Quitar"}, *quantities],
            },
            {
                "type": "EmbeddedLink",
                "text": "Agregar otro",
                "on-click-action": {
                    "name": "data_exchange",
                    "payload": {"accion": "agregar"} | sent,
                },
            },
            {
                "type": "TextCaption",
                "text": "Para cambiar o sacar un producto, elígelo otra vez, pon la nueva "
                "cantidad o «Quitar», y toca «Agregar otro». Puedes pedir hasta "
                f"{MAX_ORDER_LINES} productos distintos.",
            },
            {"type": "TextSubheading", "text": "Tu pedido"},
            {"type": "TextBody", "text": "${data.pedido}"},
        ],
        {"name": "data_exchange", "payload": {"accion": "continuar"} | sent},
    )
    screens = [product, *screens]
    ids = [s["id"] for s in screens]
    return {
        "version": FLOW_JSON_VERSION,
        "data_api_version": DATA_API_VERSION,
        "routing_model": {i: ids[n + 1 : n + 2] for n, i in enumerate(ids)},
        "screens": screens,
    }


def spec_hash(spec: FormSpec, endpoint_uri: str | None = None) -> str:
    """sha256 of the canonical JSON of the spec plus `PIPELINE_VERSION`; for a live form,
    `LIVE_PIPELINE_VERSION` and its endpoint, which a published Flow cannot change."""
    made_with = (
        {"pipeline_version": PIPELINE_VERSION}
        if endpoint_uri is None
        else {"pipeline_version": LIVE_PIPELINE_VERSION, "endpoint_uri": endpoint_uri}
    )
    canonical = json.dumps(
        made_with | {"spec": spec.to_dict()},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
