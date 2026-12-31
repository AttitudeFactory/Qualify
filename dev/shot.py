#!/usr/bin/env python3
"""`just shot /ruta` (m-25456134): a 360x780 picture of one screen of the local app.

Signs in to the `just app` running from this folder, as a test business whose Brand Kit is
finished, opens the route and saves the picture, so whoever changes a screen can look at it
on a phone before handing over. The business is kept between runs (`.local/shot.json`), so
data seeded into it shows in the next picture. It creates accounts: it only ever talks to
that app, on this machine. Standard library only until it runs itself again with the venv and
Playwright.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import unquote, urlsplit

from worktree_db import (
    Refusal,
    code_path,
    database_name,
    dsns,
    is_worktree,
    require_dsns,
    require_local,
    say,
    shell_sets_dsn,
    venv_tool,
)

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT_FILE = ROOT / ".local" / "shot.json"
PHONE = {"width": 360, "height": 780}
#: A recompile after a change took about a minute on an M1.
RELOAD_TIMEOUT = 240
#: libpq takes these from a DSN's query string over the host the DSN shows.
REDIRECTS = re.compile(r"[?&](host|hostaddr|service)=")
#: Of the fake identity of the local app (`QUALIFY_AUTH_FAKE=1`): not a credential.
PASSWORD = "captura-clave-local"
#: Resolves once nothing has changed in the page for `quiet` ms (15 s at most).
QUIET_JS = """(quiet) => new Promise((done) => {
  let timer;
  const finish = () => { watcher.disconnect(); done(); };
  const wait = () => { clearTimeout(timer); timer = setTimeout(finish, quiet); };
  const watcher = new MutationObserver(wait);
  watcher.observe(document, {subtree: true, childList: true, attributes: true,
                             characterData: true});
  setTimeout(finish, 15000);
  wait();
})"""
#: No content placeholder or work spinner left (design system §5.4), and images in.
LOADED_JS = """() => [...document.querySelectorAll('.rt-Skeleton, .q-spinner')]
  .every((mark) => !mark.checkVisibility()) && [...document.images].every((i) => i.complete)"""
#: The app scrolls inside its panel (`ui/layout.py` `app_shell`), not the document.
PANEL_HIDDEN_JS = """() => {
  const panel = document.querySelector('.q-panel');
  return panel ? panel.scrollHeight - panel.clientHeight : 0;
}"""


# -- what may be asked --------------------------------------------------------------------


def screen_route(route: str) -> str:
    if not route.startswith("/"):
        raise Refusal(f"La ruta empieza por «/» (por ejemplo /planner), no «{route}».")
    return route


def default_image(route: str) -> Path:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", route).strip("-")[:80] or "inicio"
    return ROOT / ".local" / "shots" / f"{slug}.png"


def turned_away(url: str, route: str) -> bool:
    """The app answered with the login or the Brand Kit instead of the screen asked for."""
    ended, asked = urlsplit(url).path, urlsplit(route).path
    return ended != asked and (ended in ("/login", "/brand") or ended.startswith("/brand/start"))


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="just shot", description="Foto de una pantalla de la app local, en un teléfono."
    )
    parser.add_argument("route", help="la pantalla, por ejemplo /planner")
    parser.add_argument("--out", type=Path, help="por defecto .local/shots/<ruta>.png")
    parser.add_argument("--full-page", action="store_true", help="la página entera")
    parser.add_argument("--in-venv", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


# -- before the venv ----------------------------------------------------------------------


def _local_app() -> ModuleType:
    spec = importlib.util.spec_from_file_location("local_app", ROOT / "dev" / "local-app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def answers(url: str, timeout: float) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as response:
            return response.status == 200
    except OSError:
        return False


def running_app() -> str:
    """The `just app` of this folder (safe mode, this folder's database), once it answers.

    After a change the dev server holds requests while it recompiles: waiting for the backend
    is what keeps the picture from showing the screen as it was before the change.
    """
    folder = os.path.normcase(str(ROOT))
    found = False
    app = _local_app()
    for path in app.state_dir().glob("instance-*.json"):
        try:
            with path.open("r+", encoding="utf-8") as file:
                if app.lock(file, wait=False):  # no process holds it: what a killed app left
                    continue
                file.seek(0)
                record = json.loads(file.read())
        except (OSError, ValueError):  # just removed, or half written
            continue
        if record["folder"] != folder:
            continue
        found = True
        frontend, backend = record["ports"]
        if answers(f"http://127.0.0.1:{backend}/ping", RELOAD_TIMEOUT):
            return f"http://localhost:{frontend}"
    if found:
        raise Refusal(
            "La app de esta carpeta no responde. Mira la salida de `just app`: ¿aún está "
            "arrancando, o tu cambio tiene un error?"
        )
    raise Refusal(
        "No hay una app abierta desde esta carpeta. Ábrela con `just app` (en segundo plano), "
        "espera a que diga que está lista y vuelve a intentarlo."
    )


def require_local_databases(env: Mapping[str, str]) -> None:
    """Every database `env` leads to is of this machine, the unset ones' defaults too."""
    for name, value in {**dsns("qualify"), **env}.items():
        if name.startswith("QUALIFY_") and name.endswith("_DSN"):
            require_local(value)
            if REDIRECTS.search(unquote(value)):
                raise Refusal("Solo trabajo con un Postgres de esta máquina.")


def venv_env() -> dict[str, str]:
    """This folder's code, the borrowed venv as it is, and the database `just app` uses."""
    env = {
        **os.environ,
        "PYTHONPATH": code_path(ROOT, os.environ.get("PYTHONPATH", "")),
        "UV_PROJECT_ENVIRONMENT": str(Path(venv_tool("python")).parents[1]),
    }
    if is_worktree():
        if shell_sets_dsn(os.environ):
            require_dsns()
        else:
            env.update(dsns(database_name()))
    require_local_databases(env)
    return env


def run_in_venv(argv: list[str]) -> int:
    command = ["uv", "run", "--no-sync", "--with", "pytest-playwright", "python"]
    command += [str(Path(__file__).resolve()), "--in-venv", *argv]
    return subprocess.run(command, cwd=ROOT, env=venv_env()).returncode


# -- in the browser -----------------------------------------------------------------------


def settle(page: Any) -> None:
    """Waits for the screen to stop changing and for its loading marks to go."""
    from playwright.sync_api import Error

    for _ in range(3):
        try:
            page.wait_for_load_state("load")
            page.evaluate(QUIET_JS, 1500)
            break
        except Error:  # the dev server reloads the page after compiling something new
            continue
    try:
        page.wait_for_function(LOADED_JS, timeout=15_000)
        page.evaluate(QUIET_JS, 500)
    except Error:
        say("Aviso: la pantalla seguía cargando algo al tomar la foto.")


def visit(page: Any, base: str, path: str) -> None:
    """Opens `path` of the app. Refused if the browser ends anywhere else, so that nothing
    outside it gets a form filled or a picture taken."""
    page.goto(base + path)
    settle(page)
    ended = urlsplit(page.url)
    if f"{ended.scheme}://{ended.netloc}" != base:
        raise Refusal(f"No seguí: al pedir {path}, el navegador salió de la app ({base}).")


def open_page(context: Any, base: str, path: str) -> Any:
    page = context.new_page()
    page.set_default_timeout(60_000)
    visit(page, base, path)
    return page


def sign_in(context: Any, base: str, email: str) -> Any | None:
    """A page in session (the session is per tab), or None if the app refused the login."""
    page = open_page(context, base, "/login")
    page.locator("#login-email").fill(email)
    page.locator("#login-password").fill(PASSWORD)
    page.get_by_role("button", name="Entrar", exact=True).click()
    page.wait_for_function(
        "() => location.pathname !== '/login' || document.querySelector('[role=alert]')"
    )
    if urlsplit(page.url).path == "/login":
        page.close()
        return None
    settle(page)
    return page


def brand_kit_writer() -> Callable[[str], tuple[uuid.UUID, uuid.UUID]]:
    """The e2e harness's `_finish_brand_kit`. Its folders are named before the import,
    which otherwise leaves two temporary ones behind."""
    os.environ["QUALIFY_E2E_OBJECTS_DIR"] = str(ROOT / ".local" / "objects")
    os.environ["QUALIFY_E2E_SWITCHES"] = str(ROOT / ".local" / "switches")
    from tests.e2e.conftest import _finish_brand_kit

    return _finish_brand_kit


def finish_brand_kit(base: str, email: str) -> str:
    """Writes a finished Brand Kit straight to the database. Returns the business's id."""
    write = brand_kit_writer()
    require_local_databases(os.environ)
    try:
        return str(write(email)[0])
    except AssertionError:
        raise Refusal(f"La app de {base} usa otra base de datos que esta carpeta.") from None


def sign_up(context: Any, base: str) -> dict[str, str]:
    email = f"captura-{uuid.uuid4().hex[:10]}@example.com"
    require_local_databases(os.environ)
    page = open_page(context, base, "/registro")
    page.locator("#signup-business").fill("Arepera Doña Carmen (prueba)")
    page.locator("#signup-email").fill(email)
    page.locator("#signup-password").fill(PASSWORD)
    page.locator("#signup-country").click()
    page.get_by_role("option", name="Colombia").click()
    page.get_by_role("button", name="Registrar y entrar").click()
    page.wait_for_url(lambda url: urlsplit(url).path != "/registro")
    # The wizard the signup lands on records itself as unfinished: let it write first.
    page.wait_for_timeout(3_000)
    page.close()
    account = {"email": email, "tenant": finish_brand_kit(base, email)}
    ACCOUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNT_FILE.write_text(json.dumps(account), encoding="utf-8")
    return account


def saved_account() -> dict[str, str] | None:
    try:
        return json.loads(ACCOUNT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def take(context: Any, base: str, route: str, out: Path, full_page: bool) -> None:
    account = saved_account()
    page = sign_in(context, base, account["email"]) if account else None
    if page is None:  # first run, or the database or the fake identities were recreated
        account = sign_up(context, base)
        page = sign_in(context, base, account["email"])
    if page is None:
        raise Refusal("La app no dejó entrar al negocio de prueba recién creado.")
    visit(page, base, route)
    if turned_away(page.url, route):
        # A visit to the Brand Kit's wizard leaves it unfinished: finish it and enter again.
        page.close()
        finish_brand_kit(base, account["email"])
        page = sign_in(context, base, account["email"])
        if page is None:
            raise Refusal("La app no dejó volver a entrar al negocio de prueba.")
        visit(page, base, route)
    ended = urlsplit(page.url).path
    if turned_away(page.url, route):
        raise Refusal(f"No tomé la foto: al pedir {route}, la app llevó a {ended}.")
    if ended != urlsplit(route).path:
        say(f"Aviso: al pedir {route}, la app llevó a {ended}.")
    if full_page and (hidden := page.evaluate(PANEL_HIDDEN_JS)):
        page.set_viewport_size({**PHONE, "height": PHONE["height"] + hidden})
        settle(page)
    page.screenshot(path=str(out), full_page=full_page, animations="disabled")
    say(f"Negocio de prueba (para sembrarle datos): {account['tenant']}")


def shoot(base: str, route: str, out: Path, full_page: bool) -> None:
    from dotenv import dotenv_values
    from playwright.sync_api import Error, sync_playwright

    # What the app runs with, before any import reads the environment: nothing real.
    safe = dotenv_values(ROOT / "dev" / "safe.env")
    os.environ.update({name: value or "" for name, value in safe.items()})
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(
                viewport=PHONE, is_mobile=True, has_touch=True, locale="es-CO"
            )
            take(context, base, route, out, full_page)
            browser.close()
    except Error as error:
        if "Executable doesn't exist" in str(error):
            raise Refusal(
                "Falta el navegador. Instálalo una vez con:\n"
                "uv run --no-sync --with pytest-playwright playwright install chromium"
            ) from None
        raise Refusal(f"El navegador no pudo terminar: {str(error).strip()}") from None


def main(argv: list[str]) -> int:
    try:
        options = parse(argv)
        route = screen_route(options.route)
        base = running_app()
        if not options.in_venv:
            return run_in_venv(argv)
        out = (options.out or default_image(route)).resolve()
        shoot(base, route, out, options.full_page)
        say(str(out))
        return 0
    except Refusal as refusal:
        say(str(refusal))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
