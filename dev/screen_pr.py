#!/usr/bin/env python3
"""PRs that change a screen: was it seen on a phone, and where did the bug come from (m-25456134).

  check <pr> [--repo owner/name]
      `just merge` runs it. A PR that changes a screen says so in its body, under «## Pantalla».
      Exit 0: nothing to add; 1: lines missing or invalid; 2: it could not be checked.
  report [--repo owner/name] [--days 7]
      JSON aggregates of the last window and the one before it (for the weekly job).

Standard library only and no repo imports: the weekly job runs a copy of this file with
`python3 -I` from a temp dir, so it also keeps to what Python 3.9 runs. `check` is REST only, as
the rest of `just merge`; `report` uses GraphQL, which brings a page of PRs with their files in
one call.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

UTC = timezone(timedelta())  # `datetime.UTC` needs 3.11
SCREEN_ROOTS = ("Qualify", "assets")
FOLLOW_UP_DAYS = 7  # a new screen «needed a fix» when one names it within these days
SEARCH_LIMIT = 1000  # GitHub gives no more results than this to one search
NO_DATA = "sin dato"

SEEN = "Vista a 360 px"
AUTHOR = "Escrito por"
ORIGIN = "Origen"
FOUND = "Lo encontró"
CAUGHT = "Lo habría atrapado"
# The lines of the section, as the author pastes them.
TEMPLATE = {
    SEEN: "sí — <estados vistos>",
    AUTHOR: "<agente o persona>",
    ORIGIN: "<#PR que metió el error, m-<id>, o «no se sabe»>",
    FOUND: "<cliente | fundador | equipo | agente | prueba automática>",
    CAUGHT: "<probar la pantalla | dibujarla antes | prueba automática | nada de eso>",
}
FIX_ONLY = (ORIGIN, FOUND, CAUGHT)
SEEN_OPTIONS = ("sí", "no aplica", "no")  # "no aplica" before "no": the first match wins
FOUND_OPTIONS = ("cliente", "fundador", "equipo", "agente", "prueba automática")
CAUGHT_OPTIONS = ("probar la pantalla", "dibujarla antes", "prueba automática", "nada de eso")

# The template's own `<...>`: a `<select>` or a `<https://...>` someone wrote is not one.
PLACEHOLDERS = tuple(value[value.index("<") : value.rindex(">") + 1] for value in TEMPLATE.values())
# Fenced code and HTML comments, whichever starts first, so a quoted template never counts.
HIDDEN = re.compile(
    r"^[ \t]*(?P<fence>`{3,}(?=[^`\n]*$)|~{3,}).*?(?:^[ \t]*(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|^[ \t]*<!--.*?(?:-->|\Z)"
    r"|<!--.*?-->",
    re.M | re.S,
)

QUERY = """
query($q: String!, $cursor: String) {
  search(query: $q, type: ISSUE, first: 50, after: $cursor) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on PullRequest {
        number title body mergedAt
        files(first: 100) { pageInfo { hasNextPage } nodes { path } }
      }
    }
  }
}
"""


class GhError(Exception):
    """`gh api` answered an error."""


@dataclass(frozen=True)
class PR:
    number: int
    title: str
    body: str
    merged_at: datetime
    screen: bool


def is_screen_file(path: str) -> bool:
    root, *rest = path.split("/")
    if root not in SCREEN_ROOTS or not rest:
        return False
    name = rest[-1]
    return "tests" not in rest[:-1] and not name.startswith("test_") and name != "conftest.py"


def kind(title: str) -> str | None:
    """ "fix", "feat" or None, from the Conventional Commits prefix."""
    prefix = re.match(r"(fix|feat)[(:!]", title)
    return prefix[1] if prefix else None


def fold(text: str) -> str:
    """Without accents, case or repeated spaces."""
    plain = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).casefold().split())


def fields(body: str) -> dict[str, str]:
    """What «## Pantalla» says, by key. A key written twice: the last one counts."""
    keys = {fold(key).replace(" ", ""): key for key in TEMPLATE}
    found: dict[str, str] = {}
    inside = False
    for line in HIDDEN.sub("", body.replace("\r\n", "\n")).split("\n"):
        line = line.replace("**", "")
        heading = re.match(r" {0,3}##\s+(.*)", line)
        if heading:
            inside = fold(heading[1]).rstrip(" :") == "pantalla"
        elif inside:
            label, colon, value = line.partition(":")
            label = re.sub(r"^[ \t*-]*(\[[xX]\])?", "", label)  # bullet and checkbox
            key = keys.get(fold(label).replace(" ", ""))
            if colon and key:
                found[key] = value.strip()
    return found


