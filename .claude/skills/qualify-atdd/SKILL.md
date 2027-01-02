---
name: qualify-atdd
description: Acceptance tests before code (shift-left, ATDD, BDD) in Qualify, on trial with 5 features. Turns a plan, story, epic or design into Gherkin scenarios, the selector contract developers must honour, and RED acceptance tests in the qualify-automation repo, by coordinating analista-bdd, arquitecto-atdd and datos-mocks. Use without being asked when a feature that adds a new screen or flow enters planning, to propose it for the trial before the plan is approved; not for small fixes. Also when asked by name, or for Gherkin, test ids or an E2E skeleton.
---

# Qualify — acceptance before code

**On trial** (founder, 2027-01-01): first with 5 features, then the founder decides whether it stays.
The plan of a trial feature is not ready for development until it carries the three blocks of
«Output». Other plans keep their usual acceptance criteria.

## The trial

- **Which ones:** the next 5 features that add a new screen or a new flow. Small fixes stay out, and
  so does m-25386973, the rehearsal.
- **Who decides:** when such a feature enters planning, propose it without being asked: «Esta sería
  la N de 5». It counts only with the founder's yes; with a no, plan it the usual way.
- **Where it is counted:** the Meegle ticket m-25463387, one comment per feature that starts
  `Piloto N de 5 · m-<id>`, added at the yes so that two sessions do not take the same number. N is
  the number of those comments plus one; other comments do not count. If the ticket cannot be read,
  say so instead of guessing N.
- **Its result** goes in a second comment when the feature is merged, `Resultado N de 5 · m-<id>`:
  errors found before the merge, errors that appeared after it, and the extra time it took. Write
  what was measured, or `sin medir`.
- **After the fifth:** start no sixth. Show the founder the table with the five, its late errors
  brought up to date, and ask: make it permanent, adjust it or drop it. Then change this section,
  `CLAUDE.md` and the docs that name it.
- Asked for by the founder on other work, the skill is used and does not count.

## Within a trial feature

- **Applies:** everything in it that adds or changes behaviour someone can observe.
- **With many stories:** scenarios for the feature's main path now; the full output
  for each story when that story is planned, not all at once.
- **No screen** (API, worker, migration): scenarios yes, observed through the API, the database or
  the message that goes out. Block 2 says `No aplica: sin pantalla`. The RED tests are pytest tests
  in Qualify, next to the module.
- **Nothing observable** (refactor, docs, CI): one line, `Sin escenarios: <motivo>`, and go on.

## Where each thing lives

| Thing | Place |
|---|---|
| Scenarios and selector contract | The Meegle ticket (`docs/formato-tickets-meegle.md`, «Escenarios y contrato de pantalla») |
| The attributes of the contract | `Qualify/`, written by whoever builds the screen |
| RED tests, page objects, seed data | The private repo `AttitudeFactory/qualify-automation`, usually cloned at `~/dev/qualify-automation`; if it is missing, say so and return the code in the plan |
| `tests/e2e/` in Qualify | Regression tests that already exist: keep them passing, and update them when the plan changes what they check. A scenario already covered there is cited (`path:line`), not written again; a new one goes to `qualify-automation`. Exception: a fix on a chat or reply screen adds its test here, to the `e2e-chat` group that CI runs (`qualify-pr`) |

Qualify is a public repository: nothing private goes into a scenario, a test or sample data. Use
invented businesses, never a real client's name, phone or message.

## Procedure

0. **Is it already built?** Look in the code, `tests/e2e/` and the ticket before writing anything. If
   all of it exists, say so with `path:line` and stop: there is nothing to plan. If part of it does,
   only the missing part gets scenarios and RED tests. If the work has no ticket, create it with
   `meegle-ticket`; its id names the branch.
1. **`analista-bdd`** first. Brief: the plan or ticket in full, and who asked for it. It returns
   numbered scenarios (`E1`, `E2`…) and the open questions.
2. **Settle the questions** before going on. Answer those the signed decisions, the docs or the code
   already answer. Take the rest, the ones that change behaviour, to whoever asked for the work, in
   one message. Never invent a business rule to fill a gap. If nobody can answer now, mark the
   scenario `PENDIENTE` and write no test for it.
3. **`arquitecto-atdd` and `datos-mocks` in parallel**, both with the settled scenarios. The
   architect writes the contract and the skeleton; the other one specifies the data and the fakes.
4. **Reconcile:** every scenario has a test and its data; every locator in a test is in the
   contract; every name in the contract matches the approved drawing and `qualify-copy-es`.
5. **Deliver the output with the plan**, and put blocks 1 and 2 in the ticket.

In plan mode nothing can be written to disk: the skeleton goes in the plan as text and is created in
`qualify-automation` once the plan is accepted. If one of the three agents is not in the session's
list, use `general-purpose` with its `.claude/agents/<name>.md` as the charter and the `model` that file
names; never skip the step.
A client that cannot delegate applies the three roles in order and says so.

A new screen still needs its drawing approved first (`formato-tickets-meegle.md`, «Dibujo de
pantalla»). Each hard case drawn is a scenario.

## Output (Spanish, always these three blocks)

````markdown
## 1. Escenarios (Gherkin)
```gherkin
# language: es
Característica: <lo que el dueño logra>

  @feliz
  Escenario: E1 · <resultado en una frase>
    Dado <situación de partida>
    Cuando <una sola acción>
    Entonces <lo que se ve>
```
Preguntas abiertas: <o «ninguna»>

## 2. Contrato de pantalla para developers
| Elemento | Cómo lo busca la prueba | Estados obligatorios | Escenarios |
|---|---|---|---|
| Botón aprobar | `role=button`, nombre «Aprobar» | `disabled` mientras guarda | E1, E3 |

