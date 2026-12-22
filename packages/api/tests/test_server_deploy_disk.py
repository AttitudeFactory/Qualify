"""Run the real `deploy/server-deploy.sh` against a fake server: disk handling (m-25379838).

`docker`, `df` and `flock` are fakes on PATH that record every call; nothing real is touched.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="the script runs on the Linux server; the PATH fakes need POSIX"
)

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "server-deploy.sh"
# macOS ships bash 3.2 there, the stricter one to run against.
BASH = "/bin/bash"
PREFIX = "ghcr.io/attitudefactory/"
REPOS = ("qualify-app", "qualify-web", "qualify-deploy")
NEW, RUNNING, OLD, OLDER = "a" * 40, "b" * 40, "c" * 40, "d" * 40
FOREIGN = ["pedidos-app:latest", "postgres:16", f"ghcr.io/other/pedidos:{OLD}"]
GB = 1048576  # in KiB, as `df -Pk` reports

FAKE_DOCKER = r"""
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
home = Path(os.environ["FAKE_HOME"])
with (home / "calls").open("a") as log:
    log.write("docker " + " ".join(args) + "\n")
path = home / "state.json"
state = json.loads(path.read_text())
images = state["images"]
failing = os.environ.get("FAKE_FAIL", "")


def save():
    path.write_text(json.dumps(state))


if args[:2] == ["image", "ls"]:
    repo = args[-1]
    print("\n".join(i.rsplit(":", 1)[1] for i in images if i.rsplit(":", 1)[0] == repo))
elif args[:2] == ["image", "rm"]:
    ref = args[-1]
    if ref not in images or ref in state["used"]:
        sys.exit(1)
    images.remove(ref)
    save()
elif args[:2] == ["image", "inspect"]:
    sys.exit(0 if args[-1] in images else 1)
elif args[0] == "pull":
    ref = args[-1]
    if failing and failing in ref:
        sys.exit(1)
    if ref not in images:
        images.append(ref)
        save()
elif args[0] == "create":
    print("container-id")
elif args[0] == "cp":
    deploy = Path(args[-1])
    deploy.mkdir()
    if failing != "bundle":
        (deploy / "docker-compose.prod.yml").write_text("services: {}\n")
    check = deploy / "healthcheck.sh"
    check.write_text("#!/bin/sh\nexit %d\n" % (1 if failing == "health" else 0))
    check.chmod(0o755)
elif args[0] == "compose":
    if "run" in args and failing == "migrate":
        sys.exit(1)
    if "up" in args and failing == "up":
        sys.exit(1)