def _start(value: str) -> str:
    return fold(value).lstrip("«\"' ")


def option(value: str, options: tuple[str, ...]) -> str | None:
    """The option `value` starts with."""
    return next((o for o in options if re.match(rf"{fold(o)}\b", _start(value))), None)


def origin_refs(value: str) -> tuple[list[int], list[str]]:
    """The PR numbers and ticket ids an «Origen» names; none when it says «no se sabe»."""
    text = _start(value)
    if text.startswith("no se sabe"):
        return [], []
    return [int(n) for n in re.findall(r"#(\d+)", text)], re.findall(r"\bm-(\d+)\b", text)


def invalid(key: str, value: str) -> str | None:
    """Why `value` does not answer `key`, or None when it does."""
    if any(placeholder in value for placeholder in PLACEHOLDERS):
        return "todavía tiene un «<...>» sin completar"
    if key == SEEN:
        seen = option(value, SEEN_OPTIONS)
        # A separator and then what was seen, or why not.
        if seen and re.match(r"\s*[—–\-,;:.(].*\w", _start(value)[len(fold(seen)) :]):
            return None
        return "escribe sí, no o no aplica, un guion y qué estados viste (o por qué no)"
    if key == AUTHOR:
        return None if re.search(r"\w", value) else "escribe quién escribió el cambio"
    if key == ORIGIN:
        if _start(value).startswith("no se sabe") or any(origin_refs(value)):
            return None
        return "escribe #<número de PR>, m-<id> o «no se sabe»"
    options = FOUND_OPTIONS if key == FOUND else CAUGHT_OPTIONS
    return None if option(value, options) else f"empieza con una de estas: {' | '.join(options)}"


def required(is_fix: bool) -> list[str]:
    return [key for key in TEMPLATE if is_fix or key not in FIX_ONLY]


def problems(body: str, is_fix: bool) -> list[str]:
    written = fields(body)
    wrong = []
    for key in required(is_fix):
        if key not in written:
            wrong.append(f"falta «{key}»")
        elif why := invalid(key, written[key]):
            wrong.append(f"no válida «{key}»: {why}")
    return wrong


def block(is_fix: bool) -> str:
    return "\n".join(["## Pantalla", *(f"- {key}: {TEMPLATE[key]}" for key in required(is_fix))])


def answers(body: str) -> dict[str, str]:
    """Only the lines that are valid."""
    return {key: value for key, value in fields(body).items() if not invalid(key, value)}


# --- GitHub ---------------------------------------------------------------------------


