---
name: qualify-reflex
description: Qualify's Reflex guide — where the official docs are, how to run, compile-check and debug the app here, state, events, computed vars and memo practices with the reason for each, and how production runs. Use before any edit under `Qualify/**`, `assets/**` or `rxconfig.py`, when upgrading Reflex, or for any question about Reflex.
---

# Qualify — Reflex

It ships with the repo: nothing to install. The app already exists (`rxconfig.py`, `Qualify/`):
**never run `reflex init`**.

## Docs first

Never answer a Reflex API from memory. Check the locked version (`grep -A1 'name = "reflex"'
uv.lock`) and that your environment has that one: an older venv behaves differently. The site
documents the latest release, so confirm in the installed package that what you read exists.
Append `.md` to a page URL (without the trailing slash) for plain Markdown;
`https://reflex.dev/docs/llms.txt` is the index.

| Topic | Page under `https://reflex.dev/docs/` |
|---|---|
| State layout | `state-structure/overview/`, `state/overview/` |
| Background events | `events/background-events/` |
| Computed vars | `vars/computed-vars/` |
| Memo | `library/other/memo/` |
| Component props, wrapping React | `components/props/`, `wrapping-react/overview/` |
| Styling, responsive | `styling/overview/`, `styling/responsive/` |
| Upload | `library/forms/upload/` |
| Configuration | `advanced-onboarding/configuration/` |
| Self-hosting | `hosting/self-hosting/` |

## Running it here

`uv` only, never `pip`. Setup, `.env` flags and venv traps: `qualify-dev-env` and «Primer día» in
`docs/reglas-desarrollo.md`. Read them before the first start. The embedded calendar worker is
off by default; `QUALIFY_CALENDAR_WORKER=embedded` makes the local app publish for real.

- Start: `just app` (safe mode; its supervisor closes every process, even if it is killed; the
  containers stay up; a second app needs `--otra`).
  Plain `uv run --no-sync reflex run` (after `just dev`) has no supervisor: stop it with Ctrl+C or
  SIGTERM. After `kill -9` its `multiprocessing.spawn` worker stays alive with its port and
  memory (reproduced with granian 2026-12-24). `.claude/launch.json` has the ports
  and `PYTHONPATH`, including the worktree variant that borrows the main checkout's venv.
- Other sessions run servers too: pick a free port (`--frontend-port`, `--backend-port`) and
  stop only the process you started.
- Compile check, no server: `just ci-compile`. It catches broken imports and pages that pytest
  never loads; run it after any change to a page or component. In a worktree without its own
  venv it fails, and pointing `UV_PROJECT_ENVIRONMENT` at the main venv imports the main
  checkout's `packages/*`, so the verdict can be wrong either way. Use:
  `PYTHONPATH=$PWD:$(ls -d $PWD/packages/*/src | paste -sd: -) <main checkout>/.venv/bin/python .github/scripts/reflex_compile_check.py`
- Reload: the dev server reloads on save. Restart it after changing `.env` or dependencies.
- Debug: read the server terminal (`--loglevel debug` for more) and the browser console, then
  look at the screen itself. Browser tests: `just e2e`.

## Practices

- **A separate State does not avoid blocking today.** With the disk manager we run, an event
  loads the tab's whole state tree (from memory, else disk) under one lock per tab, and the
  tab's normal events run one at a time, whichever State owns them. Only background events free
  the tab.
- **Flat, small states still pay off.** A new feature gets its own State inheriting `rx.State`:
  files stay maintainable, each save rewrites only the states that changed (smaller copies), and
  Redis, if we move to it, can load them separately. Inherit another state only when the child
  needs the parent for most of its events; for an occasional read use
  `await self.get_state(Other)`. Do not grow `CreativeState` (`Qualify/creative_state.py`, more
  than 21,000 lines). A `mixin=True` class splits the file but adds its vars to the state that
  uses it.
- **Long or external work runs in `@rx.event(background=True)`.** A normal event holds the tab's
  state, so the screen stops answering until it ends. Take `async with self:` only to read or
  write state, never around the slow call, and re-check after it that the answer still applies.
- **Blocking calls go through `await asyncio.to_thread(...)`** (database, provider, file, Redis):
  one worker serves everyone, so a blocked event loop freezes all tabs. Model:
  `CanvaState.load`, `Qualify/canva_state.py:85-112`. For an async backend seam that blocks, see
  `_off_loop` in `Qualify/tiktok_provider.py:50`.
- **Computed vars stay cached** (the default). `@rx.var(cache=False)` runs on every state update:
  use it only when the value reads something the dependency tracking cannot see (a backend-only
  plan, the clock) and say so in the docstring. A new tab computes every frontend computed var
  of every state (a later hydrate reuses cached values), so keep them cheap and do not let them
  raise.
- **`rx.memo` only where you measured slowness** that it fixes: it adds a module and a prop
  contract (every parameter typed `rx.Var[...]` or `rx.RestProp`) for no gain elsewhere.
- **Background events are not a queue.** A restart or deploy loses them, with no retry. Work that
  is paid, slow or must finish is a row in a Postgres queue with a worker.
- **Backend-only vars** (leading underscore) for what the browser must not receive.
- **A periodic refresh assigns only what changed.** Reflex resends every assigned field, equal or
  not: compare first, as `_set_if_changed` does in `Qualify/planner_state.py`.

## Layers

One direction: screen → provider → service in `qualify_api` → `qualify_shared.db` door.

| File | Holds |
|---|---|
| `*_page.py`, `*_ui.py` | Components only |
| `*_state.py` | State and events; calls providers |
| `*_vm.py` | Pure formatting into view models, unit-tested |
| `*_provider.py` | Calls the services |

Business rules live in the service. Some `Qualify/` modules still open the database: that is
debt, do not copy it (`test_ui_database_sanctity.py` blocks new ones).

Look: `docs/design-system.md` (§9.1 for new screens), the living guide at `/design` and
`Qualify/ui/`. Flows: `qualify-ux`. Text a client reads:
`qualify-copy-es`.

## Production

- One Reflex worker (`GRANIAN_WORKERS: "1"`) with the disk state manager; each tab's state,
  login included, is on a volume (`deploy/docker-compose.prod.yml`, service `reflex`). State kept
  in a module global is shared by all tenants and lost on restart: do not add it.
- More than one worker needs `REFLEX_REDIS_URL` (shared state) first.
- It starts through `python -m Qualify.serve_backend`, which stops `reflex run` from wiping the
  saved states. **A Reflex upgrade must keep `Qualify/test_serve_backend.py` green.**
- Changing the fields of a state can discard its saved copy; for `AuthState` that logs
  everyone out.

## Optional

The official plugin adds Reflex's own skills; nobody needs it here:
`claude plugin marketplace add reflex-dev/agent-skills && claude plugin install reflex@reflex-agent-skills`
(other agents: `npx skills add reflex-dev/agent-skills`).
