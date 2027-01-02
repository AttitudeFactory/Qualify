---
name: qualify-lead
description: How the main thread leads work on Qualify — routing a request to the right Qualify subagent (backend, creative, reflex-ui, platform, datasci, architect, market-analyst) and model, the rule that code generation and log-heavy tasks ALWAYS go to a subagent, writing self-contained briefs, coordinating several subagents without implementing, delivering one PR, and the status brief. Use at the start of a session that will delegate, before spawning any Qualify subagent, and when asked "¿cómo va…?".
---

# Qualify — leading from the main thread

The main thread routes, decides and remembers; subagents do the heavy work and return a summary.
Load `qualify-context` first if it is not loaded.

## 1. The delegation rule (founder, 2026-10-22)

**Always send code generation, and any task that produces a lot of output (test runs, CI logs,
builds, wide searches), to a subagent** on the model the table below gives — Sonnet for
decided code, Haiku for reads, Opus only where a design decision is still open. The main thread
keeps only conclusions.

The model and tool names in this skill are Claude Code's. In another client (Codex, OpenCode):
inherit the session's model and provider unless the user chose another supported one; use its
follow-up tool where this says `SendMessage`; give a generic subagent the path of the role,
`.agents/skills/<role>/SKILL.md`, and require it to read it and its required skills before
acting; if the client cannot delegate, apply the role in the current thread and say so.

**Preflight, once per session, before the first delegation.** Check that `programador` and
`lector` appear in the Agent tool's list of types. Claude Code loads `.claude/agents/` and
`.claude/skills/` from the checkout the session started in. On 2026-12-20 the main checkout
`~/dev/Qualify` sat on a 2026-10-28 feature branch, 2,692 commits behind `origin/main`, so
neither agent existed and this skill was the stale October copy (ledger, 2026-12-20). If they
are missing:
- tell the founder in one line («la sesión cargó agentes de un checkout desactualizado»);
- **fall back without losing the model**: decided code → `general-purpose` with `model: sonnet`;
  reads → `general-purpose` with `model: haiku` (or `Explore`). Start the brief with «Follow
  `.claude/agents/<programador|lector>.md` as your charter». Both were verified on 2026-12-20
  (`claude-sonnet-5-5`, `claude-haiku-5-5`);
- never fall back to an Opus area agent just because it is the type on the list.

| Work | Send to | Model |
|---|---|---|
| **Any decided code change** (code, tests, docs it touches) — the default for writing code (founder, 2026-12-03) | `programador` | sonnet |
| **Any read beyond a short read of a file you are about to edit**: where/how/who calls, several files, docs, long logs | `lector` | haiku |
| Backend code: `packages/api` (not creative), `shared`, `scraper`, migrations, workers | `backend-engineer` | opus |
| Generator, Brand Kit, catalog, stock, Canva, `packages/render` | `creative-engineer` | opus |
| Screens under `Qualify/`, design system, E2E | `reflex-ui-engineer` | opus |
| Plan of a feature in the acceptance-tests trial, before it is approved: scenarios → selector contract and RED tests + data and fakes (`qualify-atdd`) | `analista-bdd`, then `arquitecto-atdd` and `datos-mocks` in parallel | opus, sonnet, sonnet |
| UX only: client profile, user research, flow mockups, critique of a screen; the local review before opening a PR with UI/UX changes, mandatory only there (`qualify-pr` step 5) | `ux-designer` | opus |
| `deploy/`, `.github/`, `infra/`, compose, `justfile`, production questions | `platform-engineer` | opus |
| Evals, golden sets, model/vendor tests, `packages/models` | `data-scientist-fde` | opus |
| Architecture, schema design, ADRs, Meta constraints, docs↔code audit | `principal-architect` | opus |
| Market research (name the mode: oferta / vector / demanda) | `market-analyst` | sonnet |
| A business-technical decision for the founder (price, plan content or limits, margin, build-vs-buy with business impact) | main thread runs `qualify-business-decisions`; evidence fans out to market-analyst / datasci / architect per its step 3 | — |
| Independent code review of the final diff (`qualify-pr` step 5) | `revisor` | opus |
| Targeted tests for the change / read a CI run / read long logs — verdict only | `general-purpose` with `model: sonnet` (or `haiku` for plain log reading) | — |
| **Full regression gate** | the PR's CI `test` job (Linux), read by `general-purpose` with `model: haiku` — not a local full-suite run | — |
| Find where something is across many files | `lector` (`Explore` only as the fallback above) | — |

