"""Post the outcome of the twice-daily browser tests to the Lark group Qualify-devs.

Used by the `e2e-notify` job of `.github/workflows/e2e-daily.yml`. It reads the JUnit XML of
each part of the run, compares it with the results of the previous run on `main` (artifact
`e2e-daily-results`), posts one card and writes the results for the next run. The suite has
known and flaky failures, so what turns the job red is a NEW failure, a part that did not
finish or a part with more than half of its tests failed, not a failure by itself.

Pure stdlib. An unreachable or rejecting Lark is a warning. `DRY_RUN=1` prints the card and
posts nothing.
"""

from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from deploy_notify import _env, _fmt_duration, _github, _parse_ts, payload, post

PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"
#: What a run saves: `{"tests": {key: outcome}, "complete": bool}`.
Results = dict[str, Any]
WORKFLOW_FILE = "e2e-daily.yml"
ARTIFACT = "e2e-daily-results"
RESULTS_FILE = "results.json"
MAX_BYTES = 20_000_000
MAX_NAME = 120
NEW_SHOWN = 10
FIXED_SHOWN = 5
#: A part with more than this share of its run tests failed is not a result: an app that never
#: booted, or died half way, still ends with pytest's exit code 1. Saved as it is, it would be
#: the baseline and hide the next real failure of each of those tests.
#: Not covered: an app that dies after the middle of a part. That run is red, but its late
#: failures are saved, so a regression in those same tests stays hidden for one run. Accepted.
#: For scale: at most 9% of a part failed in run 53230349404 (2027-01-02).
MAX_FAILED_SHARE = 0.5


class PreviousUnavailable(Exception):
    """GitHub did not answer: there may be a previous run, but it cannot be read."""


# ----------------------------------------------------------------------------- parse
def parse_junit(text: str) -> dict[str, str] | None:
    """`{"classname::name": outcome}` of one JUnit XML; `None` if it cannot be trusted.

    A test can appear more than once (a rerun, or an error at teardown after it passed):
    any failure or error wins, then a skip. A failed attempt that a rerun saved leaves no
    failure in the XML."""
    if len(text) > MAX_BYTES or "<!DOCTYPE" in text:
        return None
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
        return None
    rank = {PASSED: 0, SKIPPED: 1, FAILED: 2}
    tests: dict[str, str] = {}
    for case in root.iter("testcase"):
        classname, name = case.get("classname") or "", case.get("name") or ""
        if case.find("failure") is not None or case.find("error") is not None:
            outcome = FAILED
        elif case.find("skipped") is not None:
            outcome = SKIPPED
        else:
            outcome = PASSED
        key = f"{classname}::{name}"
        if key not in tests or rank[outcome] > rank[tests[key]]:
            tests[key] = outcome
    return tests or None


