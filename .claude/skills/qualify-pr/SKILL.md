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
6. **Open the PR over REST** (`gh api repos/AttitudeFactory/Qualify/pulls …` — GraphQL is blocked in cloud sessions): title ends in `(m-<id>)`, description starts with `Resolves m-<id>`, says why, what and how to verify, and anything the founder must do before merging (secrets, server prep, auto-deploy off).
7. **Move the ticket to RESOLVED by hand** (`get_transitable_states` → `transition_state`); Meegle's completion rules do not fire yet.
8. **Update the ticket before closing a PR** (founder, 2026-10-27). Before either merging or closing without merge, update the linked Meegle ticket with the final scope, current workflow status, PR link, validation results, and remaining work or limitations. Read it back to verify the update. Record the actual outcome; never mark undelivered work as completed. If the update cannot be verified, report that limitation and leave the PR open.
9. **Merge on green CI** (founder, 2026-10-23; confirmed 2026-12-21). Once CI is green and the ticket update of step 8 is verified, agents merge with `just merge <pr>` without asking — never with `gh pr merge` directly, and never by enabling auto-merge. **Hold the merge while anything the description lists for before merging is still open** (secrets, server prep, auto-deploy off; `qualify-prod-ops` rule 3): a merge can deploy. **Contingency only — never routine:** `just merge <pr> --admin` with red or missing checks is for when production is down or degraded and the PR is the fix, or an unrelated/flaky red check blocks an urgent fix (if checks are missing, run `just ci-test` and `just test-db` locally first); it needs the explicit authorization of a repository administrator, any of them (founder, 2026-12-23), the PR states why and the founder is told right after. Deploying after the merge follows `qualify-prod-ops`.
10. In a squad, only the lead opens the PR; teammates leave changes in the tree.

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
using `just merge <pr> --admin` forces it and leaves a comment on the PR. Before the merge it
also runs **`just migration-guard`** (m-24971869), which `--admin` does **not** bypass: if the PR
adds a migration whose number `main` already has (or whose file name does not match its
`revision`), whose first `down_revision` is not `main`'s head(s) (main moved on since CI ran), or
if it edits or deletes a migration already on `main`, it refuses — merge main into the branch and
renumber or write a new migration (`qualify-migration`). `just merge <pr> --check-only` runs the
whole gate without merging; `git fetch origin && just migration-guard origin/main..HEAD` checks a local branch (it refuses a
base that is behind origin).
Then comes **`just architecture-guard`** (m-25397998): CI never runs on `main`, so it runs
`test_module_cycles.py` and `test_ui_database_sanctity.py` on the PR combined with today's `main`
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


### CI (GitHub Actions, since 2026-10-05; minutes cut 2026-10-15)

Triggered by `pull_request` → `main` (never on drafts) and `workflow_dispatch`. **`ci` does not run on push to `main`**: the PR already passed the same gate and `just merge` refuses a red PR. Only `render` (when `packages/render/**` changes), `sonar` (opt-in), `cache-prune` and `deploy` react to pushes to main. Older runs of the same PR are cancelled. Only a non-draft PR event publishes the check named `test` (the required one); a manual dispatch skips gitleaks and tests the branch head, so its job is `test (manual)`, and a draft's `test (draft)`. **Budget: GitHub Free from 2026-11 = 2,000 Actions min/month, every job billed rounded up to the whole minute** (the org is on GitHub Enterprise, 50,000 min, until then). 2026-10-01..15 measured **4,294 billed min (~8,600/month) with 94 merges** — mostly short jobs paying a full minute each, CI repeated on main, Docker on every PR and a deploy per merge. Hence the shape below: one blocking **workflow**, Docker/Node/security only when their inputs change, Claude review on demand, and deploys that follow the repo variable `QUALIFY_AUTO_DEPLOY`. **`ci` runs in parallel since 2026-12-20**: as one job it took 22-30 min and hit its timeout. The repo is **public today, where standard runners cost no minutes**; if it goes private again, each run bills 14 jobs, ~50 min in all (estimate). With `offline` in 4 shards and `db` in one job a run took ~14 min (13 of them `db`, 2026-12-23); since then `offline` runs in 8 shards (4 shards with pytest-xdist were no faster, 2026-12-24) and `db` in 3, each `db` shard with its own Postgres and Redis and, inside it, 4 pytest-xdist workers with one database and one Redis db each (`testing/testdb.py`; some tests search across every business: never two workers on one database). A `db` test must therefore not depend on another file having run first, and parametrize ids must be the same, in the same order, in every process (no `uuid4()` or clock in them; `sorted()` over anything that comes from a set). On a docs-only PR only `scope` and `test` run. «Re-run failed jobs» repeats the red ones plus `test` and keeps the other shards' results. Every job has a timeout, uv, npm and Docker layers (`render`, `deploy`; not `images`) are cached, nothing uploads SARIF (needs Advanced Security). All actions are pinned to commit SHAs; Dependabot (`.github/dependabot.yml`, weekly, grouped) bumps uv, npm (`packages/render`), actions and the render Dockerfile base image.

