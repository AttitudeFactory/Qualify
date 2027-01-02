"""Layout primitives: the app shell every business page is built from.

    app_shell(
        page_header("Clientes interesados", "Personas que te dejaron sus datos."),
        page_body(...),
    )

The shell is built as **islands floating on the app ground** (design decision C,
docs/design-system.md §4 and §10.7): the sidebar is a stack of surfaces separated by
air, the page is another, and the ground shows between them. Grouping is done by the
gap, not by a rule.

Four guarantees a screen gets for free, so no page re-implements them:

* the sidebar — business on top, then the owner's jobs (Inicio · Atiende · Publica ·
  Resultados) and «Tu negocio» with Salir at the bottom — with the active item derived
  from the route;
* zen mode: one class on the nav root collapses every island to a 72 px rail, with the
  labels revealed by mask and the width springing (``assets/qualify.css``);
* the page panel, its gutter (``tokens.PAGE_X``) and its entrance;
* the header row with page actions and the colour-mode toggle in a fixed position.
"""

from __future__ import annotations

import copy
from collections.abc import Sequence

import reflex as rx
from qualify_api.auth import SIGNUP_ROUTE
from reflex.vars.base import VarData

from ..auth_state import AuthState
from ..business_vm import (
    CLOSE_DRAWER_LABEL,
    COLLAPSE_LABEL,
    CREDIT_LABEL,
    EXPAND_LABEL,
    HERE_LABEL,
    SWITCH_MENU_LABEL,
    credit_aria,
    rail_toggle_title,
)
from ..creators_access import CreatorsAccessState
from ..generation_state import BUSY_TEXT, GenerationState
from ..pending_state import HEARTBEAT_MS, PendingState
from ..r2_media import BACKEND_BASE
from . import tokens as T
from .nav_vm import FROM_APPROVED, FROM_WEEK, HOME_ROUTE, URL_FROM, is_current
from .primitives import (
    ASSIST_ID,
    MARK_Q,
    MARK_WAVES,
    BodyWidth,
    _count_tag,
    assist_shown_closed,
    body_class,
    loading_spinner,
    media_thumb,
    soon_badge,
    theme_toggle,
    tone_badge,
)
from .state import FOCUS_MORE, MORE_ID, NavState
from .steps_vm import DOCUMENT_JS

LANDING_URL = "https://qualify.la"

# An item is (label, lucide icon, route, enabled). Enabled items navigate to a working
# screen. A disabled item is a «Pronto» entry (N10, founder decision 4, 2026-10-23): it
# still navigates, to a screen that says what is coming and links to something that
# works today, and its row shows the word «Pronto» — never a dead row, never an empty
# screen. The active item is derived from the current route, never hardcoded.
Item = tuple[str, str, str, bool]

# Not a Lucide name: the app's own composed icon (`mention_icon`), resolved by `nav_icon`.
MENTION_ICON = "qualify-mention"

# m-24842957 (NAV-1): the menu map of docs/ux-guia-navegacion.md §3, ordered by the
# owner's four jobs — what is there for me today, answer people, publish, how am I doing
# — with the rarely touched business setup at the foot.
#
# Inicio (NAV-4, m-24842962), «Por responder» (ATENDER-1, m-24842990) and «Resultados»
# (RESULTADOS-5, m-24843003) have their own screens. Menciones and Tu página web are tabs
# of Resultados; their old routes only redirect there.
RESPOND_ROUTE = "/responder"
RESULTS_ROUTE = "/resultados"

NAV_HOME: list[Item] = [("Inicio", "house", HOME_ROUTE, True)]

# The two tinted zones keep the same two tints as before (no new colour): «Escuchas»
# became «Atiende» and «Publicas» became «Publica» (guide §3).
NAV_ZONES: list[tuple[str, str, list[Item]]] = [
    (
        "listen",
        "Atiende",
        [
            # One place to answer (founder decision 3): messages, buyers, comments,
            # WhatsApp chats and interested people are tabs of «Por responder».
            ("Por responder", "messages-square", RESPOND_ROUTE, True),
            # WA-12's «WhatsApp» entry is gone (m-25027373, BU-A10): its chats are
            # attended here, in «Por responder» (m-25029799); its promotions have their
            # own entry in «Publica» (m-25017862); its menu, profile, QR codes and
            # payment methods are in «Ajustes de chats»; the number's state and
            # activity in «Tus redes». An old `/whatsapp` address redirects there.
            # m-25017861 (D1, founder 2026-11-12): what the owner prepares once (the
            # menu, the starter questions…) lives apart from the messages, last in the
            # zone: answering comes first.
            ("Ajustes de chats", "sliders-horizontal", "/chats/ajustes", True),
        ],
    ),
    (
        "publish",
        "Publica",
        [
            # No "Marca" inside a session (§ request 2026-10-02): the Brand Kit is made
            # before the login and edited from Tu negocio → Tu marca.
            # m-24955912 (founder, 2026-11-05): the catalog opens the zone as «Galería» —
            # the place where the business's products, photos and videos live — because
            # the owner thinks Galería → Crear publicación → Por aprobar; in «Tu negocio»
            # as «Tus productos» it could not be found.
            ("Galería", "images", "/catalog", True),
            ("Crear publicación", "wand-sparkles", "/create", True),
            ("Por aprobar", "layout-list", "/drafts", True),
            # m-24986801: what the owner already approved, right below what waits for
            # them. No count: approved without a day is already Tu semana's number (N11).
            ("Aprobados", "list-checks", "/aprobados", True),
            ("Tu semana", "calendar-days", "/planner", True),
            # QUA-113: Stories is a flow inside Publicar, not an entry of its own.
            ("Publicar ahora", "upload", "/publish", True),
            ("Anuncios", "megaphone", "/promotions", True),
            # m-25017862 (D3, founder 2026-11-12): WhatsApp's promotions sit next to
            # «Anuncios» — both reach people who are not writing to you today.
            # Founder, 2026-11-14: the menu says «Promociones»; the page is «Promociones
            # por WhatsApp», which stays the entry's spoken name (`NAV_FULL_NAMES`).
            ("Promociones", "badge-percent", "/whatsapp/promociones", True),
        ],
    ),
]

# «Resultados», then what is coming, marked «Pronto» (decision 4; «Señales» is
# «Oportunidades» since the second round of decisions, §2b-6).
NAV_RESULTS: list[Item] = [
    # m-24843003 (RESULTADOS-5): Redes · WhatsApp · Tu página web · Quién habla de ti
    # are tabs of this one screen, so Menciones and Tu página web have no row of their own.
    ("Resultados", "trending-up", RESULTS_ROUTE, True),
    ("Creadores", "users", "/creadores", False),
    ("Oportunidades", "bell", "/signals", False),
]

# Entries whose «Pronto» depends on the business (docs/diseno-modulo-creadores.md §11):
# the item above stays `False` — what a business off the switch sees — and the menu
# swaps in the enabled entry when the Var is true. The routes, and so which entry is
# lit, do not change.
NAV_GATES: dict[str, rx.Var] = {"Creadores": CreatorsAccessState.enabled}

NAV_BUSINESS: list[Item] = [
    ("Tu marca", "swatch-book", "/brand/kit", True),
    # Connections enable everything above, so they belong to the business setup.
    ("Tus redes", "link", "/connections", True),
    # The account itself (2026-10-06): who is in, and changing the password.
    ("Configuración", "settings", "/settings", True),
]

# m-24842963 (NAV-6, N11): the entries that carry a pending count, by label (a label
# keeps its count when its route changes, e.g. «Por responder» → /responder):
# (badge text, tone, spoken name). `warn` only where people wait for an answer;
# `neutral` (the tone of «Pronto») where nothing is urgent. At 0 nothing is rendered.
NAV_COUNTERS: dict[str, tuple[rx.Var, str, rx.Var]] = {
    # m-25029799: WhatsApp's chats count only here (`attention.total`, each chat once);
    # there is no «WhatsApp» entry any more (m-25027373).
    "Por responder": (PendingState.respond_badge, "warn", PendingState.respond_aria),
    "Por aprobar": (PendingState.approve_badge, "neutral", PendingState.approve_aria),
    "Tu semana": (PendingState.schedule_badge, "neutral", PendingState.schedule_aria),
}

# m-24973458: the entries whose icon becomes the design system's ring while something
# of the business is being made (`GenerationState.busy`, read from the server). The
# ring takes the icon's slot, so the row keeps its geometry — also collapsed (zen) and
# on the phone's bottom bar, which reads this same map.
NAV_BUSY: dict[str, rx.Var] = {"Crear publicación": GenerationState.busy}

#: m-25017862: an entry whose menu word is a short form of its page's name. The full
#: name is the link's accessible name and the collapsed rail's label (`data-label`), so
#: «Promociones» is still told apart from «Anuncios» by a screen reader and in zen.
NAV_FULL_NAMES: dict[str, str] = {"Promociones": "Promociones por WhatsApp"}