"""


@dataclass
class Result:
    code: int
    output: str
    calls: list[str]


class Server:
    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path
        self.root = tmp_path / "root"
        self.releases = self.root / "releases"
        self.releases.mkdir(parents=True)
        self.env_file = self.root / ".env.prod"
        self.env_file.write_text("COMPOSE_PROFILES=\n")
        self.state = tmp_path / "state.json"
        self.state.write_text(json.dumps({"images": list(FOREIGN), "used": []}))
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (tmp_path / "docker.py").write_text(FAKE_DOCKER)
        self._fake(bin_dir / "docker", f'exec "{sys.executable}" "{tmp_path}/docker.py" "$@"')
        self._fake(bin_dir / "flock", "exit 0")
        self._fake(
            bin_dir / "df",
            'echo "df $1" >>"$FAKE_HOME/calls"\n'
            'echo "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
            'echo "/dev/sda1 39000000 1000 $FAKE_FREE_KB 50% /"',
        )
        self.bin = bin_dir

    @staticmethod
    def _fake(path: Path, body: str) -> None:
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def add_images(self, *shas: str, repos: tuple[str, ...] = REPOS) -> None:
        state = json.loads(self.state.read_text())
        state["images"] += [f"{PREFIX}{repo}:{sha}" for sha in shas for repo in repos]
        self.state.write_text(json.dumps(state))

    def use_image(self, ref: str) -> None:
        state = json.loads(self.state.read_text())
        state["used"].append(ref)
        self.state.write_text(json.dumps(state))

    def release(self, sha: str, *, age: int, current: bool = False) -> None:
        """A release already on disk, deployed `age` hours ago."""
        deploy = self.releases / sha / "deploy"
        deploy.mkdir(parents=True)
        (deploy / "docker-compose.prod.yml").write_text("services: {}\n")
        self._fake(deploy / "healthcheck.sh", "exit 0")
        stamp = 1_700_000_000 - age * 3600
        os.utime(self.releases / sha, (stamp, stamp))
        if current:
            (self.root / "current").symlink_to(self.releases / sha)

    def shas(self) -> set[str]:
        """Shas with at least one qualify-* image on disk."""
        images = json.loads(self.state.read_text())["images"]
        return {ref.rsplit(":", 1)[1] for ref in images if ref.startswith(f"{PREFIX}qualify-")}

    def images(self) -> list[str]:
        return json.loads(self.state.read_text())["images"]

    def run(
        self, sha: str = NEW, action: str = "deploy", *, free_gb: int = 30, fail: str = ""
    ) -> Result:
        calls = self.home / "calls"
        calls.write_text("")
        env = {k: v for k, v in os.environ.items() if k != "SSH_ORIGINAL_COMMAND"}
        env.pop("QUALIFY_IMAGE_PREFIX", None)
        env |= {
            "PATH": f"{self.bin}{os.pathsep}{env['PATH']}",
            "QUALIFY_REMOTE_ROOT": str(self.root),
            "FAKE_HOME": str(self.home),
            "FAKE_FREE_KB": str(free_gb * GB),
            "FAKE_FAIL": fail,
        }
        done = subprocess.run(
            [BASH, str(SCRIPT), action, sha],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return Result(done.returncode, done.stdout + done.stderr, calls.read_text().splitlines())


@pytest.fixture
def server(tmp_path: Path) -> Server:
    """OLDER and OLD left over on disk, RUNNING live."""
    fake = Server(tmp_path)
    fake.release(OLDER, age=30)
    fake.release(OLD, age=20)
    fake.release(RUNNING, age=10, current=True)
    fake.add_images(OLDER, OLD, RUNNING)
    return fake


def _first(calls: list[str], start: str) -> int:
    return next(i for i, call in enumerate(calls) if call.startswith(start))


def _pulls(result: Result) -> list[str]:
    return [call for call in result.calls if call.startswith("docker pull")]


def test_old_sets_go_before_the_first_pull_and_the_check_reads_the_space_they_left(
    server: Server,
) -> None:
    server.add_images(NEW, repos=("qualify-app",))
    stale = server.releases / f".incoming-{OLD}"
    stale.mkdir()

    result = server.run()

    assert result.code == 0, result.output
    pull = _first(result.calls, "docker pull")
    before = result.calls[:pull]
    removed = {call.split()[-1] for call in before if call.startswith("docker image rm")}
    assert {f"{PREFIX}{repo}:{sha}" for repo in REPOS for sha in (OLD, OLDER)} <= removed
    assert not any(ref.endswith((RUNNING, NEW)) for ref in removed)
    assert "docker image prune -f" in before
    assert "docker builder prune -f --filter until=24h" in before
    assert _first(before, "df -Pk") > _first(before, "docker builder prune")
    assert not stale.exists()


def test_success_keeps_the_new_set_and_the_previous_one(server: Server) -> None:
    result = server.run()

    assert result.code == 0, result.output
    assert server.shas() == {NEW, RUNNING}
    assert (server.root / "current").resolve().name == NEW


def test_nothing_outside_the_qualify_repositories_is_named(server: Server) -> None:
    result = server.run()

    assert result.code == 0, result.output
    named = [
        call.split()[-1]
        for call in result.calls
        if call.startswith(("docker image rm", "docker image ls", "docker pull"))
    ]
    assert named
    assert all(ref.removeprefix(PREFIX).startswith("qualify-") for ref in named)
    assert set(FOREIGN) <= set(server.images())
    assert not any(" -f " in call for call in result.calls if call.startswith("docker image rm"))


def test_low_space_stops_before_any_pull(server: Server) -> None:
    result = server.run(free_gb=6)

    assert result.code != 0
    assert "6.0 GB free, 10 GB required" in result.output
    assert not _pulls(result)
    assert not any(call.startswith("docker compose") for call in result.calls)
    assert server.shas() == {RUNNING}
    assert (server.root / "current").resolve().name == RUNNING


@pytest.mark.parametrize(
    ("setting", "free_gb", "passes"),
    [("2", 5, True), ("20", 15, False), ("08", 9, True), ("five", 6, False), ("", 6, False)],
)
def test_the_minimum_comes_from_env_prod_when_it_is_an_integer(
    server: Server, setting: str, free_gb: int, passes: bool
) -> None:
    server.env_file.write_text(f"QUALIFY_DEPLOY_MIN_FREE_GB={setting}\n")

    result = server.run(free_gb=free_gb)

    assert (result.code == 0) is passes, result.output
    assert bool(_pulls(result)) is passes


def test_rollback_to_a_local_release_needs_no_free_space(server: Server) -> None:
    server.add_images(NEW)
    server.release(NEW, age=15)

    result = server.run(action="rollback", free_gb=0)

    assert result.code == 0, result.output
    assert not any(call.startswith("df -Pk") for call in result.calls)


def test_a_missing_render_image_brings_the_space_check_back(server: Server) -> None:
    server.env_file.write_text("COMPOSE_PROFILES=render\n")
    server.add_images(NEW)

    result = server.run(free_gb=1)

    assert result.code != 0
    assert "not enough free disk" in result.output


@pytest.mark.parametrize("fail", ["qualify-web", "migrate"])
def test_a_failure_before_up_discards_what_it_brought(server: Server, fail: str) -> None:
    result = server.run(fail=fail)

    assert result.code != 0
    assert server.shas() == {RUNNING}
    assert not (server.releases / NEW).exists()
    assert not (server.releases / f".incoming-{NEW}").exists()
    assert not any(" up " in call for call in result.calls)
    assert (server.root / "current").resolve().name == RUNNING


def test_a_failed_deploy_of_the_previous_sha_keeps_the_local_rollback_copy(
    server: Server,
) -> None:
    before = sorted(ref for ref in server.images() if ref.endswith((OLD, RUNNING)))

    result = server.run(OLD, fail="migrate")

    assert result.code != 0
    assert sorted(ref for ref in server.images() if ref.endswith((OLD, RUNNING))) == before
    assert (server.releases / OLD).exists()


@pytest.mark.parametrize("fail", ["qualify-deploy", "migrate"])
def test_a_half_pulled_set_loses_only_what_this_run_pulled(server: Server, fail: str) -> None:
    server.add_images(NEW, repos=("qualify-app",))

    result = server.run(fail=fail)

    assert result.code != 0
    assert [ref for ref in server.images() if ref.endswith(NEW)] == [f"{PREFIX}qualify-app:{NEW}"]
    assert f"docker image rm {PREFIX}qualify-web:{NEW}" in result.calls
    assert f"docker image rm {PREFIX}qualify-app:{NEW}" not in result.calls


def test_a_failed_deploy_does_not_cost_the_next_one_its_previous_release(server: Server) -> None:
    assert server.run("e" * 40, fail="migrate").code != 0

    result = server.run()

    assert result.code == 0, result.output
    assert server.shas() == {NEW, RUNNING}


def test_a_failure_of_the_running_sha_keeps_its_images(server: Server) -> None:
    result = server.run(RUNNING, fail="migrate")

    assert result.code != 0
    assert server.shas() == {RUNNING}
    assert (server.releases / RUNNING).exists()


def test_a_broken_bundle_leaves_no_staging_dir(server: Server) -> None:
    result = server.run(fail="bundle")

    assert result.code != 0
    assert "the bundle holds no" in result.output
    assert list(server.releases.glob(".incoming-*")) == []
    assert server.shas() == {RUNNING}


@pytest.mark.parametrize("fail", ["up", "health"])
def test_nothing_is_discarded_once_up_has_run(server: Server, fail: str) -> None:
    result = server.run(fail=fail)

    assert result.code != 0
    assert server.shas() == {NEW, RUNNING}
    assert (server.releases / NEW).exists()


def test_without_current_no_image_is_removed(tmp_path: Path) -> None:
    server = Server(tmp_path)
    server.add_images(OLD)

    result = server.run(free_gb=1)

    assert result.code != 0
    assert not any(call.startswith("docker image rm") for call in result.calls)
    assert server.shas() == {OLD}


def test_an_image_a_container_uses_stays(server: Server) -> None:
    used = f"{PREFIX}qualify-web:{OLDER}"
    server.use_image(used)

    result = server.run()

    assert result.code == 0, result.output
    assert used in server.images()