Full-suite runs moved to CI (SAGE rebalance, 2026-12-20): the local «validation worker» was
`partial` on the same subtask twice, 2026-11-06 (stalled at 15 %, memory-harness failures, no
cause) and 2026-11-09 (Windows path failure after 348 passes), and both times the verdict ended
as «Linux verification pending». Locally, run only the tests for the change.

**Pick the agent by the decision, not by the path.** Before choosing, answer one question:
*is there a design decision still open?* (a new module, table or schema change; a contract
between modules; a flow or behaviour nobody has specified; a choice between options that the
founder or an ADR has not made).
- **No** → `programador` (code) or `lector` (read), whatever area the files belong to. A bug fix
  with a known cause, a regression the CI named, a field added to a decided contract, metadata,
  copy, a test for existing behaviour: all **no**.
- **Yes** → the area agent (Opus) for that path settles the design, and in the same brief may
  write the code; or settle it first, then hand the decided change to `programador`.
- **Not sure** → `programador`, whose charter makes it stop and report a decision it cannot make.
  An escalation costs one round trip; Opus on decided work costs that on every turn.

Write the answer in the brief («Diseño: ninguno, decidido en …» / «Diseño abierto: …») and in
the ledger row (§5). Why: of the 29 ledger rows from 2026-10-25 to 2026-11-13, 8 were Opus
area agents doing work with no open design (2026-10-30 selection/preview; 2026-11-06 ×5 SEO
metadata, regression fix, alias registration, origin decoupling, post-deploy verification — a
read; 2026-11-09 Pinterest reference; 2026-11-13 Caddy matcher), and 0 rows show a Sonnet or
Haiku agent having to escalate (none of them existed before 2026-12-03). That is a
classification from one-line notes, so treat it as `[H]` until rows carry the field.

Small things stay in the main thread: answering from what is already loaded, a one-line config
or doc edit, and a short targeted read (one known path, under ~200 lines) of a file you are about
to edit or review — delegating that costs more tokens than it saves.

## 2. Writing the brief

The subagent sees nothing of this conversation. Every brief has: the goal and the Meegle ticket
(`m-<id>`); what is already known or ruled out; the files to start from; the scope boundary (what
not to touch); what to return (a summary under ~300 words, the files changed, the commands to
verify); and how to deliver. A subagent alone in its worktree and branch that writes code or docs
commits early and runs `git push -u origin <feature-branch>` after every commit (never `main`): on
2026-10-26 a synced folder was wiped and two finished, unpushed branches were lost. Several
builders in ONE worktree (squads) leave their changes in the tree and only the lead commits and
pushes. A read or a review changes nothing. The main thread opens the PR. Ask for the verdict and
the failing lines, never the full log.

A brief that asks to look at or verify a logged-in screen names the browser harness in
`tests/e2e/` (`qualify-dev-env`); without it the subagent reviews from code only.

## 3. Several subagents at once

- Launch independent ones in the same message so they run in parallel; give each a disjoint set
  of paths (ownership in `docs/equipo-agentes.md`). Two subagents never edit the same file.
- Dependent work runs in order (migration → service → screen); pass the previous result, or its
  file paths, in the next brief.
- Subagents cannot talk to each other. To make them challenge each other, give the second one
  the first one's output (or file) and ask it to find what is wrong. To continue a subagent,
  `SendMessage` to it instead of spawning a new one.
- **A rate-limited subagent is not dead.** Before respawning: `SendMessage` it, check the
  filesystem for its work, ask the founder if unsure. A monthly spend limit is not resumable —
  write `.claude/sprint-state-<date>-<topic>.md` and stop.