def busy_icon(icon: rx.Component, busy: rx.Var | bool | None) -> rx.Component:
    """The entry's icon, or the ring in its place while ``busy`` (never both). The slot
    keeps the icon's width, so the name does not move when it turns."""
    if busy is None or busy is False:
        return icon
    shown = loading_spinner("sm") if busy is True else rx.cond(busy, loading_spinner("sm"), icon)
    return rx.box(
        shown,
        display="flex",
        align_items="center",
        justify_content="center",
        # the icon's own width, so the name lines up with every other row; the 20 px
        # ring overflows it by a pixel on each side, centred
        width=f"{T.ICON_MD}px",
        flex_shrink="0",
    )


def busy_attrs(label: str, busy: rx.Var | bool | None) -> dict:
    """`aria-busy` and the spoken name of a busy-aware entry. The name keeps the visible
    word first (WCAG 2.5.3) and then says what is going on. No `title`: collapsed, the
    menu's own glass label says it (`busy_label`); on a phone a title never shows."""
    if busy is None:
        return {}
    if isinstance(busy, bool):
        return (
            {"aria_busy": "true", "aria_label": f"{label}. {BUSY_TEXT}"}
            if busy
            else {"aria_busy": "false"}
        )
    return {
        "aria_busy": rx.cond(busy, "true", "false"),
        "aria_label": rx.cond(busy, f"{label}. {BUSY_TEXT}", label),
    }


def busy_label(label: str, busy: rx.Var | bool | None) -> rx.Var | str | None:
    """The collapsed menu's hover label (`data-label`) of a busy-aware entry, or None
    for any other entry (it keeps its own)."""
    if busy is None:
        return None
    if isinstance(busy, bool):
        return f"{label} · {BUSY_TEXT}" if busy else label
    return rx.cond(busy, f"{label} · {BUSY_TEXT}", label)


# The foot block's head (guide §3): the business setup, touched rarely.
BUSINESS_ZONE_LABEL = "Tu negocio"

# Flat view of the whole menu, in visual order. Kept because it is the cheapest thing to
# assert against in a test and the shape older code imported.
NAV_ITEMS: list[Item] = [
    *NAV_HOME,
    *[item for _zone, _label, items in NAV_ZONES for item in items],
    *NAV_RESULTS,
    *NAV_BUSINESS,
]

# m-24852260: the routes of each navigation, which `nav_vm.is_current` weighs against
# one another (the most specific entry wins). The bottom bar is lit by the sidebar's
# own routes, so «Más» lights exactly when the current entry is not one of its four.
NAV_ROUTES: tuple[str, ...] = tuple(route for _label, _icon, route, _enabled in NAV_ITEMS)
GUEST_ROUTES: tuple[str, ...] = ("/brand", "/brand/kit", SIGNUP_ROUTE, "/login")

# m-24842964 (NAV-7, docs/design-system.md §4.4): the phone's bottom bar. Four accesses
# taken from the sidebar's own entries — same icon and route (N1), so when a hub moves
# (NAV-4, ATENDER-1) the bar follows on its own — then «Más», which opens the drawer.
# «Crear» is the one approved short form of «Crear publicación» (decision 5).
BOTTOM_BAR_SOURCE: tuple[str, ...] = ("Inicio", "Por responder", "Crear publicación", "Tu semana")
BOTTOM_BAR_SHORT_FORM: dict[str, str] = {"Crear publicación": "Crear"}
MORE_LABEL = "Más"
MORE_ICON = "menu"
# What «Más» counts: the counted entries that live only behind the drawer and are not
# already on the bar (WhatsApp chats are part of «Por responder»).
MORE_COUNTED: tuple[str, ...] = ("Por aprobar",)
SIDEBAR_ID = "q-sidebar"


def _menu_entry(label: str) -> Item:
    return next(item for item in NAV_ITEMS if item[0] == label)


# (shown label, the sidebar label it comes from, icon, route).
NAV_BOTTOM: list[tuple[str, str, str, str]] = [
    (BOTTOM_BAR_SHORT_FORM.get(label, label), label, icon, route)
    for label, icon, route, _enabled in map(_menu_entry, BOTTOM_BAR_SOURCE)
]

# `⌘ .` / `Ctrl .` toggles zen. On a Mac, a tooltip with a `data-mac-title` (the Mac
# spelling of its shortcut) takes it as the pointer or focus reaches it — after
# hydration, so the server's «Ctrl .» never mismatches. Registered once per document:
# the sidebar mounts on every page, so the guard is what keeps it from stacking
# listeners. Two controls do it (m-24976899): «Contraer el menú» while expanded, the
# logo while collapsed — the key presses whichever one is on screen.
_ZEN_SHORTCUT = """
if (!window.__qZenKey) {
  window.__qZenKey = true;
  document.addEventListener('keydown', function (e) {
    if ((e.metaKey || e.ctrlKey) && e.key === '.') {
      var ids = ['q-zen-toggle', 'q-zen-expand'];
      for (var i = 0; i < ids.length; i++) {
        var b = document.getElementById(ids[i]);
        if (b && b.offsetParent !== null) { e.preventDefault(); b.click(); return; }
      }
    }
  });
  if (/Mac|iPhone|iPad/.test(navigator.platform || '')) {
    var mac = function (e) {
      var el = e.target.closest ? e.target.closest('[data-mac-title]') : null;
      if (el) el.title = el.getAttribute('data-mac-title');
    };
    document.addEventListener('mouseover', mac, true);
    document.addEventListener('focusin', mac, true);
  }
}
"""


def qualify_mark(size: int = 22) -> rx.Component:
    """The isotype (decided 2026-10-12): a Q that is also a radar. One hue, two
    luminosities — the Q in accent 11, the waves in accent 9 at 45 % — so the near
    signal stands out over the far ones. Radix variables, so it follows light/dark on
    its own. Static copies for outside the app: ``assets/qualify-mark*.svg``."""
    svg = rx.el.svg
    return svg(
        svg.g(
            svg.g(
                *(svg.path(d=d) for d in MARK_WAVES),
                stroke="var(--accent-9)",
                stroke_opacity="0.45",
            ),
            svg.g(*(svg.path(d=d) for d in MARK_Q), stroke="var(--accent-11)"),
            svg.circle(cx=12, cy=12, r=2, fill="var(--accent-11)", stroke="var(--accent-11)"),
            fill="none",
            stroke_width="2",
            stroke_linecap="round",
            stroke_linejoin="round",
            transform="rotate(90 12 12)",
        ),
        view_box="0 0 24 24",
        width=f"{size}px",
        height=f"{size}px",
        flex_shrink="0",
        aria_hidden="true",
    )


# "Menciones": an @ that speaks (founder request 2026-10-14 — the plain bubble read as a
# conversation, and WhatsApp uses it). Lucide has no such glyph; it is built from two
# Lucide (ISC) icons that share the same r=10 ring around (12, 12): `at-sign`'s outer arc
# IS `message-circle`'s bubble. The @ keeps its opening bottom-right, the bubble keeps its
# tail bottom-left (verbatim from `message-circle`), and the hook of the @ runs into the
# ring as in `at-sign`. Inner circle 3.5 (not 4) for air at 18 px. Same 24-unit grid,
# 2-unit stroke and round caps as every other menu icon — nothing scaled.
_MENTION_INNER_RADIUS = "3.5"
_MENTION_RING = (
    "M15.5 8.5v4.5a3.25 3.25 0 0 0 6.5 0v-1"  # the @'s hook, into the ring at (22, 12)
    "A10 10 0 1 0 2.992 16.342"  # the ring, up and around, to the tail
    "a2 2 0 0 1 .094 1.167l-1.065 3.29a1 1 0 0 0 1.236 1.168l3.413-.998a2 2 0 0 1 1.099.092"
    "A10 10 0 0 0 18 20"  # on along the bottom, stopping at the @'s opening
)


def mention_icon(size: int) -> rx.Component:
    """The Menciones icon, drawn like `rx.icon` (currentColor, 2-unit stroke)."""
    svg = rx.el.svg
    return svg(
        svg.circle(cx=12, cy=12, r=_MENTION_INNER_RADIUS),
        svg.path(d=_MENTION_RING),
        view_box="0 0 24 24",
        width=f"{size}px",
        height=f"{size}px",
        fill="none",
        stroke="currentColor",
        stroke_width="2",
        stroke_linecap="round",
        stroke_linejoin="round",
        flex_shrink="0",
        aria_hidden="true",
    )


def nav_icon(icon: str, size: int) -> rx.Component:
    """A menu item's icon: a Lucide name, or one of the app's own composed icons.
    Never shrinks: a long label next to «Pronto» squeezed it to a sliver (m-24854881)."""
    if icon == MENTION_ICON:
        return mention_icon(size)
    return rx.icon(icon, size=size, flex_shrink="0")


def brand_mark(size: int = 22, heading_size: str = "5") -> rx.Component:
    """The wordmark: the Q-radar mark + "Qualify". Same everywhere it appears."""
    return rx.hstack(
        qualify_mark(size),
        # A text, not a heading: the wordmark must not enter the page outline as an h1.
        rx.text("Qualify", size=heading_size, weight="bold", letter_spacing="-0.02em"),
        align="center",
        spacing="2",
    )


