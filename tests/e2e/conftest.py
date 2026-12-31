"""Playwright browser tests for the Reflex app (`Qualify/`) — the minimal harness.

Not part of the offline gate: the root `testpaths` never collects `tests/`, and every
test here skips unless Playwright is importable. Run with `just e2e`.

How it runs
-----------
* Against an app already running: `QUALIFY_E2E_BASE_URL=http://localhost:3400`. That app
  must run with `QUALIFY_AUTH_FAKE=1` (offline identity) and `QUALIFY_SIGNUP_OPEN=1`
  (signup without an invite, dev only), because each test signs up its own business.
  Tests that store media (the Galería's) also need `QUALIFY_OBJECT_STORE_DIR` and
  `QUALIFY_COPY_FAKE=1` on that app, with `QUALIFY_E2E_OBJECTS_DIR` pointing at the
  same directory here — they skip otherwise, so they never write to the real bucket.
  While these tests run, pytest's own process is on that fake bucket too, whatever the
  shell carries.
  The chat tests (`chats_page`, m-25027371) need `QUALIFY_CONVERSATIONS_DM_CHANNEL=memory`
  on that app, so Instagram DMs (and the «Preguntas iniciales» client and the follow-ups
  notice that read the same switch) never reach Meta.
  It must also use this run's database: the root conftest points pytest at
  `qualify_test` (`testing/testdb.py`), so start that app with the same `QUALIFY_*_DSN`.
* Simplest way to start that app: `QUALIFY_LOCAL_ENV_FILE=dev/safe.env`
  (m-25398451). It sets the switches above, keeps `.env` out and puts the fake bucket in
  `.local/objects`, so point `QUALIFY_E2E_OBJECTS_DIR` at `<repo>/.local/objects`.
* Or the harness boots one (it inherits the test DSNs; its environment is `dev/safe.env`
  plus the overrides below, and `.env` is not read) on the agreed E2E ports
  (3390 frontend / 8390 backend), never 3100 (main) or 3400 (preview), which belong to
  other sessions.

Everything else is real: the compose Postgres (`qualify_test`: RLS, tenants), the
compiled frontend and the websocket state. Every signup creates a real local tenant,
greppable by its `e2e-<hex>@example.com` email.

Reflex keeps the client token per tab (sessionStorage), so one test = one page: a new
page is a new, unauthenticated session.
"""

from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from dotenv import dotenv_values

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_PORT = int(os.environ.get("QUALIFY_E2E_FRONTEND_PORT", "3390"))
BACKEND_PORT = int(os.environ.get("QUALIFY_E2E_BACKEND_PORT", "8390"))
BOOT_TIMEOUT_S = float(os.environ.get("QUALIFY_E2E_BOOT_TIMEOUT", "420"))
_PYTHONPATH = os.pathsep.join(
    str(REPO_ROOT / p)
    for p in (
        "packages/api/src",
        "packages/shared/src",
        "packages/scraper/src",
        "packages/creative/src",
        "packages/models/src",
    )
)


#: m-24955929: the harness's app (and anything a test starts, e.g. media-worker) never
#: touches the real bucket — the local `.env` points at production. Every
#: `R2ObjectStore` becomes this directory (`qualify_shared.objects.local_dir`, test-only),
#: and copy is written by `qualify_creative.adapters.fake_copy` (no paid call).
OBJECTS_DIR = Path(
    os.environ.get("QUALIFY_E2E_OBJECTS_DIR") or tempfile.mkdtemp(prefix="qualify-e2e-objects-")
)
#: m-25434924: a file written here flips a switch of the booted app for one business
#: (`stubs/switches_fake.py`).
SWITCHES_DIR = Path(
    os.environ.get("QUALIFY_E2E_SWITCHES") or tempfile.mkdtemp(prefix="qualify-e2e-switches-")
)
#: The local safe mode's list (m-25398451): no credential, no background work.
SAFE_ENV_FILE = REPO_ROOT / "dev" / "safe.env"
if not SAFE_ENV_FILE.is_file():  # `dotenv_values` would answer {} for a missing file
    raise RuntimeError(f"missing {SAFE_ENV_FILE}")
