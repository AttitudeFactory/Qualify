---
name: qualify-pr
description: How a change reaches main in Qualify — Meegle ticket, ticket-linked branch, local CI checks, mandatory code review, UX review only for UI/UX changes, PR title and description, ticket transitions, merge gate and Actions budget. Use before opening any PR, when CI fails, when reading a run, or when touching .github/.
---

# Qualify — from change to pull request

## The procedure (every agent, every PR)

**Documentation-only PRs** (founder, 2026-11-30): when the whole diff passes the gate in the
`qualify-docs-pr` skill, follow that skill instead of steps 4 and 5 — no local checks, no UX
review, no code review.

1. **Ticket first.** Find or create the Meegle ticket with the `meegle-ticket` skill (format: `docs/formato-tickets-meegle.md`). No ticket, no PR.
2. **Branch** `<type>/m-<id>-<slug>` off an up-to-date `origin/main` — the id must be right before the first push. Never commit or push to `main`.
3. **Conventional Commits in English**; end commit messages with the attribution line the session gives you.
4. **Checks before opening:** `just ci-lint` and the tests of what changed (`uv run --no-sync pytest <paths>`); the full offline suite runs in the PR's CI `test` job, not locally (`qualify-lead` §1). CI has no ffmpeg and skips the video tests that need it: for a video change, run those locally. Also `just test-db` (needs `just up`) if SQL changed; `just render-smoke` / `npm run typecheck` if `packages/render` changed.
5. **Independent reviews before creating or publishing a PR**, on the final merge diff: the **code** review (`review-agent` skill) is mandatory on every PR except documentation-only ones (`qualify-docs-pr`) (founder, 2026-10-27); the **UX** review (`ux-designer` subagent) is mandatory **only on a PR with UI/UX changes** (founder, 2026-12-24). CI and the author's self-review do not replace a review that applies. Report unavailable capabilities explicitly instead of silently skipping a review; record any scope limitation.
   - **UX:** a PR has UI/UX changes when it alters what a client sees, reads or does in the app or in a message: screens, styles, flows and images (e.g. `Qualify/**`, `assets/**`), or text a client or their customers read (e.g. strings in `packages/api` and `packages/creative`: errors, emails, WhatsApp and DM messages). The paths are examples; the visible effect decides. The look of generated pieces (`packages/render` templates; recipes, fonts and effects in `packages/creative`) does not count by itself; text the app shows does. A change there with no visible effect (tests, internal refactor) does not count; if in doubt, run it. Without UI/UX changes, skip it and write «Sin cambios de UI/UX» in the description instead of «Sugerencias de UX». When it applies: run locally, never in GitHub Actions, with the agent's browser, copy, mobile and accessibility checklist. **Always show its suggestions to the founder in the same turn**, and paste them into **«Sugerencias de UX»** in the PR description, each marked *aplicada* or *pendiente* with the reason. Suggestions never block; no findings means «Sin sugerencias».
   - **Code:** delegate a read-only review to the `revisor` subagent (it preloads `review-agent`; `general-purpose` with that skill only if `revisor` is missing; a client without these agent types: any read-only worker running `review-agent`); compare against the merge base of the target branch and check the full diff, tests and callers. Resolve confirmed defects, rerun affected checks, and record outstanding findings and limitations in the PR description. Re-review any material fixes before opening the PR.
   - These reviews do not replace the user's authorization to publish a PR.
6. **Open the PR over REST** (`gh api repos/AttitudeFactory/Qualify/pulls …` — GraphQL is blocked in cloud sessions): title ends in `(m-<id>)`, description starts with `Resolves m-<id>`, says why, what and how to verify, and anything the founder must do before merging (secrets, server prep, auto-deploy off). A diff that touches `Qualify/` or `assets/` also needs the «Pantalla» section (below).
7. **Move the ticket to RESOLVED by hand** (`get_transitable_states` → `transition_state`); Meegle's completion rules do not fire yet.
8. **Update the ticket before closing a PR** (founder, 2026-10-27). Before either merging or closing without merge, update the linked Meegle ticket with the final scope, current workflow status, PR link, validation results, and remaining work or limitations. Read it back to verify the update. Record the actual outcome; never mark undelivered work as completed. If the update cannot be verified, report that limitation and leave the PR open.
9. **Merge on green CI** (founder, 2026-10-23; confirmed 2026-12-21). Once CI is green and the ticket update of step 8 is verified, agents merge with `just merge <pr>` without asking — never with `gh pr merge` directly, and never by enabling auto-merge. **Hold the merge while anything the description lists for before merging is still open** (secrets, server prep, auto-deploy off; `qualify-prod-ops` rule 3): a merge can deploy. **Contingency only — never routine:** `just merge <pr> --admin` with red or missing checks is for when production is down or degraded and the PR is the fix, or an unrelated/flaky red check blocks an urgent fix (if checks are missing, run `just ci-test` and `just test-db` locally first); it needs the explicit authorization of a repository administrator, any of them (founder, 2026-12-23), the PR states why and the founder is told right after. Deploying after the merge follows `qualify-prod-ops`.
10. In a squad, only the lead opens the PR; teammates leave changes in the tree.