def _nav_row(
    icon: str,
    label: str,
    *,
    active: rx.Var | bool = False,
    trailing: rx.Component | None = None,
    below: rx.Component | None = None,
    tooltip: rx.Var | str | None = None,
    busy: rx.Var | bool | None = None,
) -> rx.Component:
    """The geometry of every sidebar row, whatever wraps it.

    ``below`` goes on a second line under the name (a «Pronto» entry, m-24854881): the
    name keeps the whole row and never has to share it with the badge; the icon stays on
    the name's line.

    Kept in one place because zen centres the icon by collapsing the label to zero
    width: if a link row and a button row had different padding, their icons would land
    in different columns the moment the rail collapses. The wrapper (``rx.link`` or
    ``rx.el.button``) carries no padding of its own.
    """
    # Last resort only: a name too long for its row ends in «…» (full name in
    # `data-label`) instead of pushing the icon out of its column (m-24854881).
    name_style = {
        "whiteSpace": "nowrap",
        "overflow": "hidden",
        "textOverflow": "ellipsis",
        "minWidth": "0",
        "fontSize": "var(--font-size-3)",
    }
    if below is None:
        icon_part = busy_icon(nav_icon(icon, T.ICON_MD), busy)
        text_part = rx.el.span(label, class_name="q-label", style=name_style)
    else:
        # The icon sits in a box one text line tall, so it centres on the name's line
        # and not between the name and the line below it.
        icon_part = rx.box(
            nav_icon(icon, T.ICON_MD),
            display="flex",
            align_items="center",
            height="var(--line-height-3)",
            flex_shrink="0",
        )
        text_part = rx.el.span(
            rx.el.span(label, style={**name_style, "display": "block"}),
            below,
            class_name="q-label",
            style={"display": "flex", "flexDirection": "column", "minWidth": "0"},
        )
    return rx.hstack(
        icon_part,
        text_part,
        *([trailing] if trailing is not None else []),
        # Centred on the label's line box: Reflex's hstack defaults to `start`, which
        # pinned the 18 px icon to the top of the 24 px text line. A two-line row
        # starts at the top instead: its icon box is already the name's line.
        align="center" if below is None else "start",
        width="100%",
        gap="0.6rem",
        # 32 px on a desktop (m-25249766: the whole menu fits a 900 px window); a phone's
        # drawer keeps 44 px rows (`.q-sidebar .q-nav-item`, assets/qualify.css).
        padding="0.25rem 0.6rem",
        border_radius=T.RADIUS_CONTROL,
        # No fill of its own: the active/hover surface is the glass capsule that
        # `assets/glass-nav.js` moves between rows (one per island). The flat fallback
        # for a document without the script lives in `assets/qualify.css`, keyed on the
        # wrapper's `aria-current="page"`.
        color=rx.cond(active, rx.color("gray", 12), rx.color("gray", 11)),
        font_weight=rx.cond(active, "600", "400"),
        class_name="q-nav-item",
        custom_attrs={"data-label": label if tooltip is None else tooltip},
    )


def _count_badge(label: str) -> rx.Component | None:
    """The pending count of an entry (N11), or None for an entry that has none. Shown
    only above 0; hidden in zen like «Pronto» (the tab title still carries the total)."""
    counter = NAV_COUNTERS.get(label)
    if counter is None:
        return None
    text, tone, _spoken = counter
    return rx.cond(
        text != "",
        rx.box(tone_badge(text, tone), class_name="q-soon", margin_left="auto"),
    )


def route_is_current(route: str, routes: Sequence[str] = NAV_ROUTES) -> rx.Var:
    """Whether ``route``'s entry is «you are here» — the one helper both navigations use
    (m-24852260). React Router owns the current location: a server event queued before
    navigation may still return the previous URL. Reading that server snapshot makes
    the selection lag a click behind. The hook also follows browser back/forward;
    the matching rule itself lives in ``nav_vm.is_current``."""
    location = VarData(
        imports={"react-router": ["useLocation"]},
        hooks={"const qNavLocation = useLocation();": None},
    )
    path = rx.Var(_js_expr="qNavLocation.pathname", _var_type=str, _var_data=location).guess_type()
    origin = rx.Var(
        _js_expr=f'(new URLSearchParams(qNavLocation.search).get("{URL_FROM}") || "")',
        _var_type=str,
        _var_data=location,
    ).guess_type()
    return is_current(route, routes, path, origin == FROM_WEEK, origin == FROM_APPROVED)


def _after_hydration() -> rx.Var:
    """True from the first effect after React hydrated the prerendered page; false in
    the prerendered HTML and in the first client render, so both agree.

    For a browser script that edits the rail's DOM (`assets/glass-nav.js`): loaded
    before hydration, it added the capsule to the server's HTML (the active row is
    known at prerender since m-24993451), React found a node it never rendered (minified
    error #418) and re-created the whole document client-side, which re-appended
    `__reflex_global_styles` after emotion's `<style>` tags so Radix base `display`
    rules beat emotion's responsive ones (mobile controls shown on desktop).

    Really "after mount": it also starts false on every client-side page mount, which is
    harmless — React dedupes the async script and `glass-nav.js` guards `__qGlassNav`."""
    hydrated = VarData(
        imports={"react": ["useEffect", "useState"]},
        hooks={
            "const [qHydrated, setQHydrated] = useState(false);"
            " useEffect(() => setQHydrated(true), []);": None
        },
    )
    return rx.Var(_js_expr="qHydrated", _var_type=bool, _var_data=hydrated).guess_type()


def _nav_item(
    label: str, icon: str, route: str, enabled: bool, routes: Sequence[str] = NAV_ROUTES
) -> rx.Component:
    """One menu entry, always a link. A «Pronto» entry (``enabled=False``) carries the
    word «Pronto» as text on a second line under its name (N10: never only by colour or
    by looking off; founder, 2026-10-26: the name is never cut to make room for it) and
    opens its own screen, which says what is coming and where to go today. An entry
    with something waiting carries its count on the right (N11, m-24842963)."""
    active = route_is_current(route, routes)
    count = _count_badge(label) if enabled else None
    busy = NAV_BUSY.get(label) if enabled else None
    soon = None if enabled else rx.box(soon_badge(), class_name="q-soon", line_height="1")
    return rx.link(
        _nav_row(
            icon,
            label,
            active=active,
            trailing=count,
            below=soon,
            tooltip=(
                NAV_FULL_NAMES.get(label) or busy_label(label, busy)
                if enabled
                else f"{label} · Pronto"
            ),
            busy=busy,
        ),
        # m-25029799: every entry opens its bare route (the «WhatsApp» entry no longer
        # opens chats on its badge's chip: it has no chats and no badge).
        href=route,
        width="100%",
        underline="none",
        aria_current=rx.cond(active, "page", ""),
        # N10: the count is announced with what it counts («Por aprobar: 3
        # publicaciones esperan tu aprobación»); only on counted entries.
        **({"aria_label": NAV_COUNTERS[label][2]} if enabled and label in NAV_COUNTERS else {}),
        # m-25017862: a short menu word is announced by its page's full name.
        **({"aria_label": NAV_FULL_NAMES[label]} if label in NAV_FULL_NAMES else {}),
        # m-24973458: «Crear publicación» while a publication is being made.
        **busy_attrs(label, busy),
        # No-op on desktop (the drawer is never open there); on a phone viewport
        # this is what makes picking a page also close the overlay instead of
        # leaving it covering the page that just loaded underneath it.
        on_click=NavState.close_mobile_nav,
    )


def nav_entry_sample(label: str, icon: str, *, busy: bool) -> rx.Component:
    """One sidebar entry in its own island, with ``busy`` fixed — the `/design` sample of
    «Crear publicación» while a publication is being made (m-24973458)."""
    return _island(
        rx.box(
            _nav_row(icon, label, busy=busy, tooltip=busy_label(label, busy)),
            **busy_attrs(label, busy),
        ),
        width="100%",
        max_width="16rem",
    )


def _gated_nav_item(item: Item) -> rx.Component:
    """An entry of `NAV_GATES`: «Pronto» for a business off the switch, the working
    entry for one on it (m-24946129). Any other entry is drawn as it is."""
    label, icon, route, enabled = item
    gate = NAV_GATES.get(label)
    if gate is None or enabled:
        return _nav_item(*item)
    return rx.cond(gate, _nav_item(label, icon, route, True), _nav_item(*item))


def _island(*children: rx.Component, tint: str | None = None, **props) -> rx.Component:
    """A floating block of glass. `tint` names a zone; without one it is neutral. Since
    m-25249766 the menu is ONE island (`sidebar`, founder 2026-12-06, decision 3); the
    zones inside it are `_nav_group` bands, not islands of their own.

    The material (translucent fill, backdrop blur, inset highlight, hairline) is CSS —
    `.q-island` in `assets/qualify.css`, "Liquid glass menu" — so light and dark are
    two sets of variables rather than two trees. A zone only hands the stylesheet its
    wash and its line colour through custom properties; the glass sits on top of them.
    """
    style: dict = {
        "padding": "0.4rem 0.35rem 0.5rem",
        "width": "100%",
        "class_name": "q-island",
        "spacing": "1",
        "align_items": "stretch",
    }
    if tint:
        style["style"] = {"--q-zone-tint": T.zone_tint(tint), "--q-zone-line": T.zone_line(tint)}
    style.update(props)
    return rx.vstack(*children, **style)