#: A paid call that some test needs to look available ends at a closed local port.
_NO_VENDOR_KEY = "e2e-placeholder-never-valid"
_CLOSED_URL = "http://127.0.0.1:9"
FAKE_ENV = {
    **{name: value or "" for name, value in dotenv_values(SAFE_ENV_FILE).items()},
    "QUALIFY_OBJECT_STORE_DIR": str(OBJECTS_DIR),
    # Screens offer the AI buttons only with a key; the stubs cannot set one, because
    # Reflex loads this environment over theirs.
    "QUALIFY_ANTHROPIC_API_KEY": _NO_VENDOR_KEY,
    "ANTHROPIC_BASE_URL": _CLOSED_URL,
    "QUALIFY_BYTEPLUS_ARK_API_KEY": _NO_VENDOR_KEY,
    "QUALIFY_BYTEPLUS_ARK_BASE_URL": _CLOSED_URL,
    # m-25032581: «Sugerir con IA» answers from `stubs/sitecustomize.py`, never Claude
    "QUALIFY_E2E_FAKE_CAPTION_HASHTAGS": "1",
    # m-25414545: «Cuéntanos cómo vendes» plans with `stubs/propose_menu_fake.py`
    "QUALIFY_E2E_FAKE_PROPOSE_MENU": "1",
    # «Proponer desde mis publicaciones» answers from the seeded texts (m-25446178).
    "QUALIFY_E2E_FAKE_TONE": "1",
    # m-25434965: «¿Qué quieres cambiar?» answers with `stubs/edit_menu_fake.py`
    "QUALIFY_E2E_FAKE_EDIT_MENU": "1",
    # m-25042557: «¿Cómo se vería tu marca?»; its rounds are run by `style_fixtures`
    "QUALIFY_BRAND_STYLE": "on",
    # m-25418727: Instagram's «Botones», whose missing text is its reply error
    "QUALIFY_QUICK_REPLIES": "on",
    "QUALIFY_E2E_SWITCHES": str(SWITCHES_DIR),
}
#: On the booted app's PYTHONPATH only (see `stubs/sitecustomize.py`).
STUBS_DIR = Path(__file__).resolve().parent / "stubs"


def fake_env() -> dict[str, str]:
    """The environment a process started by a test needs (same fake bucket, same
    PYTHONPATH as the app)."""
    env = dict(os.environ)
    env.update(FAKE_ENV)
    env["PYTHONPATH"] = _PYTHONPATH + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return env


def _env_file_line(name: str, value: str) -> str:
    """Single-quoted, so backslashes and quotes of a path survive python-dotenv."""
    quoted = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"{name}='{quoted}'\n"


def booted_app_env() -> dict[str, str]:
    """The environment of the app the harness boots. `FAKE_ENV` also goes to a file
    named by `QUALIFY_LOCAL_ENV_FILE`, which Reflex loads instead of `.env`."""
    env_file = Path(tempfile.mkdtemp(prefix="qualify-e2e-env-")) / "e2e.env"
    env_file.write_text(
        "".join(_env_file_line(name, value) for name, value in FAKE_ENV.items()),
        encoding="utf-8",
    )
    env = fake_env()
    env.pop("REFLEX_ENV_FILE", None)  # Reflex would load it too
    env.update(
        QUALIFY_LOCAL_ENV_FILE=str(env_file),
        REFLEX_TELEMETRY_ENABLED="false",
        REFLEX_CHECK_LATEST_VERSION="false",
        # Dev mode reloads on any .py change; an edit mid-run would wipe every session.
        REFLEX_HOT_RELOAD_OVERRIDE_PATHS=tempfile.mkdtemp(prefix="qualify-e2e-noreload-"),
    )
    env["PYTHONPATH"] = str(STUBS_DIR) + os.pathsep + env["PYTHONPATH"]
    return env


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "e2e: drives the compiled Reflex app in a real browser")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        item.add_marker(pytest.mark.e2e)
        # The app the harness boots inherits the test DSNs (root conftest): `db` makes the
        # root conftest create/migrate `qualify_test` before the first signup.
        item.add_marker(pytest.mark.db)


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:  # noqa: S310 — localhost only
            return 200 <= resp.status < 400
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        return False


