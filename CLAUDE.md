# CLAUDE.md

Guidance for Claude Code in this repository. **Kept short on purpose** (Anthropic recommends
<200 lines for an always-loaded file): procedures and history live in `qualify-*` skills under
`.claude/skills/`, which load only when relevant. After editing one: `git add`, `just agents-sync`.

## What Qualify is

A production multi-tenant app (Attitude Factory) for small businesses in Colombia, Venezuela and
Uruguay: Brand Kit + catalog → AI-generated pieces with human approval → publishing to
Instagram/Facebook → comments, Instagram Direct and WhatsApp with assisted replies → soon Meta
ads. The original vision (social listening + GTM over TikTok/IG video) is the long-term direction
and is mostly unbuilt. **Load the `qualify-context` skill** for the business, the clients, the app
module by module, the signed decisions and the house rules.

> ⚠ **Read the filesystem, not docs, for what exists.** Docs (this file included) describe intent
> and drift; `ls`, `git log`, `gh pr list` and the code do not.

## How to work here

- **Always delegate code generation and log-heavy work to a subagent** (founder, 2026-10-22):
  test runs, CI logs, builds → a subagent that returns only the verdict. The main thread routes,
  decides and summarizes. Routing table and briefs: **`qualify-lead`** skill.
- **Token-saving pair** (founder, 2026-12-03) — the main thread does neither job itself:
  - **Writing code → `programador` (Sonnet)**, always, once the change is decided: code, tests,
    the docs it touches. Send to an Opus area agent instead only when the change still needs
    design decisions (new module or schema, architecture, a flow nobody has specified).
  - **Reading → `lector` (Haiku)**: any search, "where/how/who calls", reading more than one
    file, docs or long logs. It returns the answer with `path:line`, not the files.
  - **The one exception:** a short targeted read (one known path, the ranges you need, roughly
    under 200 lines) of a file the main thread is about to edit or review stays in the main
    thread — sending it to an agent costs more than it saves. Anything wider goes to `lector`.
    The same holds for a one-line config or doc edit (`qualify-lead` §1).
- **Code review → `revisor`** (read-only), never `general-purpose`: it runs `review-agent` with a
  fraction of the starting context.
- **Subagents** (`.claude/agents/`, each preloads its `qualify-*` skills): `backend-engineer`,
  `creative-engineer`, `reflex-ui-engineer`, `platform-engineer`, `data-scientist-fde`,
  `principal-architect`, `market-analyst`, `product-owner`, `ux-designer` (UX only: client profile,
  research, mockups, and the local suggestions-only review, mandatory only before a PR with
  UI/UX changes, see `qualify-pr` step 5). Ownership map: `docs/equipo-agentes.md`.
- **Close what you open**, every agent, before answering: stop the test servers you started (Ctrl+C
  or SIGTERM, never `kill -9` on the parent: its workers survive it) and delete the containers you
  created with `docker run` (`docker rm -f -v <name>`), never the shared compose ones. Only who
  created a worktree removes it, once its PR is merged or nobody needs it (how: `qualify-lead` §4).
  Never touch another session's.
  No secrets or data anyone needs in `/private/tmp` or `/tmp`: macOS empties it on restart.
- **Squads** are skills the founder triggers: `/qualify-team-dev`, `/qualify-team-po`,
  `/qualify-team-research`. Agent teams (experimental) are off.
- **Every change ships as a PR with its Meegle ticket; agents may merge it with `just merge <pr>`
  once CI is green** (`--admin` only as a production contingency) and deploy through the
  documented paths (founder, 2026-10-23) — full procedure, CI table and Actions budget:
  **`qualify-pr`**; what still needs the founder: **`qualify-prod-ops`**.
  Tickets: `meegle-ticket`. Client onboarding: `meegle-altas`.
- **Acceptance tests before code, on trial with 5 features** (founder, 2027-01-01): when a feature that
  adds a **new screen or flow** enters planning, load **`qualify-atdd`** without being asked and
  propose it as «la N de 5»; the founder confirms each one. Small fixes stay out.
- **Screens** (founder, 2026-12-31, m-25456134): a **new screen or flow** is not coded until its
  ticket has the use case + phone wireframe, approved by whoever asked
  (`docs/formato-tickets-meegle.md`, «Dibujo de pantalla»). **Every PR touching `Qualify/` or
  `assets/`** is looked at in the running app at 360 px and carries a «Pantalla» section, or
  `just merge` refuses it (`qualify-pr`).

## Skills index (Qualify's own)