def _nav_group(*children: rx.Component, tint: str | None = None, **props) -> rx.Component:
    """A group of the menu's one island, separated from the next by air (P4). A zone
    («Atiende», «Publica») keeps its alpha-3 wash and alpha-6 line as a rounded band
    inside the island (§11.2) — a surface, no glass of its own, so no backdrop-filter."""
    style: dict = {"width": "100%", "class_name": "q-nav-group"}
    if tint:
        style["class_name"] = "q-nav-group q-nav-group--zone"
        style["style"] = {"--q-zone-tint": T.zone_tint(tint), "--q-zone-line": T.zone_line(tint)}
    style.update(props)
    return rx.vstack(*children, spacing="0", align_items="stretch", **style)


def _zone_head(label: str, zone: str) -> rx.Component:
    return rx.hstack(
        rx.text(
            label,
            size="1",
            weight="medium",
            color=T.zone_ink(zone),
            class_name="q-label q-mono",
            style={"letterSpacing": "0.09em", "textTransform": "uppercase"},
            white_space="nowrap",
        ),
        width="100%",
        padding="0.15rem 0.6rem 0.1rem",
        class_name="q-zone-head",
        height="1.35rem",
        align="center",
    )


def business_logo(size: str = "36px", icon_size: int = T.ICON_MD) -> rx.Component:
    """The open business's main Brand Kit logo on a neutral tile (`.q-biz-logo`:
    `contain`, so a white or transparent logo still reads in dark mode), or the store
    icon when it has none. ``alt=""``: the business name always sits next to it (or the
    control around it carries the name). The path lives an hour; the shell mints a fresh
    one on mount when it is getting old (`AuthState.refresh_business_logo`)."""
    return rx.box(
        media_thumb(
            # `/r2media` is served by the backend, not the frontend's origin.
            rx.cond(
                AuthState.business_logo_src != "",
                BACKEND_BASE + AuthState.business_logo_src,
                "",
            ),
            size=size,
            icon="store",
            icon_size=icon_size,
            fit="contain",
        ),
        class_name="q-biz-logo",
        flex_shrink="0",
    )


#: The logo on the expanded row: a little under the collapsed 36 px so a 232 px rail
#: still leaves the name room next to the 44 px «Contraer el menú».
_ROW_LOGO = "32px"


def _business_menu_item(option: rx.Var) -> rx.Component:
    """One business of the login. The open one is marked «Aquí estás» and does nothing;
    the others switch (the browser sends back their position only)."""
    here = option["current"].to(str) != ""
    return rx.cond(
        here,
        rx.menu.item(
            rx.icon("store", size=T.ICON_SM, flex_shrink="0"),
            rx.el.span(option["name"].to(str), style=_CHIP_TEXT_STYLE),
            rx.hstack(
                rx.icon("check", size=T.ICON_SM),
                rx.text(HERE_LABEL, size="1", weight="medium"),
                spacing="1",
                align="center",
                class_name="q-here-mark",
                margin_left="auto",
                flex_shrink="0",
            ),
            min_height="2.75rem",
            gap="0.5rem",
            aria_current="true",
        ),
        rx.menu.item(
            rx.icon("store", size=T.ICON_SM, flex_shrink="0"),
            rx.el.span(option["name"].to(str), style=_CHIP_TEXT_STYLE),
            on_click=AuthState.switch_business(option["index"].to(str)),
            min_height="2.75rem",
            gap="0.5rem",
        ),
    )


def _business_name(name: rx.Var | str) -> rx.Component:
    return rx.text(
        name,
        size="3",
        title=name,
        weight="bold",
        letter_spacing="-0.02em",
        min_width="0",
        class_name="q-biz-name",
        as_="span",
    )


def _business_switcher() -> rx.Component:
    """Logo + name: with 2+ businesses a button that opens «Cambiar de negocio» (ADR 43
    S4, moved here from the header chip by m-24976899); with one, plain text — nothing
    to choose, so nothing to tap. Without a session (`/design`, a guest) the name falls
    back to «Qualify» so it never reads empty."""
    name = rx.cond(AuthState.business_name != "", AuthState.business_trigger_label, "Qualify")
    plain = rx.hstack(
        business_logo(_ROW_LOGO),
        _business_name(name),
        align="center",
        spacing="2",
        min_width="0",
        flex="1",
        class_name="q-biz-trigger q-biz-trigger--plain",
    )
    switchable = rx.menu.root(
        rx.menu.trigger(
            rx.el.button(
                business_logo(_ROW_LOGO),
                _business_name(name),
                rx.icon("chevron-down", size=T.ICON_SM, flex_shrink="0", color=T.TEXT_MUTED),
                type="button",
                class_name="q-biz-trigger",
                disabled=AuthState.opening_business != "",
                aria_label=AuthState.business_trigger_aria,
            ),
        ),
        rx.menu.content(
            rx.text(
                SWITCH_MENU_LABEL,
                size="1",
                weight="medium",
                color=T.TEXT_MUTED,
                padding="0.35rem 0.75rem",
            ),
            rx.foreach(AuthState.business_menu, _business_menu_item),
            align="start",
            min_width="15rem",
        ),
    )
    return rx.cond(AuthState.can_switch_business, switchable, plain)


def _rail_icon_button(icon: str, label: str, *, shortcut: bool = True, **props) -> rx.Component:
    """A 44×44 icon control of the top row (WCAG 2.5.5 / N12 thumb target)."""
    return rx.el.button(
        rx.icon(icon, size=T.ICON_SM),
        type="button",
        aria_label=label,
        title=rail_toggle_title(label) if shortcut else label,
        custom_attrs={"data-mac-title": rail_toggle_title(label, mac=True)} if shortcut else {},
        **props,
    )


def tenant_block() -> rx.Component:
    """Top island (alternative B, «El logo abre y cierra», m-24976899).

    Expanded: one row — the business's logo and name (which opens «Cambiar de negocio»
    with 2+ businesses) and «Contraer el menú». Collapsed: the logo alone, and the logo
    IS «Expandir el menú» — same place, at the top; on hover/focus it shows the
    open-panel icon (CSS on the button, `.q-rail-expand`). On a phone the rail is the
    «Más» drawer: no collapsed mode, and «Cerrar el menú» (×) takes the toggle's place.
    Which control shows is CSS (`assets/qualify.css`, "Sidebar top row"), so the
    collapse never moves anything to the bottom. Under the row, «Con el respaldo de
    ◎ Qualify» (`CREDIT_LABEL`) links to the landing."""
    row = rx.hstack(
        _business_switcher(),
        _rail_icon_button(
            "panel-left-close",
            COLLAPSE_LABEL,
            id="q-zen-toggle",
            class_name="q-rail-btn q-rail-collapse",
            on_click=NavState.toggle_zen,
        ),
        _rail_icon_button(
            "x",
            CLOSE_DRAWER_LABEL,
            shortcut=False,
            class_name="q-rail-btn q-rail-close",
            # Back to the «Más» that opened the drawer (keyboard and screen readers).
            on_click=[NavState.close_mobile_nav, rx.call_script(FOCUS_MORE)],
        ),
        align="center",
        spacing="0",
        width="100%",
        min_width="0",
        class_name="q-biz-row",
    )
    expand = rx.el.button(
        business_logo(),
        rx.box(
            rx.icon("panel-left-open", size=T.ICON_SM),
            class_name="q-rail-expand__icon",
            aria_hidden="true",
        ),
        id="q-zen-expand",
        type="button",
        class_name="q-rail-expand",
        aria_label=EXPAND_LABEL,
        title=rail_toggle_title(EXPAND_LABEL),
        custom_attrs={"data-mac-title": rail_toggle_title(EXPAND_LABEL, mac=True)},
        on_click=NavState.toggle_zen,
    )
    made_with = rx.link(
        rx.hstack(
            rx.text(CREDIT_LABEL, size="1", color=T.TEXT_MUTED),
            qualify_mark(T.ICON_SM),
            rx.text("Qualify", size="1", weight="medium", color=rx.color("gray", 12)),
            align="center",
            spacing="1",
            white_space="nowrap",
        ),
        href=LANDING_URL,
        is_external=True,
        underline="none",
        class_name="q-label q-credit",
        aria_label=credit_aria(),
    )
    return _nav_group(row, expand, made_with)


def logout_action() -> rx.Component:
    """Bottom of the sidebar: ends the login (every business of it). Changing business
    without leaving is the header chip's «Cambiar de negocio» (ADR 43, `business_chip`)."""
    return rx.el.button(
        _nav_row("log-out", "Salir"),
        on_click=AuthState.logout,
        width="100%",
        padding="0",
        border="none",
        background="transparent",
        cursor="pointer",
        text_align="left",
        font="inherit",
    )


