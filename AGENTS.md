# Repository Guidelines

Qualify is a multi-tenant marketing CRM (Reflex UI + FastAPI-backed modular monolith) built as a Python 3.12+ uv workspace. Cross-client roles and skills live in `.agents/skills/`. `.claude/skills/` is the single source of every skill it holds: its copy in `.agents/skills/` is generated, so edit in `.claude/skills` and run `just agents-sync` (CI fails when they differ). Load `qualify-context` and the relevant workflow skill before nontrivial work. Claude Code uses `CLAUDE.md`, `.claude/agents/` and `.claude/skills/`. Docs in `docs/` are Spanish prose and describe intent — trust the filesystem and config over docs.

## Structure

- `Qualify/` — the Reflex app (client-facing screens); colocated UI tests are collected by root pytest.
- `packages/<name>/src/qualify_<name>/` — `api` (backend monolith + workers), `shared` (the **only** sanctioned DB doors, nine: table in `.claude/rules/arquitectura.md`; + R2), `scraper`, `creative`, `models` (ML), `docs-harvester`.
- `packages/render/` — Node 22+/TypeScript Remotion service. **Excluded from the uv workspace** (no pyproject.toml); manage it with npm inside that directory only.
- `migrations/postgres/` — Alembic: whole schema, RLS policies and DB roles (roles are created by migrations, not compose).
- `tests/e2e/` — Playwright (`just e2e`, needs `just up` + installed Chromium; `just render-up` for the specs that render). On PRs CI runs only the chat group (`just e2e-chat`); the whole suite runs on `main` twice a day (`e2e-daily.yml`).

## Commands

- `just dev` — docker compose up (Postgres 16, Redis 7) + `alembic upgrade head` + seed. The render service starts only with `just render-up`. `just down` stops the stack and keeps its data; `just reset` asks for confirmation and **drops the local volumes**.
- `uv sync` — default groups are backend + crm + dev; there are no local models (m-24854498). Run the `packages/models` tests with `uv run --no-sync --with jiwer --with huggingface-hub pytest packages/models/tests`.
- `just app` — launch the CRM locally in safe mode (`dev/safe.env`, not `.env`: nothing is published, sent or charged). A plain Reflex run loads `.env` only because `rxconfig.py` sets `env_file=".env"`; production overrides config via `REFLEX_<FIELD>` env vars.
- Before pushing: `just ci-lint` and the tests of what you changed. `just ci-test` mirrors the CI offline suite, which the PR's CI runs; run it locally only to reproduce a CI failure, or before an `--admin` merge with missing checks. `just lint` / `just fmt` modify files.
- `just test` — unit + db, offline; the db tests need the compose stack (`just up`). `just test-db` — only `db`-marked tests. `just test-fresh` — reset `qualify_test` first. Single test: `uv run pytest path/to/test_file.py::test_name`.
- `just merge <pr>` — the merge gate (on top of the GitHub ruleset that requires `test`): refuses unless required checks are green and the PR's migrations still sit on top of `main` (`just migration-guard`, not bypassed by `--admin`), and the architecture tests pass on the PR combined with `main` (`just architecture-guard`), and a PR that changes a screen says so in its «Pantalla» section. `--admin` is a logged contingency only; `--check-only` runs the gate without merging.
- Renderer: in `packages/render/`, `npm install`, `npm run typecheck`, `npm run bundle`; or `just render-dev` (Remotion Studio), `just render-smoke`.
- Always `uv`, never `pip`/`conda`. Many justfile recipes use `uv run --no-sync` on purpose — a stray `uv sync` with different groups can disrupt the shared `.venv`.

## Testing quirks

- Root `conftest.py` **aborts any pytest run** whose DSN doesn't point at a `*_test` database or whose Redis URL is db 0. Tests default to `qualify_test` + Redis 15, never the dev `qualify` database. Data left behind is kept for inspection; reset explicitly (`just test-db-reset` or `--reset-test-db`).
- Markers: `db` (needs compose Postgres/Redis), `integration` (external network/paid vendors — never in CI), `slow` (opt-in benchmarks). Default `addopts` excludes `integration` and `slow`.
- `testpaths` in `pyproject.toml` is an **audited allow-list**: `packages/shared/tests/test_gate_coverage.py` fails if any `packages/*/tests` dir is neither listed there nor in the justified deny-list (`[[tool.qualify.test-gate.excluded]]`). Adding a package means deciding its gate status explicitly.
- CI jobs (parallel; `test` goes green only if all pass): `scope` (gitleaks on the PR commits; generated skills and Codex adapters up to date), `lint` (ruff check → ruff format --check → Reflex compile), `offline-1..8` (offline pytest with coverage), `db-1..3` (each with its own Postgres and Redis; **migration reversibility gate**: `alembic upgrade head` → `downgrade base` → `upgrade head` must land clean; then its share of `pytest -m db`). Any new migration must be fully reversible.
- An autouse fixture strips Langfuse keys — tests never export traces; a test needing tracing configures its own client.

## Danger: workers act for real

`just calendar-tick`, `whatsapp-tick`, `creative-tick`, `conversations-tick`, `webhook-tick` and their `*-worker` variants **publish, send and spend real money** (Meta posts, WhatsApp messages, BytePlus billed renders). Scope is mandatory: locally always `--tenant <uuid>`, never `--all-tenants`. `consumption-*`, `webhook-*` and `reel-analysis-*` have no tenant flag and are not limited to one business: do not run them locally without reading what they touch. Purge/backfill recipes are dry-run unless `--execute`. `just eval-*` experiments spend real Claude/BytePlus credits and are never part of CI.