| Skill | Use it when |
|---|---|
| `qualify-context` | Any work or question about the product, clients, status |
| `qualify-lead` | Delegating, coordinating subagents, status briefs |
| `qualify-pr` | Opening a PR, CI failures, `.github/` |
| `qualify-docs-pr` | A PR that changes only `docs/` or the root `README.md` |
| `qualify-dev-env` | `just` recipes, tests, venv/uv traps, running workers locally |
| `qualify-migration` | Any Alembic revision (RLS, numbering, reversibility) |
| `qualify-copy-es` | Any text a client reads |
| `qualify-reflex` | Editing `Qualify/`, `assets/` or `rxconfig.py`; any Reflex question |
| `qualify-ux` | Designing or reviewing a screen or flow: benefits not features, atomic steps, mobile |
| `qualify-ui` | Choosing or porting a UI component: need → component → ready, pending or discarded |
| `impeccable` (third-party) | Visual critique, audit or polish of a screen (`/impeccable critique …`), always on the running app's URL: its detector barely checks `.py`, so a clean result there means nothing. `docs/design-system.md`, `qualify-ux` and `qualify-copy-es` win over it. No `init`, `live`, `generate` or `hooks on`; no PRODUCT.md/DESIGN.md |
| `qualify-measure` | Changing a prompt/model/vendor, building an eval, documenting a model test |
| `qualify-prod-ops` | Production, deploys, secrets, outages |
| `qualify-lark-admin` | Meegle work items and space config, Lark admin — via MCP, `meegle`/`lark-cli` or Chrome |
| `qualify-atdd` | Planning a feature with a new screen or flow (trial, 5 features): scenarios, selector contract and RED tests before code |
| `qualify-backlog` | Writing stories / planning an epic |
| `qualify-business-decisions` | Price, plan content/limits, unit economics, build-vs-buy with business impact — options table for the founder |
| `qualify-history` | Earned-media pipeline, roadmap phases, why a past decision was made |
| `qualify-scrapecreators` | Any ScrapeCreators discovery, question, ticket or code — query and test with the CLI (`just sc`) |
| `qualify-team-dev` / `-po` / `-research` | The founder asks for a squad |

## Repo map

| Path | What |
|---|---|
| `Qualify/` | Reflex app (the screens clients use); design system in `Qualify/ui/`, rules in `docs/design-system.md` |
| `packages/api/` | `qualify_api` — the modular-monolith backend (connections, publishing, planner, inbox, intent, conversations, whatsapp, creative, catalog, auth, meegle…) |
| `packages/shared/` | The only sanctioned DB doors, nine (table in `.claude/rules/arquitectura.md`) + R2 |
| `packages/creative/`, `packages/render/` | Generation providers and pricing; the Remotion render service (the repo's one Node runtime) |
| `packages/models/`, `packages/scraper/` | Multimodal model wrappers and scrapers — libraries/spikes, not a running pipeline |
| `migrations/postgres/` | Alembic — the whole schema, with RLS |
| `deploy/`, `.github/`, `infra/` | Production on Hetzner, CI/CD |
| `docs/` | Spanish product/architecture docs; start at `docs/index.md`; ADRs in `docs/arquitectura.md` §6 + `docs/adr-*.md` |

## Commands (details and traps: `qualify-dev-env`)

```bash
just dev        # up + migrate + seed — local stack from cold; stale machine: just actualizar
just ci-lint    # ruff check + format --check, as CI
just ci-test    # offline tests + coverage, as CI
just test-db    # tests that need the compose Postgres/Redis
just merge <pr> # the merge gate — refuses unless CI is green and migrations sit on main's head
```

Workers (`*-tick`, `*-worker`) **publish or send for real**: locally always `--tenant <uuid>`;
`consumption-*`, `webhook-*` and `reel-analysis-*` have no such flag and are not limited to one tenant.

## Hard rules

Rules for every developer, person or agent: **`docs/reglas-desarrollo.md`**. Detail for `packages/` and
`migrations/`: `.claude/rules/arquitectura.md` (loads when a file there is read; open it first to plan).

- **Tenant isolation:** every table about a business has `tenant_id` + RLS (`qualify-migration`);
  a global table says why in its migration; DB access only through the `qualify_shared.db` doors.
- **A capability is a service in `qualify_api` first**; screen, HTTP route and CLI are thin adapters.
- **One Postgres** (ADR 31); no new datastore, runtime or vendor without an options table and the founder's decision.
- **Provenance** on every derived row (source id + model/prompt/pipeline version), except one the owner
  approves one by one before it is saved (`docs/arquitectura.md` §1.6); **idempotency** on every outbox, webhook and worker.
- **Assisted, never autonomous** for anything sent or published: a person approves what a model writes
  (ADR 21c); no TikTok scheduled publishing.
- **Buy commodity, build the core.** Raw scrape payloads are kept so data can be re-parsed.

## Reflex code

Before editing Reflex code, load `qualify-reflex` (committed here, nothing to install). Never run
`reflex init` here.

## Compact instructions

When compacting, keep: the user's request and every decision or correction they gave, in their
words; the ticket id, branch, worktree path and PR; files changed and why; checks run with their
verdict, and what was not verified; running subagents and what each one owes; the next step.
Drop: file contents, logs, screenshots, search output and discarded options.

## Conventions

- **Language:** `docs/` and `README.md` in Spanish; `CLAUDE.md`, skills, agents and code in English;
  client-facing strings in Spanish per `qualify-copy-es`.
- **Commits:** Conventional Commits in English.
- **Code:** `ruff` (line-length 100, `E`/`F`/`I`/`UP`), type hints on every signature, tests
  offline (`-m "not integration"`).
- **Tooling:** always `uv`, never `pip`/`conda`; standalone CLIs via `uv tool install`.

## graphify

A knowledge graph of the repo lives at graphify-out/. **CI builds it from `main`** (`code-graph.yml`,
3×/day) and a SessionStart hook syncs it to every clone and links it into each worktree.

Rules:
- For codebase questions, first run `graphify query "<question>"`. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- The graph describes `main`: read the files your branch changed directly.
- **Never run `graphify update` or a `/graphify` rebuild locally** — it takes minutes and, through the worktree symlinks, would overwrite the shared copy with branch code.
- If `graphify query` says the graph is missing: `just graph-sync`.