def _guest_islands() -> rx.Component:
    """The rail of a pre-login Brand Kit (§ request 2026-10-02): no sections — every
    other page needs a login — only where the kit is being saved and the way into an
    account (the signup with that email adopts it)."""
    # "Tu marca" under "Tu negocio" is the same label and route as the logged-in rail's
    # entry (m-24842958, N1: one name per place), so a pointer to it holds for a guest
    # too. "Crea tu marca" is the creation entry (/brand), same words as its header.
    return rx.fragment(
        _nav_group(
            _nav_item("Crea tu marca", "palette", "/brand", True, GUEST_ROUTES),
            rx.text(
                "Guardando en ",
                rx.text.strong(AuthState.guest_email),
                size="1",
                color=T.TEXT_MUTED,
                class_name="q-label",
                padding="0.25rem 0.5rem",
                overflow_wrap="anywhere",
            ),
        ),
        _nav_group(
            _zone_head(BUSINESS_ZONE_LABEL, "business"),
            _nav_item("Tu marca", "swatch-book", "/brand/kit", True, GUEST_ROUTES),
            rx.divider(margin="0.15rem 0"),
            _nav_item("Crear cuenta", "user-plus", SIGNUP_ROUTE, True, GUEST_ROUTES),
            _nav_item("Iniciar sesión", "log-in", "/login", True, GUEST_ROUTES),
            rx.divider(margin="0.15rem 0"),
            rx.el.button(
                _nav_row("mail", "Usar otro correo"),
                on_click=AuthState.leave_brand_draft,
                width="100%",
                padding="0",
                border="none",
                background="transparent",
                cursor="pointer",
                text_align="left",
                font="inherit",
            ),
            class_name="q-nav-group q-nav-foot",
        ),
    )


#: This page load, read in the browser (never while prerendering: see `drawer_open`).
_PAGE_LOAD = rx.Var(_js_expr=DOCUMENT_JS, _var_type=str).guess_type()


def drawer_open() -> rx.Var[bool]:
    """The phone's «Más» drawer is open, and was opened on this page load. The server
    keeps `NavState` across a reload; the comparison is made in the browser, so a loaded
    page never shows the drawer, not even for a moment. `&` stops at a closed drawer, so
    the prerender never reaches `window`."""
    return NavState.mobile_open & (NavState.mobile_page_load == _PAGE_LOAD)


def sidebar() -> rx.Component:
    return rx.el.nav(
        rx.script(_ZEN_SHORTCUT),
        rx.script(_KEEP_BAR_STILL),
        # The liquid glass capsule and zen label (assets/qualify.css, "Liquid glass
        # menu"). A plain `<script async src>` rendered here rather than an
        # `rx.App(head_components=…)` entry: React 19 hoists an async script to the
        # head and loads it once per document whatever page mounts the rail, and it
        # does not depend on react-helmet (which `head_components` use, and which only
        # injects on Reflex >= 0.9.9 — the shared venv was at 0.9.7 on 2026-10-08).
        # The file guards its own double-run. Rendered only once React has hydrated
        # (`_after_hydration`): the script adds the capsule to the prerendered rail, and
        # doing that before hydration makes React throw the whole document away and
        # re-create it, which re-appends the global stylesheet after emotion's rules.
        rx.cond(_after_hydration(), rx.el.script(src="/glass-nav.js", async_=True)),
        # m-24842963 (NAV-6): the pending counts are re-read on every screen (the rail
        # mounts with each page) and every 30 s while one is open; the same read writes
        # «(N)» at the start of the tab title. Browser-side timer, stops with the page.
        # The same beat closes the session of a member removed from the business. The
        # beat also fires on mount; the check is cached, so it is cheap.
        rx.moment(
            interval=HEARTBEAT_MS,
            on_change=lambda _tick: [AuthState.watch_membership, PendingState.tick],
            display="none",
        ),
        # m-25249766: ONE island of glass for the whole menu (founder, 2026-12-06,
        # decision 3): the groups inside are bands, the capsule one per menu. The shell
        # went from 7 surfaces with backdrop-filter (6 islands + header) to 2.
        _island(
            tenant_block(),
            rx.cond(
                AuthState.is_guest,
                _guest_islands(),
                rx.fragment(
                    _nav_group(*[_nav_item(*item) for item in NAV_HOME]),
                    *[
                        _nav_group(
                            _zone_head(label, zone), *[_nav_item(*i) for i in items], tint=zone
                        )
                        for zone, label, items in NAV_ZONES
                    ],
                    _nav_group(*[_gated_nav_item(item) for item in NAV_RESULTS]),
                    _nav_group(
                        _zone_head(BUSINESS_ZONE_LABEL, "business"),
                        *[_nav_item(*item) for item in NAV_BUSINESS],
                        rx.divider(margin="0.15rem 0"),
                        logout_action(),
                        class_name="q-nav-group q-nav-foot",
                    ),
                ),
            ),
            spacing="2",
            padding="0.4rem 0.35rem 0.5rem",
            class_name="q-island q-rail-island",
        ),
        aria_label="Secciones",
        # The bottom bar's «Más» names the drawer it opens (`aria-controls`).
        id=SIDEBAR_ID,
        # The Creadores switch is read with the counts (cheap, once per business).
        # m-24973458: and whether a publication is being made (polls only while one is).
        on_mount=[
            PendingState.on_shell_mount,
            # m-24976899: the business logo of the top row (fresh path, right tenant).
            AuthState.refresh_business_logo,
            CreatorsAccessState.check,
            GenerationState.on_shell_mount,
        ],
        class_name=rx.cond(
            NavState.zen,
            rx.cond(drawer_open(), "q-sidebar q-zen q-mobile-open", "q-sidebar q-zen"),
            rx.cond(drawer_open(), "q-sidebar q-mobile-open", "q-sidebar"),
        ),
        # What `drawer_history.DRAWER_HISTORY` watches.
        custom_attrs={"data-mobile-open": rx.cond(drawer_open(), "true", "false")},
        display="flex",
        flex_direction="column",
        gap=T.GAP,
        padding=T.GAP,
        height="100vh",
        position="sticky",
        top="0",
        flex_shrink="0",
        overflow="hidden auto",
    )


_CHIP_TEXT_STYLE = {
    "overflow": "hidden",
    "textOverflow": "ellipsis",
    "whiteSpace": "nowrap",
    "minWidth": "0",
}


def business_chip() -> rx.Component:
    """ADR 43 A9 on a phone only: «Estás en {negocio}» above the page title.

    m-24976899 moved the business (and «Cambiar de negocio») to the sidebar's top row.
    On desktop and tablet that row is always on screen, so the header no longer repeats
    it; on a phone the sidebar is the «Más» drawer, closed by default, and nothing else
    on the screen says which business is open — so this compact, plain label stays
    there (`.q-business-chip`, shown only at ≤ 640 px). No menu: switching lives in
    the drawer's top row. Neutral and monochrome on purpose: no second hue (§2.3)."""
    return rx.cond(
        AuthState.is_authenticated,
        rx.box(
            tone_badge(AuthState.business_chip_label, "neutral", icon="store", size="1"),
            overflow="hidden",
            style={"textOverflow": "ellipsis", "whiteSpace": "nowrap"},
            max_width="100%",
            min_width="0",
            class_name="q-business-chip",
        ),
    )


def session_badge() -> rx.Component:
    """Kept for import compatibility; the session now lives in the sidebar
    (`tenant_block` on top, `logout_action` at the bottom). Renders nothing."""
    return rx.fragment()


#: The page subtitle's id: the h1 names it in `aria-describedby` (one header per page).
SUBTITLE_ID = "q-page-subtitle"