## Screen PRs: the «Pantalla» section (founder, 2026-12-31, m-25456134)

Any PR that changes a file under `Qualify/` or `assets/` (tests aside) puts this in its body;
`just merge` refuses it otherwise (`dev/screen_pr.py check <pr>` says what is missing):

```markdown
## Pantalla
- Vista a 360 px: sí — <estados vistos>
- Escrito por: <agente o persona>
- Componentes: <los usados>; del kit habría servido mejor: <cuál, o «ninguno»>
```

A `fix` PR adds:

```markdown
- Origen: <#PR que metió el error, m-<id>, o «no se sabe»>
- Lo encontró: <cliente | fundador | equipo | agente | prueba automática>
- Lo habría atrapado: <probar la pantalla | dibujarla antes | prueba automática | nada de eso>
```

- **Look before writing it:** open the changed screen in the running app at 360 px (with `just app`
  up, `just shot /ruta` saves a capture) and go through what applies: empty, error, long text,
  keyboard or panel open, first tap, back. List what was seen and what was not. `no — <motivo>` and
  `no aplica — sin efecto visible` are valid; an invented `sí` is not.
- **Componentes:** what the screen uses and which kit component would have fit better, if any
  (`qualify-ui` catalog); `just merge` does not require this line.
- **Origen:** find the PR that introduced the broken lines (`git log -L` or `git blame`, then its
  merge commit). «no se sabe» only after looking.
- The check only sees that the lines are written, not that they are true.
- The weekly report counts these lines (`dev/screen_pr.py report`).

## Reference (moved from CLAUDE.md on 2026-10-22)

### Merging to `main` — the rule and the gate

**Agents merge once CI is green, without asking** (founder, 2026-10-23; confirmed 2026-12-21),
after updating and reading back the linked Meegle ticket (step 8).
**Founder's rule (2026-10-05): nothing merges to `main` with CI red.**
GitHub enforces it too: the repo is public and the
ruleset «main: CI verde para mergear» is active (verified 2026-12-20; requires a PR and `test`, only repo admins bypass).
Agents' gate is `just merge <pr>`, which also covers what the ruleset does not: it refuses unless `test` is green (a skipped `test`, a draft's, does not count) and no other job of `ci` is red or running, and — **only when they reported** —
`docker-deploy`, `node-render`, `docker-render` and every part of `brand-still-layout` too (they live in path-filtered workflows that
start no runner on PRs that do not touch their inputs); a separately authorized contingency
using `just merge <pr> --admin` forces it and leaves a comment on the PR. It also refuses a screen PR
without its «Pantalla» section (above); `--admin` warns, goes on and says so in the comment. Before the merge it
also runs **`just migration-guard`** (m-24971869), which `--admin` does **not** bypass: if the PR
adds a migration whose number `main` already has (or whose file name does not match its
`revision`), whose first `down_revision` is not `main`'s head(s) (main moved on since CI ran), or
if it edits or deletes a migration already on `main`, it refuses — merge main into the branch and
renumber or write a new migration (`qualify-migration`). `just merge <pr> --check-only` runs the
whole gate without merging; `git fetch origin && just migration-guard origin/main..HEAD` checks a local branch (it refuses a
base that is behind origin).
Then comes **`just architecture-guard`** (m-25397998): CI never runs on `main`, so it runs
`test_module_cycles.py`, `test_ui_database_sanctity.py` and `Qualify/test_design_debt_guard.py`
(UI debt caps: two green PRs lowering one cap merge cleanly and break it) on the PR combined with today's `main`
(only when the PR changes a `.py` file). It refuses if they fail or if it cannot run (no network,
merge conflict, git older than 2.38, a PR from a fork, whose code never runs locally); `--admin`
warns, goes on and says so in the PR comment.
Before opening a PR: `git fetch origin && just architecture-guard origin/main..HEAD`.
**Agents merge through `just merge`, never `gh pr merge` directly.** The recipe talks to GitHub over REST only (`gh api`): Claude Code cloud sessions have `gh` authenticated through an injected token but **GraphQL is blocked there**, so `gh pr view/checks/merge/comment` fail in the cloud while `gh api` works — keep any new gh tooling on REST. The ruleset's definition
is `infra/github/ruleset-main.json` (`just protect-main`).

