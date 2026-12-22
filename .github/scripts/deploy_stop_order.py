"""Prove, with real Compose, that a deploy stops the slow workers before the web app.

`docker compose up -d` recreates every container (old one stopped) before it starts any, in
dependency order. The workers with a long `stop_grace_period` must therefore be dependencies
of the web app, or the app is down until the slowest has stopped (m-25382874).

Builds a stand-in of deploy/docker-compose.prod.yml — the same services, `depends_on` and
grace periods, every container a small shell that logs its SIGTERM — then deploys it twice
and reads the order of the stops. No secrets, no network, no vendor.

    python3 .github/scripts/deploy_stop_order.py --image qualify-web:ci     # needs `sh`
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

COMPOSE_FILE = Path(__file__).resolve().parents[2] / "deploy" / "docker-compose.prod.yml"
PROJECT = "stop-order"
#: What a client notices when it stops; `render` is called by the app while it serves, and
#: the last four answer clients or publish what they scheduled.
WEB = (
    "api",
    "reflex",
    "caddy",
    "render",
    "webhook-worker",
    "whatsapp-worker",
    "conversations-worker",
    "calendar-worker",
)
#: Above this a service must be stopped before the web app.
SLOW_SECONDS = 30
#: How long a slow worker takes to stop here: enough to tell an order from a coincidence.
HOLD_SECONDS = 5

_UNITS = {"h": 3600, "m": 60, "s": 1}

STAND_IN = (
    'trap \'echo "$$SVC stopping" >>/log/order; sleep $$HOLD;'
    ' echo "$$SVC stopped" >>/log/order; exit 0\' TERM;'
    " while :; do sleep 1 & wait $$!; done"
)


def seconds(duration: str | None) -> int:
    """A Compose duration (`150s`, `4m`, `1m30s`); Docker's default, 10 s, when absent."""
    if duration is None:
        return 10
    if not re.fullmatch(r"(\d+[hms])+", duration):
        raise ValueError(f"unsupported stop_grace_period: {duration!r}")
    return sum(int(n) * _UNITS[unit] for n, unit in re.findall(r"(\d+)([hms])", duration))


def slow_services(services: Mapping[str, Any]) -> list[str]:
    return sorted(
        name
        for name, service in services.items()
        if seconds(service.get("stop_grace_period")) > SLOW_SECONDS
    )


def stand_in(services: Mapping[str, Any], *, image: str, log_dir: str) -> dict[str, Any]:
    """The stack's shape without its content: what a default `up` runs, plus `render`."""
    slow = slow_services(services)
    kept = {n: s for n, s in services.items() if not s.get("profiles") or n == "render"}
    fake: dict[str, Any] = {}
    for name, service in kept.items():
        fake[name] = {
            "image": image,
            "entrypoint": ["sh", "-c", STAND_IN],
            "environment": {"SVC": name, "HOLD": str(HOLD_SECONDS if name in slow else 0)},
            "volumes": [f"{log_dir}:/log"],
            "healthcheck": {"test": ["CMD", "true"], "interval": "1s"},
            "depends_on": service.get("depends_on") or {},
        }
        if "stop_grace_period" in service:
            fake[name]["stop_grace_period"] = service["stop_grace_period"]
        if name not in ("postgres", "redis"):  # a release changes neither of them
            fake[name]["environment"]["RELEASE"] = "${RELEASE}"
    return {"name": PROJECT, "services": fake}


def misplaced(order: Sequence[str], slow: Sequence[str]) -> list[str]:
    """What is wrong in the log of a deploy; empty when every slow worker had stopped
    before anything of the web app was told to."""
    missing = [f"{name} stopped" for name in slow if f"{name} stopped" not in order]
    missing += [f"{name} stopping" for name in WEB if f"{name} stopping" not in order]
    if missing:
        return [f"never logged: {line}" for line in missing]
    return [
        f"{web} was stopped before {name} had finished"
        for name in slow
        for web in WEB
        if order.index(f"{web} stopping") < order.index(f"{name} stopped")
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--image", required=True, help="any local image with `sh`")
    args = parser.parse_args()

    import yaml  # noqa: PLC0415 — in the runner's system Python; the helpers do not need it

    services = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))["services"]
    slow = slow_services(services)
    with tempfile.TemporaryDirectory() as tmp:
        log_dir = Path(tmp) / "log"
        log_dir.mkdir()
        compose = Path(tmp) / "compose.json"  # JSON is YAML
        compose.write_text(
            json.dumps(stand_in(services, image=args.image, log_dir=str(log_dir))),
            encoding="utf-8",
        )

        def dc(release: str, *command: str) -> None:
            subprocess.run(
                ["docker", "compose", "-f", str(compose), *command],
                check=True,
                env={**os.environ, "RELEASE": release},
            )

        try:
            dc("one", "up", "-d", "--pull", "never")
            dc("two", "up", "-d", "--pull", "never")  # the deploy: same flags that matter
            order = (log_dir / "order").read_text(encoding="utf-8").splitlines()
        finally:
            dc("two", "down", "--timeout", "0")

    print("\n".join(["Order of the stops:", *(f"  {line}" for line in order)]))
    problems = misplaced(order, slow)
    for problem in problems:
        print(f"::error::{problem}")
    if not problems:
        print(f"The web app stopped last, after {', '.join(slow)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