def page_header(
    title: str | rx.Var,
    subtitle: str | rx.Var | None = None,
    *actions: rx.Component,
    badge: rx.Component | None = None,
    kicker: rx.Component | None = None,
    show_session: bool = False,
    title_id: str = "",
) -> rx.Component:
    """Title row of a business page.

    ``title_id``: an id for the ``h1``, which can then take the focus (a page whose body is
    read again keeps its title on screen).

    ``actions`` render right-aligned, in the order given, before the colour-mode toggle.
    On a phone (≤ 640 px) only the line with the title, the badge, the actions and the
    toggle stays pinned; the business chip, the kicker and the subtitle scroll away
    (m-25142793). Actions that do not fit beside the title wrap to a second row of that
    pinned line; the title ends in «…» before it ever pushes the toggle down.
    ``badge`` sits next to the title — for a state that describes the whole page ("demo",
    a count), never for an action. ``show_session`` is accepted for compatibility and
    ignored: the session lives in the sidebar.

    ``kicker`` is additive — every existing call site is unaffected. It is a whole component (same
    convention as ``badge``, not a raw string) that renders ABOVE the title — pass it
    already styled as the small-caps eyebrow treatment the sidebar's zone labels and
    `section` already use elsewhere (uppercase, letter-spaced, muted), for the one case
    a page needs a label above its title rather than beside it, e.g. a step counter.
    The h1 is size 6 on every page, size 5 on a phone (`assets/qualify.css`); exactly one
    per page (`as_="h1"` below, §8).
    """
    # m-25142793: laid out by `assets/qualify.css` («Encabezado de página»).
    # · > 640 px — the title column (kicker, title, subtitle) and each action,
    #   top-aligned flex items that wrap below the column when they do not fit; the toggle
    #   keeps the bar's top-right corner; the sheet `.q-page-header` is the sticky glass.
    # · ≤ 640 px — the sheet gives up its box (`display: contents`) and only the bar is
    #   pinned: title (+ badge), the actions, the toggle in its top-right corner. The
    #   chip, the kicker and the subtitle scroll away, so they need a copy OUTSIDE the
    #   bar (`.q-page-head-top`, `.q-page-head-sub`); each copy is `display: none` at
    #   the other width, so a page reads and tabs through one of them only.
    # Layout lives in the stylesheet, not in props: a prop would outrank the media query.
    described = {"aria-describedby": SUBTITLE_ID} if subtitle is not None else {}
    focusable = {"id": title_id, "tab_index": -1} if title_id else {}
    title_row = rx.hstack(
        rx.heading(title, size="6", as_="h1", custom_attrs=described, **focusable),
        *([badge] if badge is not None else []),
        align="center",
        spacing="2",
        class_name="q-page-head-title",
    )
    column = rx.box(
        *(
            [rx.box(copy.deepcopy(kicker), class_name="q-page-head-kicker q-page-head-wide")]
            if kicker is not None
            else []
        ),
        title_row,
        *(
            [
                rx.text(
                    subtitle,
                    size="2",
                    color=T.TEXT_MUTED,
                    id=SUBTITLE_ID,
                    class_name="q-page-head-desc q-page-head-wide",
                )
            ]
            if subtitle is not None
            else []
        ),
        class_name="q-page-head-main",
    )
    bar = rx.box(
        column,
        *([rx.box(*actions, class_name="q-page-head-actions")] if actions else []),
        # Ghost: the toggle is a page control, never the page's one solid action (P3).
        rx.box(theme_toggle(), class_name="q-page-head-toggle"),
        class_name="q-page-head-bar",
    )
    top = rx.box(
        # ADR 43 A9: the active business — on a phone only (m-24976899); above it,
        # the sidebar's top row is always on screen.
        business_chip(),
        *([rx.box(kicker, class_name="q-page-head-kicker")] if kicker is not None else []),
        class_name="q-page-head-top",
    )
    return rx.box(
        top,
        bar,
        *(
            # the phone's copy, read as content there (a screen reader on a phone may
            # not announce `aria-describedby` on a heading); the wide copy, which the
            # h1 names, is `display: none` at that width, so nothing is read twice
            [rx.text(subtitle, size="2", color=T.TEXT_STRONG, class_name="q-page-head-sub")]
            if subtitle is not None
            else []
        ),
        # A sheet of glass pinned to the top of the panel (`.q-page-header`,
        # assets/qualify.css): the panel is the scroll container, so `sticky` works.
        # `.q-page-head` scopes the m-25142793 layout (the wizard's `step_head` shares
        # `.q-page-header` but not this structure).
        class_name="q-page-header q-page-head",
    )


def page_body(
    *children: rx.Component,
    spacing: str = "4",
    align_items: str = "start",
    width: BodyWidth = "full",
) -> rx.Component:
    """The gutter every block below the header shares. Children settle in on load,
    staggered by position — one orchestrated entrance per screen, never per component.

    ``width="read"`` is the reading column (§12.8): forms and settings, on the left,
    under the title. ``"full"`` (the default) is for lists and grids. It also takes a
    Var holding one of the two.
    """
    return rx.vstack(
        *children,
        width="100%",
        max_width=T.CONTENT_MAX,
        spacing=spacing,
        align_items=align_items,
        padding=T.PAD_BODY,
        # Grow into the panel's spare height, never shrink below the content's own.
        # This is what lets a page hand a child `flex="1"` and have it reach the panel's
        # bottom edge without doing any `100vh` arithmetic of its own (see `app_shell`).
        flex="1 0 auto",
        # `q-page-body`: on a phone the shell reserves the bottom bar's height at its
        # foot (assets/qualify.css, "Bottom bar"), so no page writes it by hand.
        class_name=body_class("q-settle q-page-body", width),
    )


def _bottom_badge(text: rx.Var | str, tone: str) -> rx.Component:
    """A count on the icon's corner (absolute, like the old menu button's): the cell
    keeps its size and nothing is drawn at 0."""
    if isinstance(text, str):
        return rx.box(tone_badge(text, tone), class_name="q-menu-count") if text else rx.fragment()
    return rx.cond(text != "", rx.box(tone_badge(text, tone), class_name="q-menu-count"))


def _bottom_cell_body(
    icon: str,
    label: str,
    active: rx.Var | bool,
    badge: rx.Component | None,
    busy: rx.Var | bool | None = None,
) -> rx.Component:
    return rx.box(
        rx.box(
            busy_icon(nav_icon(icon, T.ICON_MD), busy),
            *([badge] if badge is not None else []),
            class_name="q-bottom-icon",
        ),
        rx.el.span(label, class_name="q-bottom-label"),
        class_name="q-bottom-cell",
        custom_attrs={"data-active": rx.cond(active, "true", "false")},
    )


def bottom_bar_link(
    label: str,
    icon: str,
    route: str,
    *,
    active: rx.Var | bool,
    badge: rx.Component | None = None,
    aria_label: rx.Var | str | None = None,
    busy: rx.Var | bool | None = None,
    busy_name: str | None = None,
) -> rx.Component:
    """One of the bar's four accesses: a real link, `aria-current` on the active one.
    ``busy`` swaps its icon for the ring (m-24973458); ``busy_name`` is the menu's full
    name the busy label starts with (defaults to ``label``)."""
    attrs: dict = {"aria_label": aria_label} if aria_label is not None else {}
    attrs.update(busy_attrs(busy_name or label, busy))
    return rx.link(
        _bottom_cell_body(icon, label, active, badge, busy),
        href=route,
        underline="none",
        class_name="q-bottom-link",
        aria_current=rx.cond(active, "page", ""),
        **attrs,
        on_click=NavState.close_mobile_nav,
    )


def bottom_bar_more(
    *,
    active: rx.Var | bool,
    badge: rx.Component | None = None,
    aria_label: rx.Var | str = MORE_LABEL,
    expanded: rx.Var | bool = False,
    interactive: bool = True,
) -> rx.Component:
    """«Más»: a button, not a link — it opens the drawer, it does not navigate."""
    return rx.el.button(
        _bottom_cell_body(MORE_ICON, MORE_LABEL, active, badge),
        type="button",
        class_name="q-bottom-link q-bottom-more",
        aria_label=aria_label,
        aria_expanded=rx.cond(expanded, "true", "false"),
        aria_controls=SIDEBAR_ID,
        # The real bar's «Más» has the id the drawer's × sends the focus back to.
        **(
            {"id": MORE_ID, "on_click": NavState.toggle_mobile_nav(_PAGE_LOAD)}
            if interactive
            else {}
        ),
    )


def bottom_bar_frame(*cells: rx.Component, demo: bool = False) -> rx.Component:
    """The bar's island. ``demo`` renders it in the flow (the `/design` sample)
    instead of fixed to the bottom of a phone screen."""
    return rx.el.nav(
        *cells,
        aria_label="Accesos rápidos (muestra)" if demo else "Accesos rápidos",
        class_name="q-bottom-bar q-bottom-bar--demo" if demo else "q-bottom-bar",
    )


def _bottom_bar() -> rx.Component:
    """The phone's bottom bar (m-24842964, NAV-7, docs/design-system.md §4.4): Inicio ·
    Por responder · Crear · Tu semana, then «Más», which opens the same drawer the ☰
    button used to. Only at ≤ 640 px (`.q-bottom-bar` in assets/qualify.css); above,
    the sidebar gives the same accesses. The counts are the menu's (`NAV_COUNTERS`),
    never read again here; «Más» carries what waits only inside the drawer."""
    actives = [route_is_current(route) for _label, _source, _icon, route in NAV_BOTTOM]
    cells: list[rx.Component] = []
    for (label, source, icon, route), active in zip(NAV_BOTTOM, actives, strict=True):
        counter = NAV_COUNTERS.get(source)
        cells.append(
            bottom_bar_link(
                label,
                icon,
                route,
                active=active,
                badge=_bottom_badge(counter[0], counter[1]) if counter else None,
                # A short form speaks the menu's full name («Crear publicación»), which
                # contains the visible word (N1, WCAG 2.5.3).
                aria_label=counter[2] if counter else (source if source != label else None),
                busy=NAV_BUSY.get(source),
                busy_name=source,
            )
        )
    on_none = ~actives[0]
    for active in actives[1:]:
        on_none = on_none & ~active
    # Neutral always: what «Más» counts (Por aprobar) is not people waiting.
    more_badge = _bottom_badge(PendingState.more_badge, "neutral")
    cells.append(
        bottom_bar_more(
            # Every page has a cell that says «you are here»: one outside the four
            # (Tu marca, WhatsApp, Por aprobar…) lights «Más».
            active=on_none,
            badge=more_badge,
            aria_label=PendingState.more_aria,
            expanded=drawer_open(),
        )
    )
    return bottom_bar_frame(*cells)


