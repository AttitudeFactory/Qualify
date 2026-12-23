"""Static guard (m-25397974): a screen never opens the database. The path is screen ->
provider -> service -> DB door (`docs/reglas-desarrollo.md` §1), so a NEW module under
`Qualify/` may not import `qualify_shared.db` or the SQLite `Qualify/db.py`, take a DB door
re-exported by another module, use Reflex's session helpers, nor build an engine or session.
The modules that already did are listed below, and that list can only shrink. Pure AST test:
no database, no import of the scanned modules.

Accepted gaps, not covered on purpose: `psycopg.connect`, `sqlite3.connect`, `import_module`,
`scoped_session`, `engine_from_config` and an aliased builder (`mk = sa.create_engine; mk()`).
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]

# Debt that predates this test. ONLY REMOVE lines from this list: never add one. A new screen
# calls a service of `qualify_api` instead. Keep it sorted.
_EXCEPTIONS = (
    "Qualify/ad_results_provider.py",
    "Qualify/brand_style_choice_provider.py",
    "Qualify/brand_style_provider.py",
    "Qualify/business_info_provider.py",
    "Qualify/catalog_provider.py",
    "Qualify/catalog_whatsapp_provider.py",
    "Qualify/clarity_provider.py",
    "Qualify/connections_provider.py",
    "Qualify/conversations_provider.py",
    "Qualify/creative_provider.py",
    # SQLite leftover, used only by `Qualify/seed_data.py`; it goes when that does.
    "Qualify/db.py",
    "Qualify/final_review_provider.py",
    "Qualify/ig_plus_provider.py",
    "Qualify/inbox_provider.py",
    "Qualify/leads_provider.py",
    "Qualify/media_in_use.py",
    "Qualify/pinterest_provider.py",
    "Qualify/planner_provider.py",
    "Qualify/promotion_provider.py",
    "Qualify/promotion_unpublished_provider.py",
    "Qualify/refresh_referentes.py",
    # SQLite leftover: seeds the mock mentions through `Qualify/db.py`; they go together.
    "Qualify/seed_data.py",
    "Qualify/tiktok_provider.py",
    "Qualify/whatsapp_campaigns_provider.py",
    "Qualify/whatsapp_chats_provider.py",
    "Qualify/whatsapp_contacts_provider.py",
    "Qualify/whatsapp_menu_provider.py",
    "Qualify/whatsapp_provider.py",
)

_DOORS = ("qualify_shared.db", "Qualify.db")
_BUILDERS = {"create_engine", "create_async_engine", "sessionmaker", "async_sessionmaker"}
_SESSION_CLASSES = {"Session", "AsyncSession"}
_ORM_PACKAGES = {"sqlalchemy", "sqlmodel"}
_REFLEX_HELPERS = {
    "session",
    "asession",
    "sqla_session",
    "get_engine",
    "get_async_engine",
    "get_db_engine",
}


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


_YIELDING = {"Iterator", "Generator", "AsyncIterator", "AsyncGenerator"}


def _door_names() -> frozenset[str]:
    """Public functions of `qualify_shared.db` that yield (their return annotation is an iterator
    or generator), read from its source so none is missed."""
    package = _REPO_ROOT / "packages/shared/src/qualify_shared/db"
    return frozenset(
        node.name
        for path in package.glob("*.py")
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and not node.name.startswith("_")
        and isinstance(node.returns, ast.Subscript)
        and _dotted(node.returns.value).split(".")[-1] in _YIELDING
    )


_DOOR_NAMES = _door_names()


def _is_door(module: str) -> bool:
    return any(module == door or module.startswith(f"{door}.") for door in _DOORS)


def _is_reflex_helper(dotted: str) -> bool:
    parts = dotted.split(".")
    return (
        parts[0] == "reflex"
        and parts[-1] in _REFLEX_HELPERS
        and (len(parts) == 2 or parts[1] == "model")
    )


def _runtime_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Every node below `node`, except the body of an `if TYPE_CHECKING:`."""
    if isinstance(node, ast.If) and ast.unparse(node.test) in (
        "TYPE_CHECKING",
        "typing.TYPE_CHECKING",
    ):
        children: list[ast.AST] = list(node.orelse)
    else:
        children = list(ast.iter_child_nodes(node))
    for child in children:
        yield child
        yield from _runtime_nodes(child)


