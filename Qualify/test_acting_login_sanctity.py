"""m-25435800: a screen that publishes, schedules or approves marks who is acting.

The services check, fresh, that the acting login is still a member of the business
(`qualify_api.tenancy.acting`), so every call from a screen goes inside `acting_session`.
Two static scans: (a) every reference to a `GUARDED` provider function sits inside that
`with`; (b) every provider function that calls a guarded service method is in `GUARDED`.

Not covered: the Conversaciones and WhatsApp chat sends, which the screens reach through a
`gw = gateway()` alias that the scan does not follow.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parent

#: (provider module, function or Class.method) that reaches a guarded door.
GUARDED: frozenset[tuple[str, str]] = frozenset(
    {
        ("publishing_provider", "start_publish"),
        ("publishing_provider", "start_many_publish"),
        ("planner_provider", "schedule_post"),
        ("planner_provider", "reschedule_event"),
        ("planner_provider", "approve_post"),
        ("creative_provider", "approve_draft"),
        ("creative_provider", "approve_draft_version"),
        ("final_video_card_provider", "approve"),
        ("variations_provider", "approve_variation_angle"),
        ("replies_provider", "decide_draft"),
        ("replies_provider", "send_draft"),
        ("replies_provider", "retry_draft"),
        ("followups_provider", "FollowupsGateway.approve"),
        ("ice_breakers_provider", "publish"),
        ("ice_breakers_provider", "remove"),
        ("whatsapp_templates_provider", "create_template"),
        ("whatsapp_templates_provider", "delete_template"),
        ("whatsapp_campaigns_provider", "launch"),
        ("whatsapp_menu_provider", "publish_version"),
        ("whatsapp_menu_provider", "archive_menu"),
    }
)

#: factory function -> class it returns, so `gateway().approve` is seen as that method.
FACTORIES: dict[tuple[str, str], str] = {
    ("followups_provider", "gateway"): "FollowupsGateway",
}

#: (module, function holding the reference, guarded function) -> why no mark is needed there.
EXCEPTIONS: dict[tuple[str, str, str], str] = {
    (
        "planner_provider",
        "approve_post",
        "approve_draft",
    ): "approve_post is itself guarded: its callers mark the login",
    (
        "replies_state",
        "discard_draft",
        "decide_draft",
    ): "discarding a reply publishes and sends nothing",
    (
        "ice_breakers_state",
        "confirm",
        "publish",
    ): "picked as a value for _remote, which holds the mark",
    (
        "ice_breakers_state",
        "confirm",
        "remove",
    ): "picked as a value for _remote, which holds the mark",
}

#: (module, function): a guest draft has no login, so the mark may be `nullcontext()` there.
GUEST_ALLOWED: frozenset[tuple[str, str]] = frozenset({("creative_state", "approve_selected")})

GUARDED_METHODS = frozenset(
    {
        "approve",
        "approve_angle",
        "approve_parts",
        "approve_version",
        "archive_menu",
        "create_template",
        "delete_template",
        "launch",
        "publish_version",
        "reschedule",
        "schedule",
        "schedule_many",
        "schedule_series",
        "schedule_weekly",
        "stage_and_start_publish",
        "stage_and_start_many_publish",
    }
)

#: (provider module, function) that calls a same-named method of something else.
NOT_A_DOOR: dict[tuple[str, str], str] = {
    ("catalog_cutout_provider", "approve"): "approves a product cutout, not a publication",
    ("creative_provider", "approve_voice"): "approves the brand voice profile",
    (
        "product_sticker_provider",
        "ProductionProductStickerGateway.approve_stickers",
    ): "approves product stickers",
    ("seasonal_provider", "ProductionSeasonalGateway.approve"): "approves a seasonal idea",
}

_MARKS = frozenset({"acting_session", "acting_login"})


def _modules() -> list[tuple[str, ast.Module]]:
    return [
        (path.stem, ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(APP.rglob("*.py"))
        if not path.name.startswith("test_") and path.name != "conftest.py"
    ]


def _call_name(node: ast.expr) -> str:
    if not isinstance(node, ast.Call):
        return ""
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _is_mark(node: ast.expr) -> bool:
    """A call to a mark; with a literal `None` it marks nobody, so it does not count."""
    if not isinstance(node, ast.Call) or _call_name(node) not in _MARKS:
        return False
    values = [*node.args, *(k.value for k in node.keywords)]
    return not any(isinstance(v, ast.Constant) and v.value is None for v in values)


def _marks(node: ast.expr, guest_allowed: bool) -> bool:
    if guest_allowed and isinstance(node, ast.IfExp):
        return _is_mark(node.body) and _call_name(node.orelse) == "nullcontext"
    return _is_mark(node)


def _bindings(tree: ast.Module) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Local name -> imported function, and local alias -> imported module."""
    functions: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        source = (node.module or "").rsplit(".", 1)[-1]
        for alias in node.names:
            local = alias.asname or alias.name
            if source in ("", "Qualify"):
                modules[local] = alias.name
            else:
                functions[local] = (source, alias.name)
    return functions, modules


