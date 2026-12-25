---
name: qualify-team-dev
description: Build squad for a Meegle epic or ticket set that crosses areas — the main thread leads, Qualify subagents (architect + only the engineers whose paths the goal touches) implement in parallel — decided tasks on `programador` (Sonnet), tasks that still need design on the area engineer (Opus) — and the lead opens the PR. Use when the founder types /qualify-team-dev or asks to build something that spans backend, generator, UI, platform or evals.
disable-model-invocation: true
argument-hint: "<m-id(s) or epic, and the goal>"
---

# Build squad

Load `qualify-lead` and `qualify-context`. $ARGUMENTS is the goal (in a client that leaves that
placeholder literal, the text of the invocation) — ideally Meegle ticket id(s) or an epic. If empty, ask. No ticket → create it with `meegle-ticket` first.

**A goal that touches one area is not a squad:** hand it to `programador` directly (or to that
area's engineer if it still needs design decisions).

## 1. Plan (main thread)

- Read the ticket; send the code-area reading to `lector` (Haiku) — the main thread reads only a
  short targeted range of a file it is about to edit or review (`CLAUDE.md`, token-saving pair).
- Break the goal into tasks per area with dependencies: migration → repository/service →
  screen; eval before a prompt swap.
- Decide who is needed: `principal-architect` only when there is a migration, a cross-module
  contract, a new vendor or a Meta permission; then, per task, `programador` when the task is decided (the architect's answer counts) and
  the area engineer only when it still needs design decisions.

## 2. Design gate (if the architect is involved)

Spawn `principal-architect` first with the tickets and your task breakdown: "Return the schema /
contracts / module boundaries the engineers must follow, any ADR needed, and risks. Do not write
product code." Its answer goes into every engineer's brief.

## 3. Build

Spawn the builders — one `programador` instance per decided task, an area engineer only for
an undecided one — **in one message** (parallel) when their paths are disjoint; in sequence
when one needs the other's output. Each brief (see `qualify-lead` §2) says: ticket, its tasks,
the architect's decisions, its paths only, "plan first, then implement; run `just ci-lint` and
the tests for your package; leave changes in the working tree; return files changed, tests run
and anything unresolved". `programador` preloads `qualify-context`, `qualify-dev-env`, `qualify-migration` and
`qualify-copy-es`; name any other skill the task needs in its brief. Area engineers preload
theirs through their agent definition. A client that does not preload: each one reads them, and
its role in `.agents/skills/<role>/SKILL.md`.

## 4. Review and deliver

- Read each diff; send problems back to the same subagent with `SendMessage` (or the client's follow-up tool).
- Cross-area seams (a service and the screen that calls it): give `lector` both diffs and ask it
  to find mismatches.
- Run `just ci-lint` and the tests of the changed paths (and `just test-db` if SQL changed)
  **through a subagent** that returns only the verdict and failing lines; the full suite is the
  PR's CI `test` job.
- Open the PR per `qualify-pr`; merge and deploy are the main thread's, per `qualify-pr` and
  `qualify-prod-ops`. Never publish or send for real.
- Synthesis: PR link(s), what was built and tested, what the founder must do before merging,
  open decisions, exact verification commands.
