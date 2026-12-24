---
name: meegle-altas
description: "Qualify's client onboarding («Alta de cliente») run from Meegle: how to operate an alta, configure the plugin/item type, push its secrets to prod, diagnose a failed invite (webhook inbox, Resend, Open API errors like 20006), replay an event without double-emailing, and file Meegle tickets the house way. Use whenever the task touches the Alta de cliente item, the Meegle plugin MII_AFCA1DEF3E56063B, qualify_api.meegle, the invite email/Resend sender, or 'dar de alta a un cliente'. Complements the generic `meegle` skill (CLI/MCP CRUD, MQL), which knows nothing of this."
---

# Altas de cliente desde Meegle — playbook

Measured live in production on 2026-10-21 (first real alta, «Raul Dev Games», item `24823037`).
Architecture and decisions live in `docs/plan-altas-meegle.md` (§2 item, §3 wiring, §7 runbook) and
`docs/despliegue-hetzner.md` §9 (Resend). This skill is the **operational know-how those docs do not
carry**: where things are in the UIs, what breaks, and the safe order of operations. Read the
filesystem before trusting any id below; re-measure if something does not match.

The generic `meegle` skill (installed at `~/.claude/skills/meegle`, or `~/.agents/skills/meegle` for other clients) covers CRUD/MQL/transitions
through the CLI/MCP. Do not confuse its write formats with the Open API the engine uses (see §4).

## 1. The map (ids)

| Thing | Value |
|---|---|
| Space «Qualify» | `project_key 6ad251e7ce655b7ed3a0e9b4`, `simple_name 5h2wsx` |
| Web host for links | `https://project.larksuite.com/5h2wsx/…` (Issues `/issue/detail/<id>`, Features `/story/detail/<id>`, Altas `/alta_cliente/detail/<id>`) |
| Type «Alta de cliente» | `6ad27a818d034c2af89a26d1` (api name `alta_cliente`), node flow |
| Nodes | Start → **Datos** → **Invitada** → **Registrada** → Kit de marca listo → Primera publicación (last two are completed by hand today) |
| Fields a person fills | Correo `field_29cd26` · Nombre de la persona `field_c8031e` · Nota personal `field_3282f4` (name = the business) · **Canal** `field_926885` (select: Instagram `__1xmw_a1`, TikTok `1vacrknc8`) · **Cuenta de Instagram** `field_dbfee5` (identifier retained under its original name during rollout; m-24882931). Legacy «Instagram / TikTok» `field_7ec111` also exists — **unused, never read by Qualify** |
| Fields Qualify writes | Estado Qualify `field_4c0e3a` · Enlace `field_030caa` · Vence `field_e41757` · Registrada el `field_2428e7` · Tenant `field_79b2e5` · Qualify ref `field_bad786` (= `signup_invites.id`) |
| Estado Qualify options | pendiente `nn3fbfvn_` · invitada `wfs1n6zlv` · entregada `02oruntuu` · abierta `0ogw11wex` · rebotó `6kw6hd1cl` · registrada `g8fvke61g` · vencida `7rpgqmjod` · error `sl5hpvl2l` |
| Acting user (`X-User-Key`) | Herwin `7697105028321938981` (until the «Qualify bot» member of D1 exists) |
| Plugin | `MII_AFCA1DEF3E56063B`, https://project.larksuite.com/openapp/MII_AFCA1DEF3E56063B (v1.0.0, Launched, org) |
| Callbacks | Meegle → `https://app.qualify.la/api/meegle/events`; Resend → `https://app.qualify.la/api/mail/resend` |

The engine resolves fields/nodes **by display name** (`SchemaResolver`), so renaming a field or node in
Meegle breaks it (the event retries, then dies with the name in `last_error`). Rename only together with
`QUALIFY_MEEGLE_FIELD_*` / `QUALIFY_MEEGLE_NODE_*`.

**Canal + Cuenta (m-24882931, founder 2026-10-28).** A founder-created Alta must
supply «Canal» (select `Instagram` / `TikTok`) and «Cuenta» (identifier or profile URL).
Overrides: `QUALIFY_MEEGLE_FIELD_CHANNEL`, `QUALIFY_MEEGLE_FIELD_ACCOUNT`.
The engine resolves select option ids against metadata and normalizes the identifier for
that explicit network. Missing/unknown channel NEVER implies Instagram. An invalid or
missing channel/account does not block the invitation; an enabled prefill records the
reason in one idempotent comment without scraping. During the field rollout the existing
«Cuenta de Instagram» (`field_dbfee5`, override `QUALIFY_MEEGLE_FIELD_INSTAGRAM`) may
supply the identifier ONLY if «Cuenta» does not exist; it never supplies the channel.
TikTok short URLs are rejected offline; use `@usuario` or the full profile URL instead.
Remote schema verified 2026-10-28: «Canal» `field_926885` exists with Instagram
`__1xmw_a1` and TikTok `1vacrknc8`. The identifier remains «Cuenta de Instagram»
`field_dbfee5` so the currently deployed version can still read it. New code accepts it
for either selected channel through the explicit legacy-field fallback; rename to «Cuenta»
only after the new code is deployed and layouts are checked. Display name is cosmetic
for the identifier, never a source for inferring network.