## 3. Pruebas en RED
Rama de `qualify-automation`, archivos, datos y fakes que usa, el código del esqueleto y el
resultado de la corrida en RED (o «sin correr: <motivo>»).
````

## Rules for scenarios

- Observable behaviour only: what the person does and sees. No tables, functions, endpoints or
  selectors.
- One `Cuando` per scenario; it can run alone, in any order.
- Cover the happy path, the edge cases and the errors. For anything that charges, sends or
  publishes, each applicable case of «Qué pasa si falla» is a scenario.
- Few and sharp. More than about 10 for one story means the story should be split.
- Nothing a model wrote is sent or published without a person approving it: if the plan touches
  that, one scenario proves it.

## Rules for the contract

The app is located today by role and accessible name, and has no `data-testid` (checked
2027-01-01). Keep that order of preference, it also protects accessibility:

1. ARIA role + accessible name (`get_by_role("button", name="Aprobar")`), or the field's label.
2. `data-testid` only when 1 cannot point at one single stable thing: repeated cards, containers,
   charts, text that changes with the data. In Reflex: `custom_attrs={"data-testid": "drafts-card"}`.
   Name: `<screen>-<element>`, English, kebab-case, no position and no database id.
3. Never a new dependency on a CSS class, DOM position or generated id. Older tests use some
   classes: leave them. For an element that already exists, use what it has today; adding a test id
   to it is a change for the developer, listed as such in the contract. A field with no accessible
   name is the same case: the contract asks for its label, and until then the test uses the
   hand-written id it has.

Each row also fixes the states a test waits for: loading (`role="status"` or `aria-busy`), error
(`role="alert"` with its exact text), empty, disabled. Changing a name or attribute in the contract
means changing the test in the same piece of work.

## Rules for the tests

- Python, pytest and the Playwright already in `qualify-automation`. No new framework, no
  `pytest-bdd`: the scenario id in the test name is the link (`test_e1_…`).
- They live in `acceptance/` (`acceptance/pages/` for page objects; the first story creates it), apart
  from `tests/`, which tests that repo itself. Run: `uv run pytest acceptance -k <area>`.
- Only against the throwaway stack (`qa build --repo <Qualify> --ref <SHA>`, `qa up`, `qa check`,
  `qa seed --users 1 --run-id <the RUN_ID of acceptance/conftest.py>`; then `qa down`), never production. `checks.check()` runs before the first test. Each
  scenario runs at 360 px (phone) and 1280 px (desktop).
- **One stack per machine.** Every worktree shares its containers and port 18080. Before `qa up`, run
  `docker ps -a --filter label=com.docker.compose.project=qualify-automation`. If it lists something
  you did not start, it belongs to another session: do not run `up` or `down`, wait or say so.
- Reuse `acceptance/conftest.py`: isolation check, one seeded business, a logged-in page per width,
  and a screenshot of each failure when `QA_SHOTS_DIR` is set. It was first written for m-25386973;
  if it is not in that repo's `main` yet, look for it in its open branches before writing another.
- **Fakes go on the server, not in the browser.** Reflex talks to its backend over a websocket, so
  mocking browser requests does not isolate a screen. Use the provider fakes of the `safe.env` of
  `qualify-automation` and the seed in `inside/seed_inside.py`. That file is a copy of Qualify's
  `dev/safe.env` and falls behind: compare them first, and update the copy if a switch is missing.
  `page.route` is only for what the browser itself downloads (images, video). A fake that does not
  exist yet is work for Qualify and goes in the plan as a prerequisite.
- **RED for the right reason:** run it against `main` and see it fail because the behaviour is
  missing, not because of a broken import, login, seed or locator. So each test asserts the steps
  before the missing one, and an `ERROR` is not a RED.
- **Guards:** a scenario that already passes stays only if it protects what the change could break
  (`Sin cambios, «Cancelar» cierra sin preguntar`). Its docstring says `GUARD` and it is reported
  apart; it does not count as RED. Any other test that passes before the code exists proves nothing:
  fix it or drop it.
- **GREEN is not the end.** The review of the code may find a case no scenario covers. Add the
  scenario, see it RED against the commit that has the bug, then fix it. On m-25386973 the first
  version passed all its tests and still did nothing on an approved piece.
- Run the two widths at the same time, after one `seed`: `uv run pytest acceptance -k movil` and
  `-k escritorio`. They share one business, so a test that changes data uses its own piece per width;
  if it cannot, run one width after the other.

## Definition of done

1. The RED tests wait in their own `qualify-automation` branch, `test/m-<id>-<slug>`; its `main`
   stays green. No `skip` or `xfail` to hide them.
2. The developer builds until they are GREEN against the Qualify branch's commit. They may fix a
   test that is wrong, never weaken an assertion to pass; a changed behaviour changes the scenario
   in the ticket first, with the yes of whoever asked.
3. The Qualify PR says it under «Verificación»: the commit tested, then one line per scenario,
   `E1 → test_e1_… → pasa (360 y 1280)`. A criterion that is not a behaviour (a measurement, a row
   in the database) gets its line too, with its evidence. The ticket links both PRs. Merge the
   tests' PR right after Qualify's.
4. Without a screen, the tests go in the Qualify PR itself, next to the module: points 1 and 3 apply
   without the second repo and without widths, and CI runs them.
5. Before the merge, the tests of `qualify-automation` run on a machine with Docker: no PR runs them
   and `just merge` does not check them. If they were not run, the PR says so and the ticket is not
   done. Once both PRs are merged, `sanity-check.yml` of `qualify-automation` runs them twice a day
   against Qualify's `main` and posts to Qualify-devs.
