---
name: qualify-dev-env
description: Qualify's local development environment — every `just` recipe (dev stack, migrations, tests, workers that publish or send for real, evals, Langfuse, render), and the known traps of the shared uv venv (macOS hidden .pth files, sync alternation, missing jiwer, PYTHONPATH bypass, editing an applied migration). Use when setting up, running tests, when imports fail after a sync, or before running any worker or tick locally.
---

# Qualify — local environment and its traps

Run `just --list` for the live recipe list; the notes below are what the list does not say.

**Workers that act for real** (`calendar-tick`, `whatsapp-tick`, `conversations-tick` and their `*-worker` loops) publish or send through the real Meta/WhatsApp APIs. Locally always pass `--tenant <uuid>`, never `--all-tenants`: the dev database holds dozens of test tenants.
Even a scoped `calendar-tick --tenant <uuid>` READS Graph since m-25019220 (it fills missing Instagram permalinks of published attempts, up to 50 reads/hour per connection): with real credentials in the local database those are real Meta calls on the account's budget.

**Safe mode** (m-25398451): `QUALIFY_LOCAL_ENV_FILE=dev/safe.env uv run --no-sync reflex run` starts the app so it cannot publish, send or spend. Reflex then loads that versioned file instead of `.env` (no key of `.env` reaches the process), with override, so its lines also beat the shell; the database stays whatever the shell says (localhost by default). Stored connection tokens do not decrypt. It covers the Reflex app only: **the variable does nothing for `just *-tick` / `*-worker` or any other CLI, which load the whole `.env` and act for real**. What the app writes stays in the database: a post scheduled or a message queued in safe mode goes out for real if a normal worker later runs on it, so try those flows on a separate database (`QUALIFY_*_DSN`). Set it in the shell, not inside `.env`. A new credential variable goes into `dev/safe.env` (`test_safe_env.py`).

**Which one to start** (m-25398464):

- `just up`: only Postgres and Redis, for tests and CLIs. It also applies compose changes to the containers.
- `just app`: the local app to click through. Safe mode (below), one per machine, Ctrl+C or closing the terminal leaves no app process; containers stay up (`just down` stops them). Log in with the user you already created in that folder, or create one at `/registro`. The backend listens on 127.0.0.1 only. A second one is refused: `just app --otra` opens it on free ports, never from the same folder.
- `just app-render`: the same plus the render service, only when the change renders images or video.

