"""Static guards on the local stack (m-25398450): render starts on demand, memory is capped."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICES = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))[
    "services"
]
JUSTFILE = (REPO_ROOT / "justfile").read_text(encoding="utf-8")


def _recipe(name: str) -> str:
    """The body of a justfile recipe: the indented lines under its header."""
    match = re.search(rf"^{name}:.*\n((?:[ \t]+.*\n)+)", JUSTFILE, re.MULTILINE)
    assert match, f"no recipe `{name}` in the justfile"
    return match.group(1)


def test_only_postgres_and_redis_start_by_default() -> None:
    default = {name for name, svc in SERVICES.items() if not svc.get("profiles")}
    assert default == {"postgres", "redis"}
    assert SERVICES["render"]["profiles"] == ["render"]
    assert SERVICES["render"]["restart"] == "no"


def test_every_service_is_capped_without_swap() -> None:
    caps = {
        name: (svc.get("mem_limit"), svc.get("memswap_limit")) for name, svc in SERVICES.items()
    }
    assert caps == {
        "postgres": ("1024m", "1024m"),
        "redis": ("96m", "96m"),
        "render": ("1536m", "1536m"),
    }


def test_local_coverage_uses_sysmon_like_ci() -> None:
    assert "COVERAGE_CORE=sysmon" in _recipe("ci-test")


def test_down_stops_everything_and_keeps_the_data() -> None:
    body = _recipe("down")
    assert body.split() == ["docker", "compose", "--profile", "render", "stop"]


def test_reset_runs_the_confirming_script() -> None:
    assert "dev/local-reset.py" in _recipe("reset")


def test_only_langfuse_reset_drops_volumes_from_the_justfile() -> None:
    recipes = re.findall(r"^([a-z][\w-]*)[^:=\n]*:(?!=).*\n((?:[ \t]+.*\n)+)", JUSTFILE, re.M)
    dropping = [name for name, body in recipes if re.search(r"down .*(-v\b|--volumes)", body)]
    assert dropping == ["langfuse-reset"]


def test_render_starts_only_from_its_own_recipe() -> None:
    # Naming a service would start it too, whatever its profile.
    assert _recipe("up").split() == ["docker", "compose", "up", "-d", "--wait"]
    assert re.search(r"^dev: up migrate seed$", JUSTFILE, re.MULTILINE)
    render_up = _recipe("render-up").split()
    assert "--profile render up" in " ".join(render_up)
    assert render_up[-1] == "render"