@pytest.fixture(scope="package", autouse=True)
def _fake_bucket() -> Iterator[None]:
    """m-25460583: pytest's own process uses the fake bucket too — a test may store media in
    it (`add_media`), and its shell may carry production's R2 keys, over which the directory
    wins. A fixture, so that importing this module changes nothing."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("QUALIFY_OBJECT_STORE_DIR", str(OBJECTS_DIR))
        yield


@pytest.fixture(scope="session")
def app_server() -> Iterator[str]:
    """Base URL of an app in fake-auth, open-signup mode; boots one when none is given."""
    external = os.environ.get("QUALIFY_E2E_BASE_URL")
    if external:
        yield external.rstrip("/")
        return
    if _port_open(FRONTEND_PORT) or _port_open(BACKEND_PORT):
        raise RuntimeError(
            f"ports {FRONTEND_PORT}/{BACKEND_PORT} are busy; stop that process or point "
            "QUALIFY_E2E_BASE_URL at it"
        )
    env = booted_app_env()
    log_path = Path(tempfile.mkdtemp(prefix="qualify-e2e-logs-")) / "reflex.log"
    log = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(  # noqa: S603 — fixed argv, our own repo
        [
            "uv",
            "run",
            "--no-sync",
            "reflex",
            "run",
            "--frontend-port",
            str(FRONTEND_PORT),
            "--backend-port",
            str(BACKEND_PORT),
        ],
        cwd=REPO_ROOT,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    base = f"http://localhost:{FRONTEND_PORT}"
    try:
        deadline = time.monotonic() + BOOT_TIMEOUT_S
        while not (_http_ok(f"http://localhost:{BACKEND_PORT}/ping") and _http_ok(base)):
            if proc.poll() is not None:
                raise RuntimeError(f"reflex exited during boot; see {log_path}")
            if time.monotonic() > deadline:
                raise RuntimeError(f"reflex did not boot in time; see {log_path}")
            time.sleep(1.0)
        yield base
    finally:
        if os.name == "nt":
            # Kill only the process tree this fixture created (uv plus its servers).
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            os.killpg(proc.pid, signal.SIGINT)
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
        log.close()


def _finish_brand_kit(email: str) -> tuple[uuid.UUID, uuid.UUID]:
    """Give the just-registered business a (bare) finished Brand Kit, straight in the
    local database. Every app page except the Brand Kit's own sends a business without
    one to /brand (`AuthState.require_login`); the kit wizard is not what these tests
    are about. The tenant is found by the signup email, then written under its own RLS
    scope through the sanctioned doors."""
    from qualify_api.creative.brand_service import BrandKitService
    from qualify_api.tenancy.models import Brand, User
    from qualify_creative.schemas import BrandKit, ToneAxes
    from qualify_shared.db.admin import admin_session
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with admin_session() as session:
        row = session.execute(select(User.tenant_id, User.id).where(User.email == email)).first()
    assert row is not None, f"signup created no user for {email}"
    tenant_id, user_id = row
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    assert brand_id is not None
    kit = BrandKit(
        brand_id=brand_id,
        positioning="Arepas hechas al momento",
        audience="Vecinos del barrio",
        tone_axes=ToneAxes(
            formal_casual=50, sober_enthusiastic=50, technical_plain=50, brief_elaborate=50
        ),
    )
    BrandKitService().upsert_kit(tenant_id=tenant_id, brand_id=brand_id, kit=kit, user_id=user_id)
    # The signup opens the Brand Kit wizard, which records its position as unfinished
    # (`connect.progress.completed = False`) — and an unfinished kit sends every page
    # back to /brand (`brand_finish.kit_status`). Mark it finished, as the wizard's last
    # step would.
    from qualify_api.creative.brand_kit_store import BrandKitStore

    BrandKitStore().set_document_key(
        tenant_id=tenant_id,
        brand_id=brand_id,
        document="connect",
        key="progress",
        value={"completed": True},
    )
    return tenant_id, user_id


# Production's Facebook-Login grant BEFORE Fase C (m-24840401): basic, publishing and
# comments, but none of the messaging scopes nor the Page-subscription one.
PRE_FASE_C_SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "business_management",
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_comments",
]
_E2E_PLATFORM_APP = uuid.UUID("e2e00000-0000-4000-8000-000000000001")


def _seed_instagram_connection(tenant_id: uuid.UUID, user_id: uuid.UUID, scopes: list[str]) -> None:
    """An active Instagram connection with the given scopes, as a connect would leave
    it — WITHOUT a credential: these tests never call Meta. Inserted in-tenant
    (`qualify_admin` has no INSERT on `social_connections`, by design)."""
    from qualify_api.connections.models import PlatformApp, SocialConnection
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.admin import admin_session
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with admin_session() as session:
        if session.get(PlatformApp, _E2E_PLATFORM_APP) is None:
            session.add(
                PlatformApp(
                    id=_E2E_PLATFORM_APP,
                    app_id="e2e-test-app",
                    secret_ref="env:E2E_TEST_APP_SECRET",
                    api_version="v23.0",
                )
            )
    connection_id = uuid.uuid4()
    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
        session.add(
            SocialConnection(
                id=connection_id,
                tenant_id=tenant_id,
                brand_id=brand_id,
                platform_app_id=_E2E_PLATFORM_APP,
                platform="instagram",
                account_type="business",
                external_account_id=f"e2e-{connection_id}",
                external_username="@arepera.e2e",
                linked_page_id=f"e2e-page-{connection_id}",
                granted_scopes=scopes,
                status="active",
                access_posture="development",
                current_credential_version=1,
                connected_by_user_id=user_id,
            )
        )


def _open_business(app_server: str, context, scopes: list[str] | None):  # noqa: ANN001, ANN202
    """Sign up a brand-new business through the real /registro form, finish its Brand
    Kit in the database (plus an Instagram connection when `scopes` is given), then
    log in on a NEW tab: the token is per tab, and the kit check runs at login."""
    email = f"e2e-{uuid.uuid4().hex[:10]}@example.com"
    password = "e2e-clave-segura"
    signup = context.new_page()
    signup.set_default_timeout(30_000)
    signup.goto(f"{app_server}/registro")
    # Labelled fields since m-24842967 (a placeholder is not a label); the country is
    # required since the signup deduces zone and currency from it.
    signup.locator("#signup-business").fill("E2E · Arepera Doña Carmen")
    signup.locator("#signup-email").fill(email)
    signup.locator("#signup-password").fill(password)
    signup.locator("#signup-country").click()
    signup.get_by_role("option", name="Colombia").click()
    signup.get_by_role("button", name="Registrar y entrar").click()
    expect(signup).not_to_have_url(re.compile(r"/registro"), timeout=60_000)
    # Let the wizard the signup lands on write its progress before the kit is finished
    # under it (a late write would mark the kit unfinished again).
    signup.wait_for_timeout(3_000)
    signup.close()

    tenant_id, user_id = _finish_brand_kit(email)
    if scopes is not None:
        _seed_instagram_connection(tenant_id, user_id, scopes)

    page = context.new_page()
    page.set_default_timeout(30_000)
    page.goto(f"{app_server}/login")
    page.locator("#login-email").fill(email)
    page.locator("#login-password").fill(password)
    page.get_by_role("button", name="Entrar", exact=True).click()
    expect(page).not_to_have_url(re.compile(r"/login"), timeout=60_000)
    # Test-only metadata from THIS signup, so fixtures never guess the latest tenant.
    page._qualify_e2e_tenant_id = tenant_id
    page._qualify_e2e_user_id = user_id
    page._qualify_e2e_email = email
    return page


@pytest.fixture()
def signed_up_page(app_server: str, context):  # noqa: ANN001, ANN201 — pytest-playwright
    """A page logged into a brand-new business with no connected accounts yet."""
    return _open_business(app_server, context, scopes=None)


@pytest.fixture()
def chats_page(app_server: str, context):  # noqa: ANN001, ANN201 — pytest-playwright
    """m-25027371: a business with a WhatsApp number and an Instagram account, each with
    chats in every state the shared thread draws (`chat_fixtures.seed_chats`). The page
    carries the seeded ids as `_qualify_e2e_chats`. Needs the app to read Instagram
    through the in-memory channel (`QUALIFY_CONVERSATIONS_DM_CHANNEL=memory`)."""
    from .chat_fixtures import seed_chats

    page = _open_business(app_server, context, scopes=None)
    page._qualify_e2e_chats = seed_chats(page._qualify_e2e_tenant_id, page._qualify_e2e_user_id)
    return page


@pytest.fixture()
def pre_fase_c_page(app_server: str, context):  # noqa: ANN001, ANN201 — pytest-playwright
    """A page logged into a business whose Instagram was connected before Fase C."""
    return _open_business(app_server, context, scopes=list(PRE_FASE_C_SCOPES))
