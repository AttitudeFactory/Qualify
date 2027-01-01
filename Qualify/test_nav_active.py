"""m-24852260 (PASOS-13): the menu always shows which module you are in.

Every `app.add_page` route of Qualify.py, opened at a real address (`/drafts/123`, not
the `/drafts/[draft_id]` pattern), lights exactly one entry of the sidebar and exactly
one cell of the phone's bottom bar — or, in the sidebar, none for the routes outside the
menu listed below. «/» lights «Inicio» in both. Both navigations are lit by the same
rule (`nav_vm.is_current`), which reads React Router's current location, never the
matched pattern (`router.page.path` is `/index` on «/»).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from qualify_api.auth import LEGACY_SIGNUP_ROUTE, SIGNUP_ROUTE

from .auth_state import BRAND_START_ROUTE, RESET_ROUTE
from .business_switch import SWITCH_ROUTE
from .business_vm import CHOOSE_ROUTE
from .planner_vm import week_return_query
from .ui import layout, nav_vm

_HERE = Path(__file__).parent

# Names a route may be given by in Qualify.py (anything else fails the collection, so a
# new route cannot slip past this test).
_ROUTE_NAMES = {
    "RESET_ROUTE": [RESET_ROUTE],
    "BRAND_START_ROUTE": [BRAND_START_ROUTE],
    "_signup_route": [SIGNUP_ROUTE, LEGACY_SIGNUP_ROUTE],
    "CHOOSE_ROUTE": [CHOOSE_ROUTE],
    "SWITCH_ROUTE": [SWITCH_ROUTE],
    "_data_route": [
        "/create/datos",
        *(f"/create/datos/{d}" for d in ("horario", "ubicacion", "pagos", "contacto", "menu")),
    ],
}

# A real address for each dynamic route.
_REAL_PATH = {
    "/drafts/[draft_id]": "/drafts/123",
    "/drafts/[draft_id]/promote": "/drafts/123/promote",
}


def _registered_routes() -> list[str]:
    tree = ast.parse((_HERE / "Qualify.py").read_text(encoding="utf-8"))
    routes: list[str] = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_page"
        ):
            continue
        route = {k.arg: k.value for k in node.keywords}.get("route", ast.Constant("/"))
        if isinstance(route, ast.Constant):
            routes.append(route.value)
        elif isinstance(route, ast.Name) and route.id in _ROUTE_NAMES:
            routes.extend(_ROUTE_NAMES[route.id])
        else:
            raise AssertionError(f"unknown route expression in Qualify.py: {ast.dump(route)}")
    return routes


_ENTRY_BY_LABEL = {label: route for label, _icon, route, _enabled in layout.NAV_ITEMS}

# Registered route → the sidebar entry it lights (None = a route outside the menu: the
# pre-login screens, the team's design guide, the Canva return legs — which redirect
# into the screen that opened them — and the Brand Kit creation steps of the guest rail).
_SIDEBAR_EXPECTED: dict[str, str | None] = {
    "/": "Inicio",
    "/vitrina": "Inicio",  # only redirects home
    "/responder": "Por responder",
    "/inbox": "Por responder",
    "/conversations": "Por responder",
    "/leads": "Por responder",
    # m-25027373: no «WhatsApp» entry any more; `/whatsapp` only redirects.
    "/whatsapp": None,
    "/create": "Crear publicación",
    "/create/datos": "Crear publicación",  # m-25042561
    "/create/datos/horario": "Crear publicación",
    "/create/datos/ubicacion": "Crear publicación",
    "/create/datos/pagos": "Crear publicación",
    "/create/datos/contacto": "Crear publicación",
    "/create/datos/menu": "Crear publicación",
    "/drafts": "Por aprobar",
    "/drafts/[draft_id]": "Por aprobar",
    "/drafts/[draft_id]/promote": "Por aprobar",
    "/aprobados": "Aprobados",  # m-24986801
    "/planner": "Tu semana",
    "/promotions": "Anuncios",
    "/promotions/forms": "Anuncios",
    "/promotions/perfil": "Anuncios",
    "/promotions/[promotion_id]": "Anuncios",
    # m-25017862: under /whatsapp, yet it lights its own entry, never «WhatsApp».
    "/whatsapp/promociones": "Promociones",
    # m-25017861: «Ajustes de chats» and its two addresses light the one entry.
    "/chats/ajustes": "Ajustes de chats",
    "/chats/ajustes/instagram": "Ajustes de chats",
    "/chats/ajustes/whatsapp": "Ajustes de chats",
    # m-25027373: «Tu número»'s old panels light the place they now hang from.
    "/chats/ajustes/whatsapp/perfil": "Ajustes de chats",
    "/chats/ajustes/whatsapp/codigos-qr": "Ajustes de chats",
    "/chats/ajustes/formas-de-pago": "Ajustes de chats",
    "/chats/ajustes/whatsapp/cuando-estas-cerrado": "Ajustes de chats",
    # m-25143230: only redirects, into «Resultados › WhatsApp».
    "/connections/whatsapp/actividad": "Resultados",
    "/publish": "Publicar ahora",
    "/stories": "Publicar ahora",  # only redirects into Publicar ahora
    "/resultados": "Resultados",
    "/menciones": "Resultados",
    "/clarity": "Resultados",
    "/creadores": "Creadores",
    # m-24946129 / m-24946132: a creator's sheet and Comparar light «Creadores».
    "/creadores/comparar": "Creadores",
    "/creadores/[creator_id]": "Creadores",
    "/signals": "Oportunidades",
    "/brand/kit": "Tu marca",
    "/brand/kit/estilo": "Tu marca",
    "/brand/negocio": "Tu marca",
    "/catalog": "Galería",
    "/connections": "Tus redes",
    "/settings": "Configuración",
    # Outside the menu.
    "/design": None,
    "/design/pasos": None,
    "/404": None,  # the app's own 404: outside the sidebar
    "/login": None,
    SIGNUP_ROUTE: None,
    LEGACY_SIGNUP_ROUTE: None,
    "/forgot": None,
    RESET_ROUTE: None,
    BRAND_START_ROUTE: None,
    CHOOSE_ROUTE: None,  # ADR 43 S3: the business selector, before any business opens
    SWITCH_ROUTE: None,  # ADR 43 S4: redeems a switch pass, then redirects to Inicio
    "/brand": None,
    "/brand/manual": None,
    "/brand/connect": None,
    "/brand/connect/setup": None,
    "/canva/callback": None,
    "/canva/return": None,
}

_BOTTOM_ROUTES = [route for _label, _source, _icon, route in layout.NAV_BOTTOM]
_BOTTOM_LABEL = {route: label for label, _source, _icon, route in layout.NAV_BOTTOM}


def _path(route: str) -> str:
    return _REAL_PATH.get(route, route)


def _lit_sidebar(path: str, query: dict[str, str] | None = None) -> list[str]:
    routes = nav_vm.current_routes(layout.NAV_ROUTES, path, query)
    by_route = {route: label for label, route in _ENTRY_BY_LABEL.items()}
    return [by_route[route] for route in routes]


def _lit_bottom(path: str, query: dict[str, str] | None = None) -> str:
    """The one bottom-bar cell lit: one of the four, or «Más» when none of them is."""
    from_week = nav_vm.comes_from_week(query or {})
    lit = [
        _BOTTOM_LABEL[route]
        for route in _BOTTOM_ROUTES
        if nav_vm.is_current(route, layout.NAV_ROUTES, path, from_week)
    ]
    assert len(lit) <= 1, f"{path}: {lit}"
    return lit[0] if lit else layout.MORE_LABEL


def test_every_registered_route_has_an_expectation() -> None:
    assert sorted(set(_registered_routes())) == sorted(_SIDEBAR_EXPECTED)


@pytest.mark.parametrize("route", sorted(_SIDEBAR_EXPECTED))
def test_each_route_lights_exactly_its_sidebar_entry(route: str) -> None:
    expected = _SIDEBAR_EXPECTED[route]
    assert _lit_sidebar(_path(route)) == ([expected] if expected else [])


@pytest.mark.parametrize("route", sorted(_SIDEBAR_EXPECTED))
def test_each_route_lights_exactly_one_bottom_cell(route: str) -> None:
    expected = _SIDEBAR_EXPECTED[route]
    entry_route = _ENTRY_BY_LABEL.get(expected) if expected else None
    want = _BOTTOM_LABEL.get(entry_route, layout.MORE_LABEL)
    assert _lit_bottom(_path(route)) == want


def test_home_lights_inicio_in_both_navigations() -> None:
    assert _lit_sidebar("/") == ["Inicio"]
    assert _lit_bottom("/") == "Inicio"
    # …and only on «/»: every path starts with «/».
    assert "Inicio" not in _lit_sidebar("/planner")


def test_a_ficha_lights_por_aprobar_and_from_tu_semana_lights_tu_semana() -> None:
    assert _lit_sidebar("/drafts/123") == ["Por aprobar"]
    assert _lit_bottom("/drafts/123") == layout.MORE_LABEL  # «Por aprobar» is in «Más»
    query = dict(
        pair.split("=", 1) for pair in week_return_query("2026-10-19", "lista")[1:].split("&")
    )
    assert _lit_sidebar("/drafts/123", query) == ["Tu semana"]
    assert _lit_bottom("/drafts/123", query) == "Tu semana"
    # The list itself is never «Tu semana», whatever its query says.
    assert _lit_sidebar("/drafts", query) == ["Por aprobar"]


def test_a_ficha_opened_from_aprobados_lights_aprobados_only() -> None:
    """m-24986801 (N7): `/drafts/<id>?desde=aprobados` is «Aprobados», never also «Por
    aprobar»; the list `/drafts` stays «Por aprobar» whatever its query says."""
    query = {"desde": "aprobados"}
    assert _lit_sidebar("/drafts/123", query) == ["Aprobados"]
    assert _lit_sidebar("/aprobados") == ["Aprobados"]
    assert _lit_sidebar("/aprobados", {"ver": "stickers"}) == ["Aprobados"]
    assert _lit_sidebar("/drafts", query) == ["Por aprobar"]
    assert _lit_sidebar("/drafts/123") == ["Por aprobar"]
    from_approved = nav_vm.comes_from_approved(query)
    lit = [
        route
        for route in _BOTTOM_ROUTES
        if nav_vm.is_current(route, layout.NAV_ROUTES, "/drafts/123", False, from_approved)
    ]
    assert lit == []  # «Aprobados» lives behind «Más» on the phone


def test_a_query_or_a_trailing_view_keeps_the_entry() -> None:
    assert _lit_sidebar("/planner/") == ["Tu semana"]
    assert _lit_sidebar("/publish", {"flow": "stories"}) == ["Publicar ahora"]
    # A prefix that is not a sub-screen lights nothing.
    assert _lit_sidebar("/draftsx") == []


def test_the_guest_rail_lets_the_more_specific_entry_win() -> None:
    def lit(path: str) -> list[str]:
        return nav_vm.current_routes(layout.GUEST_ROUTES, path)

    assert lit("/brand") == ["/brand"]
    assert lit(BRAND_START_ROUTE) == ["/brand"]
    assert lit("/brand/manual") == ["/brand"]
    assert lit("/brand/kit") == ["/brand/kit"]
    assert lit(SIGNUP_ROUTE) == [SIGNUP_ROUTE]
    assert lit("/login") == ["/login"]


def test_the_page_reads_the_browser_path_never_the_route_pattern() -> None:
    active = layout.route_is_current("/")
    assert "qNavLocation.pathname" in str(active)
    assert "rx_router_" not in str(active)
    data = active._get_all_var_data()
    assert data is not None
    assert "const qNavLocation = useLocation();" in data.hooks
    assert "react-router" in dict(data.imports)


def test_ficha_origin_comes_from_the_same_client_location() -> None:
    for route in ("/drafts", "/aprobados", "/planner"):
        rendered = str(layout.route_is_current(route))
        assert 'new URLSearchParams(qNavLocation.search).get("desde")' in rendered
        assert "rx_router_" not in rendered


def test_active_is_never_the_capsule_alone() -> None:
    """Weight 600 + `aria-current="page"` (not only the glass capsule), in gray 12."""
    rendered = str(layout._nav_item("Inicio", "house", "/", True).render())
    assert '"page"' in rendered
    assert '"600"' in rendered
    assert "gray-12" in rendered


def test_active_entry_never_returns_to_accent_text() -> None:
    """m-25418607: accent 11 on the glass capsule measured down to 1.1:1."""
    rendered = str(layout._nav_item("Inicio", "house", "/", True).render())
    assert "accent-11" not in rendered


def _menu_rules() -> list[tuple[str, str]]:
    """qualify.css as (selector, declarations), comments dropped and whitespace collapsed."""
    css = (Path(__file__).parent.parent / "assets" / "qualify.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        (" ".join(selector.split()), " ".join(body.split()))
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    ]


def _menu_rule(*parts: str) -> str:
    """The body of the one rule whose selector holds every part."""
    found = [body for sel, body in _menu_rules() if all(p in sel for p in parts)]
    assert len(found) == 1, parts
    return found[0]


def test_the_menu_island_has_no_depth_layer() -> None:
    """m-25418607: on the tall menu island that layer is a cone of light over the modules."""
    assert _menu_rule(".q-rail-island::before") == "content: none;"


def test_the_dark_menu_keeps_little_white_in_its_glass() -> None:
    """m-25418607: these values are what keeps white text at 4.5:1 or more."""
    body = _menu_rule(
        ":is(.dark, .dark-theme)", ".radix-themes:not(.light, .light-theme) .q-sidebar,"
    )
    fill = body.split("--q-glass-fill:")[1].split(";")[0]
    assert "radial-gradient" not in fill  # no pointer spot over the teal glow
    for value in (
        "--q-glass-sheen: linear-gradient(115deg, transparent 66%, rgba(255, 255, 255, 0.055));",
        "radial-gradient(circle at 28% 13%, rgba(255, 255, 255, 0.06), transparent 34%)",
        "linear-gradient(135deg, rgba(255, 255, 255, 0.06), rgba(255, 255, 255, 0.02) 47%, "
        "rgba(255, 255, 255, 0.05));",
        "--q-blob-gloss: linear-gradient(180deg, rgba(255, 255, 255, 0.10), "
        "rgba(255, 255, 255, 0.03) 46%, transparent);",
        "--q-blob-shimmer: rgba(255, 255, 255, 0.04);",
        "--q-blob-brightness: 0.45;",
    ):
        assert value in body


def test_the_menu_capsule_shadow_is_short_in_light() -> None:
    """m-25418607: the long shadow greyed the next row's label."""
    bodies = [
        body
        for sel, body in _menu_rules()
        if sel.startswith(".q-sidebar") and ".dark" not in sel and "--q-blob-shadow" in body
    ]
    assert len(bodies) == 1
    assert "--q-blob-shadow: 0 4px 10px rgba(15, 23, 42, 0.10), 0 1px 3px" in bodies[0]


