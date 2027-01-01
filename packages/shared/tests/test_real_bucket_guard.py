"""A test does not reach the real bucket, even with R2 keys in the shell (m-25460583).

What is not covered is said in `_no_real_bucket` (root `conftest.py`). The keys here are
fakes, handed to a child pytest the way a developer's shell would hand it production's;
what could be sent with them ends at a closed local port or proxy.

- `tests/e2e/conftest.py` puts its tests on the fake bucket. CI installs no Playwright and
  never collects `tests/`, so `tests/e2e/test_fake_bucket.py` is run here with Playwright
  stubbed and without the root `conftest.py`.
- The root `conftest.py`, for every test not marked `integration`, blanks the keys and
  refuses a request to R2 if they come back.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import boto3
import pytest
from botocore.config import Config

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
#: A plugin that stands in for Playwright in the child: CI does not install it.
_PLAYWRIGHT_STUB = """\
import sys
import types

sync_api = types.ModuleType("playwright.sync_api")
sync_api.expect = None
sys.modules["playwright"] = types.ModuleType("playwright")
sys.modules["playwright.sync_api"] = sync_api
"""


def _run_with_keys(
    args: list[str], path: tuple[Path, ...] = (), **extra: str
) -> subprocess.CompletedProcess[str]:
    env = {name: value for name, value in os.environ.items() if name not in _NOT_INHERITED}
    env |= _KEYS | extra
    first = [str(entry) for entry in (*path, _REPO_ROOT / "packages" / "shared" / "src")]
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (*first, env.get("PYTHONPATH"))))
    return subprocess.run(  # noqa: S603 — this interpreter, our own argv
        [sys.executable, *args],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


@pytest.mark.parametrize("store_in_shell", [False, True])
def test_the_e2e_process_stores_in_its_fake_bucket(tmp_path: Path, store_in_shell: bool) -> None:
    (tmp_path / "playwright_stub.py").write_text(_PLAYWRIGHT_STUB, encoding="utf-8")
    objects = tmp_path / "objects"
    shell = {"QUALIFY_OBJECT_STORE_DIR": str(tmp_path / "shell")} if store_in_shell else {}
    run = _run_with_keys(
        # `--confcutdir`: the root conftest is not loaded, only the e2e one protects
        ["-m", "pytest", "tests/e2e/test_fake_bucket.py", "--confcutdir=tests/e2e", "-q"]
        + ["-o", "addopts=--import-mode=importlib", "-p", "no:cacheprovider"]
        + ["-p", "playwright_stub"],
        path=(tmp_path,),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        QUALIFY_E2E_OBJECTS_DIR=str(objects),
        QUALIFY_E2E_SWITCHES=str(tmp_path / "switches"),
        **shell,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "1 passed" in run.stdout, run.stdout
    assert (objects / "t" / "probe.txt").exists()


@_probe
def test_probe_r2_is_not_configured() -> None:
    with pytest.raises(R2ConfigurationError):
        R2Settings.from_env()


@_probe
@pytest.mark.integration
def test_probe_integration_keeps_the_keys() -> None:
    assert R2Settings.from_env().bucket == _KEYS["QUALIFY_R2_BUCKET"]


@_probe
def test_probe_keys_that_come_back_do_not_reach_r2() -> None:
    client = boto3.client(
        "s3",
        endpoint_url="https://fake-account.r2.cloudflarestorage.com",
        aws_access_key_id=_KEYS["QUALIFY_R2_ACCESS_KEY_ID"],
        aws_secret_access_key=_KEYS["QUALIFY_R2_SECRET_ACCESS_KEY"],
        region_name="auto",
        # Without the guard the request ends at a closed local proxy: it never leaves.
        config=Config(proxies={"https": "http://127.0.0.1:9"}, retries={"total_max_attempts": 1}),
    )
    with pytest.raises(RuntimeError, match="real bucket"):
        client.list_objects_v2(Bucket=_KEYS["QUALIFY_R2_BUCKET"])


def test_the_root_conftest_keeps_tests_off_the_bucket_outside_integration() -> None:
    probes = (
        "test_probe_r2_is_not_configured",
        "test_probe_integration_keeps_the_keys",
        "test_probe_keys_that_come_back_do_not_reach_r2",
    )
    run = _run_with_keys(
        # `-m ""`: the default expression would leave the `integration` probe out
        ["-m", "pytest", *(f"{__file__}::{name}" for name in probes), "-m", "", "-q"]
        + ["-p", "no:cacheprovider"],
        **{_PROBING: "1"},
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "3 passed" in run.stdout, run.stdout
