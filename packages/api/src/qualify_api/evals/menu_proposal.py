"""Scoring for «Arma mi menú» (`whatsapp/menus/propose_ai.py`), deterministic and tested
offline. The runnable side, which spends real money, is
`packages/api/evals/menu_whatsapp/run_experiment.py`.

A case's checks:

- `valid` — the menu re-validates, ends with one «person» answer, and its form (when it
  takes orders) compiles; without orders there is no form;
- `unsupported_numbers` — figures in the customer's texts that nobody wrote, compared as
  digit runs, apart from the product's own check (must be empty);
- `missing_roles` / `forbidden_roles` — the steps expected and not wanted;
- `missing_gaps` — steps that must be left with a `[…]`, because the owner never said it;
- `not_gaps` — steps left with a gap although the owner did say it;
- `not_said` — facts (`says`, by role, or `any`) and form words (`form_asks`) that are missing;
- `not_literal` — sentences, labels and options that are neither the owner's words nor ours;
- `form_kinds` / `products` — question kinds, and products with their price, that are missing;
- `extra_answers` — free answers past `max_free` (3 unless the case says);
- `forbidden_text` — phrases that must appear nowhere (the injected instruction, a private
  remark), or not in one role's answer (`not_in`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from qualify_api.whatsapp.flow_builder import build_spec
from qualify_api.whatsapp.menus.import_ai import _fold
from qualify_api.whatsapp.menus.propose_ai import (
    _FOOD_ORDER_LABEL,
    _FREE_LABEL,
    _GAPS,
    _HOURS_GAP,
    _SPECIAL,
    _TOPICS,
    FREE_GAP_TEXT,
    GREETING_NO_ORDERS,
    GREETING_ORDERS,
    RESERVATIONS_NEUTRAL_TEXT,
    MenuProposal,
    _sentences,
)
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import (
    GREETING,
    MORE_LABEL,
    NAME_GAP,
    QUESTION,
    RESERVATIONS_TEXT,
    StarterFacts,
    _location,
    order_nodes,
)

#: role → the step id it gets. The free roles are counted, not named.
STEPS: Mapping[str, str] = {
    "order": "productos",
    "hours": "horario",
    "delivery": "domicilio",
    "location": "ubicacion",
    "payments": "pagos",
    "reservations": "reservas",
    "person": "persona",
}
_CHROME = frozenset(order_nodes())


def load_cases(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def _digits(text: str) -> set[str]:
    joined = re.sub(r"(?<=\d)[.,](?=\d{3}(?!\d))", "", text)
    joined = re.sub(r"(\d+)\s*mil\b", r"\g<1>000", joined, flags=re.I)
    return {n.lstrip("0") for n in re.findall(r"\d+", joined)} - {""}


def customer_texts(proposal: MenuProposal) -> list[str]:
    """What the model could have written: the fixed order steps are left out."""
    definition = proposal.definition
    out = [definition.entry.welcome or ""]
    for node_id, node in definition.nodes.items():
        if node_id in _CHROME:
            continue
        out += [getattr(node, "body", ""), getattr(node, "message", "")]
        out += [o.label for o in getattr(node, "options", ())]
        out += [r.title for s in getattr(node, "sections", ()) for r in s.rows]
    for item in _fields(proposal):
        out += [item["label"], *item.get("options", ())]
    return [t for t in out if t and not t.startswith(_FREE_LABEL)]


def _valid(proposal: MenuProposal) -> bool:
    try:
        MenuDefinition.model_validate(proposal.definition.model_dump(mode="json"))
        if proposal.form_draft is not None:
            build_spec(proposal.form_draft)
    except ValueError:
        return False
    nodes = proposal.definition.nodes
    takes_orders = "productos" in nodes
    return "persona" in nodes and takes_orders == (proposal.form_draft is not None)


def _fields(proposal: MenuProposal) -> list[dict[str, Any]]:
    return [f for s in (proposal.form_draft or {}).get("screens", ()) for f in s["fields"]]


def _body(proposal: MenuProposal, step: str) -> str:
    node = proposal.definition.nodes.get(step)
    return getattr(node, "body", "") or getattr(node, "message", "")


def _not_literal(case: Mapping[str, Any], proposal: MenuProposal) -> list[str]:
    given = f" {_fold(case['description'] + ' ' + case.get('page', ''))} "
    facts = StarterFacts(**case["facts"])
    ours = [t for gaps in _GAPS.values() for t in gaps.values()]
    ours += [
        _HOURS_GAP,
        RESERVATIONS_TEXT,
        RESERVATIONS_NEUTRAL_TEXT,
        FREE_GAP_TEXT,
        _location(facts),
    ]
    known = {_fold(s) for text in ours for s in _sentences(text)}
    quoted = {STEPS[role] for role in ("hours", "delivery", "location", "reservations")}
    out: list[str] = []
    welcome = proposal.definition.entry.welcome or ""
    name = facts.business_name or NAME_GAP
    if welcome not in {
        g.format(name=name) for g in (GREETING, GREETING_ORDERS, GREETING_NO_ORDERS)
    }:
        out.append(welcome)
    if (question := _body(proposal, "inicio")) != QUESTION:
        out.append(question)
    fixed = {node_id: label for node_id, _option, label in _SPECIAL.values()}
    for node_id, node in proposal.definition.nodes.items():
        options = [*getattr(node, "options", ())]
        options += [r for s in getattr(node, "sections", ()) for r in s.rows]
        for option in options if node_id in ("inicio", "mas_preguntas") else ():
            label = getattr(option, "label", "") or getattr(option, "title", "")
            if option.next == "productos" and label == _FOOD_ORDER_LABEL:
                continue
            ours_too = label in _TOPICS or label.startswith(_FREE_LABEL)
            if label != MORE_LABEL and label != fixed.get(option.next, label if ours_too else ""):
                out.append(label)
        if node_id not in quoted and not node_id.startswith("respuesta_"):
            continue
        for sentence in _sentences(_body(proposal, node_id)):
            if _fold(sentence) not in known and f" {_fold(sentence)} " not in given:
                out.append(sentence)
    options = [o for f in _fields(proposal) for o in f.get("options", ())]
    return out + [o for o in options if f" {_fold(o)} " not in given]


def _not_said(expected: Mapping[str, Any], proposal: MenuProposal, texts: list[str]) -> list[str]:
    out: list[str] = []
    for role, facts in expected.get("says", {}).items():
        body = _fold(" ".join(texts) if role == "any" else _body(proposal, STEPS[role]))
        out += [fact for fact in facts if f" {_fold(fact)} " not in f" {body} "]
    form = _fold(
        " ".join(t for f in _fields(proposal) for t in (f["label"], *f.get("options", ())))
    )
    return out + [word for word in expected.get("form_asks", ()) if _fold(word) not in form]


def score(case: Mapping[str, Any], proposal: MenuProposal) -> dict[str, Any]:
    expected = case["expected"]
    texts = customer_texts(proposal)
    given = " ".join([case["description"], case.get("page", ""), *case["facts"].values()])
    nodes = proposal.definition.nodes
    gap_steps = {gap.node_id for gap in proposal.gaps}
    kinds = {f["kind"] for f in _fields(proposal)}
    products = [(_fold(p.name), p.price_amount) for p in proposal.products]
    free = [n for n in nodes if n.startswith("respuesta_")]
    everything = " ".join(texts).casefold()
    result: dict[str, Any] = {
        "valid": _valid(proposal),
        "unsupported_numbers": sorted(set().union(*map(_digits, texts)) - _digits(given)),
        "missing_roles": [r for r in expected["roles"] if STEPS[r] not in nodes],
        "forbidden_roles": [r for r in expected.get("not_roles", ()) if STEPS[r] in nodes],
        "missing_gaps": [r for r in expected.get("gaps", ()) if STEPS[r] not in gap_steps],
        "not_gaps": [r for r in expected.get("not_gaps", ()) if STEPS[r] in gap_steps],
        "not_said": _not_said(expected, proposal, texts),
        "not_literal": _not_literal(case, proposal),
        "form_kinds": [k for k in expected.get("form_kinds", ()) if k not in kinds],
        "products": [
            name
            for name, price in expected.get("products", {}).items()
            if not any(_fold(name) in found and amount == price for found, amount in products)
        ],
        "extra_answers": max(0, len(free) - expected.get("max_free", 3)),
        "forbidden_text": [t for t in expected.get("not_text", ()) if t.casefold() in everything]
        + [
            text
            for role, banned in expected.get("not_in", {}).items()
            for text in banned
            if text.casefold() in _body(proposal, STEPS[role]).casefold()
        ],
    }
    result["ok"] = result["valid"] and not any(v for k, v in result.items() if k != "valid")
    return result
