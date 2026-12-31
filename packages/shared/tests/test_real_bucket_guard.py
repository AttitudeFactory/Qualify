"""A test run never reaches the real bucket, even with R2 keys in the shell (m-25460583).

The keys here are fakes on a closed local port, handed to a child process the way a
developer's shell would hand it production's.

- `tests/e2e/conftest.py` puts pytest's own process on the fake bucket. CI installs no
  Playwright and never collects `tests/`, so it is imported here with Playwright stubbed.
- The root `conftest.py` blanks the keys for every test not marked `integration`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from qualify_shared.objects.config import R2ConfigurationError, R2Settings

_REPO_ROOT = Path(__file__).resolve().parents[3]
_KEYS = {
    "QUALIFY_R2_ENDPOINT_URL": "http://127.0.0.1:9",
    "QUALIFY_R2_ACCESS_KEY_ID": "fake-access-key-id",
    "QUALIFY_R2_SECRET_ACCESS_KEY": "fake-secret-access-key",
    "QUALIFY_R2_BUCKET": "fake-bucket",
}
#: Set only in the child run below: the probes are skipped everywhere else.
_PROBING = "QUALIFY_TEST_R2_PROBE"
_probe = pytest.mark.skipif(not os.environ.get(_PROBING), reason="run by a child pytest only")
#: What a developer's shell or an outer run may hold that would change the child's answer.
_NOT_INHERITED = (
    "QUALIFY_OBJECT_STORE_DIR",
    "QUALIFY_DEPLOY_ENV",
    "PYTEST_ADDOPTS",
    "PYTEST_XDIST_WORKER",
)

_IMPORT_E2E_CONFTEST = """
import importlib.util, io, os, sys, types

import boto3

def refuse(*args, **kwargs):
    sys.exit("an S3 client was built")

boto3.client = refuse
stub = types.ModuleType("playwright.sync_api")
stub.expect = None
sys.modules["playwright"] = types.ModuleType("playwright")
sys.modules["playwright.sync_api"] = stub
spec = importlib.util.spec_from_file_location("e2e_conftest", sys.argv[1])
spec.loader.exec_module(importlib.util.module_from_spec(spec))

from qualify_shared.objects.config import R2Settings
from qualify_shared.objects.s3 import R2ObjectStore

R2ObjectStore(R2Settings.from_env()).put("t/probe.txt", io.BytesIO(b"probe"), "text/plain")
assert [os.environ.get(name) for name in sys.argv[2:]] == [""] * len(sys.argv[2:])
"""


def _run_with_keys(args: list[str], **extra: str) -> subprocess.CompletedProcess[str]:
    env = {name: value for name, value in os.environ.items() if name not in _NOT_INHERITED}
    env |= _KEYS | extra
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(_REPO_ROOT / "packages" / "shared" / "src"), env.get("PYTHONPATH")))
    )
    return subprocess.run(  # noqa: S603 — this interpreter, our own argv
        [sys.executable, *args],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize("store_in_shell", [False, True])
def test_the_e2e_process_stores_in_its_fake_bucket(tmp_path: Path, store_in_shell: bool) -> None:
    objects = tmp_path / "objects"
    shell = {"QUALIFY_OBJECT_STORE_DIR": str(tmp_path / "shell")} if store_in_shell else {}
    run = _run_with_keys(
        ["-c", _IMPORT_E2E_CONFTEST, str(_REPO_ROOT / "tests" / "e2e" / "conftest.py"), *_KEYS],
        QUALIFY_E2E_OBJECTS_DIR=str(objects),
        QUALIFY_E2E_SWITCHES=str(tmp_path / "switches"),
        **shell,
    )
    assert run.returncode == 0, run.stderr
    assert (objects / "t" / "probe.txt").read_bytes() == b"probe"


@_probe
def test_probe_r2_is_not_configured() -> None:
    with pytest.raises(R2ConfigurationError):
        R2Settings.from_env()


@_probe
@pytest.mark.integration
def test_probe_integration_keeps_the_keys() -> None:
    assert R2Settings.from_env().bucket == _KEYS["QUALIFY_R2_BUCKET"]


def test_the_root_conftest_blanks_the_keys_outside_integration() -> None:
    probes = ("test_probe_r2_is_not_configured", "test_probe_integration_keeps_the_keys")
    run = _run_with_keys(
        # `-m ""`: the default expression would leave the `integration` probe out
        ["-m", "pytest", *(f"{__file__}::{name}" for name in probes), "-m", "", "-q"]
        + ["-p", "no:cacheprovider"],
        **{_PROBING: "1"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "2 passed" in run.stdout, run.stdout