def _mobile_nav_backdrop() -> rx.Component:
    """Dims the page behind the open drawer and closes it on tap-outside. Only
    mounted while the drawer is open, so it can never intercept a click on desktop
    or while the drawer is closed."""
    return rx.box(
        on_click=NavState.close_mobile_nav,
        class_name="q-nav-backdrop",
        aria_hidden="true",
    )


# The Glass Lab's two dials that CSS cannot hold: refraction (feDisplacementMap scale)
# and surface frequency (feTurbulence baseFrequency = dial / 1000). Mirrored as the
# `--q-lab-refraction` / `--q-lab-frequency` records in assets/qualify.css, which is
# where the other dials live — change both when the Lab changes.
LAB_REFRACTION = 21
LAB_FREQUENCY = 9

_REFRACTION_SVG = f"""<svg width="0" height="0" aria-hidden="true" focusable="false">
  <filter id="q-refraction" x="-40%" y="-40%" width="180%" height="180%">
    <feTurbulence type="fractalNoise" baseFrequency="{LAB_FREQUENCY / 1000:.3f}"
      numOctaves="2" seed="12" result="noise"/>
    <feDisplacementMap in="SourceGraphic" in2="noise" scale="{LAB_REFRACTION}"/>
  </filter>
</svg>"""


def _refraction_filter() -> rx.Component:
    """The SVG filter every glass surface's depth layer refracts through
    (`.q-island::before { filter: url(#q-refraction) }`). Rendered once per shell;
    sized to nothing and kept in the flow (a `display: none` SVG would not resolve
    as a filter target in every browser)."""
    return rx.html(
        _REFRACTION_SVG,
        position="absolute",
        width="0",
        height="0",
        overflow="hidden",
        aria_hidden="true",
    )


ASSIST_TITLE = "Qualify te sugiere"
ASSIST_LANDMARK = "Sugerencias de Qualify"
ASSIST_CLOSE_LABEL = "Cerrar sugerencias"
ASSIST_BODY_ID = "q-assist-body"

# A press that focuses a button can move it from under the pointer, and the click is lost
# (qualify.css reacts to where the focus is).
# · Review's edit bar, any pointer: the press leaves the focus where it is, so a sheet
#   folded by a focused field stays folded. The field is blurred on the click, before the
#   button's own handler, so it still sends its last letters first.
# · Tu marca's open section, on touch: the bar hides while the focus is in its buttons, so a
#   tap that starts with no field focused leaves the focus where it is. With a field focused
#   the focus must move, and the bar is already hidden.
_KEEP_BAR_STILL = """
if (!window.__qKeepBarStill) {
  window.__qKeepBarStill = true;
  var typing = function (a) {
    return !!a && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
  };
  document.addEventListener('mousedown', function (e) {
    if (!e.target.closest) return;
    if (e.target.closest('.q-rv-editbar button')) { e.preventDefault(); return; }
    if (!window.matchMedia('(pointer: coarse)').matches || typing(document.activeElement)) return;
    if (e.target.closest('.q-kit-section--open button')) e.preventDefault();
  }, true);
  document.addEventListener('click', function (e) {
    if (!e.target.closest || !e.target.closest('.q-rv-editbar button')) return;
    if (typing(document.activeElement)) document.activeElement.blur();
  }, true);
}
"""

# In the <head>, before the app's own scripts (`rx.App(head_components=…)`): listeners on
# `window` run in the order they were added (capture does not change it), and the router
# adds its own as the app starts. Only a listener already there can hide a pop from it.
ASSIST_POP_HOOK = (
    "window.addEventListener('popstate', function (e) {"
    # The «Más» drawer covers the sheet, so its entry is the one on top (m-25434921).
    " if (window.__qMenuPop && window.__qMenuPop()) { e.stopImmediatePropagation(); return; }"
    " if (window.__qAssistPop) window.__qAssistPop(e); });"
)

# Keys and clicks of the panel, registered once per document:
# · Esc closes it when the focus is inside: the column's × (which sends the focus back
#   to «Sugerencias»), or, for an open sheet, its strip (the focus stays on the strip).
# · Alt+S opens and closes it from anywhere except while typing — not Ctrl+/, which on a
#   Spanish keyboard is Ctrl+Shift+7. It presses whichever control is on screen.
# · 900–1279 px: the open column collapses the menu to its 72 px rail (§11.1) without
#   touching `NavState.zen`. There the rail's logo («Expandir el menú», or Ctrl .) would
#   toggle a zen nobody can see — whether the owner's own zen is on or off — so it
#   closes the panel instead, and the menu comes back as it was.
# The browser never needs the layout: it reads what is on screen.
_ASSIST_KEYS = """
if (!window.__qAssistKeys) {
  window.__qAssistKeys = true;
  var shown = function (sel) {
    var el = document.querySelector(sel);
    return el && el.offsetParent !== null ? el : null;
  };
  var RAIL_MQ = '(min-width: 900px) and (max-width: 1279px) and (hover: hover)';
  var typing = function (el) {
    return !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  };
  document.addEventListener('keydown', function (e) {
    var panel = document.getElementById('q-assist');
    if (!panel) return;
    if (e.key === 'Escape' && panel.contains(document.activeElement)) {
      var close = shown('#q-assist .q-assist-close');
      if (close) { e.preventDefault(); close.click(); return; }
      var peek = shown('#q-assist .q-assist-peek');
      if (peek && panel.getAttribute('data-sheet') === 'true') {
        e.preventDefault(); peek.click(); peek.focus();
      }
    } else if (e.altKey && !e.ctrlKey && !e.metaKey && e.code === 'KeyS' &&
               !typing(document.activeElement)) {
      var t = shown('#q-assist-toggle') || shown('#q-assist .q-assist-peek');
      if (t) { e.preventDefault(); t.click(); }
    }
  });
  // The phone's «atrás» folds an open sheet before it leaves the page (§11.4, N5): an
  // opened sheet pushes one entry on the same address; «atrás» pops it and folds the
  // sheet; a sheet folded any other way (strip, ×, Esc, «Usar…») takes its entry back.
  // Those pops are OURS and nobody else may see them: the router would read the new
  // location and rerun the page's on_load (an edit in progress would close). `ours` is the
  // entry we pushed and stand on (its address and the router's `idx`); `__qAssistPop`,
  // called before the router by `ASSIST_POP_HOOK`, swallows the one pop that lands
  // exactly one entry back from it. Any other pop goes through untouched.
  // shortcut: a sheet open while another script pushes an entry of its own is not
  // recognised as ours (the pop goes through, the sheet just folds); fix when seen.
  var popping = false;
  var ours = null;
  var leaving = false;
  var onOurs = function () {
    var st = window.history.state || {};
    return !!ours && window.location.href === ours.href && st.qAssistSheet === ours.href;
  };
  // A screen that goes back by itself (a step's «Atrás», «‹ Por responder», a closing
  // drawer…) means the entry under ours: with the sheet open it skips ours too.
  var nativeGo = window.history.go.bind(window.history);
  window.history.go = function (n) {
    if (!(n < 0 && !leaving && onOurs())) { nativeGo(n); return; }
    leaving = true;  // a fold or an unmount before this pop lands must not go back again
    nativeGo(n - 1);
  };
  window.history.back = function () { window.history.go(-1); };
  var leaveOurs = function () { if (!leaving) { leaving = true; nativeGo(-1); } };
  var foldOpenSheet = function () {
    var peek = shown('#q-assist[data-sheet="true"] .q-assist-peek');
    if (peek) { popping = true; peek.click(); }
  };
  new MutationObserver(function (records) {
    records.forEach(function (r) {
      var el = r.target;
      if (el.id !== 'q-assist') return;
      var open = el.getAttribute('data-sheet') === 'true';
      var st = window.history.state || {};
      // The mark is the address: a step's own pushState copies the state, never it.
      var mine = st.qAssistSheet === window.location.href;
      if (open && !mine && shown('#q-assist .q-assist-peek')) {
        window.history.pushState(
          Object.assign({}, st, {qAssistSheet: window.location.href}), '');
        ours = {href: window.location.href, idx: st.idx};
      } else if (!open) {
        if (popping) popping = false;
        else if (mine) leaveOurs();
      }
    });
  }).observe(document.documentElement,
             {subtree: true, attributes: true, attributeFilter: ['data-sheet']});
  window.__qAssistPop = function (e) {
    var o = ours;
    ours = null;
    leaving = false;
    var st = window.history.state || {};
    if (o && window.location.href === o.href && st.qAssistSheet !== o.href &&
        st.idx === o.idx) {
      e.stopImmediatePropagation();
    }
    foldOpenSheet();
  };
  // The panel leaving with its sheet open (Guardar, Cancelar, a card that goes away): take
  // our entry back, but only while we still stand on it; after a route change do nothing.
  window.__qAssistUnmount = function () {
    popping = false;
    if (!onOurs()) ours = null;
    else leaveOurs();
  };
  document.addEventListener('click', function (e) {
    var expand = e.target.closest ? e.target.closest('#q-zen-expand') : null;
    if (!expand || !window.matchMedia(RAIL_MQ).matches) return;
    // A closed column keeps its × in the layout (visibility: hidden): ask data-open.
    var close = shown('#q-assist[data-open="true"] .q-assist-close');
    if (close) { e.preventDefault(); e.stopPropagation(); close.click(); }
  }, true);
}
"""