def test_the_current_page_keeps_a_flat_background_while_the_capsule_is_away() -> None:
    body = _menu_rule(":has(.is-glass-hover)", '[aria-current="page"]', ":not(.is-glass-hover)")
    assert body == "background: var(--gray-a4);"


def test_the_credit_name_reads_in_gray_12() -> None:
    """m-25418607: accent 11 could not reach 4.5:1 on the menu's glass."""
    source = (_HERE / "ui" / "layout.py").read_text(encoding="utf-8")
    assert 'rx.text("Qualify", size="1", weight="medium", color=rx.color("gray", 12))' in source


def test_the_collapsed_menu_label_takes_the_menu_values() -> None:
    """m-25418607: the script appends the label outside `.q-sidebar`; dark read 2:1."""
    selectors = [sel for sel, body in _menu_rules() if "--q-blob-shadow" in body]
    mine = [sel for sel in selectors if ".q-sidebar" in sel]
    assert len(mine) == 2 and all(".q-glass-label" in sel for sel in mine)
    dark = next(sel for sel in mine if ".dark" in sel)
    assert ".radix-themes:not(.light, .light-theme) .q-glass-label" in dark
    assert ".radix-themes:is(.dark, .dark-theme) .q-glass-label" in dark


def test_the_visible_collapsed_label_has_no_filter() -> None:
    """m-25418607: a filter on it stops its backdrop-filter from seeing the page."""
    assert "filter: none;" in _menu_rule(".q-glass-label.is-visible")