| Workflow / job | Runs | What | Blocks? |
|---|---|---|---|
| `ci` / `scope` → `lint`, `offline-1..8`, `db-1..3` → `test` | every non-draft PR event (not on main) | `scope`: docs-only? + gitleaks over the PR's own commits + `python3 infra/agents/sync.py --check` (`.agents/skills` and `.codex/agents` match their sources: edit in `.claude/skills` and run `just agents-sync`). `lint`: `ruff check --output-format=github` (inline annotations) + `ruff format --check` → import + dry-compile the whole Reflex app (`just ci-compile`, no bun/network; pytest never loads `Qualify/Qualify.py`) → counts the offline and `db` suites (one `--collect-only`). `offline-N`: `pytest -m "not integration and not db and not slow"` + `--cov` over its share of the files (`.github/scripts/ci_shards.py`). `db-N`: its own Postgres 16 + Redis 7 service containers: `alembic upgrade head` → `downgrade base` (must leave no revision) → `upgrade head` → `pytest -m db -n 4 --dist loadfile` over its share of the files that can hold `db` tests (`ci_shards.py --db`: `*_db.py` or a file that writes `mark.db`; never add the marker from a conftest). `test`: all of them green and the shards of each matrix ran exactly the tests `lint` counted → combined coverage (artifact, step summary, sticky PR comment via `.github/scripts/coverage_summary.py`) | **yes**, through `test`, the one required check (coverage % informs only; reversibility is a gate, ADR 27; gitleaks fails on a real secret; stale generated skills fail) |
| `images` / `docker-deploy` | PR touching what the **build** depends on (`deploy/**`, `.dockerignore`, `pyproject.toml`/`uv.lock`/member manifests, `rxconfig.py`, `reflex.lock/**`) — **not** plain code PRs (`Qualify/**`, `packages/*/src/**`: `test` covers the code, and a build that breaks in `deploy` keeps the previous release live) and **not** on main | builds `deploy/Dockerfile` `web` + `app` (`push: false`) with the runner's own Docker and **no layer cache**: exporting one cost more than it saved (figures in the workflow), validates both Caddyfiles, then smoke: Reflex backend `/ping` 200 and Caddy serving `/`, `/login`, a dynamic route | **yes, when it ran** |
| `render` / `node-render` + `docker-render` | PR or main touching `packages/render/**` | `npm ci` + `npm run typecheck` (Node 22); `docker build` with `push: false` | **yes, when they ran** |
| `render` / `brand-still-layout (…)`, ten parallel parts | as above but **not on a push to main** (the PR already drew them), after `docker-render` | draws every layout of the recipe library in the built image and checks what was measured (`packages/render/scripts/brand-still-layout.mjs`, two of its twenty parts per job) | **yes, when they ran**: any part red, cancelled or running stops the merge, and so does a part that has not reported once `docker-render` ran |
| `deploy` / `resolve` → `images` → `deploy` → `notify` | manual (`workflow_dispatch`), plus on its own per the repo variable `QUALIFY_AUTO_DEPLOY`: `merge` (or `true`) = every push to main; `daily` = 07:23 UTC, the tip of main only if GHCR has no image for it yet; anything else = manual only | builds + pushes `ghcr.io/attitudefactory/qualify-{app,web,deploy}:<sha>` (arm64), ssh with a forced-command key that can only send `deploy <sha>` → `deploy/server-deploy.sh` (pull; migrate → up) + external smoke; `notify` posts a Lark card (outcome, commit/PR/author, trigger, stage durations, failed step) to Qualify-devs (`DEVOPS_WEBHOOK_URL`, optional `DEVOPS_WEBHOOK_SECRET`; `.github/scripts/deploy_notify.py`) | n/a (deploys, does not gate) |
| `cache-prune` / `codeql-databases` | push to main; manual (dry run by default) | keeps the 2 newest CodeQL databases per language in the Actions cache (10 GB for the whole repo; each merge adds ~500 MB) and deletes the older ones (`.github/scripts/prune_codeql_cache.py`; run it locally for a dry run). ~1 billed min per merge if the repo goes private | no |
| `security` / `sast`, `deps`, `repo` | weekly (Mon 06:17 UTC) on main, manual, and PRs touching dependencies, workflows, `deploy/**`, `infra/**`, Dockerfiles | semgrep + bandit (medium+); `pip-audit` over `uv export` (never `ml`) + `npm audit` high+; `trivy fs` + `gitleaks git` over the **full** history | trivy/semgrep/bandit/audits no (summary + artifact); **gitleaks yes** (redacted — rotate, then purge or allowlist in `.gitleaks.toml`) |
| `review` / `Claude auto-review` | **on demand only**: add the label `claude-review` to the PR (remove + re-add for another pass); `@claude` in a comment for anything else | review by Claude | no |
| `sonar` / `scan main` | push to main (code paths), only with the repo variable `SONAR_ENABLED=true` + secret `SONAR_TOKEN` | SonarQube Cloud (`sonarcloud.io`, ADR 40; free while the repo is public, where standard runners cost no minutes) | no |
| `code-graph` / `build` | schedule 11:17, 16:17, 21:17 UTC (06:17, 11:17, 16:17 Colombia) + manual (`just graph-build [true]`); **not** on push | skips in ~1 billed min if the published graph is already main's tip; else `uv tool install graphifyy==<GRAPHIFY_VERSION in dev/code-graph-sync.py>` → `graphify update .` → node-count guard → `code-graph.tar.gz` + `code-graph.json` swapped into the fixed prerelease `code-graph` (tag never moved, never latest). ~6 billed min per build (estimate), worst case ~560 min/month. Clients: `dev/code-graph-sync.py` (SessionStart hook, `just graph-sync`) | no |

Reproduce locally: `just ci-lint`, `just ci-test`, `just test-db` (needs `just up`), `just audit`. Reading a run: `gh run list --workflow ci --limit 5`, `gh run view <id>` (job list + durations), `gh run view <id> --log-failed` (only the failing steps), `gh run watch <id>`; scanner findings live in each run's **Summary** tab and in the `sast-reports` / `dependency-audits` / `repo-scans` artifacts. The `ml`/torch group is never installed in CI — `packages/models/tests` is not part of the gate (R11(b) above).