In the main checkout `just app` never migrates or seeds (`qualify` is not only the app's): if it says the database is not ready, run `just migrate`. From a worktree it uses this folder's `.venv` or else the main checkout's, the main checkout's compose project, and the worktree's own database (below), which it creates or upgrades before opening. Run `just down` in the main checkout.

**One database per worktree** (m-25398473, `dev/worktree_db.py`). The main checkout stays on `qualify`; a worktree uses `qualify_wt_<folder>_<hash>`, so branches with different migrations do not break each other.

- `just app`, `just app-render`, `just migrate`, `just seed` and `just worktree-db` create or upgrade it, with the worktree's migrations. A new one is a copy of `qualify_template`, built from the local `origin/main` ref (nothing is fetched); a branch that lacks, or has a different version of, any of `main`'s migration files is built from scratch.
- `just worktree-db --recrear` drops and rebuilds it (its data is lost). Needed after editing a migration already applied to it, and when a branch switch or a rebase in the same folder leaves it with migration files the branch lacks or has changed (compared by content, not only by id).
- `just worktree-db -- <command>` runs a command against it, for example `just worktree-db -- just calendar-tick --tenant <uuid>`.
- `just migrate-down` is refused from a worktree and against these databases: roles belong to the whole server. In the main checkout it is expected to fail at `DROP ROLE` while other databases on the server hold grants (not tried).
- If the shell sets any of the nine DSN variables of `testing/testdb.py`, the shell wins and no worktree database is created or used. A partial set is refused: `migrate`/`migrate-down` need `QUALIFY_MIGRATION_DSN`, `seed` needs `QUALIFY_ADMIN_DSN` and `QUALIFY_APP_DSN`, `just app` and `worktree-db -- <command>` need all nine.
- **Workers run from a worktree still use `qualify`** unless run through `just worktree-db -- …`.

**One Redis database per worktree** (m-25398483). The local Redis has 128: 0 is the main checkout, 1–15 are for tests, 16–127 for worktrees. The number is noted in the worktree database's `COMMENT`.

- Assigned only when something runs (`just app`, `just worktree-db -- <command>`), as `QUALIFY_REDIS_URL`; `migrate` and `seed` work with Redis off. A `QUALIFY_REDIS_URL` set in the shell wins.
- A Redis container created before this change still has 16: the command warns and uses db 0. `just up` in the main checkout, with `main` up to date, recreates it (its data is lost).
- `just worktree-db --recrear` also empties this worktree's number, unless another database notes it (a new one is assigned on the next run) or a client is connected to it (kept).

**Leftover databases:** `just limpiar-bases` only lists them (size, last use, folder, Redis number, why each stays). `--borrar` asks for the typed word, needs a terminal and Redis up, and drops only the `qualify_wt_*` of this clone (the `checkout` in the comment; one without it gets it when its worktree next runs) whose folder is gone from disk and from `git worktree list` and that have no connections; `*_test` databases are never dropped. Server for both: `QUALIFY_LOCAL_REDIS_URL` (default `redis://localhost:6379`, local only).

## Reference (moved from CLAUDE.md on 2026-10-22)

### Commands

A `justfile` is the entry point for everything backend. Prefer it over ad-hoc commands — the recipes encode ordering that is easy to get wrong (e.g. `dev` = `up` → `migrate` → `seed`):

```bash
just dev          # up + migrate + seed — the full local stack from cold
just up           # docker compose up -d --wait (postgres + redis; not render)
just render-up    # start the render service (:3200) when a piece, smoke or e2e needs it
just migrate      # alembic upgrade head, as qualify_owner (in a worktree: its own database)
just worktree-db [--recrear | -- <command>]  # m-25398473: this worktree's own database
just limpiar-bases [--borrar]  # m-25398483: list (or delete) databases of removed worktrees
just migrate-down # alembic downgrade base — must land clean (reversibility is a gate)
just seed         # the two real tenants, via admin_session()
just test         # uv run pytest -m "not integration"  — also runs db and slow tests; CI's mirror is ci-test
just test-db      # only the tests needing the compose Postgres/Redis, in one process on `qualify_test`
uv run --no-sync pytest -m db -n 4 --dist loadfile  # the same in parallel, as CI: each worker on a new copy (`qualify_gw0_test`, …) and its own Redis db (14 downward, never 0; flushed at the start); one such run at a time per server, and nothing else connected to `qualify_test`
just lint / fmt   # ruff check . / ruff format .
just ci-lint      # the ruff steps of the CI `lint` job (ruff check + format --check), no sync
just ci-test      # the CI `offline` shards in one process: offline tests + coverage per package
just audit        # pip-audit over the lock + npm audit (packages/render) — informational
just down         # stops everything, render included, and KEEPS the data (compose stop)
just reset        # DROPS this checkout's local volumes: asks you to type `borrar`, refuses a remote DSN or Docker host
just graph-sync   # link this worktree to the CI-built code graph and download it if main moved (never `graphify update` locally)
just graph-build [true]  # dispatch code-graph.yml now over REST (true = rebuild even if current; ~6 Actions min)
just calendar-tick --tenant <uuid>     # QUA-111: one Planificador tick — PUBLISHES FOR REAL
just calendar-worker --tenant <uuid>   # QUA-111: a tick every 60 s until Ctrl+C
just whatsapp-tick --tenant <uuid>     # WA-08: one pass of the WhatsApp outbox sender — SENDS FOR REAL
just whatsapp-worker --tenant <uuid>   # WA-08: a pass every 5 s until Ctrl+C (locally always --tenant)
just conversations-tick --tenant <uuid> [--sync]    # QUA-226: one pass of the DM outbox sender (+ Instagram poll) — SENDS FOR REAL unless QUALIFY_CONVERSATIONS_DM_CHANNEL=memory
just conversations-worker --tenant <uuid> [--sync]  # QUA-226: a pass every 5 s until Ctrl+C
just conversations-seed --tenant <uuid>             # QUA-226: sample DMs through the in-memory channel (needs QUALIFY_CONVERSATIONS_DM_CHANNEL=memory)
just brand-style-load --tenant <uuid> --brand <uuid> --folder <dir> --source <label> --loaded-by <name> [--out <dir>] [--apply --confirm-target <db-host>/<db>/<bucket> --confirm-business "<business>/<brand>"]  # m-25042546: dry run unless --apply; needs the render service. --apply is refused for a local DB on the production bucket. Production (one-off container, never `exec` in reflex): ADR 52 §2.9
QUALIFY_META_READS=fixture <run the app>            # m-24852203: Interacciones' Meta READS (media list, media, comments) from dev/meta-fixtures/inbox.json, no token; refused where QUALIFY_DEPLOY_ENV=production; replies stay real
just inbox-fixture-export --tenant <uuid> --connection <uuid> --out <path>  # m-24852203: LOCAL fixture from a connection's own rows (real data, never commit) for QUALIFY_META_READS_FIXTURE=<path>
just inbox-thumbs-backfill --tenant <uuid> --connection <uuid>  # m-24852202: optional; keeps in R2 the pictures of publications monitored before 0089 (real Meta reads)
```

`brand-style-load` in production (there is no `just` in the image): from `/opt/qualify/current`, `docker compose --env-file /opt/qualify/.env.prod --env-file deploy/release.env -f deploy/docker-compose.prod.yml run --rm --no-deps -T -v <folder>:/load:ro api python -m qualify_api.creative.brand_style_load --tenant <uuid> --brand <uuid> --folder /load --source "<label>" --loaded-by "<name>"` (dry run; to write add `--apply --confirm-target postgres/qualify/<bucket> --confirm-business "<business>/<brand>"`, as the dry run prints them).

The calendar executor (QUA-111, `packages/api/src/qualify_api/planner/worker.py`) publishes due, approved `calendar_events` through `PublishService`. **Locally always pass `--tenant`:** `--all-tenants` is the production discovery, and this dev database holds dozens of test tenants it would act on. Decision, guarantees and UML: `docs/automatizacion-calendario-qua111.md`.

**Keeping the machine current (m-25398258).** Sessions read their agents from the MAIN checkout and every worktree uses the MAIN checkout's `.venv`, so those two must not fall behind. `dev/machine-update.py` (system `python3`, stdlib) does it:

- SessionStart hook: one line when behind (`uv.lock`, `.claude/` or `CLAUDE.md` changed, 50+ commits, or the `.venv` does not match the lock), else silent. Commit drift is read from the local `origin/main`; the fetch and the `.venv` comparison run detached every 30 min and show up in the next session.
- `just actualizar` (from any worktree): `merge --ff-only` on the main checkout, then `uv sync --locked --inexact` (plus `--group ml` when `qualify-models` is installed), unhides the `.pth` files and checks the imports. It refuses on another branch, modified files or own commits on main. When the `.venv` will need the sync and a process is using it, nothing is touched, code included (`multiprocessing` helpers orphaned for over a day and listening on no port are only listed; without `lsof` or `/proc` it asks for `--forzar`): `--esperar` waits for short runs, `--forzar` updates anyway, nothing is killed. `--check` only reports. No migrations: once the environment is current it says when `just migrate` is pending.
- Version backups: `.git/qualify-machine-update/versions-*.txt`; the failure message prints the rollback command.
- Not detected: a bare `python` from an activated venv that has loaded only the standard library. A checkout older than the script has no hook yet: `git fetch origin main && git merge --ff-only --no-overwrite-ignore origin/main` once.

**Worktrees.** One under `.claude/worktrees/` normally has no `.venv` of its own. Call
`<main checkout>/.venv/bin/python -m pytest …`, `…/bin/alembic` and `…/bin/ruff` directly, with
`PYTHONPATH=$PWD:$(ls -d $PWD/packages/*/src | paste -sd: -)`; without it the editable installs
import the main checkout's code. `UV_PROJECT_ENVIRONMENT=<main checkout>/.venv` is allowed only
with `uv run --no-sync` or a recipe that already passes it (`ci-lint`, `ci-test`, `e2e`), with the
same `PYTHONPATH`. **Never `uv sync`, a plain `uv run`, or `just test`, `test-db`,
`test-db-reset`, `test-fresh`, `lint`, `fmt`, `dev` or any other recipe without `--no-sync` from a
worktree:** they sync, which creates a `.venv` there or, with the variable, re-points the shared one
to the worktree. `just migrate`, `seed` and `worktree-db` are safe there: they never sync. Run
`just up` from the main checkout only: from a worktree it starts a second stack that collides on 5432.

**Renumbered migration on the dev database** (applied locally, then `main` took its number). Never
downgrade. First merge `main` and renumber your file, and confirm the target is the local database
(`QUALIFY_MIGRATION_DSN` unset or on localhost; never production). Then
`alembic stamp <the down_revision your file had when you applied it>` →
`alembic upgrade <main's head>` → apply by hand only what you changed in your migration's body →
`alembic stamp <your new number>`. Finish with `alembic upgrade head` (it must do nothing) and
check that `main`'s new tables exist. For `qualify_test`, recreate it with
`<main checkout>/.venv/bin/python testing/testdb.py reset` — not `just reset`, which deletes the dev database.

**R2 is production.** There is no development bucket (founder, 2026-11-06): a local `.env` with R2
credentials points to production storage. Agents never write or delete R2 objects in local tests;
use the fake bucket the tests use, `QUALIFY_OBJECT_STORE_DIR=<temp dir>` (every `R2ObjectStore`
becomes that directory), set on the app and on every worker the run starts. It isolates storage
only: Meta, Anthropic and publishing stay real.

**Browser tests (`tests/e2e/`, `just e2e`, not run in CI).** Also the way to SEE a logged-in
screen; needs Postgres and Redis up (`just up`), and `just render-up` if the test renders a piece. Prefer the app the harness boots on 3390/8390
(fake auth, fake bucket): its fixtures (`conftest.py`) sign up a business, and `page.screenshot`
works at phone and desktop widths. An app started any other way reads the real `.env`, so an upload
reaches the production bucket: before setting `QUALIFY_E2E_BASE_URL`, meet the conditions in the
docstring of `tests/e2e/conftest.py`. Ports taken by others: 3100 main checkout, 3320 worktree
preview, 3400 preview. Reflex keeps the client token per tab: a new page is a new, logged-out
session. Chromium: `uv run --no-sync --with playwright playwright install chromium`.

Operational traps worth knowing before you touch this stack:

- **A render container created before m-25398450 keeps running** (it restarts by itself and `just up` does not touch it). Stop it once: `docker stop qualify-render-1` (the prefix is the folder name of the checkout that started it).
- **Editing an already-applied Alembic revision does not re-run it.** `just migrate` will no-op. Production is live: never edit a revision that is already on `main`, write a new one (`qualify-migration`; `just migration-guard` refuses the edit). A revision that exists only on your branch can be edited; re-verifying it means `just reset` → `just dev` — a full recreate, not a re-migrate.
- **Do not run `uv sync`/`uv venv` while other agents are working.** The shared workspace `.venv` has been broken by concurrent `uv` runs before; `uv run --no-sync pytest ...` is the safe read-only form.
- **Do not alternate `uv sync` ↔ `uv sync --group ml` — this, not concurrency, is what actually breaks the venv.** Observed twice in sequence on 2026-07-26 with a single agent running, so the trap above does not explain it: toggling between the default groups (no `ml`) and `--group ml` corrupts the shared venv's editable-install mechanism. The packages still appear in `uv pip list`, but `import qualify_models` (etc.) fails exactly as if the venv had never been synced. The only fix that worked both times was `rm -rf .venv && uv sync --group ml`. Practical rule: always sync with `--group ml` (the `Qualify/` tests are in `testpaths` now and import `qualify_models` for real), and prefer `uv run --no-sync` for everything read-only.
  - **ROOT CAUSE FOUND (2026-08-18) — and it is neither alternation nor concurrency: macOS `UF_HIDDEN` on the `.pth` files.** Something on this machine batch-applies the BSD `hidden` flag to files under the repo (observed on `.venv/lib/python3.12/site-packages/*.pth` in both the main checkout and a worktree, timestamps minutes after a clean sync that had verifiably worked), and **CPython ≥3.12 `site.py` silently skips hidden `.pth` files** — which is exactly uv's editable-install mechanism for workspace members. That reproduces every documented symptom: `uv pip list` still shows the packages (dist-info is read directly), imports fail "as if never synced", and `rm -rf .venv && uv sync` *sometimes* fixes it (until the flag gets re-applied). **The cheap fix, before any venv rebuild:** diagnose with `ls -lO .venv/lib/python3.12/site-packages/*.pth` (the word `hidden` in the flags column is the tell) and repair with `chflags nohidden .venv/lib/python3.12/site-packages/*.pth` — one second instead of minutes. Newly created files do NOT inherit the flag; the applier is unidentified (candidates: Finder/iCloud tooling), so the flag can return — re-run the `chflags` line, don't nuke the venv.
  - **Measured later the same day, in a worktree under `.claude/worktrees/`: the flag returns in under 2 seconds and covers the ENTIRE `.venv` tree (225/225 entries in site-packages, plus every ancestor up to the worktree root)** — consistent with something recursively hiding every dot-directory (`.claude/`, `.venv/`) and re-asserting it continuously. In that situation `chflags` is a losing race. **The bypass that does not depend on the flag at all: `PYTHONPATH=packages/api/src:packages/shared/src:packages/scraper/src:packages/models/src`** — Python 3.12 skips hidden `.pth` files but never skips `PYTHONPATH`. `.claude/launch.json` (`qualify-crm`) sets it for `reflex run`; export it likewise before `uv run --no-sync pytest` when a worktree venv is affected.
- **`jiwer` is missing from the shared root venv — and a full fresh sync does NOT fix it.** Re-measured 2026-08-08 immediately after a clean `rm -rf .venv && uv sync --group ml` (the C3 ritual): `import jiwer` still fails. This **disproves** the earlier "partial-sync gap" diagnosis — the real cause is that a workspace-root `uv sync` installs member packages' *dependencies* but **not their `[dependency-groups]`** (`jiwer` lives in `packages/models/pyproject.toml` `[dependency-groups].eval`). Do not "fix" this by experimenting with `--all-packages`/group flags — that risks the alternation trap above. Working workaround (the suite also needs `huggingface-hub`, from the `ml` group): `uv run --no-sync --with jiwer --with huggingface-hub pytest packages/models/tests -m "not integration" -q` → **233 passed, 9 failed (2026-12-25)**; the 9 predate m-24854498 (`sample_source.mp4` is not committed; `test_permission_capability.py` lags the rules). Does not touch CI (the root gate does not collect that directory).

For the Reflex UI specifically (start, compile check, reload, debug), follow the **qualify-reflex** skill.

**The root gate covers `testpaths` only.** `packages/models/tests` is deliberately excluded (R11(b) — it needs `ml` and `jiwer`, which the default sync lacks), so a green root run says nothing about the models suite: see the `jiwer` trap above before claiming it passes.