**Only a human completion of «Datos» triggers Alta prefill.** Writes from the application
arrive with `source=openapi` and are ignored before dispatch; field changes and item creation
also never schedule a prefill. Future direct signup will create/update an Alta for customer
administration but its channel/handle sync MUST NEVER cause another scrape or Alta prefill.

**Plan / Paquete / Motivo and the «Plan ampliado» node (m-24852131)** are optional too
(`MeegleNames.plan|pack|plan_reason|node_plan`, overrides `QUALIFY_MEEGLE_FIELD_PLAN`,
`_PACK`, `_PLAN_REASON`, `QUALIFY_MEEGLE_NODE_PLAN`). «Datos» validates them (invalid → no
invite, `error`, Datos rolled back) and stores them on the invite (0097); `register_business`
applies them through `set_plan` / `add_pack` (`meegle.plan_request.apply_on_registration`).
Completing «Plan ampliado» on a registered Alta applies them at once
(`OnboardingEngine.apply_plan_update`); idempotency keys `meegle:<event id>:plan|pack`. The
business is found through `signup_invites.registered_tenant_id`, never the editable «Tenant»
field. Doc: `docs/plan-altas-meegle.md` §2. Until the founder creates them in the type,
altas behave exactly as before.

**«Lecturas sin límite» (m-24956180, founder 2026-11-05)** rides the same path
(`MeegleNames.uncapped_reads`, override `QUALIFY_MEEGLE_FIELD_UNCAPPED_READS`): select
`Sí · No`, optional. `Sí` writes `business_read_limits` (0131) and the business's
ScrapeCreators reads skip both caps (Creators 50/300 and the gate's 150/600) while every
credit is still booked; `No` restores the caps; empty changes nothing. Create it as a
**select**, not a Switch: an untouched Switch reads as «no change», so a Switch could turn
the flag on but never off. On its own it is
enough for «Plan ampliado» (no plan or pack needed). As of 2026-11-05 the live Alta type has
neither this field, nor «Plan»/«Paquete»/«Motivo», nor the «Plan ampliado» node: all are
created in the admin UI (the Meegle MCP has no field/node creation tool).

## 2. Operating an alta (what to tell the founder)

1. Meegle → «Alta de cliente» → **New**. The dialog only asks the **name**: put the business name.
2. Open the item and fill **Correo**, **Nombre de la persona**, **Nota personal**, **Canal**
   and the account identifier (currently labeled **Cuenta de Instagram** for both channels).
   Both channel and identifier are required for the priority Alta prefill flow. If those fields are not
   visible, they are missing from the detail-page layout (§3), not from the type.
3. **Complete «Datos»**. Within ~1 min (worker tick 5 s since m-25017174): Estado = invitada, Enlace, Vence, Qualify ref,
   and a comment «Invitación enviada a …». When Resend confirms delivery: Estado = entregada and
   «Invitada» completes. Open → abierta. Signup → registrada + Tenant + «Registrada» completes.
4. **Resend** = roll back «Datos» and complete it again (new invite; the old one stays valid until it
   expires). **Cancel** = terminate the item (all its unused invites expire now, Estado = vencida).
5. The personal note goes into the email verbatim, in the founder's own voice. Customer-facing copy is
   plain Spanish, never English or slang («publicación», never «post»; no «Brand Kit»).

## 2bis. Brand Kit prefill from the Alta (PB-4, m-24852198) — OFF by default

Epic m-24852192, `docs/epica-prellenado-brand-kit-alta.md`. Code: `qualify_api.meegle.prefill`
(settings, cap, scheduler, runner) and `prefill_jobs` (queue, migration 0092 `alta_prefill_jobs`).

- **Switches** (both required; no value lives in code or in the env examples):
  `QUALIFY_ALTA_PREFILL_ENABLED` (`1`/`true`/`yes`/`on`) and `QUALIFY_ALTA_PREFILL_MAX_USD` (USD
  per Alta, positive decimal). Off, unset, invalid or below the minimum run → nothing happens at
  all: no draft, no job, no comment; the Alta works exactly as before.
  **Founder update 2026-10-28:** production prefill is ON with `MAX_USD=5` as an operational
  execution safeguard, independently from measured cost. US$0.15 is an informational
  experimental reference, NOT an approved business cap; that decision remains open.
  Pushing a new value uses `env-push` with the founder's go. Future direct signup is
  documented in m-24887988; syncing channel/handle to its Alta must NEVER enqueue prefill
  or scrape again.
- **Flow.** «Datos» completed → `start_invitation` sends the email → only then
  `AltaPrefillScheduler.schedule`: with an explicit valid «Canal» and account, `start_alta_brand_kit_draft`
  (reserved draft, PB-0) + one row in `alta_prefill_jobs` keyed by item + network + username;
  without valid channel/account, the same draft + a comment-only row with `handle = ''`
  and the reason `no_channel`, `invalid_channel`, `no_handle` or `invalid_handle`. The runner
  comments once per item/key without calling any scraping or AI provider. The handler itself never calls Meegle or a
  vendor. The event is settled `processed` with `prefill=<label>` in `last_error`
  (`enqueued`, `duplicate`, `no_handle`, `email_has_account`, `error`…); with the prefill off it
  settles exactly as before (no label). Anything the scheduler raises is swallowed — a retried
  «Datos» event would email the invitation again (§7).
- **Run.** The `webhook-worker` loop drains due jobs after the message batch, on its own
  30 s gate (`PREFILL_EVERY`; the loop itself ticks every 5 s since m-25017174), and
  `just webhook-tick` after its one batch, when the Meegle engine is configured: `prefill_brand_kit(..., source={"kind": "alta",
  "meegle_work_item_id": <id>}, propose=True)` with `CallCaps` derived from the cap, then ONE
  comment: «Identidad de marca propuesta.» / «…la cuenta de Instagram es privada.» / «…no se pudo
  leer la cuenta de Instagram.» (not found, read failed, cap reached, account taken). Exactly
  one retry 30 s later (`RETRY_AFTER`, m-24976695; it was 5 min until 2026-11-08) — in practice
  ~30-60 s, since the `webhook-worker` claims it on its next 30 s prefill pass — only for `read_failed`
  (or a proposal that could not be saved), with the budget the first attempt left. A job found while the switch is off is settled `disabled`
  silently. The proposal lands in `brand_kit_details.connect.prefill` of the draft and the
  signup with the Alta's invite adopts it (PB-5 shows it).
- **Cap → a dollar meter per turn** (OL2-0, m-24854322; formula in the module docstring). Each
  attempt carries one `claude_tools.DollarMeter` of `max_usd - spent_usd`: every ScrapeCreators
  credit (US$0.0019, Freelance rounded up) is booked before the request, and every Claude turn is
  priced before it is sent (input bound × p_in × 1.25 + `max_tokens` × p_out) — sent as asked,
  with a lowered `max_tokens`, or refused (nothing sent). The Alta's own limits: ≤ 2 credits
  (snapshot 5: profile, plus one post page only when needed), rubro 1,500 tokens × 2 attempts,
  catalog 3 turns × 1,200 at effort `low` with a «choose now» hint, no creation run. Worst case
  US$0.1403 (pinned in `test_alta_dollar_meter.py`), minimum run US$0.0501 (a cap below it does
  not run). A cut or refused Claude turn degrades the step (catalog → the account's own tags or
  the rubro run's) and the job still ends `ok`. `runs[].usage` carries `metered_usd`,
  `refused_turns`, `lowered_turns`, `overruns` (always 0). The web wizard has no meter.
- **Idempotency / cost on record.** «Datos» twice or a replayed event → `duplicate`, no second
  charge; a corrected username is a new job. Each job keeps `max_usd`, `spent_usd`, `runs` (per
  attempt: caps, usage, real cost, outcome), `pipeline_version`. Inspect:
  `select meegle_work_item_id, handle, status, outcome, attempts, spent_usd, last_error from alta_prefill_jobs order by created_at desc limit 10`
  (as `qualify_owner`; RLS hides it from `qualify_app` without a tenant).
- **Never twice.** A `running` job whose lock is older than `STALE_AFTER` (30 min) is reclaimed
  and closed `interrupted` («…no se pudo leer…»), never run again — its spend was not
  recorded. A run is bounded to ~20.5 min (`MAX_RUN_SECONDS`: Claude through a client with a
  90 s timeout and no SDK retries, up to 12 turns; ScrapeCreators 6 × 20 s; picture 4 × 8 s), so
  a live run is not mistaken for a dead one. The comment is at most once: retried (3 tries) only
  when Meegle answered a refusal (`err_code` or 4xx); a timeout, transport failure or 5xx, or a
  reclaimed comment phase, closes the job with `last_error = comment_unconfirmed` — check the
  item by hand in that case.
- **Budget.** One comment per Alta (Meegle Free: 500 Open API calls/day), deduplicated per item
  like the job (the invitation itself is not: §7).

## 3. Configuration in the UIs (where things actually are)

- **Plugin Secret** → Developer Platform → plugin → *Basic Information* → *Plug-in credentials*, eye icon.
  **Never press ↻** (rotates the secret and breaks prod until re-pushed).
- **Callback token** → plugin → *Features* → *Event listener* → *Edit*. Subscribed today: *Other work
  item* (Alta) with 2001 / 2004 / 1005. Changing the event subscription needs a new plugin version +
  reinstall; the callback URL can change live.
- Both hosts issue tokens (`project.larksuite.com` and `meegle.com`); prod uses
  `QUALIFY_MEEGLE_BASE_URL=https://project.larksuite.com`.
- **Fields not visible on the item** → Space Configuration → «Alta de cliente» → layout of the detail
  page: add the fields to a group (one group is enough; the founder unified them into one).
- Meegle Free: **100 webhooks/day** (shared with ticket notices), 500 API calls/day, 10 automation
  rules/space, no charts/dashboards. An alta costs ~3 webhooks and ~6 calls. Never subscribe 1009
  (one event per edited field) without doing the math in `plan-altas-meegle.md` §7.4.

## 4. Writing to Meegle from code — the traps

- **Select fields through the Open API must be written as `{"value": "<option_id>", "label": "<label>"}`.**
  A bare option id is `err_code 20006 Invalid Param` (this failed the first production alta). Use
  `SchemaResolver.select_field_value(name, label)`; never hand-roll it. Text, link and date (ms) fields
  take plain values.
- The MCP/CLI (`mcp__meegle__update_field`) is a different path: there a select takes the bare
  `option_id` string. Don't copy formats between the two.
- The engine ignores events with `source = "openapi"` (its own writes), settled `processed` /
  `ignored:openapi`. To trigger the engine for a test, complete the node in the Meegle UI.
- A Meegle write that returns success is not proof: re-read the item.

## 5. Secrets and prod

- Local source file: `.env.meegle-prod` at the worktree root (gitignored by `.env.*`). Keys:
  `QUALIFY_MEEGLE_{PLUGIN_ID,BASE_URL,PLUGIN_SECRET,CALLBACK_TOKEN,PROJECT_KEY,WORK_ITEM_TYPE,USER_KEY}`,
  `QUALIFY_RESEND_API_KEY`, `QUALIFY_MAIL_FROM`, `QUALIFY_INVITE_SIGNER`, `QUALIFY_RESEND_WEBHOOK_SECRET`;
  optional `QUALIFY_MAIL_REPLY_TO`, `QUALIFY_MEEGLE_NOTIFY_WEBHOOK_URL` (ticket notices, m-24822994).
- Push: `QUALIFY_ENV_SOURCE=.env.meegle-prod just env-push qualify-prod KEY1 KEY2 …` (`--dry-run` first).
  It prints fingerprints only and recreates the services. **Never** read, print or edit
  `/opt/qualify/.env.prod`; never echo a secret in chat or logs.
- Without the six Meegle vars the engine is off (`MeegleNotConfigured`) and events land `unsupported`
  (replayable).
- Prod-changing steps (env-push, replay) need the founder's go-ahead each time. Merges follow
  `qualify-pr`: on green CI, only with `just merge <pr>`.

## 6. Resend (sender)

- Verified domain: `attitudefactory.co`. `send.attitudefactory.co` exists in Resend but is **Not
  Started** → sending from it is **403**. Current sender: `QUALIFY_MAIL_FROM=Qualify <no-reply@attitudefactory.co>`
  (key `qualify-prod`, sending access). Migration to `no-reply@send.qualify.la`: m-24821371 (Free plan =
  one domain, so it is a swap, not an add).
- Test a key/sender without emailing a person: send to `delivered@resend.dev` (200 = OK).
- Webhook (delivered/opened/bounced) is per account, not per domain; check *Attempts* show 200.
- Gmail sender avatar = the Google account of the sender address (m-24823464); BIMI needs DMARC
  `quarantine`/`reject` (today `p=none`) + VMC/CMC — out of scope for now.

## 7. Diagnosing a failed alta

Symptom: «Datos» completed, no email, item unchanged.

```bash
ssh qualify-prod
qdc exec -T postgres psql -U qualify_owner qualify -c "select id, field, entry_id, status, attempts, next_attempt_at, last_error from meta_webhook_events where object in ('meegle','resend') order by received_at desc limit 10"
qdc logs --since 30m webhook-worker | grep -i -E 'meegle|resend|invite'
```

- `last_error` with `20006` → a write format problem (§4). With a field/node name → renamed in Meegle (§1).
- Resend `403` → unverified sender domain (§6). `MailNotConfigured` → missing env.
- `unsupported` → engine off (env) or another item type.
- `processed` with `invite_failed:<reason>` (in `last_error`) → bad email or mail failure: Estado =
  error, «Datos» rolled back on purpose; the person fixes «Correo» and completes «Datos» again.
- Retry backoff 1m / 5m / 30m / 2h / 12h, 6 attempts, then `dead`.
- To count the invites an event already created: `select count(*) from signup_invites where meegle_work_item_id = <item id>`.

**The duplicate-email trap.** Every retry of a «Datos» event runs `create_invite` again → a **new
invite** each attempt (the failed ones stay as unsent rows until they expire). So never just let a
broken event keep retrying after you fix half the cause. Safe order, used on 2026-10-21:

1. Fix the code (PR → green → `just merge`) and wait for the deploy.
2. Fix the config (`env-push`).
3. Replay the **one** pending event exactly once. The worker claims rows with `status in ('pending',
   'failed') and next_attempt_at <= now()`, so for a `failed` row:
   `update meta_webhook_events set next_attempt_at = now() where id = '<event id>' and status = 'failed' returning status, attempts`.
   A `dead` row also needs `status = 'pending', attempts = 0, last_error = null, locked_at = null,
   locked_by = null` (the same reset `WebhookQueue.requeue_unsupported_comments` does). Then watch
   the row reach `processed`.
4. Watch: one email in Resend → Logs, item at invitada → entregada.
5. Revert any hand-made test writes on the item (Estado back, Enlace/ref cleared) before the replay.

## 8. Filing Meegle tickets the house way

Issue via `mcp__meegle__create_workitem`, `project_key 6ad251e7ce655b7ed3a0e9b4`, `work_item_type "issue"`:

```json
[{"field_key":"template","field_value":"617474"},
 {"field_key":"name","field_value":"<título en español>"},
 {"field_key":"priority","field_value":"2"},
 {"field_key":"field_00304b","field_value":"24786482"},
 {"field_key":"role_owners","field_value":"[{\"role\":\"issue_operator\",\"owners\":[\"7697105028321938981\"]},{\"role\":\"issue_reporter\",\"owners\":[\"7697105028321938981\"]},{\"role\":\"operator\",\"owners\":[\"7697105028321938981\"]}]"},
 {"field_key":"description","field_value":"<markdown en español>"}]
```

- Priority `0`–`3` = P0–P3. `field_00304b` = parent Feature (24786482 «Resend + altas desde Meegle»;
  24821370 = migration epic to qualify.la). Epics are Features (`work_item_type "story"`, template `617476`).
- Description: business reason, current state measured, steps, acceptance criteria, out of scope; keep it
  under ~6,000 chars and put long research in `mcp__meegle__add_comment`.
- Status transitions from Backlog: `1188909` In Progress, `1188910` RESOLVED; from RESOLVED `1188916`
  Done. Meegle's GitHub completion rules don't move anything (`qualify-pr`), so move tickets by hand.
- Every PR carries `m-<id>` in branch, title and `Resolves m-<id>`.

## 9. Open work around altas (as of 2026-10-21)

| Ticket | What |
|---|---|
| m-24852192 | Epic: Brand Kit prefilled from the Alta (replaces m-24823674); PB-4 = m-24852198 (§2bis), PB-6 = m-24852200 sets the cap |
| m-24823681 | Cost per client and per node (Anthropic tokens, scraping, generation) shown in Meegle |
| m-24823661 | Invite email: connected animations (vertical mobile / horizontal desktop), GIF button |
| m-24822994 | Ticket notices to Lark Qualify-devs (needs `QUALIFY_MEEGLE_NOTIFY_WEBHOOK_URL`) |
| m-24821371 | Resend sender → `send.qualify.la` |
| m-24823464 | Qualify logo as the Gmail sender avatar |

Check each ticket's real status before relying on this table.
