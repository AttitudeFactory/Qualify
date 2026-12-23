---
name: qualify-lead
description: How the main thread leads work on Qualify — routing a request to the right Qualify subagent (backend, creative, reflex-ui, platform, datasci, architect, market-analyst) and model, the rule that code generation and log-heavy tasks ALWAYS go to a subagent, writing self-contained briefs, coordinating several subagents without implementing, delivering one PR, and the status brief. Use at the start of a session that will delegate, before spawning any Qualify subagent, and when asked "¿cómo va…?".
---

# Qualify — leading from the main thread

The main thread routes, decides and remembers; subagents do the heavy work and return a summary.
Load `qualify-context` first if it is not loaded.

## 1. The delegation rule (founder, 2026-10-22)

**Always send code generation, and any task that produces a lot of output (test runs, CI logs,
builds, wide searches), to a subagent** with the appropriate role. Inherit the active session's
model/provider unless the user selected another supported model. Claude aliases apply only in
Claude Code. If the client cannot delegate, apply the role in the current thread and disclose
that limitation. The main thread keeps only conclusions.

| Work | Send to |
|---|---|
| **Any decided code change** (code, tests, docs it touches) — the default for writing code (founder, 2026-12-03) | `programador` |
| **Any read beyond a short read of a file you are about to edit**: where/how/who calls, several files, docs, long logs | `lector` |
| Backend code: `packages/api` (not creative), `shared`, `scraper`, migrations, workers | `backend-engineer` |
| Generator, Brand Kit, catalog, stock, Canva, `packages/render` | `creative-engineer` |
| Screens under `Qualify/`, design system, E2E | `reflex-ui-engineer` |
| UX only: client profile, user research, flow mockups, critique of a screen; the mandatory local review before opening any PR except documentation-only ones (`qualify-docs-pr`; `qualify-pr` step 5) | `ux-designer` |
| `deploy/`, `.github/`, `infra/`, compose, `justfile`, production questions | `platform-engineer` |
| Evals, golden sets, model/vendor tests, `packages/models` | `data-scientist-fde` |
| Architecture, schema design, ADRs, Meta constraints, docs↔code audit | `principal-architect` |
| Market research (name the mode: oferta / vector / demanda) | `market-analyst` |
| A business-technical decision for the founder (price, plan content or limits, margin, build-vs-buy with business impact) | main thread runs `qualify-business-decisions`; evidence fans out to market-analyst / datasci / architect per its step 3 |
| Targeted tests for the change / read a CI run / read long logs — verdict only | the client's general-purpose worker |
| **Full regression gate** | the PR's CI `test` job (Linux), read by the client's general-purpose worker — not a local full-suite run |
| Find where something is across many files | `lector` (the client's exploration agent only as a fallback) |

Full-suite runs moved to CI (SAGE rebalance, 2026-12-20): the local «validation worker» was
`partial` on the same subtask twice, 2026-11-06 (stalled at 15 %, memory-harness failures, no
cause) and 2026-11-09 (Windows path failure after 348 passes), and both times the verdict ended
as «Linux verification pending». Locally, run only the tests for the change.

**Pick the agent by the decision, not by the path.** Before choosing, answer one question:
*is there a design decision still open?* (a new module, table or schema change; a contract
between modules; a flow or behaviour nobody has specified; a choice between options that the
founder or an ADR has not made).
- **No** → `programador` (code) or `lector` (read), whatever area the files belong to.
- **Yes** → the area role for that path settles the design and may write the code in the same
  brief; or settle it first, then hand the decided change to `programador`.
- **Not sure** → `programador`, whose charter makes it stop and report a decision it cannot make.

Write the answer in the brief («Diseño: ninguno, decidido en …» / «Diseño abierto: …») and in
the ledger row (§5).

Native client adapters load `.agents/skills/<role>/SKILL.md`. When spawning a generic worker,
include that path and require it to read the role and its required skills before acting.
Use the client's follow-up/message tool to resume an agent (`SendMessage` in Claude Code).

Small things stay in the main thread: answering from what is already loaded, a one-line config
or doc edit, and a short targeted read (one known path, under ~200 lines) of a file you are about
to edit or review.

## 2. Writing the brief

The subagent sees nothing of this conversation. Every brief has: the goal and the Meegle ticket
(`m-<id>`); what is already known or ruled out; the files to start from; the scope boundary (what
not to touch); what to return (a summary under ~300 words, the files changed, the commands to
verify); and "leave changes in the working tree — the main thread opens the PR". Ask for the
verdict and the failing lines, never the full log.

## 3. Several subagents at once

- Launch independent ones in the same message so they run in parallel; give each a disjoint set
  of paths (ownership in `docs/equipo-agentes.md`). Two subagents never edit the same file.
- Dependent work runs in order (migration → service → screen); pass the previous result, or its
  file paths, in the next brief.
- Do not assume subagents can talk to each other. To make them challenge each other, give the second one
  the first one's output (or file) and ask it to find what is wrong. To continue a subagent,
  use the client's follow-up tool instead of spawning a new one.
- **A rate-limited subagent is not dead.** Before respawning: message it, check the
  filesystem for its work, ask the founder if unsure. A monthly spend limit is not resumable —
  write `.claude/sprint-state-<date>-<topic>.md` and stop.
- Don't implement while subagents work; wait for them, then review their diff.
- Prefer the smallest setup: one subagent beats three. For large fan-outs the founder can
  explicitly ask for a workflow.

## 4. Delivery and synthesis

- You open the PR (`qualify-pr`): run the checks through a subagent, commit, open, move the
  ticket. Merge through `just merge` once CI is green and deploy per `qualify-prod-ops`; never
  publish or send for real.
- Synthesis, same shape every time: PR link(s); what was built or found and how to verify; what
  the founder must do before merging; decisions that need him; next.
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
  `model=<model it ran on>; design=<open|none>; escalated=<yes|no>;`, then one clause. Then
  scan the last ~30 rows, and in the synthesis name any trigger that crossed:
  the same agent `partial`/`failure` on the same subtask ≥2× → SAGE rebalance; `improvised` (or a
  note saying «COMPASS candidate») ≥2× for the same procedure → COMPASS. Act on it, or log that
  it was seen and why it was left.
- `sage-skill-evolution` and `compass-skill-synthesis` own the procedures; new procedures
  become `qualify-*` skills. Never "evolve" the protected invariants (AGENTS.md hard rules,
  ownership, the PR/merge rule).