def unmarked_references(module: str, tree: ast.Module) -> list[tuple[str, str, str]]:
    """(module, enclosing function, guarded function) of every reference with no mark."""
    functions, modules = _bindings(tree)
    found: list[tuple[str, str, str]] = []

    def target(node: ast.AST) -> tuple[str, str] | None:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            return functions.get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in modules:
                return modules[node.value.id], node.attr
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call):
            factory = functions.get(getattr(node.value.func, "id", ""))
            if factory in FACTORIES:
                return factory[0], f"{FACTORIES[factory]}.{node.attr}"
        return None

    def walk(node: ast.AST, function: str, marked: bool) -> None:
        hit = target(node)
        if hit in GUARDED and hit[0] != module and not marked:
            found.append((module, function, hit[1]))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, (ast.With, ast.AsyncWith)):
            allowed = (module, function) in GUEST_ALLOWED
            marked = marked or any(_marks(i.context_expr, allowed) for i in node.items)
        for child in ast.iter_child_nodes(node):
            walk(child, function, marked)

    walk(tree, "<module>", False)
    return found


def door_callers(module: str, tree: ast.Module) -> set[tuple[str, str]]:
    """(module, function or Class.method) of every caller of a guarded method.

    A nested function counts as the function that holds it.
    """
    found: set[tuple[str, str]] = set()

    def walk(node: ast.AST, scope: tuple[str, ...], inside: bool = False) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not inside:
            scope = (*scope, node.name)
            inside = not isinstance(node, ast.ClassDef)
        if isinstance(node, ast.Call):
            name = _call_name(node)
            own = isinstance(node.func, ast.Name) and (module, name) in GUARDED
            if name in GUARDED_METHODS or own:
                found.add((module, ".".join(scope)))
        for child in ast.iter_child_nodes(node):
            walk(child, scope, inside)

    walk(tree, ())
    return found


def test_every_screen_reference_to_a_guarded_function_marks_the_login() -> None:
    found = {hit for module, tree in _modules() for hit in unmarked_references(module, tree)}

    assert found - set(EXCEPTIONS) == set()
    assert set(EXCEPTIONS) - found == set(), "stale exception"


def test_every_provider_function_that_reaches_a_door_is_listed() -> None:
    found = {
        caller
        for module, tree in _modules()
        if module.endswith("_provider")
        for caller in door_callers(module, tree)
    }

    assert found - GUARDED - set(NOT_A_DOOR) == set()
    assert set(NOT_A_DOOR) - found == set(), "stale exception"


def test_every_guarded_function_exists() -> None:
    trees = dict(_modules())
    for module, name in GUARDED:
        *owner, function = name.split(".")
        body = trees[module].body
        if owner:
            body = next(
                node.body
                for node in body
                if isinstance(node, ast.ClassDef) and node.name == owner[0]
            )
        defined = {
            node.name for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assert function in defined, f"{module}.{name}"


def test_the_ice_breaker_call_picked_in_confirm_runs_inside_the_mark() -> None:
    methods = {
        node.name: node
        for node in ast.walk(dict(_modules())["ice_breakers_state"])
        if isinstance(node, ast.AsyncFunctionDef)
    }

    def loads(node: ast.AST, marked: bool) -> list[bool]:
        if isinstance(node, ast.Name) and node.id == "call":
            return [marked] if isinstance(node.ctx, ast.Load) else []
        if isinstance(node, (ast.With, ast.AsyncWith)):
            marked = marked or any(_marks(i.context_expr, False) for i in node.items)
        return [hit for child in ast.iter_child_nodes(node) for hit in loads(child, marked)]

    handed_on = [
        node
        for node in ast.walk(methods["confirm"])
        if isinstance(node, ast.Call)
        and _call_name(node) == "_remote"
        and any(isinstance(a, ast.Name) and a.id == "call" for a in node.args)
    ]

    assert len(handed_on) == len(loads(methods["confirm"], False)) == 1
    assert loads(methods["_remote"], False) == [True]


_SNIPPET = """
from .creative_provider import approve_draft
from . import final_video_card_provider as provider

async def approve(self):
    {with_line}:
        await asyncio.to_thread(approve_draft, 1)
        await asyncio.to_thread(provider.approve, 1)
"""


def test_the_scan_reports_an_unmarked_reference_and_accepts_a_marked_one() -> None:
    bare = ast.parse(_SNIPPET.format(with_line="if True"))
    marked = ast.parse(_SNIPPET.format(with_line="with acting_session(login)"))
    guest = ast.parse(_SNIPPET.format(with_line="with acting_session(x) if x else nullcontext()"))

    assert unmarked_references("some_state", bare) == [
        ("some_state", "approve", "approve_draft"),
        ("some_state", "approve", "approve"),
    ]
    assert unmarked_references("some_state", marked) == []
    assert len(unmarked_references("some_state", guest)) == 2  # only where it is allowed


def test_marking_a_literal_none_is_not_a_mark() -> None:
    literal = ast.parse(_SNIPPET.format(with_line="with acting_login(None)"))
    named = ast.parse(_SNIPPET.format(with_line="with acting_login(login)"))

    assert len(unmarked_references("some_state", literal)) == 2
    assert unmarked_references("some_state", named) == []


_GATEWAY_SNIPPET = """
from .followups_provider import gateway

async def approve(self):
    {with_line}:
        await asyncio.to_thread(lambda: gateway().approve(1))
        await asyncio.to_thread(gateway().discard, 1)
"""


def test_the_scan_sees_a_method_reached_through_its_factory() -> None:
    bare = ast.parse(_GATEWAY_SNIPPET.format(with_line="if True"))
    marked = ast.parse(_GATEWAY_SNIPPET.format(with_line="with acting_session(login)"))

    assert unmarked_references("some_state", bare) == [
        ("some_state", "approve", "FollowupsGateway.approve")
    ]
    assert unmarked_references("some_state", marked) == []
