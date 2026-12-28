"""Safe mode of the local app (m-25398451): `QUALIFY_LOCAL_ENV_FILE=dev/safe.env`.

The local `.env` holds real credentials and the production bucket, and Reflex loads it
with `override=True`. Safe mode must therefore replace that file, not add to it.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[3]
SAFE_FILE = REPO_ROOT / "dev" / "safe.env"
ENV_EXAMPLE = REPO_ROOT / ".env.example"
FAKE = "dotenv-value-of-"
SAFE_FERNET_LABEL = b"qualify-safe-mode-not-a-secret!!"

#: What a credential (or an outgoing webhook) is called in this code base.
CREDENTIAL_NAME = re.compile(
    r"^(?:[A-Z0-9]+_)*(?:KEY|KEY_ID|SECRET|TOKEN|PASSWORD|WEBHOOK_URL|CLIENT_ID|APP_ID|PLUGIN_ID)$"
    r"|^(?:[A-Z0-9]+_)*R2_[A-Z0-9_]+$"
)
#: Credential-looking names that safe mode deliberately does not blank.
NOT_BLANKED = {
    "QUALIFY_OAUTH_STATE_SECRET": "signs local state only; empty would replace the dev default",
    "QUALIFY_DEV_KEY_ID": "a key label, not a secret; empty would replace the default label",
    "PINTEREST_FERNET_KEY_ID": "a key label, not a secret; empty would replace the default label",
    "QUALIFY_OMNIHUMAN_REQ_KEY": "a model request key, not a credential",
}


def _safe_values() -> dict[str, str]:
    assert SAFE_FILE.is_file(), "dev/safe.env is missing"
    return {name: value or "" for name, value in dotenv_values(SAFE_FILE).items()}


def _example_names() -> set[str]:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    return set(re.findall(r"^#?[ \t]*([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))


def _dotenv_names() -> set[str]:
    names = set(_safe_values()) | _example_names() | {"NOT_LISTED_ANYWHERE"}
    return names - {"QUALIFY_LOCAL_ENV_FILE", "REFLEX_ENV_FILE"}


def _load_config(
    root: Path, **shell: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    """Load a copy of `rxconfig.py` as `reflex run` does, and return the process env."""
    shutil.copyfile(REPO_ROOT / "rxconfig.py", root / "rxconfig.py")
    base = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT")}
    script = (
        "import json, os\n"
        "from reflex_base.config import get_config\n"
        "get_config()\n"
        "print('ENV=' + json.dumps(dict(os.environ)))\n"
    )
    result = subprocess.run(  # noqa: S603 — our interpreter, fixed script
        [sys.executable, "-c", script],
        cwd=root,
        # The copy comes first; the repo root only serves what `rxconfig.py` imports.
        env={**base, "PYTHONPATH": os.pathsep.join([str(root), str(REPO_ROOT)]), **shell},
        capture_output=True,
        text=True,
        timeout=120,
    )
    for line in result.stdout.splitlines():
        if line.startswith("ENV="):
            return result, json.loads(line[4:])
    return result, {}


@pytest.fixture()
def repo_copy(tmp_path: Path) -> Path:
    """A repo root with a `.env` full of fake values and the real `dev/safe.env`."""
    root = tmp_path / "repo"
    (root / "dev").mkdir(parents=True)
    shutil.copyfile(SAFE_FILE, root / "dev" / "safe.env")
    (root / ".env").write_text(
        "".join(f"{name}={FAKE}{name}\n" for name in sorted(_dotenv_names())), encoding="utf-8"
    )
    return root


# -- which file is loaded ------------------------------------------------------------------


def test_safe_mode_lets_no_key_of_dotenv_through(repo_copy: Path) -> None:
    result, env = _load_config(repo_copy, QUALIFY_LOCAL_ENV_FILE="dev/safe.env")

    assert result.returncode == 0, result.stderr
    assert sorted(k for k, v in env.items() if FAKE in v) == []
    for name, value in _safe_values().items():
        assert env[name] == value, name


def test_safe_mode_also_beats_keys_exported_in_the_shell(repo_copy: Path) -> None:
    exported = {name: f"shell-value-of-{name}" for name in _safe_values()}

    result, env = _load_config(repo_copy, QUALIFY_LOCAL_ENV_FILE="dev/safe.env", **exported)

    assert result.returncode == 0, result.stderr
    assert {name: env[name] for name in exported} == _safe_values()


def test_the_path_is_relative_to_the_repo_not_to_the_cwd(repo_copy: Path) -> None:
    elsewhere = repo_copy.parent / "elsewhere"
    elsewhere.mkdir()
    shutil.copyfile(REPO_ROOT / "rxconfig.py", repo_copy / "rxconfig.py")
    script = "import rxconfig; print(rxconfig.config.env_file)"
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        cwd=elsewhere,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": os.pathsep.join([str(repo_copy), str(REPO_ROOT)]),
            "QUALIFY_LOCAL_ENV_FILE": "dev/safe.env",
        },
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(repo_copy.resolve() / "dev" / "safe.env")


@pytest.mark.parametrize(
    "shell", [{}, {"QUALIFY_LOCAL_ENV_FILE": ""}, {"QUALIFY_LOCAL_ENV_FILE": ".env"}]
)
def test_without_the_variable_dotenv_is_read_as_before(
    repo_copy: Path, shell: dict[str, str]
) -> None:
    result, env = _load_config(repo_copy, QUALIFY_APP_DSN="from-the-shell", **shell)

    assert result.returncode == 0, result.stderr
    assert env["QUALIFY_APP_DSN"] == f"{FAKE}QUALIFY_APP_DSN"  # override=True


def test_without_the_variable_a_missing_dotenv_is_harmless(tmp_path: Path) -> None:
    result, _env = _load_config(tmp_path)

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("dev/safe.envv", "is not a file"),
        ("dev", "is not a file"),
        (f"dev/safe.env{os.pathsep}.env", "must name one file"),
    ],
)
def test_a_bad_value_stops_the_app(repo_copy: Path, value: str, message: str) -> None:
    result, env = _load_config(repo_copy, QUALIFY_LOCAL_ENV_FILE=value)

    assert result.returncode != 0
    assert message in result.stderr
    assert env == {}


def test_safe_mode_refuses_reflex_env_file(repo_copy: Path) -> None:
    """Reflex loads `REFLEX_ENV_FILE` at import, before `rxconfig.py` can say anything."""
    result, _env = _load_config(
        repo_copy, QUALIFY_LOCAL_ENV_FILE="dev/safe.env", REFLEX_ENV_FILE=".env"
    )

    assert result.returncode != 0
    assert "REFLEX_ENV_FILE" in result.stderr


# -- what the safe file holds --------------------------------------------------------------


def _code_credential_names() -> set[str]:
    """Credential-looking string constants of the app and the packages (tests included)."""
    names: set[str] = set()
    roots = [REPO_ROOT / "Qualify", *sorted((REPO_ROOT / "packages").glob("*/src"))]
    for path in (p for root in roots for p in root.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        exported: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign | ast.AugAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                    exported |= {id(child) for child in ast.walk(node.value)}
        names |= {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in exported
            and CREDENTIAL_NAME.match(node.value)
        }
    return names


def test_every_credential_the_code_or_the_example_names_is_in_the_safe_file() -> None:
    found = _code_credential_names() | {n for n in _example_names() if CREDENTIAL_NAME.match(n)}
    assert "QUALIFY_R2_BUCKET" in found and "ZYTE_API_KEY" in found  # the scan still works

    missing = found - set(_safe_values()) - set(NOT_BLANKED)

    assert sorted(missing) == [], "add them to dev/safe.env with an empty value"


def test_the_safe_file_holds_no_credential() -> None:
    values = _safe_values()
    filled = {name for name, value in values.items() if value and CREDENTIAL_NAME.match(name)}

    # Two exceptions: a throwaway Fernet key that says so when decoded, and the key of the
    # local browser session, which says so as it is.
    assert filled == {"QUALIFY_DEV_FERNET_KEY", "REFLEX_SECRET_KEY"}
    assert values["REFLEX_SECRET_KEY"] == "qualify-safe-mode-session-key-not-a-secret"
    assert base64.urlsafe_b64decode(values["QUALIFY_DEV_FERNET_KEY"]) == SAFE_FERNET_LABEL


def test_the_safe_file_leaves_the_database_to_the_shell() -> None:
    assert [n for n in _safe_values() if n.endswith("_DSN") or n == "QUALIFY_REDIS_URL"] == []


# -- what the app can do under it ----------------------------------------------------------


@pytest.fixture()
def safe_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """This process under the safe file, with the network closed."""
    for name, value in _safe_values().items():
        monkeypatch.setenv(name, value)

    def no_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("safe mode tried to reach the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)


@pytest.mark.usefixtures("safe_process")
def test_every_switch_is_read_as_off_or_fake() -> None:
    from qualify_creative.adapters.fake_copy import fake_copy_enabled
    from qualify_shared.objects.config import R2Settings

    from qualify_api.auth.config import fake_auth_enabled
    from qualify_api.conversations.composition import dm_channel_mode
    from qualify_api.creative import vendor_recovery
    from qualify_api.inbox.simulator import simulator_enabled
    from qualify_api.mail import FakeMailer, default_mailer, reset_default_mailer
    from qualify_api.planner.embedded import EmbeddedWorkerConfig, WorkerMode
    from qualify_api.vendors.scrapecreators import paid_switch_on

    assert EmbeddedWorkerConfig.from_env().mode is WorkerMode.OFF
    assert not vendor_recovery.enabled()
    assert not paid_switch_on()
    assert fake_auth_enabled()
    assert os.environ["QUALIFY_SIGNUP_OPEN"] == "1"  # fake auth starts with no users
    assert fake_copy_enabled()
    assert simulator_enabled()
    assert dm_channel_mode() == "memory"
    assert R2Settings.from_env().endpoint_url.startswith("local-dir://")
    reset_default_mailer()
    try:
        assert isinstance(default_mailer(), FakeMailer)
    finally:
        reset_default_mailer()


class _StoredToken:
    """A connection token as the local database may hold it: encrypted with another key."""

    def __init__(self, key: str) -> None:
        self.credential = SimpleNamespace(
            ciphertext=Fernet(key.encode()).encrypt(b"a-real-token"), key_id="dev-1"
        )

    def read_current(self, _connection_id: object) -> SimpleNamespace:
        return self.credential


@pytest.mark.usefixtures("safe_process")
@pytest.mark.parametrize("stored_with", ["public default key", "a key from .env"])
def test_no_sender_can_open_a_stored_token(
    monkeypatch: pytest.MonkeyPatch, stored_with: str
) -> None:
    """Publishing, comment replies, Instagram Direct and WhatsApp all take their Meta
    token from this same seam, so none of them can act."""
    from qualify_api.config import MetaOAuthSettings
    from qualify_api.connections import credential_reader, crypto
    from qualify_api.publishing import composition as publishing
    from qualify_api.replies import composition as replies
    from qualify_api.whatsapp.outbox import ResolverClientFactory

    key = (
        crypto._DEFAULT_DEV_FERNET_KEY
        if stored_with == "public default key"
        else Fernet.generate_key().decode()
    )
    reader = _StoredToken(key)
    for module in (credential_reader, publishing, replies):
        monkeypatch.setattr(module, "DbCredentialReader", lambda _tenant: reader)
    settings = MetaOAuthSettings.from_env()
    encryptor = crypto.DevEncryptor()  # builds: the screens that need one still load
    ids = {"tenant_id": uuid4(), "connection_id": uuid4()}

    for send in (
        publishing.ResolverPublishClientFactory(settings, encryptor).client_for,
        replies.ResolverReplyClientFactory(settings, encryptor).client_for,
        ResolverClientFactory(settings, encryptor),
    ):
        with pytest.raises(InvalidToken):
            asyncio.run(send(**ids))


# -- the two users of the list, and production ---------------------------------------------


def test_e2e_derives_its_environment_from_the_safe_file(tmp_path: Path) -> None:
    """A sentinel added to a copy of the safe file must reach the e2e app: a hand-written
    list in the conftest cannot know it."""
    (tmp_path / "dev").mkdir()
    (tmp_path / "tests" / "e2e").mkdir(parents=True)
    shutil.copyfile(SAFE_FILE, tmp_path / "dev" / "safe.env")
    with (tmp_path / "dev" / "safe.env").open("a", encoding="utf-8") as handle:
        handle.write("\nQUALIFY_SENTINEL=from-the-safe-file\n")
    shutil.copyfile(
        REPO_ROOT / "tests" / "e2e" / "conftest.py", tmp_path / "tests" / "e2e" / "conftest.py"
    )
    (tmp_path / "tests" / "e2e" / "__init__.py").write_text("", encoding="utf-8")
    script = (
        "import json, sys, types\n"
        "sync = types.ModuleType('playwright.sync_api'); sync.expect = None\n"
        "sys.modules['playwright'] = types.ModuleType('playwright')\n"
        "sys.modules['playwright.sync_api'] = sync\n"
        "from e2e import conftest\n"
        "env = conftest.booted_app_env()\n"
        "print(json.dumps([env, conftest.FAKE_ENV]))\n"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(tmp_path / "tests"),
            "REFLEX_ENV_FILE": ".env",
            "QUALIFY_E2E_OBJECTS_DIR": str(tmp_path / "it's a \\ dir #1"),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    env, fake_env = json.loads(result.stdout.splitlines()[-1])

    env_file = Path(env["QUALIFY_LOCAL_ENV_FILE"])
    assert env_file.is_absolute()
    assert "REFLEX_ENV_FILE" not in env
    loaded = dotenv_values(env_file)
    assert loaded == fake_env  # what Reflex will load, quoting included
    assert loaded["QUALIFY_SENTINEL"] == "from-the-safe-file"
    assert set(_safe_values()) <= set(loaded)


def test_nothing_that_ships_names_the_safe_mode_variable() -> None:
    """Local only: production and CI never select an env file for the app with it."""
    folders = [REPO_ROOT / "deploy", REPO_ROOT / ".github"]
    files = [p for folder in folders for p in folder.rglob("*") if p.is_file()]
    assert files

    hits = [
        str(path.relative_to(REPO_ROOT))
        for path in files
        if b"QUALIFY_LOCAL_ENV_FILE" in path.read_bytes()
    ]

    assert hits == []