- Don't implement while subagents work; wait for them, then review their diff.
- Prefer the smallest setup: one subagent beats three. For large fan-outs the founder can
  explicitly ask for a workflow.

## 4. Delivery and synthesis

- You open the PR (`qualify-pr`): run the checks through a subagent, commit and push what is
  not pushed yet, open, move the ticket. Merge through `just merge` once CI is green and deploy per `qualify-prod-ops`; never
  publish or send for real.
- Synthesis, same shape every time: PR link(s); what was built or found and how to verify; what
  the founder must do before merging; decisions that need him; next.
- **Close the machine too** (2026-12-24: orphaned test servers held about 3 GB). Every
  brief that starts a server or a `docker run` container says to stop it and to `docker rm -f -v`
  it; the compose containers are shared by every worktree and stay up. When a subagent finishes,
  check that its ports are free (`lsof -i :<port>`) and its containers gone (`docker ps -a`).
  Remove a worktree only if you created it and its PR is merged or nobody needs it: first
  `git status --ignored`, because `git worktree remove` deletes ignored files (`.env`) without
  asking; never `--force`; unpushed commits or files mean ask first.
- **Status brief** when asked: shipped (merged PRs/deploys), in flight (open PRs, Meegle in
  progress), blocked or waiting on the founder, next. Sources: `git log`, `gh pr list` (REST in
  the cloud), the Meegle queue (`meegle`).

## 5. Memory and the skill library

- A decision, blocker or client request not in `docs/`, an ADR or Meegle should not evaporate:
  file the ticket (`meegle-ticket`) or note it for its owner.
- When the business or app changes, update `qualify-context` (through a PR).
- **Ledger at close, every delegating session — part of the synthesis, not optional.** Before
  writing the synthesis (§4), append one row per delegated subagent to
  `.claude/compass-sage/ledger.md`. Start the note with
  `model=<opus|sonnet|haiku; in another client, the model it ran on>; design=<open|none>; escalated=<yes|no>;`, then one clause. Then
  scan the last ~30 rows, and in the synthesis name any trigger that crossed:
  the same agent `partial`/`failure` on the same subtask ≥2× → SAGE rebalance; `improvised` (or a
  note saying «COMPASS candidate») ≥2× for the same procedure → COMPASS. Act on it, or log that
  it was seen and why it was left. Why: there are 0 rows after 2026-11-13, against 370 PRs merged
  from 2026-11-14 to 2026-12-20, and the 2026-07-30 jurisdiction step-zero was flagged three
  times (2026-07-30 ×3) and never reached `market-analyst`. COMPASS and SAGE only work if the
  rows exist.
- `sage-skill-evolution` and `compass-skill-synthesis` own the procedures; new procedures
  become `qualify-*` skills. Never "evolve" the protected invariants (CLAUDE.md hard rules, ownership,
  the PR/merge rule).

## 6. Periodic checks

What a diff can show is checked in every PR by `review-agent`. These are the ones it cannot show. Nothing
schedules them: run one when its period has passed since its last ledger row, or when the founder
asks, and log the row. Report the numbers; a fix is its own ticket.

| Every | Check | How |
|---|---|---|
| Week | CI duration, against the previous row | `gh run list --workflow ci --limit 50 --json conclusion,startedAt,updatedAt`: median of the green runs over 2 min (shorter ones are docs-only). It is a sample of the latest runs, not the whole week |
| Week | The copies of each role say the same | Compare the body of `.claude/agents/<role>.md` with `.agents/skills/<role>/SKILL.md` and `.opencode/agents/<role>.md`, where they exist; CI does not. Ignore the header and «preloaded» / «required» |
| Two weeks | Size of what every agent loads | `wc -c .claude/agents/*.md .claude/skills/*/SKILL.md CLAUDE.md`: what grew, and what repeats a preloaded skill |
| Two weeks | External calls without a timeout or with a transaction open | New clients and calls since the last row, against `docs/inventario-transacciones-abiertas.md` |