def read_parts(
    folder: Path, parts: list[str]
) -> tuple[dict[str, str], list[str], dict[str, tuple[int, int]]]:
    """The tests of every part under `folder/<part>/`; the parts that did not finish (no exit
    code of 0 or 1, pytest's run to its end, or no readable XML); and the finished parts with
    more than `MAX_FAILED_SHARE` failed, as `(failed, run)`. The tests of a part over that
    share are left out, finished or not."""
    tests: dict[str, str] = {}
    unfinished: list[str] = []
    mass: dict[str, tuple[int, int]] = {}
    for part in parts:
        try:
            code = (folder / part / "exit-code").read_text(encoding="utf-8").strip()
            found = parse_junit((folder / part / "junit.xml").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            code, found = "", None
        ran = [outcome for outcome in (found or {}).values() if outcome != SKIPPED]
        broken = ran.count(FAILED) > MAX_FAILED_SHARE * len(ran)
        # What an interrupted part did report still counts.
        if not broken:
            tests.update(found or {})
        if code not in ("0", "1") or found is None:
            unfinished.append(part)
        elif broken:
            mass[part] = (ran.count(FAILED), len(ran))
    return tests, unfinished, mass


# ----------------------------------------------------------------------------- compare
def compare(
    current: dict[str, str], previous: Results | None, whole: bool
) -> dict[str, list[str] | int]:
    """The sets of the card. With no previous run, every failure is `still` (the baseline), as
    is a test an incomplete baseline never saw. `whole`: every part of this run finished."""
    before = previous["tests"] if previous else {}
    complete = previous is not None and previous["complete"]
    failing = sorted(k for k, v in current.items() if v == FAILED)
    new = [k for k in failing if before.get(k) != FAILED and (complete or k in before)]
    return {
        "new": new,
        "still": sorted(set(failing) - set(new)),
        "fixed": sorted(k for k, v in current.items() if v == PASSED and before.get(k) == FAILED),
        # A test not seen may be in the part that did not finish.
        "stopped": sorted(
            k
            for k, v in before.items()
            if v == PASSED and (current.get(k) == SKIPPED or (whole and k not in current))
        ),
        "passed": sum(v == PASSED for v in current.values()),
        "skipped": sum(v == SKIPPED for v in current.values()),
    }


def results_to_save(
    current: dict[str, str], previous: Results | None, unfinished: list[str]
) -> Results | None:
    """What the next run compares with; `None` = nothing finished, save nothing. When a part
    did not finish, the tests not seen keep their previous outcome. The baseline is complete
    once any run finished whole."""
    if not current:
        return None
    if not unfinished:
        return {"tests": current, "complete": True}
    before = previous or {"tests": {}, "complete": False}
    return {"tests": {**before["tests"], **current}, "complete": before["complete"]}


# ----------------------------------------------------------------------------- the card
def label(key: str) -> str:
    """«test_x.py · test_name» from a `classname::name`, on one line and capped."""
    classname, _, name = key.partition("::")
    modules = [part for part in classname.split(".") if part.startswith("test_")]
    where = f"{modules[-1]}.py" if modules else classname
    text = " ".join(f"{where} · {name}".split())
    return text if len(text) <= MAX_NAME else text[: MAX_NAME - 1] + "…"


def part_name(part: str) -> str:
    return f"parte {part}" if part.isdigit() else part.replace("-", " ")


def _listing(heading: str, keys: list[str], shown: int) -> dict[str, Any]:
    lines = [heading, *(f"• {label(key)}" for key in keys[:shown])]
    if len(keys) > shown:
        lines.append(f"y {len(keys) - shown} más")
    return {"tag": "div", "text": {"tag": "plain_text", "content": "\n".join(lines)}}


def headline(new: int, unfinished: bool, mass: int, comparable: bool) -> tuple[str, str]:
    """(title, header colour). `mass`: how many parts had more than half of their tests fail."""
    if new:
        what = "1 fallo nuevo" if new == 1 else f"{new} fallos nuevos"
        if unfinished or mass:
            what += " y corrida incompleta"
        return f"Pruebas de navegador: {what}", "red"
    if mass:
        where = "una parte" if mass == 1 else f"{mass} partes"
        return f"Pruebas de navegador: falló más de la mitad de {where}", "red"
    if unfinished:
        return "Pruebas de navegador: corrida incompleta", "orange"
    if not comparable:
        return "Pruebas de navegador: no se pudo comparar", "orange"
    return "Pruebas de navegador: sin fallos nuevos", "green"


def build_card(ctx: dict[str, Any]) -> dict[str, Any]:
    """The Lark interactive card. Pure, so it is testable."""
    sets = ctx["sets"]
    comparable, first = ctx["comparable"], ctx["first"]
    mass: dict[str, tuple[int, int]] = ctx["mass"]
    title, colour = headline(len(sets["new"]), bool(ctx["unfinished"]), len(mass), comparable)
    sha: str = ctx["sha"]
    # With no test at all there is no baseline to speak of.
    ran = bool(sets["passed"] or sets["still"] or sets["new"] or sets["skipped"])
    if not comparable or (first and not ran):
        failing = [("Fallaron", len(sets["still"]))]
    elif first:
        failing = [("Fallan (base)", len(sets["still"]))]
    else:
        failing = [
            ("Fallos nuevos", len(sets["new"])),
            ("Siguen fallando", len(sets["still"])),
            ("Se arreglaron", len(sets["fixed"])),
        ]
    fields = [
        ("Pasaron", sets["passed"]),
        *failing,
        ("Omitidas", sets["skipped"]),
        *([("Dejaron de correr", len(sets["stopped"]))] if sets["stopped"] else []),
        ("Duración", _fmt_duration(ctx["duration"])),
        ("Commit", f"[`{sha[:7]}`]({ctx['repo_url']}/commit/{sha})"),
    ]
    elements: list[dict[str, Any]] = [
        {
            "tag": "div",
            "fields": [
                {"is_short": True, "text": {"tag": "lark_md", "content": f"**{k}**\n{v}"}}
                for k, v in fields
            ],
        }
    ]
    notes: list[str] = []
    if not comparable:
        notes.append("No se pudo leer la corrida anterior.")
    elif first and ran:
        notes.append(
            "Primera corrida, incompleta: la base se completa en la próxima."
            if ctx["unfinished"] or mass
            else "Primera corrida: los fallos quedan como base para comparar."
        )
    if ctx["unfinished"]:
        names = ", ".join(part_name(p) for p in ctx["unfinished"])
        notes.append(f"No terminaron: {names}.")
    if mass:
        names = ", ".join(f"{part_name(p)} ({bad} de {run})" for p, (bad, run) in mass.items())
        notes.append(f"Falló más de la mitad: {names}.")
    if notes:
        text = "\n".join(notes)
        elements.append({"tag": "div", "text": {"tag": "plain_text", "content": text}})
    if sets["new"]:
        elements.append(_listing("Fallos nuevos:", sets["new"], NEW_SHOWN))
    if sets["fixed"]:
        elements.append(_listing("Se arreglaron:", sets["fixed"], FIXED_SHOWN))
    elements += [
        {
            "tag": "note",
            "elements": [
                {
                    # "Deploy": the custom bot may only accept messages with that keyword.
                    "tag": "plain_text",
                    "content": f"Mismo bot que los avisos de Deploy · run {ctx['run_id']}",
                }
            ],
        },
        {
            "tag": "action",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "Ver corrida"},
                    "url": ctx["run_url"],
                    "type": "default" if colour == "green" else "primary",
                }
            ],
        },
    ]
    return {
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": colour},
        "elements": elements,
    }