def _violations(path: Path, package: list[str]) -> list[tuple[int, str]]:
    """(line, what) for each way `path` reaches the database on its own."""
    nodes = list(_runtime_nodes(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))))
    hits: set[tuple[int, str]] = set()
    # local name -> the dotted name it was imported as
    imported: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_door(alias.name):
                    hits.add((node.lineno, f"import {alias.name}"))
                if alias.asname:
                    imported[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    imported[root] = root
        elif isinstance(node, ast.ImportFrom):
            # A relative import climbs from the file's own package: resolve it to absolute.
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            written = "." * node.level + (node.module or "")
            for alias in node.names:
                target = f"{module}.{alias.name}"
                imported[alias.asname or alias.name] = target
                if (
                    _is_door(module)
                    or _is_door(target)
                    or alias.name in _DOOR_NAMES
                    or _is_reflex_helper(target)
                ):
                    hits.add((node.lineno, f"from {written} import {alias.name}"))

    def resolve(expression: ast.expr) -> str:
        head, _, rest = _dotted(expression).partition(".")
        return ".".join(part for part in (imported.get(head, head), rest) if part)

    for node in nodes:
        if isinstance(node, ast.Attribute):
            full = resolve(node)
            if node.attr in _DOOR_NAMES or _is_door(full) or _is_reflex_helper(full):
                hits.add((node.lineno, ast.unparse(node)))
        if not isinstance(node, ast.Call):
            continue
        full = resolve(node.func)
        # `_dotted` is "" past a call or a subscript; the attribute name still tells.
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else full.split(".")[-1]
        from_orm = full.split(".")[0] in _ORM_PACKAGES
        if name in _BUILDERS or (full.split(".")[-1] in _SESSION_CLASSES and from_orm):
            hits.add((node.lineno, f"{ast.unparse(func)}(...)"))
    return sorted(hits)


def _scan(repo_root: Path) -> dict[str, list[tuple[int, str]]]:
    found: dict[str, list[tuple[int, str]]] = {}
    for path in sorted((repo_root / "Qualify").rglob("*.py")):
        if path.name.startswith("test_") or path.name == "conftest.py":
            continue
        relative = path.relative_to(repo_root)
        if hits := _violations(path, list(relative.parent.parts)):
            found[relative.as_posix()] = hits
    return found


def _assert_no_new_modules(
    found: dict[str, list[tuple[int, str]]], allowed: tuple[str, ...]
) -> None:
    offenders = [
        f"{file}:{line}: {what}"
        for file, hits in found.items()
        if file not in allowed
        for line, what in hits
    ]
    assert not offenders, (
        "A module under Qualify/ opens the database. It must call a service of qualify_api "
        "instead (screen -> provider -> service -> DB door), see docs/reglas-desarrollo.md §1. "
        "Do not add it to the exception list:\n" + "\n".join(offenders)
    )


def _assert_no_stale_exceptions(
    found: dict[str, list[tuple[int, str]]], allowed: tuple[str, ...]
) -> None:
    stale = [file for file in allowed if file not in found]
    assert not stale, (
        "These files are gone or no longer open the database. Remove them from _EXCEPTIONS "
        "in packages/shared/tests/test_ui_database_sanctity.py:\n" + "\n".join(stale)
    )


@pytest.fixture(scope="module")
def repo_scan() -> dict[str, list[tuple[int, str]]]:
    return _scan(_REPO_ROOT)


def test_no_new_ui_module_opens_the_database(
    repo_scan: dict[str, list[tuple[int, str]]],
) -> None:
    _assert_no_new_modules(repo_scan, _EXCEPTIONS)


def test_the_exception_list_only_shrinks(repo_scan: dict[str, list[tuple[int, str]]]) -> None:
    assert list(_EXCEPTIONS) == sorted(set(_EXCEPTIONS)), "Keep _EXCEPTIONS sorted and unique"
    _assert_no_stale_exceptions(repo_scan, _EXCEPTIONS)


def test_door_names_are_read_from_the_source() -> None:
    # An empty or partial set would silently disable the re-export check.
    assert _DOOR_NAMES
    assert {"tenant_session", "tenant_unit_of_work", "admin_session"} <= _DOOR_NAMES


def _write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


@pytest.mark.parametrize(
    "source",
    [
        "import qualify_shared.db",
        "import qualify_shared.db.session as session",
        "from qualify_shared import db",
        "from qualify_shared.db.session import ping_database",
        "from qualify_shared.db import tenant_session",
        "from qualify_shared.db.session import tenant_session",
        "def load():\n    from qualify_shared.db.admin import admin_session",
        "if TYPE_CHECKING:\n    pass\nelse:\n    import qualify_shared.db",
        "from ..db import get_session",
        "from .. import db",
        "from Qualify.db import get_session",
        "from Qualify import db",
        "import Qualify.db",
        "def load():\n    from ..db import get_session",
        "from .catalog_provider import tenant_session",
        "from qualify_api.catalog.service import tenant_unit_of_work",
        "from qualify_api.catalog import service\nservice.tenant_session(x)",
        "import qualify_shared\nqualify_shared.db.tenant_session(x)",
        "import qualify_shared as qs\nqs.db.session",
        "import reflex as rx\nwith rx.session() as s:\n    pass",
        "import reflex as rx\nrx.asession()",
        "import reflex\nreflex.model.get_engine()",
        "from reflex import session",
        "from reflex.model import asession as opened",
        "from reflex import model\nmodel.sqla_session()",
        "if not TYPE_CHECKING:\n    import qualify_shared.db",
        "if TYPE_CHECKING and DEBUG:\n    import qualify_shared.db",
        "from sqlmodel import create_engine\nengine = create_engine('sqlite://')",
        "from sqlalchemy import create_engine as make\nmake('sqlite://')",
        "import sqlalchemy as sa\nsa.create_engine('sqlite://')",
        "from sqlalchemy.ext.asyncio import create_async_engine\ncreate_async_engine(url)",
        "from sqlalchemy.orm import sessionmaker\nmaker = sessionmaker()",
        "from sqlalchemy.ext.asyncio import async_sessionmaker\nasync_sessionmaker()",
        "from sqlmodel import Session\nwith Session(engine):\n    pass",
        "from sqlalchemy import orm\norm.Session(engine)",
        "import sqlalchemy.orm\nsqlalchemy.orm.Session(engine)",
    ],
)
def test_detector_flags(tmp_path: Path, source: str) -> None:
    _write(tmp_path, "Qualify/sub/new_page.py", source)
    with pytest.raises(AssertionError, match=r"Qualify/sub/new_page\.py:\d+: .*"):
        _assert_no_new_modules(_scan(tmp_path), ())


@pytest.mark.parametrize(
    "source",
    [
        "from sqlalchemy import select\nfrom sqlalchemy.orm import Session\ndef f(s: Session): ...",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import qualify_shared.db",
        "import typing\nif typing.TYPE_CHECKING:\n    from qualify_shared.db import session",
        "from qualify_shared import observability",
        "from requests import Session\nSession()",
        "from qualify_api.health import ping_database\nping_database()",
        "def tenant_session():\n    pass\ntenant_session()",
        "admin_session = None\nprint(admin_session)",
        "import reflex as rx\nclass Item(rx.Model):\n    pass\nrx.text(rx.State)",
        "from reflex import Model\nstore.session()",
    ],
)
def test_detector_allows(tmp_path: Path, source: str) -> None:
    _write(tmp_path, "Qualify/new_page.py", source)
    assert _scan(tmp_path) == {}


@pytest.mark.parametrize(
    ("relative", "source"),
    [
        ("Qualify/new_page.py", "from .db import get_session"),
        ("Qualify/new_page.py", "from . import db"),
        ("Qualify/__init__.py", "from .db import get_session"),
        ("Qualify/a/b/new_page.py", "from ...db import get_session"),
    ],
)
def test_detector_flags_the_sqlite_module(tmp_path: Path, relative: str, source: str) -> None:
    _write(tmp_path, relative, source)
    assert list(_scan(tmp_path)) == [relative]


@pytest.mark.parametrize(
    "source",
    [
        "from .db import helper",
        "from . import db",
        "from Qualify.ui.db import helper",
        "from Qualify.ui import db",
        "from .. import ui",
        "from Qualify import dbx",
    ],
)
def test_detector_allows_another_db_module(tmp_path: Path, source: str) -> None:
    _write(tmp_path, "Qualify/ui/new_part.py", source)
    assert _scan(tmp_path) == {}


def test_detector_ignores_test_files(tmp_path: Path) -> None:
    for name in ("test_page_db.py", "conftest.py"):
        _write(tmp_path, f"Qualify/{name}", "import qualify_shared.db")
    assert _scan(tmp_path) == {}


def test_detector_reports_a_stale_exception(tmp_path: Path) -> None:
    _write(tmp_path, "Qualify/migrated_provider.py", "from qualify_api import catalog")
    allowed = ("Qualify/deleted_provider.py", "Qualify/migrated_provider.py")
    with pytest.raises(AssertionError) as error:
        _assert_no_stale_exceptions(_scan(tmp_path), allowed)
    assert all(file in str(error.value) for file in allowed)
