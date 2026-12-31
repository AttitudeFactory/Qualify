"""Static guard: the design system is the only door to its own rules.

The sibling of `packages/shared/tests/test_object_store_sanctity.py`, for the UI. A rule
that lives only in `docs/design-system.md` is remembered until it is not; a rule that
fails `just test` is a rule. Pure AST — no Reflex import, no page import, so it runs in
the offline gate.

Rules (founder, 2026-10-08; docs/plan-migracion-liquid-glass.md §3 D9):

* **Waiting.** A skeleton is content loading, a spinner is work in progress, and both
  come from `Qualify/ui`: pages never call `rx.skeleton(...)` or `rx.spinner(...)`.
  (`rx.button(loading=...)` is a prop, not a call, and stays allowed.)
* **Colour.** A page names colours by role (`T.TEXT_MUTED`, `tone="error"`,
  `T.tone_color(...)`), never by value: no hex literal handed to a component (as a
  keyword or inside `style={...}`), no `rx.color(...)` outside `Qualify/ui`. Hex strings
  that are *data* (a palette read from a logo, a campaign's colour) are not style.
* **Elevation and material.** `box_shadow=`, `backdrop_filter=` and `text_shadow=` are
  the system's to set (`ui.card`, `.q-*` classes, the Radix skin), never a page's.
* **Suggestions** (§11.12, m-25249767). «Qualify te sugiere» is `ui.assistant_panel` +
  `ui.suggestion_card`: no page builds its own panel (`rx.el.aside`, a `q-assist` /
  `q-suggestion` class), its ✦ label or the iris of «hecho con IA» (`T.AI_SCALE`).
* **Uploads.** `rx.upload(...)` / `rx.upload.root(...)` only through `ui.dropzone` (the
  styled widget paints an inline dashed border no class can override).

Enforcement is per module: every page module is checked, except the ones still listed
in `_PENDING` — the files the Liquid Glass batches (lotes A–E) have not migrated yet. A
batch removes its files from `_PENDING` as part of its definition of done; a file can
never be added back. `test_pending_list_is_honest` keeps the list from rotting: a file
that is already clean must leave it.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent

# The package that owns the rules: it may call whatever Radix primitive it wraps.
_SANCTIONED_DIR = _APP_ROOT / "ui"

# The living style guide renders the raw Radix scales on purpose (that is what it is
# for); it is the one page allowed to call `rx.color` directly.
_SANCTIONED_FILES = {"styleguide_page.py"}

# `rx.<name>(...)` calls a page may never make. The value is the door it must use instead.
_FORBIDDEN_RX_CALLS: dict[str, str] = {
    "skeleton": "ui.skeleton_card / ui.skeleton_rows (content loading)",
    "spinner": "ui.loading_spinner (work in progress)",
    "color": "ui.tokens (T.TEXT_MUTED, T.tone_color, T.platform_scale, ...)",
    "upload": "ui.dropzone (the styled rx.upload paints an inline border no class overrides)",
}

# Keyword arguments a page may never pass to a component.
_FORBIDDEN_KWARGS: dict[str, str] = {
    "box_shadow": "T.ELEV_* through ui.card / a .q-* class",
    "backdrop_filter": "the island/overlay materials of the system",
    "text_shadow": "no shadow on text in this system",
}

# A colour written as a value. Deliberately strict: a 3- to 8-digit hex after `#`.
_HEX = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")

# Page modules the migration batches have not reached yet (lote → files). Shrinks only.
# Every lote (A–E, 2026-10-08) has migrated: the guard now protects the whole app. The
# set stays so a future page can be parked here while it is being built.
_PENDING: set[str] = set()


def _page_modules() -> list[Path]:
    """Every app module outside `ui/`, tests excluded (they build no screens)."""
    return sorted(
        path
        for path in _APP_ROOT.glob("*.py")
        if not path.name.startswith("test_")
        and _SANCTIONED_DIR not in path.parents
        and path.name not in _SANCTIONED_FILES
    )


def _rx_call_name(node: ast.Call) -> str | None:
    """`rx.spinner(...)` -> "spinner", `rx.upload.root(...)` -> "upload"; else None."""
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Attribute):
        func = func.value  # `rx.upload.root(...)`: the namespace is what matters
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "rx"
    ):
        return func.attr
    return None


def _offences(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    where = path.relative_to(_APP_ROOT.parent)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _rx_call_name(node)
            if name in _FORBIDDEN_RX_CALLS:
                found.append(f"{where}:{node.lineno} rx.{name}(...) -> {_FORBIDDEN_RX_CALLS[name]}")
            for keyword in node.keywords:
                if keyword.arg in _FORBIDDEN_KWARGS:
                    found.append(
                        f"{where}:{node.lineno} {keyword.arg}= -> {_FORBIDDEN_KWARGS[keyword.arg]}"
                    )
                # A hex colour handed to a component (`color="#fff"`, `style={...}` is
                # caught below). Hex strings in data — a palette extracted from a logo, a
                # campaign's chosen colour — are values, not style, and pass.
                value = keyword.value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    if _HEX.search(value.value):
                        found.append(
                            f"{where}:{node.lineno} {keyword.arg}={value.value!r} -> a T.* token"
                        )
                if keyword.arg == "style" and isinstance(value, ast.Dict):
                    for item in value.values:
                        if isinstance(item, ast.Constant) and isinstance(item.value, str):
                            if _HEX.search(item.value):
                                found.append(
                                    f"{where}:{node.lineno} style={{...{item.value!r}}}"
                                    " -> a T.* token"
                                )
    return found


def test_nothing_targets_radix_themes_accordion_classes() -> None:
    """Reflex's accordion renders `.AccordionTrigger` and siblings, without `rt-`: a
    `.rt-Accordion…` selector, in a stylesheet or a `style={}`, matches nothing."""
    sources = [*(_APP_ROOT.parent / "assets").rglob("*.css"), *_APP_ROOT.rglob("*.py")]
    offenders = sorted(
        str(path.relative_to(_APP_ROOT.parent))
        for path in sources
        if path != Path(__file__).resolve()
        and ".rt-Accordion" in re.sub(r"/\*.*?\*/", "", path.read_text("utf-8"), flags=re.S)
    )
    assert not offenders, f"use .Accordion… without the rt- prefix in {offenders}"


def test_migrated_pages_use_the_design_system() -> None:
    offenders = [
        line for path in _page_modules() if path.name not in _PENDING for line in _offences(path)
    ]
    assert not offenders, "Style outside the design system:\n" + "\n".join(offenders)


def test_pending_list_is_honest() -> None:
    """A file that no longer offends must leave `_PENDING` (so the rule now protects it),
    and the list may only name files that exist."""
    names = {path.name for path in _page_modules()}
    unknown = sorted(_PENDING - names)
    assert not unknown, f"_PENDING names files that do not exist: {unknown}"
    clean = sorted(name for name in _PENDING if not _offences(_APP_ROOT / name))
    assert not clean, f"Already clean — remove from _PENDING: {clean}"


def test_guard_sees_the_app() -> None:
    """The guard is only as good as its file list: it must find real page modules and
    must not be looking at the sanctioned package."""
    modules = _page_modules()
    assert any(m.name == "inbox_page.py" for m in modules)
    assert all(_SANCTIONED_DIR not in m.parents for m in modules)


# Non-visual or already-shown exports of `Qualify/ui/__init__.py` that need no sample of
# their own on /design (one reason each). Everything else must be imported (so, used) by
# `styleguide_page.py`; a new component without a sample fails the test below.
_NO_SAMPLE_NEEDED: dict[str, str] = {
    "LANDING_URL": "constant (a URL), not a component",
    "TONE_NOTICE": "constant: the text of `tone_notice`",
    "NAV_BUSINESS": "constant: the business zone's menu data",
    "NAV_ITEMS": "constant: the menu's rows, rendered by `sidebar` on every page",
    "NAV_ZONES": "constant: the menu's zones, rendered by `sidebar` on every page",
    "logout_action": "needs a session; it is the sidebar's footer, shown by `app_shell`",
    "tenant_block": "needs tenant data; it is the sidebar's header, shown by `app_shell`",
    "sidebar": "the whole /design page is drawn inside `app_shell`, which renders it",
    "session_badge": "deprecated no-op kept for imports: renders an empty fragment",
    "step_sync": "script helper that keeps the browser's step in sync, draws nothing",
    "SortHandle": "trigger class behind `sort_handle`, which has its sample",
    "tokens": "the module of design tokens (imported as `T` in the page)",
}


def _ui_exports() -> list[str]:
    tree = ast.parse((_APP_ROOT / "ui" / "__init__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        assert not (
            isinstance(node, ast.AugAssign | ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "__all__"
        ), "write ui/__all__ as a plain `__all__ = [...]`: this guard cannot read += or annotated"
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
        ):
            return [elt.value for elt in node.value.elts]  # type: ignore[attr-defined]
    raise AssertionError("Qualify/ui/__init__.py has no __all__")


def _names_imported_from_ui(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.level == 1
        and (node.module or "").split(".")[0] == "ui"
        for alias in node.names
    }


def test_every_ui_component_has_a_sample_on_design() -> None:
    # Limit: this checks the name is imported/used in styleguide_page.py, not that the
    # sample is reachable from the rendered page.
    shown = _names_imported_from_ui(_APP_ROOT / "styleguide_page.py")
    for name in _ui_exports():
        assert name in shown or name in _NO_SAMPLE_NEEDED, (
            f"New Qualify/ui component {name} has no sample on /design "
            "(styleguide_page.py) — add one in the same PR."
        )


def test_no_sample_allowlist_is_honest() -> None:
    """An allowlisted name must still be exported and still need no sample."""
    exports = set(_ui_exports())
    shown = _names_imported_from_ui(_APP_ROOT / "styleguide_page.py")
    assert not sorted(set(_NO_SAMPLE_NEEDED) - exports), "allowlist names a removed export"
    assert not sorted(set(_NO_SAMPLE_NEEDED) & shown), "already shown on /design: drop it"


# §11.12 (m-25249767): «Qualify te sugiere» is drawn by `Qualify/ui` only — a page hands
# its suggestions to `assistant_panel` / `suggestion_card`, never builds the panel, the
# card or the ✦ label of «hecho con IA» itself.
_ASSIST_CLASSES = re.compile(r"\bq-(?:assist|suggestion)")


def _assist_offences(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    where = path.relative_to(_APP_ROOT.parent) if _APP_ROOT in path.parents else path.name
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "AI_SCALE":
            found.append(f"{where}:{node.lineno} T.AI_SCALE -> suggestion_card / assistant_toggle")
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "aside"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "el"
        ):
            found.append(f"{where}:{node.lineno} rx.el.aside(...) -> ui.assistant_panel")
        args = [*node.args, *(keyword.value for keyword in node.keywords)]
        for arg in args:
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                continue
            if "✦" in arg.value:
                found.append(f"{where}:{node.lineno} a ✦ label by hand -> ui.suggestion_card")
            if _ASSIST_CLASSES.search(arg.value):
                found.append(f"{where}:{node.lineno} {arg.value!r} -> ui.assistant_panel")
    return found


def test_no_page_builds_its_own_suggestions_panel() -> None:
    offenders = [line for path in _page_modules() for line in _assist_offences(path)]
    assert not offenders, "Suggestions panel outside Qualify/ui:\n" + "\n".join(offenders)


def test_assist_guard_catches_a_hand_made_panel(tmp_path: Path) -> None:
    """The rule is only as good as its matcher: a page that builds the panel by hand
    must fail it."""
    page = tmp_path / "probe_page.py"
    page.write_text(
        "import reflex as rx\n"
        "from .ui import tokens as T\n"
        "x = rx.el.aside(rx.badge('✦ Idea', color_scheme=T.AI_SCALE), class_name='q-assist')\n",
        encoding="utf-8",
    )
    found = _assist_offences(page)
    assert len(found) == 4, found