## Conventions

- Ruff: line-length 100, rules `E`, `F`, `I`, `UP`; `extend-exclude` covers `.claude`, `.agents`, `docs` (agent infra and Spanish prose — don't lint-fix them). Pre-commit runs ruff through uv.
- Type hints on every signature; UI files follow `*_state.py`, `*_provider.py`, `*_vm.py`.
- Language: `docs/` and `README.md` in Spanish; code, commits and skills in English; client-facing strings in Spanish per the `qualify-copy-es` skill.
- Commits/PRs: Conventional Commits with the Meegle ticket, e.g. `feat(creative): add queue recovery (m-24852160)`; branch names, PR titles and `Resolves m-<number>` include the `m-<id>`.
- **Read first:** `docs/reglas-desarrollo.md`, the rules for every developer, person or agent. Before editing `packages/` or `migrations/`, also open `.claude/rules/arquitectura.md` (only Claude Code loads it by itself).
- Hard rules (see CLAUDE.md): every table about a business has `tenant_id` + RLS, and a global table says why in its migration; anything sent or published is assisted, never autonomous (a person approves what a model writes, ADR 21c); no TikTok scheduled publishing; DB access only through `qualify_shared.db` doors; provenance on derived rows; idempotency on every outbox/webhook/worker; one Postgres for everything (no new datastores/vendors without a founder decision).

## Environment & deploy

- `.env.example` is the config reference (copy to `.env`, gitignored). Without DSN vars, code defaults to localhost `qualify`. `QUALIFY_AUTH_FAKE=1` / `QUALIFY_SIGNUP_OPEN=1` are dev/test only.
- Production is a Hetzner VPS behind a shared edge Caddy: `just deploy <ssh-target> [ref]`, `just deploy-status`, `just deploy-logs`, `just env-push <target> KEY...` (copies secrets from local `.env` without printing them). Details: `docs/despliegue-hetzner.md` and the `qualify-prod-ops` skill.
- `graphify-out/` holds a knowledge graph of `main`, built by CI (`code-graph.yml`) and synced at session start; `graphify query "<question>"` answers codebase questions (files your branch changed: read them directly). Never run `graphify update` locally (minutes, and it would overwrite the shared copy with branch code); if the graph is missing, `just graph-sync`.

## Client capabilities

- Use a named native subagent when supported. Otherwise give a generic subagent the role's
  `SKILL.md` path and a self-contained brief. If delegation is unavailable, apply the role
  in the current thread and state that limitation; do not claim a separate review occurred.
- Inherit the active session's model, provider, tools and permissions. Claude model aliases
  apply only to Claude adapters. Tool names and plugin skills depend on the client; use
  available equivalents and disclose capabilities that prevent completing a task.
- Before changing Reflex code, load `qualify-reflex` (`.agents/skills/qualify-reflex/SKILL.md`;
  committed, nothing to install). Never run `reflex init`.
- `impeccable` (third-party design skill): use it only on the running app's URL, never on a `.py` (its detector
  barely checks them and reports clean). `docs/design-system.md`, `qualify-ux` and `qualify-copy-es` win over it.
  Do not run `init`, `live`, `generate` or `hooks on`, nor create PRODUCT.md or DESIGN.md.

## How to work here

- **Delegate code generation and log-heavy work to a subagent when supported** (founder, 2026-10-22):
  writing code → `programador` once the change is decided, the Qualify area role while a design
  decision is still open (both on the active session model); test runs, CI logs, builds, wide
  searches → a subagent that returns only the verdict. The main thread routes, decides and summarizes. Routing
  table and briefs: **`qualify-lead`** skill.
- **Roles** (cross-client instructions: `.agents/skills/<role>/SKILL.md`; Codex adapters in
  `.codex/agents/`; existing Claude definitions remain in `.claude/agents/`): `backend-engineer`,
  `creative-engineer`, `reflex-ui-engineer`, `platform-engineer`, `data-scientist-fde`,
  `principal-architect`, `market-analyst`, `product-owner`, `ux-designer` (UX only: client profile,
  research, mockups, and the local suggestions-only review, mandatory only before a PR with
  UI/UX changes, see `qualify-pr` step 5),
  and two cross-area roles: `programador` (writes any decided code
  change) and `lector` (read-only searches and long reads). Pick by whether a design decision
  is still open, not by path (`qualify-lead` §1). Ownership map: `docs/equipo-agentes.md`.
- **Squads** are skills the founder triggers: `/qualify-team-dev`, `/qualify-team-po`,
  `/qualify-team-research`. Agent teams (experimental) are off.
- **Every change ships as a PR with its Meegle ticket; agents may merge it with `just merge <pr>`
  once CI is green** (`--admin` only as a production contingency) and deploy through the
  documented paths (founder, 2026-10-23) — full procedure, CI table and Actions budget:
  **`qualify-pr`**; what still needs the founder: **`qualify-prod-ops`**.
  Tickets: `meegle-ticket`. Client onboarding: `meegle-altas`.
- **Screens** (founder, 2026-12-31, m-25456134): a new screen or flow is not coded until its ticket
  has the use case + phone wireframe approved by whoever asked (`docs/formato-tickets-meegle.md`,
  «Dibujo de pantalla»); every PR touching `Qualify/` or `assets/` is looked at in the running app
  at 360 px and carries a «Pantalla» section, or `just merge` refuses it (`qualify-pr`).
