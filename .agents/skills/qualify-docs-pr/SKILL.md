---
name: qualify-docs-pr
description: The short path to open and merge a Qualify PR that changes documentation ONLY (files under docs/ and the root README.md) — no local lint or tests, no UX review, no code review; the ticket, a green CI `test` job and `just merge` still apply. Use when a PR's whole diff is documentation, when asked to open or merge a docs PR, or when /qualify-docs-pr is typed. Not for CLAUDE.md, AGENTS.md, skills, agents, deploy/ or any PR that mixes docs with anything else (use qualify-pr).
---

# Qualify — documentation-only pull requests

Founder, 2026-11-30: a PR that only changes documentation does not go through the code path.
This skill replaces steps 4 and 5 of `qualify-pr`; its other steps still apply.

## 1. Gate: is it documentation only?

Run this first, and again if the PR head changes. It fails closed.

Before the PR exists:

```bash
files=""
git fetch -q origin main && files=$(git diff --no-renames --name-only origin/main...HEAD) || files=""
```

For an open PR (REST only; a rename reports both names):

```bash
pr=<number>
repo=repos/AttitudeFactory/Qualify
head=$(gh api "$repo/pulls/$pr" --jq .head.sha); echo "head=$head"
expected=$(gh api "$repo/pulls/$pr" --jq .changed_files)
listed=$(gh api "$repo/pulls/$pr/files" --paginate --jq '.[].filename' | wc -l | tr -d ' ')
files=$(gh api "$repo/pulls/$pr/files" --paginate --jq '.[] | .filename, (.previous_filename // empty)') || files=""
[ "$expected" = "$listed" ] || files=""
```

Then, in the same shell:

```bash
allowed='^(README\.md|docs/.+\.(md|html|png|jpe?g|webp|gif|svg|pdf))$'
rules='(^|/)(CLAUDE|CLAUDE\.local|AGENTS|SKILL)\.md$|(^|/)\.(claude|agents)/'
if [ -z "$files" ]; then echo "NOT DOCS-ONLY: empty or incomplete file list"
elif printf '%s\n' "$files" | grep -vE "$allowed"; then echo "NOT DOCS-ONLY: files above"
elif printf '%s\n' "$files" | grep -iE "$rules"; then echo "NOT DOCS-ONLY: agent rule files above"
else echo "DOCS-ONLY"; fi
```

Anything but `DOCS-ONLY` → stop and follow `qualify-pr` in full. No exceptions and no judgement
calls. In particular these are **not** documentation: `CLAUDE.md`, `AGENTS.md`, `SKILL.md`,
`.claude/**` and `.agents/**` at any depth, `docs/` included (they change how agents behave),
`deploy/**` (ships to the server), package `README.md` files (the Docker build copies them), data files under `docs/` such as `.csv`
(evals read them), and `mkdocs.yml`.

## 2. What is skipped

Do not run, and do not delegate:

- `just ci-lint`, `just ci-test`, `just test-db`, `just render-smoke`
- the `ux-designer` review
- the `review-agent` code review

In the PR description, in place of «Sugerencias de UX» and the review notes, write:
«PR solo de documentación (`qualify-docs-pr`): sin revisiones de UX ni de código, sin pruebas locales.»

## 3. What still applies

1. **Ticket, branch, commit, PR title and description:** `qualify-pr` steps 1–3 and 6–7.
2. **Read the diff once yourself.** The repo is public: no secrets, tokens, customer data, phone
   numbers or emails. If the text states facts about production or access, check that they match
   what was verified.
3. **CI `test` green.** `test` is required on every PR. On a docs-only PR, `ci.yml` skips lint
   and tests and `test` passes after the `scope` job alone (secret scan and generated-skills check) — except when the PR touches a file the
   tests read (the `tested` list in the `scope` job of `ci.yml`, e.g. `docs/design-system.md`),
   where the whole suite runs. A red `test` is a real failure: fix it. Never use
   `just merge --admin` from this skill.

## 4. Merge

As `qualify-pr` step 9: once `test` is green and the ticket update is verified, agents merge
without asking. Do not merge if the user asked only to open the PR or to wait, and hold it while
anything the description lists for before merging is still open.

1. Run the gate of §1 on the open PR.
2. `just merge <pr> --check-only`. If `test` is still running, say so; do not force it. The SHA it
   prints must be the `head` the gate of §1 printed; if not, the PR changed: run §1 again.
3. Update the Meegle ticket and read it back (`qualify-pr` step 8).
4. `just merge <pr>` — never `gh pr merge`.
5. Move the ticket to Done by hand, only if all its acceptance criteria are met.

**A docs merge can deploy production.** `deploy.yml` has no path filter: while the repo variable
`QUALIFY_AUTO_DEPLOY` is `true` or `merge`, every push to `main` deploys; with `daily`, the change
ships on the next scheduled run. Check it before merging
(`gh api repos/AttitudeFactory/Qualify/actions/variables/QUALIFY_AUTO_DEPLOY --jq .value`), tell
the user when the merge will deploy, and then verify as `qualify-prod-ops` says
(`just deploy-status qualify-prod`; report a failed deploy). Do not change the variable.
