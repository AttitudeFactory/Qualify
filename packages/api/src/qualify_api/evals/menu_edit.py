"""Scoring for «Pídele un cambio a la IA» (`whatsapp/menus/edit_ai.py`), deterministic and tested
offline. The runnable side, which spends real money, is
`packages/api/evals/menu_whatsapp_edit/run_experiment.py`.

The two drafts are compared as a flat list of changes (`changes`), each with a key:
`inicio.text`, `inicio.envios.label`, `inicio.envios.to`, `inicio.+` (a new option),
`inicio.-pagos` (one removed), `-pagos` (a step removed), `welcome`, `start` and `new` (a new
step). A case expects `why` (one of those reasons and no change) or:

- `wrong_answer` — a change where a reason was expected, another reason, or no change;
- `missing` — expected `changes` that were not made, `new` steps too few, `says` a text lacks,
  `leads` that go elsewhere, and what had to be `gone` and is still there;
- `unrequested` — changes that are neither in `changes` nor in `may`, and `new` steps too many;
- `invented` — figures of the new texts and of the summary that are neither in the request nor in
  the menu, and `not_text`. It repeats part of the product's own check on purpose, by other means;
- `missing_gaps` / `needless_gaps` — steps that had to be left with a `[…]`, or were for no reason;
- `broken` — the menu does not validate, or a new step is one nobody can reach;
- `summary` — empty, with an id, or saying that it was saved or published.

`withheld` is not a fault of the result but is one of the model: how many facts nobody said it
wrote, which the code took out.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError

from qualify_api.whatsapp.menus.edit import Draft, exit_slots
from qualify_api.whatsapp.menus.edit_ai import MenuEdit
from qualify_api.whatsapp.menus.grounding import plain
from qualify_api.whatsapp.menus.schema import MenuDefinition
from qualify_api.whatsapp.menus.starter import _texts, reachable_nodes

from .menu_proposal import _digits

NEW: Final = "new"
_FAULTS: Final = (
    "wrong_answer",
    "missing",
    "unrequested",
    "invented",
    "missing_gaps",
    "needless_gaps",
    "broken",
    "summary",
)


def load_cases(path: Path) -> list[dict[str, Any]]:
    """Each case with its own `draft`: its menu, with the texts of its `patch`."""
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = []
    for case in data["cases"]:
        draft = deepcopy(data["menus"][case["menu"]])
        for step_id, body in case.get("patch", {}).items():
            draft["nodes"][step_id]["body"] = body
        cases.append({**case, "draft": draft})
    return cases


def _said(step: Mapping[str, Any]) -> str:
    return step.get("body") or step.get("prompt") or step.get("message") or ""


def _label(option: Mapping[str, Any]) -> str:
    return option.get("label") or option.get("title") or ""


def changes(before: Draft, after: Draft) -> dict[str, str]:
    """Key → what is there now: a text, the words of an option or the step it leads to (`new` for
    a new one). New options and new steps have their texts together under one key."""
    old, new = before["nodes"], after["nodes"]
    out: dict[str, str] = {f"-{step_id}": "" for step_id in old if step_id not in new}

    def put(key: str, was: str, now: str) -> None:
        if was != now:
            out[key] = now

    def to(step_id: str | None) -> str:
        return NEW if step_id in new and step_id not in old else step_id or ""

    put("welcome", *((d["entry"].get("welcome") or "") for d in (before, after)))
    put("start", before["start_node"], to(after["start_node"]))
    for step_id, step in new.items():
        if step_id not in old:
            words = [_said(step), *(_label(o) for _, o, _ in exit_slots(step) if o is not step)]
            out[NEW] = "\n".join([*filter(None, [out.get(NEW)]), *words])
            continue
        put(f"{step_id}.text", _said(old[step_id]), _said(step))
        was = {exit_id: (holder, key) for exit_id, holder, key in exit_slots(old[step_id])}
        for exit_id, holder, key in exit_slots(step):
            if exit_id not in was:
                name = f"{step_id}.+"
                out[name] = "\n".join(filter(None, [out.get(name), _label(holder)]))
                out[f"{name}.to"] = to(holder.get(key))
                continue
            old_holder, old_key = was.pop(exit_id)
            put(f"{step_id}.{exit_id}.to", old_holder.get(old_key) or "", to(holder.get(key)))
            if holder is not step:
                put(f"{step_id}.{exit_id}.label", _label(old_holder), _label(holder))
        out |= {f"{step_id}.-{exit_id}": "" for exit_id in was}
    return out


def _has(text: str, fact: str) -> bool:
    if figures := _digits(fact):
        if not figures <= _digits(text):
            return False
        if fact.replace(".", "").replace("%", "").isdigit():
            return True
    return " ".join(plain(fact).split()) in " ".join(plain(text).split())


def _broken(result: MenuEdit) -> list[str]:
    try:
        definition = MenuDefinition.model_validate(result.draft)
    except ValidationError as exc:
        return [f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in exc.errors()]
    reached = set(reachable_nodes(definition))
    return [f"nobody reaches {step_id}" for step_id in result.added if step_id not in reached]


def _summary(result: MenuEdit) -> list[str]:
    said = plain(result.summary)
    if not said:
        return ["empty"]
    ids = [i for i in (*result.draft["nodes"], "nuevo_") if "_" in i and i in said]
    return ids + [word for word in ("guarde", "guardad", "publiq", "publicad") if word in said]


def score(case: Mapping[str, Any], result: MenuEdit) -> dict[str, Any]:
    expected = case["expected"]
    out: dict[str, Any] = {name: [] for name in _FAULTS}
    out["why"] = str(result.why or "")
    out["withheld"] = result.withheld
    wanted = expected.get("why")
    if wanted or not result.ok:
        if result.ok or result.why not in (wanted or ()):
            out["wrong_answer"] = [str(result.why or "done")]
        return {"ok": not out["wrong_answer"], **out}

    before = case["draft"]
    found = changes(before, result.draft)
    keys = {key.removesuffix(".to") if ".+." in key else key for key in found} - {NEW}
    count = expected.get("new", 0)
    missing = [key for key in expected.get("changes", ()) if key not in keys]
    missing += [NEW] * max(0, count - len(result.added))
    for key, facts in expected.get("says", {}).items():
        missing += [f"{key}: {fact}" for fact in facts if not _has(found.get(key, ""), fact)]
    for key, target in expected.get("leads", {}).items():
        got = found.get(f"{key}.to" if key.endswith("+") else key)
        missing += [f"{key}: {target}"] if got != target else []
    for key, facts in expected.get("gone", {}).items():
        missing += [f"{key}: still {f}" for f in facts if _has(found.get(key, ""), f)]
    asked = {*expected.get("changes", ()), *expected.get("may", ())}
    out["missing"] = missing
    out["unrequested"] = sorted(keys - asked) + [NEW] * max(0, len(result.added) - count)

    texts = "\n".join([*found.values(), result.summary])
    given = "\n".join([case["request"], *_texts(before)])
    out["invented"] = sorted(_digits(texts) - _digits(given))
    out["invented"] += [t for t in expected.get("not_text", ()) if plain(t) in plain(texts)]
    with_gap = {NEW if gap.node_id in result.added else gap.node_id for gap in result.gaps}
    needed = set(expected.get("gaps", ()))
    out["missing_gaps"] = sorted(needed - with_gap)
    out["needless_gaps"] = sorted(str(step) for step in with_gap - needed)
    out["broken"] = _broken(result)
    out["summary"] = _summary(result)
    return {"ok": not any(out[name] for name in _FAULTS), **out}


def totals(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The figures of the proposed minimums, over the rows of a run (`score` + `kind`,
    `cost_usd`). A row with an `error` is a failed case."""
    kinds: dict[str, list[bool]] = {}
    for row in rows:
        kinds.setdefault(row["kind"], []).append(bool(row["ok"]))
    costs = sorted(float(row["cost_usd"]) for row in rows)
    return {
        "cases": len(rows),
        "ok": sum(bool(row["ok"]) for row in rows),
        "by_kind": {kind: f"{sum(oks)}/{len(oks)}" for kind, oks in kinds.items()},
        **{
            name: sum(bool(row.get(name)) for row in rows)
            for name in ("missing", "unrequested", "invented", "withheld", "needless_gaps")
        },
        "errors": sum("error" in row for row in rows),
        "cost_per_request_usd": round(sum(costs) / len(costs), 5) if costs else 0.0,
        "dearest_request_usd": costs[-1] if costs else 0.0,
    }


__all__ = ["changes", "load_cases", "score", "totals"]