def gh(*args: str) -> str:
    done = subprocess.run(
        ["gh", "api", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if done.returncode:
        raise GhError((done.stderr or done.stdout).strip())
    return done.stdout


def pr_files(repo: str, number: int) -> list[str]:
    """Every path the PR touches, a rename's old one too (REST paginates up to 3000 files)."""
    return gh(
        f"repos/{repo}/pulls/{number}/files?per_page=100",
        "--paginate",
        "--jq",
        ".[] | .filename, (.previous_filename // empty)",
    ).splitlines()


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _search_page(repo: str, terms: str, cursor: str | None) -> dict:
    args = ["graphql", "-f", f"query={QUERY}", "-f", f"q=repo:{repo} is:pr is:merged {terms}"]
    if cursor:
        args += ["-f", f"cursor={cursor}"]
    return json.loads(gh(*args))["data"]["search"]


def _to_pr(repo: str, node: dict) -> PR:
    files = node["files"]
    screen = bool(files) and any(is_screen_file(f["path"]) for f in files["nodes"])
    if not screen and (not files or files["pageInfo"]["hasNextPage"]):
        screen = any(map(is_screen_file, pr_files(repo, node["number"])))
    merged_at = _moment(node["mergedAt"])
    return PR(node["number"], node["title"], node["body"] or "", merged_at, screen)


def search(repo: str, terms: str, page: dict | None = None) -> list[PR]:
    """Every merged PR that matches, up to SEARCH_LIMIT."""
    page = page or _search_page(repo, terms, None)
    nodes = list(page["nodes"])
    while page["pageInfo"]["hasNextPage"]:
        page = _search_page(repo, terms, page["pageInfo"]["endCursor"])
        nodes += page["nodes"]
    return [_to_pr(repo, node) for node in nodes]


def merged_between(repo: str, start: datetime, end: datetime) -> list[PR]:
    """The PRs merged from `start` to `end`, both included; a range too big is split in two."""
    terms = f"merged:{_iso(start)}..{_iso(end)}"
    page = _search_page(repo, terms, None)
    seconds = int((end - start).total_seconds())
    if page["issueCount"] > SEARCH_LIMIT and seconds > 1:
        middle = start + timedelta(seconds=seconds // 2)
        after = middle + timedelta(seconds=1)
        return merged_between(repo, start, middle) + merged_between(repo, after, end)
    return search(repo, terms, page)


def pr_body(repo: str, number: int) -> str | None:
    """The body of one PR; None when the number is not a PR."""
    try:
        return json.loads(gh(f"repos/{repo}/pulls/{number}"))["body"] or ""
    except GhError as error:
        if "HTTP 404" in str(error):
            return None
        raise


# --- check ----------------------------------------------------------------------------


def check(number: int, repo: str) -> int:
    pr = json.loads(gh(f"repos/{repo}/pulls/{number}"))
    if not any(map(is_screen_file, pr_files(repo, number))):
        return 0
    is_fix = kind(pr["title"]) == "fix"
    wrong = problems(pr["body"] or "", is_fix)
    if not wrong:
        print(f"screen_pr: #{number} OK — la sección «## Pantalla» está completa.")
        return 0
    print(
        f"screen_pr: #{number} cambia una pantalla y su sección «## Pantalla» no está completa:",
        *(f"  {line}" for line in wrong),
        "Pega este bloque en la descripción del PR y complétalo"
        " (si ya hay una sección «## Pantalla», reemplázala):",
        "",
        block(is_fix),
        sep="\n",
        file=sys.stderr,
    )
    return 1


# --- report ---------------------------------------------------------------------------


def _pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _tickets(title: str) -> set[str]:
    return set(re.findall(r"\bm-(\d+)\b", title))


def origin_author(repo: str, known: list[PR]) -> Callable[[PR], str]:
    """Who wrote the PR a fix names in «Origen», as that PR's «Escrito por» says."""
    by_number = {pr.number: pr for pr in known}

    def of_ticket(ticket: str, fix: PR) -> str | None:
        def before(prs: list[PR]) -> list[PR]:
            return [p for p in prs if p.merged_at < fix.merged_at and ticket in _tickets(p.title)]

        found = before(known)
        if all(kind(p.title) == "fix" for p in found):  # what broke may be older than the window
            found += before(search(repo, f'"m-{ticket}" in:title'))
        if not found:
            return None
        # A ticket has several PRs: the latest that was not itself a fix.
        return max(found, key=lambda p: (kind(p.title) != "fix", p.merged_at)).body

    def author_of(fix: PR) -> str:
        numbers, tickets = origin_refs(answers(fix.body).get(ORIGIN, ""))
        body = None
        if numbers:
            number = numbers[0]
            body = by_number[number].body if number in by_number else pr_body(repo, number)
        elif tickets:
            body = of_ticket(tickets[0], fix)
        author = answers(body or "").get(AUTHOR, "")
        return " ".join(author.split()).rstrip(".").lower() or NO_DATA

    return author_of


def window_stats(
    prs: list[PR], start: datetime, end: datetime, author_of: Callable[[PR], str]
) -> dict:
    """The screen PRs merged in [start, end)."""
    screen = [pr for pr in prs if pr.screen and start <= pr.merged_at < end]
    said = {pr.number: answers(pr.body) for pr in screen}
    fixes = [pr for pr in screen if kind(pr.title) == "fix"]
    complete = sum(not problems(pr.body, kind(pr.title) == "fix") for pr in screen)
    known_origin = sum(any(origin_refs(said[pr.number].get(ORIGIN, ""))) for pr in fixes)

    def counts(of: list[PR], key: str, options: tuple[str, ...]) -> dict[str, int]:
        tally = Counter(option(said[pr.number].get(key, ""), options) or NO_DATA for pr in of)
        return {name: tally[name] for name in (*options, NO_DATA)}

    return {
        "merged_from": _iso(start),
        "merged_before": _iso(end),
        "screen_prs": len(screen),
        "complete_section": {"count": complete, "pct": _pct(complete, len(screen))},
        "seen_360px": counts(screen, SEEN, SEEN_OPTIONS),
        "fix_prs": {
            "count": len(fixes),
            "pct_of_screen_prs": _pct(len(fixes), len(screen)),
            "with_known_origin_pct": _pct(known_origin, len(fixes)),
        },
        "found_by": counts(fixes, FOUND, FOUND_OPTIONS),
        "would_have_caught": counts(fixes, CAUGHT, CAUGHT_OPTIONS),
        "origin_pr_written_by": dict(Counter(author_of(pr) for pr in fixes).most_common()),
    }


def feature_follow_up(prs: list[PR], start: datetime, end: datetime) -> dict:
    """Screen features merged in [start, end) that a later fix names within FOLLOW_UP_DAYS."""
    features = [
        p for p in prs if p.screen and kind(p.title) == "feat" and start <= p.merged_at < end
    ]
    fixes = [
        (pr, origin_refs(answers(pr.body).get(ORIGIN, ""))) for pr in prs if kind(pr.title) == "fix"
    ]
    horizon = timedelta(days=FOLLOW_UP_DAYS)
    fixed = sum(
        any(
            feature.merged_at < fix.merged_at <= feature.merged_at + horizon
            and (feature.number in numbers or _tickets(feature.title) & set(tickets))
            for fix, (numbers, tickets) in fixes
        )
        for feature in features
    )
    # With no screen fix naming an origin there is nothing to go by: no data, not 0 %.
    named = sum(
        fix.screen and start < fix.merged_at <= end + horizon and any(refs) for fix, refs in fixes
    )
    return {
        "merged_from": _iso(start),
        "merged_before": _iso(end),
        "fixed": fixed,
        "of": len(features),
        "fixes_naming_origin": named,
        "pct": _pct(fixed, len(features)) if named else None,
    }


def report(repo: str, days: int, now: datetime) -> dict:
    span, follow_up = timedelta(days=days), timedelta(days=FOLLOW_UP_DAYS)
    # The previous window of features starts this far back: each one has had its days to break.
    found = merged_between(repo, now - 2 * span - follow_up, now)
    prs = list({pr.number: pr for pr in found}.values())
    author_of = origin_author(repo, prs)
    result: dict = {"repo": repo, "days": days}
    for name, end in (("current", now), ("previous", now - span)):
        stats = window_stats(prs, end - span, end, author_of)
        stats["features_fixed_within_7_days"] = feature_follow_up(
            prs, end - follow_up - span, end - follow_up
        )
        result[name] = stats
    return result


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # accents and « » on a Windows console too
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check")
    one.add_argument("pr", type=int)
    weekly = commands.add_parser("report")
    weekly.add_argument("--days", type=int, default=7)
    for command in (one, weekly):
        command.add_argument("--repo", help="owner/name; default: the current checkout's")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            return check(args.pr, args.repo or "{owner}/{repo}")  # gh fills the placeholders
        repo = args.repo or gh("repos/{owner}/{repo}", "--jq", ".full_name").strip()
        result = report(repo, args.days, datetime.now(UTC))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as error:  # 1 means «incomplete»: nothing that broke may end as that
        print(f"screen_pr: no se pudo comprobar con gh: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