def assistant_panel(
    *children: rx.Component,
    title: str = ASSIST_TITLE,
    count: rx.Var | str | None = None,
    idle: rx.Var | None = None,
) -> rx.Component:
    """«Qualify te sugiere» (m-25249766, docs/design-system.md §11.4): the AI help a
    screen already has, gathered beside the work. Hand it to ``app_shell(assistant=…)``
    with `suggestion_card`s inside, and put `assistant_toggle()` in the header's
    actions. No free chat, no new model call (founder, 2026-12-06, decision 1).

    One tree, two layouts by CSS (`.q-assist`, assets/qualify.css): from 900 px (1280 px
    on a touch tablet) a 360 px column that pushes the work — open unless the owner closed it
    (`NavState.assist_closed`, remembered for the session), and up to 1279 px it folds
    the menu to its 72 px rail while open; narrower, a sheet docked UNDER the work,
    never over it: folded to its 52 px strip on every page, opened to at most 45 % of
    the screen (`NavState.assist_sheet`), and the work above shrinks and keeps
    scrolling. Not a dialog: an `<aside>` landmark, so opening it never takes the focus
    and the work stays usable. Opaque material (no backdrop-filter): long text is read
    inside it.

    ``idle`` (a Var): the page has nothing to suggest yet, so the desktop column starts
    closed then (§11.12-c) unless the owner opened it (`NavState.assist_opened`); pass
    the same Var to `assistant_toggle(idle=…)`."""
    open_attr = rx.cond(assist_shown_closed(idle), "false", "true")
    sheet_attr = rx.cond(NavState.assist_sheet, "true", "false")
    peek = rx.el.button(
        rx.icon("sparkles", size=T.ICON_SM, class_name="q-assist-spark", aria_hidden="true"),
        rx.el.span(title),
        *_count_tag(count),
        rx.icon("chevron-up", size=T.ICON_SM, class_name="q-assist-chev", aria_hidden="true"),
        type="button",
        class_name="q-assist-peek",
        aria_expanded=sheet_attr,
        aria_controls=ASSIST_BODY_ID,
        on_click=NavState.toggle_assist_sheet,
    )
    head = rx.box(
        rx.heading(
            rx.icon("sparkles", size=T.ICON_SM, class_name="q-assist-spark", aria_hidden="true"),
            title,
            as_="h2",
            size="3",
            weight="medium",
            class_name="q-assist-title",
        ),
        rx.el.button(
            rx.icon("x", size=T.ICON_SM),
            type="button",
            class_name="q-rail-btn q-assist-close",
            aria_label=ASSIST_CLOSE_LABEL,
            title=ASSIST_CLOSE_LABEL,
            on_click=NavState.close_assist,
        ),
        class_name="q-assist-head",
    )
    return rx.el.aside(
        rx.script(_ASSIST_KEYS),
        rx.box(class_name="q-assist-grab", aria_hidden="true"),
        peek,
        head,
        rx.box(*children, id=ASSIST_BODY_ID, class_name="q-assist-body"),
        id=ASSIST_ID,
        aria_label=ASSIST_LANDMARK,
        class_name="q-assist",
        custom_attrs={"data-open": open_attr, "data-sheet": sheet_attr},
        # The panel mounts with each page: the sheet always starts folded (§11.4).
        on_mount=NavState.fold_assist_sheet,
        # …and leaves folded: the server flag, and the extra history entry if still ours.
        on_unmount=[
            rx.call_script("window.__qAssistUnmount && window.__qAssistUnmount()"),
            NavState.fold_assist_sheet,
        ],
    )


def app_shell(
    *children: rx.Component,
    spacing: str = "0",
    rail: bool = True,
    assistant: rx.Component | None = None,
) -> rx.Component:
    """Sidebar + page panel, floating on the app ground. Pass ``page_header`` first,
    then the body blocks. ``rail=False`` drops the sidebar (and the phone's bottom bar): the
    panel alone, for a flow that is only its views — the Brand Kit wizard (§ request
    2026-10-02: "solo las views, más nada").

    **The panel is the scroll container, not the document.** The shell is exactly one
    viewport tall and clips; the panel is a fixed ``calc(100vh - 2 * gap)`` box that
    scrolls internally only when its own content is genuinely taller. This replaced a
    chain of `min-height` arithmetic (shell 100vh → panel 100vh - 2*gap → each page
    subtracting its own paddings) that had to cancel to the pixel and did not: measured
    in a browser 2026-09-03, the panel's own 1px top+bottom border was never subtracted
    anywhere, so every screen overflowed the document by exactly 2px and showed a
    scrollbar it never needed. Arithmetic that must be exact across four nested boxes
    breaks whenever any of them gains a border or a padding — a definite height plus
    ``overflow: auto`` cannot drift, and it matches what the sidebar has always done
    (`height: 100vh`, `overflow: hidden auto`).

    **A page must fill the panel with ``flex``/``height``, never with its own ``100vh``
    maths.** This is not a style preference: a page that keeps computing
    ``calc(100vh - …)`` inside this fixed-height panel is measuring the VIEWPORT while
    living in a box that is already smaller than it, so its content overshoots and the
    layout visibly breaks. That exact mismatch happened on 2026-09-03 when
    `creative_wizard_pages.py` was restored from another worktree while this file kept
    the new model — if you are reverting one of the two, revert both.

    ``assistant`` (m-25249766) is an `assistant_panel`: the panel and the work then share
    a `.q-work` box that takes the panel's place in the ground — side by side on a wide
    desktop, the sheet under the work narrower. Without it the tree is the one above.
    """
    chrome = [rx.cond(drawer_open(), _mobile_nav_backdrop()), sidebar()] if rail else []
    after: list[rx.Component] = [_bottom_bar()] if rail else []
    if rail:
        # m-25192045: the «new message» sound (script + «activa el sonido» notice), last.
        from ..message_sound_ui import message_sound_notice

        after.append(
            rx.cond(AuthState.is_authenticated & ~AuthState.is_guest, message_sound_notice())
        )
    panel = rx.el.main(
        rx.vstack(
            *children,
            width="100%",
            # Fills the panel when the page is short (so a page can hand its own
            # children a real height to grow into) and grows past it when the page
            # is long (so the panel scrolls instead of clipping).
            min_height="100%",
            spacing=spacing,
            align_items="start",
            # Without the rail the panel spans the whole window while `page_body`
            # stops at CONTENT_MAX: cap the header+body column to that width and
            # centre it, so a wide screen does not leave the wizard hugging the left.
            **({} if rail else {"max_width": T.CONTENT_MAX, "margin_x": "auto"}),
        ),
        background=T.SURFACE_BG,
        border=T.BORDER,
        class_name="q-panel",
        flex="1",
        min_width="0",
        overflow="hidden auto",
        **(
            # Inside `.q-work`, which owns the height and the air around both.
            {"height": "100%", "min_height": "0"}
            if assistant is not None
            else {
                "height": f"calc(100vh - 2 * {T.GAP})",
                "margin": f"{T.GAP} {T.GAP} {T.GAP} 0" if rail else T.GAP,
            }
        ),
    )
    work = (
        panel
        if assistant is None
        else rx.box(
            panel,
            assistant,
            class_name="q-work",
            height=f"calc(100vh - 2 * {T.GAP})",
            margin=f"{T.GAP} {T.GAP} {T.GAP} 0" if rail else T.GAP,
        )
    )
    return rx.hstack(
        _refraction_filter(),
        *chrome,
        work,
        # After <main>: a screen reader and the keyboard reach the content first.
        *after,
        width="100%",
        spacing="0",
        align_items="start",
        # The ground is `T.GROUND` plus a soft mesh of the two zone colours (`.q-ground`,
        # assets/qualify.css): the glass islands need something behind them to refract.
        class_name="q-ground",
        height="100vh",
        overflow="hidden",
    )


def section(
    title: str | rx.Var,
    *children: rx.Component,
    description: str | rx.Var | None = None,
    actions: Sequence[rx.Component] = (),
    spacing: str = "3",
    heading_as: str = "h2",
) -> rx.Component:
    """A titled block inside ``page_body``: h2 (``heading_as``) + optional description +
    actions on the right, then its content. Use it instead of ad-hoc ``rx.heading(size="4")``
    rows."""
    return rx.vstack(
        rx.hstack(
            rx.vstack(
                rx.heading(title, size="4", as_=heading_as),
                *(
                    [rx.text(description, size="2", color=T.TEXT_MUTED)]
                    if description is not None
                    else []
                ),
                spacing="1",
                align_items="start",
            ),
            rx.spacer(),
            *actions,
            width="100%",
            align="center",
            spacing="3",
        ),
        *children,
        width="100%",
        spacing=spacing,
        align_items="start",
    )
