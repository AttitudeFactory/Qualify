"""Delete the old CodeQL databases from the repository's Actions cache.

CodeQL's default setup saves one overlay base database per language on every push to main
(~425 MB Python, ~70 MB JavaScript). They crowd the 10 GB limit and GitHub evicts useful
entries. Used by `.github/workflows/cache-prune.yml`. Dry run unless `--delete`:

    python3 .github/scripts/prune_codeql_cache.py            # needs `gh` logged in
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any

PREFIX = "codeql-overlay-base-database-"
REF = "refs/heads/main"
#: Per language: the newest one serves the PRs, the other covers a PR that is reading it.
KEEP = 2
# <prefix><format>-<hash>-<language>-<CodeQL version>-<commit>-<run>-<attempt>
KEY = re.compile(re.escape(PREFIX) + r"\d+-[0-9a-f]+-(?P<language>[a-z][a-z-]*)-\d+\.\d+")

Gh = Callable[..., "subprocess.CompletedProcess[str]"]


def gh(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", "api", *args], capture_output=True, text=True, check=False)


def list_entries(repo: str, run: Gh = gh) -> list[dict[str, Any]]:
    """Every cache entry GitHub returns for the prefix and the ref, all pages."""
    query = f"key={PREFIX}&ref={REF}&per_page=100"
    result = run("--paginate", "--slurp", f"repos/{repo}/actions/caches?{query}")
    if result.returncode != 0:
        raise RuntimeError(f"could not list the caches: {result.stderr.strip()}")
    return [entry for page in json.loads(result.stdout) for entry in page["actions_caches"]]


def stale(entries: list[dict[str, Any]], keep: int = KEEP) -> list[dict[str, Any]]:
    """All but the `keep` newest of each language. Whatever does not match is never returned."""
    by_language: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        match = KEY.match(entry["key"])
        if entry["ref"] == REF and match:
            by_language.setdefault(match["language"], []).append(entry)
    old: list[dict[str, Any]] = []
    for group in by_language.values():
        group.sort(key=lambda entry: (entry["created_at"], entry["id"]), reverse=True)
        old += group[keep:]
    return old


def main(argv: list[str] | None = None, run: Gh = gh) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default="AttitudeFactory/Qualify")
    parser.add_argument("--delete", action="store_true", help="really delete (default: dry run)")
    args = parser.parse_args(argv)

    entries = list_entries(args.repo, run)
    old = stale(entries)
    freed = failed = 0
    for entry in old:
        size = int(entry["size_in_bytes"])
        label = f"{entry['id']} {entry['key']} ({size / 1e6:.0f} MB, {entry['created_at']})"
        if not args.delete:
            print(f"would delete {label}")
            freed += size
            continue
        # By id: the key never goes into a URL.
        path = f"repos/{args.repo}/actions/caches/{int(entry['id'])}"
        result = run("--method", "DELETE", path)
        if result.returncode == 0:
            print(f"deleted {label}")
            freed += size
        elif "HTTP 404" in result.stderr:
            print(f"already gone {label}")
        else:
            print(f"::warning::could not delete {label}: {result.stderr.strip()}")
            failed += 1
    verb = "freed" if args.delete else "would free"
    print(f"{len(entries)} CodeQL databases on {REF}, {len(old)} old; {verb} {freed} bytes")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