### Every PR carries its Meegle ticket number

**Rule (2026-10-20): every PR names the Meegle ticket it delivers as `m-<work item id>`** — the
id is the number in the ticket URL (`…/issue/detail/24789646` → `m-24789646`; Cmd+Shift+C on the
ticket copies it). It goes in three places:

- **branch**: `<type>/m-<id>-<slug>` (`feat/m-24789646-dm-propuesto`);
- **PR title**, at the end: `feat(conversations): DM drafts from comment intents (m-24789646)`;
- **PR description**: `Resolves m-24789646` — the keyword is what lets the merge move the ticket.

Meegle is the only tracker (Linear is retired); no ticket → create or find one first, never open
the PR without it. **Create it with `/meegle-ticket`** (`.claude/skills/meegle-ticket/`, project skill:
every Claude Code session on this repo has it), in the format of `docs/formato-tickets-meegle.md`. Several tickets: `Resolves m-111, m-222`. Agents follow the same rule.

Why it matters: the Meegle **GitHub plugin** (Space configuration → Plug-ins → GitHub) receives
this repo's `pull_request`/`push` webhooks. `m-<id>` (or `f-<id>`, any case, anywhere in branch,
commit, title or description) **links** the PR to the ticket — it shows under the ticket's GitHub
tab. A completion rule is configured — **PR opened → `RESOLVED`** (review; planned rename «To Be
Reviewed») and **PR merged → `Done`**, the latter meant to be driven by `close|fix|resolve` (+ `-s`,
`-d`, `-ing`) followed by `m-<id>` — **but as of 2026-10-20 no completion rule moves anything**.
Measured on PRs #168, #169 and #170: the PR linked to the ticket and Meegle received every event
with 200, yet nothing moved — not Issues (rule on statuses; ticket in Backlog or In Progress; with
`m-<id>` or a bare number) and not Features (rule «PR merged → complete Backend Development» on the
node-driven Product Feature Request template, two test Features sitting in that node, with the
custom link pattern `[0-9]+` and again after setting it to `m-[0-9]+`; per-item «Upgrade Template»
changed nothing visible). Until Meegle fixes or explains it, **move the ticket by hand** (In
Progress → review → Done) when the PR opens and merges. The custom link pattern is now `m-[0-9]+`,
matching the documented syntax. Branch and commit links cannot be edited afterwards, so get the id right
before the first push. Reference: https://meegle.com/b/helpcenter/product/integration-github

The other direction is a GitHub **autolink** (repo Settings → Autolink references, id `18004011`):
every `m-<id>` in a PR title, description, comment or commit renders as a link to
`https://project.larksuite.com/5h2wsx/issue/detail/<id>`. It only resolves **Issues** (Features
live under `/story/detail/`), and GitHub offers autolinks on private repos only on paid plans, so
it may stop rendering once the org is back on GitHub Free (2026-11) — the Meegle side keeps working.

### CI

The full reference is [`references/ci.md`](references/ci.md): every workflow and job, what triggers it,
what blocks, the shards, the caches and the minutes. **Open it before touching `.github/`, adding a job
or a `db` test, or when a CI failure is not explained by its own log.** For everything else:

- `test` is the one required check. `just merge` also stops on any other red `ci` job, and on
  `images` or `render` when they ran. CI does not run on drafts or on push to `main`.
- `e2e-chat` (browser tests, `just e2e-chat`) runs on PRs that touch chat screens, as two parallel
  jobs, `box` and `others` (`just e2e-chat-box`, `just e2e-chat-others`). It is informational:
  `just merge` does not wait for it, so **look at both before merging**. Every chat or reply screen
  fix adds its test to the group (one of the two lists in the `justfile`; a new file also goes in the
  `paths` of `.github/workflows/e2e-chat.yml`).
- Reproduce locally: `just ci-lint`, `just ci-test`, `just test-db` (needs `just up`), `just audit`.
- Read a run: `gh run list --workflow ci --limit 5`, `gh run view <id>`, `gh run view <id> --log-failed`
  (only the failing steps). Scanner findings are in the run's **Summary** tab.