# ----------------------------------------------------------------------------- previous run
def _download(url: str) -> bytes:
    req = urllib.request.Request(url)
    # Not forwarded on the redirect: the storage behind it refuses a second credential.
    req.add_unredirected_header("Authorization", f"Bearer {_env('GITHUB_TOKEN')}")
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - GitHub's API
        return resp.read(MAX_BYTES + 1)


def read_results(archive: bytes) -> Results | None:
    """One `e2e-daily-results` zip; `None` if it is not readable."""
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            if zipped.getinfo(RESULTS_FILE).file_size > MAX_BYTES:
                return None
            saved = json.loads(zipped.read(RESULTS_FILE))
        tests = {str(k): v for k, v in saved["tests"].items() if v in (PASSED, FAILED, SKIPPED)}
        return {"tests": tests, "complete": saved.get("complete") is True}
    except (zipfile.BadZipFile, KeyError, TypeError, AttributeError, ValueError):
        return None


def previous_results(repo: str, run_id: str) -> Results | None:
    """What was saved by the latest earlier run on `main` that saved any; `None` if none
    did. Raises `PreviousUnavailable` when GitHub cannot be read."""
    listed = _github(
        f"/repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs"
        "?branch=main&status=completed&per_page=30"
    )
    if listed is None:
        raise PreviousUnavailable
    for run in listed.get("workflow_runs") or []:
        if str(run.get("id")) == run_id:
            continue
        found = _github(f"/repos/{repo}/actions/runs/{run['id']}/artifacts?name={ARTIFACT}")
        if found is None:
            raise PreviousUnavailable
        for artifact in found.get("artifacts") or []:
            if artifact.get("expired"):
                continue
            try:
                saved = read_results(_download(artifact["archive_download_url"]))
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise PreviousUnavailable from exc
            if saved is not None:
                return saved
    return None


# ----------------------------------------------------------------------------- main
def _duration(repo: str, run_id: str) -> float | None:
    run = _github(f"/repos/{repo}/actions/runs/{run_id}")
    started = _parse_ts((run or {}).get("run_started_at"))
    return (datetime.now(UTC) - started).total_seconds() if started else None


def _send(card: dict[str, Any]) -> None:
    if _env("DRY_RUN"):
        print(json.dumps(card, ensure_ascii=False, indent=2))
        return
    webhook = _env("DEVOPS_WEBHOOK_URL")
    if not webhook:
        print("::warning::DEVOPS_WEBHOOK_URL is empty; no card was posted.")
        return
    try:
        post(webhook, payload(card, _env("DEVOPS_WEBHOOK_SECRET")), noun="browser tests")
    except Exception as exc:
        # Only the type: the message of an exception can carry the webhook URL.
        print(f"::warning::Could not post to Lark ({type(exc).__name__}).")


def main() -> int:
    repo, run_id = _env("GITHUB_REPOSITORY"), _env("GITHUB_RUN_ID")
    server = _env("GITHUB_SERVER_URL", "https://github.com")
    parts = _env("E2E_PARTS").split()
    if not parts:
        print("::error::E2E_PARTS is empty.")
        return 2
    current, unfinished, mass = read_parts(Path(_env("E2E_JUNIT_DIR", "junit")), parts)
    # Neither kind gave its results, so neither replaces what was saved before.
    missing = [*unfinished, *mass]
    previous: Results | None = None
    comparable = True
    try:
        previous = previous_results(repo, run_id)
    except PreviousUnavailable:
        comparable = False
        print("::warning::The previous results could not be read; nothing is saved.")
    first = comparable and previous is None
    sets = compare(current, previous, not missing)
    # Saved before posting: nothing that happens with Lark loses the baseline.
    saved = results_to_save(current, previous, missing) if comparable else None
    if saved is not None:
        out = Path(_env("E2E_RESULTS_DIR", ".")) / RESULTS_FILE
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    _send(
        build_card(
            {
                "sets": sets,
                "comparable": comparable,
                "first": first,
                "unfinished": unfinished,
                "mass": mass,
                "duration": _duration(repo, run_id),
                "sha": _env("GITHUB_SHA"),
                "run_id": run_id,
                "repo_url": f"{server}/{repo}",
                "run_url": f"{server}/{repo}/actions/runs/{run_id}",
            }
        )
    )
    return 1 if sets["new"] or missing else 0


if __name__ == "__main__":
    sys.exit(main())
