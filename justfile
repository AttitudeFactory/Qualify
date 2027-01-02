set shell := ["bash", "-cu"]

# `just` with no target lists the recipes.
default:
    @just --list

# One-command dev environment (the founder's ask): infra up -> migrate -> seed.
# `--wait` blocks until Postgres + Redis pass their healthchecks, so migrate never
# races a cold DB.
dev: up migrate seed

# Sync the default workspace env (backend + crm + dev). Use
# `uv sync --group ml` when you need the models package.
sync:
    uv sync

# m-25398258. Works from any worktree; runs no migrations. `--esperar` waits for processes using
# the .venv, `--forzar` updates anyway, `--check` only reports.
# Update this machine: fast-forward the MAIN checkout and sync its .venv.
actualizar *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; "$p" dev/machine-update.py --now {{args}}

up:
    docker compose up -d --wait

# m-25398473: the main checkout uses `qualify`; a worktree gets a database of its own.
# DDL + RLS + roles, run as qualify_owner (see migrations/postgres/env.py).
migrate:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/worktree_db.py migrate

# Refused from a worktree.
# Reversible teardown of the schema (roles/tables/policies) — must land clean.
migrate-down:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/worktree_db.py migrate-down

# Seeds the two real tenants via admin_session() (qualify_admin, BYPASSRLS):
# PuntoServis (CO, 1 owner seat) + the inmobiliaria (UY, 1 owner + N agents).
seed:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/worktree_db.py seed

# `--recrear` drops and rebuilds it; `-- <command>` runs a command against it.
# This worktree's own database: create or upgrade it.
[positional-arguments]
worktree-db *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/worktree_db.py worktree-db "$@"

# Only lists; `--borrar` deletes those of folders that no longer exist, after asking (m-25398483).
# Leftover worktree databases.
limpiar-bases *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/clean-databases.py {{args}}

# Invite someone to register their own business — the ONLY way in for the MVP. Stores a
# single-use, 7-day invite and emails it via Resend (QUALIFY_RESEND_API_KEY /
# QUALIFY_MAIL_FROM; signed as QUALIFY_INVITE_SIGNER). The link is printed too, so it can be
# shared by hand. Name, business and note are optional:
#   just invite maria@arepera.com María "Arepera La Nona" "Como hablamos hoy, aquí va tu acceso."
invite email name="" business="" note="":
    uv run python -m qualify_api.auth.provision invite --email "{{email}}" \
        --name "{{name}}" --business "{{business}}" --note "{{note}}"

# QUA-66: register a new business (assigns a tenant_id automatically) — same service
# the /registro page uses. Prompts for the password. Example:
#   just register-business "Polette" hlrd1993+polet@gmail.com VE America/Caracas USD
register-business name email country timezone currency:
    uv run python -m qualify_api.auth.provision register \
        --name "{{name}}" --email "{{email}}" --country "{{country}}" \
        --timezone "{{timezone}}" --currency "{{currency}}"

# QUA-66: attach a login to an EXISTING tenant (e.g. the seeded ones).
link-login tenant email:
    uv run python -m qualify_api.auth.provision link --tenant "{{tenant}}" --email "{{email}}"

# Recompute stored referentes computed by an older algorithm (PHASED_PLAN_VERSION went up).
# SPENDS Scrape Creators credits — always look first:
#   just refresh-referentes --dry-run
#   just refresh-referentes --max-credits 40 [--tenant <uuid>] [--brand <uuid>]
refresh-referentes *args:
    uv run --no-sync python -m Qualify.refresh_referentes {{args}}

# Classify, with Claude (Haiku 5.5), the catalog hashtags the rules left open.
# SPENDS Anthropic credits (under $0.003 per batch of 80, estimated) — look first:
#   just classify-hashtags --dry-run
#   just classify-hashtags --max-batches 10
classify-hashtags *args:
    uv run --no-sync python -m Qualify.classify_hashtags {{args}}

# QUA-111: the calendar executor (claim → publish → advance → settle). PUBLISHES FOR REAL
# to the connected accounts of the tenants in scope. Scope is mandatory:
#   just calendar-tick --tenant <uuid>     # one tick, that tenant only (use this locally)
#   just calendar-tick --all-tenants       # one tick, every tenant (production; e.g. cron)
calendar-tick *args:
    uv run --no-sync python -m qualify_api.planner.worker --once {{args}}

# QUA-111: the calendar worker — a tick every --interval seconds (default 60) until Ctrl+C.
#   just calendar-worker --tenant <uuid>
#   just calendar-worker --all-tenants [--interval 60]
calendar-worker *args:
    uv run --no-sync python -m qualify_api.planner.worker {{args}}

# m-24828907: the piece purge — R2 files of pieces 90 days past their last use. The
# calendar worker already runs it daily, for real (QUALIFY_PIECE_PURGE_EXECUTE=0 turns that
# off); this runs it once, now. DRY RUN unless --execute. It also runs VE-12 RA5
# (m-24921060): the reel cuts (`source-window-*.mp4`) of part folders, 30 days after
# they were written, nothing else of the piece. Scope is mandatory:
#   just piece-purge --tenant <uuid> [--execute]     # use this locally
#   just piece-purge --all-tenants [--execute]       # production
#   just piece-purge --tenant <uuid> --pending [--execute]  # m-24973446: delete what R2
#     kept of pieces purged for the app only (bucket lock on t/); dry run without --execute
piece-purge *args:
    uv run --no-sync python -m qualify_api.planner.worker --purge-pieces {{args}}

# m-25389671: copies of a Clip that never became a piece (folders with no row, 7 days old).
# Lists only. --execute also needs QUALIFY_DEPLOY_ENV=production (the R2 bucket is shared),
# QUALIFY_COPY_ORPHANS_EXECUTE=1 and the piece purge switch not off. Scope mandatory:
#   just copy-orphans --tenant <uuid>                # use this locally
#   just copy-orphans --all-tenants [--execute]      # production
copy-orphans *args:
    uv run --no-sync python -m qualify_api.creative.copy_orphans {{args}}

# m-24823681: consumption ledger daily-sync to Meegle (no --tenant scope: it reads every
# «Alta de cliente» with ledger rows cross-tenant via admin_session). The node-completion
# path is the primary trigger; this is the catch-up. Meegle accepts a repeated comment.
#   just consumption-tick                # one pass, then exit
#   just consumption-worker              # a pass every 24 h until Ctrl+C
consumption-tick *args:
    uv run --no-sync python -m qualify_api.consumption.worker --once {{args}}

consumption-worker *args:
    uv run --no-sync python -m qualify_api.consumption.worker {{args}}

# m-24973635: an Alta client's own logo files + colours into its Brand Kit (draft or
# adopted). WRITES Postgres + R2: --dry-run first; never locally (.env points at the prod
# bucket). Usage: just alta-brand-files --meegle-item <id> --file KIND:NAME=PATH ... --colors ...
alta-brand-files *args:
    uv run --no-sync python -m qualify_api.meegle.alta_brand_files {{args}}

# m-24852145: plans Básico / Plus / Pro, assigned to the business's SUBSCRIPTION (ADR 43).
# Team only (admin_session). Upgrade applies now, downgrade from the next month:
#   just set-plan --tenant <uuid> --plan plus --reason "Pidió más videos" --by herwin@attitudefactory.co
#   just set-plan --tenant <uuid> --plan basico --from 2026-12 --reason "..." --by ...
#   just set-plan --tenant <uuid> --plan ilimitado --reason "Negocio del fundador" --by ...  (internal, never billed)
set-plan *args:
    uv run --no-sync python -m qualify_api.plans.cli set {{args}}

# m-24852145: `just plans` = the catalog in force; `just plans --tenant <uuid>` = the plan
# history of that business's subscription (who, when, why, previous and new plan).
plans *args:
    uv run --no-sync python -m qualify_api.plans.cli history {{args}}

# m-24852129: after the payment, add ONE of the fixed 90-day packs — «+2 videos»,
# «+20 creaciones» or «+10 vistas previas» (never a free quantity). Team only (admin_session):
#   just add-pack --tenant <uuid> --paquete "+2 videos" --reason "Pidió más" --by herwin@attitudefactory.co [--support <id>] [--usd 29] [--payment-ref "..."]
add-pack *args:
    uv run --no-sync python -m qualify_api.plans.cli add-pack {{args}}

# m-24852129: the packs of a business — what is left, when each expires, what was paid.
packs *args:
    uv run --no-sync python -m qualify_api.plans.cli packs {{args}}

# m-24852129: stop a pack counting from now on (never deleted): just revoke-pack <id> --reason "..." --by ...
revoke-pack *args:
    uv run --no-sync python -m qualify_api.plans.cli revoke-pack {{args}}

# m-24852145: cost against charge per subscription and month (team only; never shown in
# the app): just plan-report [--month 2026-10] [--tenant <uuid>]
plan-report *args:
    uv run --no-sync python -m qualify_api.plans.report {{args}}

# m-25129422: the month's charge per subscription — lines, total, paid, pending and a
# Spanish message to paste into WhatsApp/email. PRINTS ONLY, sends nothing (D19):
#   just plan-invoice [--month 2026-11] [--tenant <uuid>]
[positional-arguments]
plan-invoice *args:
    uv run --no-sync python -m qualify_api.plans.payments invoice "$@"

# m-25129422: record ONE monthly-fee payment received by hand. Idempotent on the payment
# reference (the same receipt twice = one row). Team only (admin_session):
#   just plan-payment --tenant <uuid> --month 2026-11 --usd 149 --method zelle --payment-ref "Zelle 4471" --by herwin@attitudefactory.co [--local 470000 --currency COP] [--paid-on 2026-11-03]
[positional-arguments]
plan-payment *args:
    uv run --no-sync python -m qualify_api.plans.payments payment "$@"

# m-24852145 (D18): the plan's USD cap alert, once per subscription and month, to Lark
# (QUALIFY_SUPPORT_WEBHOOK_URL). Never pauses anything. The calendar worker runs it daily.
plan-cost-alerts *args:
    uv run --no-sync python -m qualify_api.plans.cost_alerts {{args}}

# m-24852492: compare our Seedance tasks (creative_vendor_tasks) with BytePlus's own task
# list — billed videos not collected, tasks without a piece, pieces without a task.
# READ-ONLY (sends and pays nothing); exit 2 = something to look at. The calendar worker
# already recovers billed videos on its own (QUALIFY_VENDOR_RECOVERY=off turns it off).
#   just creative-tasks-report --tenant <uuid> [--days 7] [--json]   # use this locally
#   just creative-tasks-report --all-tenants [--days 7] [--json]     # production
creative-tasks-report *args:
    uv run --no-sync python -m qualify_api.creative.vendor_reconcile {{args}}

# m-24852158: BytePlus's queue as we live it — tasks at once (p50/p95/max per model
# group), queue wait and render, per day and hour, plus the epic's three triggers.
# READ-ONLY, team only (admin_session; no owner screen reads it).
#   just creative-queue-report [--days 7] [--tz America/Bogota] [--tenant <uuid>] [--json]
creative-queue-report *args:
    uv run --no-sync python -m qualify_api.creative.vendor_queue_report {{args}}

# QUA-147: the Meta webhook intake processor. Settles recorded changes (mentions ->
# resolution + ingestion; every other field, comments included -> `unsupported`).
#   just webhook-tick                 # one batch, then exit
#   just webhook-worker [--interval 5]    # a batch every N s until Ctrl+C; also runs the
#                                         # 29-day retention purge at start and every 24 h
webhook-tick *args:
    uv run --no-sync python -m qualify_api.webhooks.worker --once {{args}}

webhook-worker *args:
    uv run --no-sync python -m qualify_api.webhooks.worker {{args}}

# QUA-147: retention purges. DRY RUN unless --execute (they print what they would delete).
#   just webhook-purge [--execute]                        # > 29 days, never pending/processing
#   just webhook-purge-account <ig_account_id> [--execute]  # one account, any state (QUA-127)
webhook-purge *args:
    uv run --no-sync python -m qualify_api.webhooks.worker --purge {{args}}

webhook-purge-account account *args:
    uv run --no-sync python -m qualify_api.webhooks.worker --purge-account {{account}} {{args}}

# Requeue Instagram `comments` recorded as unsupported before their handler existed, so
# own-post comments that @mention the account become mentions. Dry run unless --execute.
#   just webhook-requeue-comments [--account <ig_account_id>] [--execute]
webhook-requeue-comments *args:
    uv run --no-sync python -m qualify_api.webhooks.worker --requeue-comments {{args}}

# m-24789472: requeue Instagram postbacks (Ice Breakers, buttons, menu) recorded as
# `unsupported` before Conversaciones read them. Dry run unless --execute.
#   just webhook-requeue-postbacks [--account <ig_account_id>] [--execute]
webhook-requeue-postbacks *args:
    uv run --no-sync python -m qualify_api.webhooks.worker --requeue-postbacks {{args}}

# m-25018661: requeue Instagram DMs a person unsent (`is_deleted`), recorded as
# `unsupported` before the handler erased them, so the stored copy and the original
# changes are erased. Needs an explicit scope; dry run unless --execute.
#   just webhook-requeue-deleted (--account <ig_account_id> | --all-accounts) [--execute]
webhook-requeue-deleted *args:
    uv run --no-sync python -m qualify_api.webhooks.worker --requeue-deleted {{args}}

# WA-06: manual smoke of the WhatsApp Cloud API client against the test number. DEV ONLY —
# reads QUALIFY_WA_SYSTEM_USER_TOKEN and QUALIFY_WA_PHONE_NUMBER_ID from the environment,
# sends for real, prints only the wamid(s).
#   just whatsapp-smoke --to +57300... --text "hola" [--buttons] [--phone-number]
whatsapp-smoke *args:
    uv run --no-sync python -m qualify_api.whatsapp.smoke {{args}}

# m-25379645: create the business's order form as a WhatsApp Flow (design
# docs/diseno-whatsapp-flows-produccion.md §1). Calls Meta for real; --publish cannot be undone.
# Locally always against the test WABA. --phone only when the business has several numbers.
#   just wa-flow-create --tenant <uuid> [--phone <phone_number_row_id>] [--publish] [--dry-run]
#   just wa-flow-create --tenant <uuid> --live [--publish] [--dry-run]   # live form; needs QUALIFY_FLOWS_LIVE_TENANTS
#   just wa-flow-create --tenant <uuid> --live --off [--dry-run]         # off switch, no Meta call
#   just wa-flow-create --tenant <uuid> --rotate-key [--dry-run]         # new encryption key (calls Meta)
#   just wa-flow-create --tenant <uuid> --deprecate-replaced [--dry-run]   # forms replaced 7+ days ago
wa-flow-create *args:
    uv run --no-sync python -m qualify_api.whatsapp.flows_cli {{args}}

# m-25389304: how each number's menu stands before moving it to the order form. Read-only,
# no Meta call. Without --tenant it lists every business with a WhatsApp number.
#   just wa-menu-report [--tenant <uuid>]...
wa-menu-report *args:
    uv run --no-sync python -m qualify_api.whatsapp.menus.report {{args}}

# E-0 (m-25379650): live probe of the Flows data endpoint, TEST WABA only. `upload-key` and
# `key-status` call real Meta and need --confirm. Guide: docs/guia-prueba-viva-flows-endpoint.md
#   just wa-flow-probe keygen | serve [--delay 12] | upload-key ... | key-status ...
wa-flow-probe *args:
    uv run --no-sync python -m qualify_api.whatsapp.flow_probe {{args}}

# WA-05: connect a WhatsApp Business number to a tenant (administrative, no OAuth). The
# system-user token comes from QUALIFY_WA_SYSTEM_USER_TOKEN in the environment of THIS ONE
# process only: it is verified (/debug_token + GET /{phone_number_id}), encrypted into
# oauth_credentials and never printed. Re-running rotates the credential and refreshes the
# number's metadata. Exit 2 = token rejected/missing scopes, 3 = Meta auth error (nothing
# written in either case).
#   QUALIFY_WA_SYSTEM_USER_TOKEN=... just whatsapp-connect --tenant <uuid> --brand <uuid> \
#       --waba-id <id> --phone-number-id <id>
whatsapp-connect *args:
    uv run --no-sync python -m qualify_api.whatsapp.connect {{args}}

# ADR 48 (m-25017356): register the Commerce Manager catalog connected by hand to a brand's
# WABA. Checks the token's scopes (catalog_management + business_management) and that the
# catalog is listed on the WABA with the stored credential; never prints the token. Exit
# 2 = token rejected/missing scopes, 3 = Meta refused, 4 = usage/no number, 5 = catalog not
# on the WABA, 6 = another catalog with live items (nothing written in any of them).
#   QUALIFY_WA_SYSTEM_USER_TOKEN=... just whatsapp-catalog-connect --tenant <uuid> \
#       --brand <uuid> --catalog-id <id> [--link-url https://…]
whatsapp-catalog-connect *args:
    uv run --no-sync python -m qualify_api.whatsapp.catalog_sync.connect {{args}}

# WA-08: the WhatsApp outbox sender (claim → 24 h window → pacing → send → settle). SENDS
# FOR REAL from the connected numbers of the tenants in scope; since ADR 48 the same pass
# also uploads queued WhatsApp catalog runs (--catalog-interval 0 turns that off). Scope is
# mandatory:
#   just whatsapp-tick --tenant <uuid>     # one pass, that tenant only (use this locally)
#   just whatsapp-tick --all-tenants       # one pass, every tenant (production)
whatsapp-tick *args:
    uv run --no-sync python -m qualify_api.whatsapp.worker --once {{args}}

# WA-08: the WhatsApp worker — a pass every --interval seconds (default 5) until Ctrl+C.
#   just whatsapp-worker --tenant <uuid>
#   just whatsapp-worker --all-tenants [--interval 5]
whatsapp-worker *args:
    uv run --no-sync python -m qualify_api.whatsapp.worker {{args}}

# m-24955918 (ADR 47): the Galería's media-worker — prepares business videos (FFmpeg,
# H.264 + AAC, first 60 s) and reconciles R2 folders daily. Writes to R2 FOR REAL.
#   just media-worker --tenant <uuid> [--once | --reconcile]   # locally, always --tenant
#   just media-worker --all-tenants                             # production only
media-worker *args:
    uv run --no-sync python -m qualify_api.catalog.media_worker {{args}}

# m-24852163 (ADR 41): the generation queue worker — claims `creative_jobs` fairly (lanes,
# 3 reserved slots, 2 per business, aging), submits to BytePlus once, polls by id, settles;
# plus the recovery of billed BytePlus videos (m-24852492). Once the generator enqueues
# (m-24852166) it SENDS BILLED TASKS TO BYTEPLUS FOR REAL. Scope is mandatory:
#   just creative-tick --tenant <uuid>     # one round, that tenant only (use this locally)
#   just creative-worker --tenant <uuid>   # a round every --interval seconds (default 2)
#   just creative-worker --all-tenants     # production (the compose service)
creative-tick *args:
    uv run --no-sync python -m qualify_api.creative.worker --once {{args}}

creative-worker *args:
    uv run --no-sync python -m qualify_api.creative.worker {{args}}

# m-24854855 (ADR 42 R8): the reels worker — enqueues the weekly «Ideas para tus reels» run
# of every brand opened in the 14 days before its Monday 06:00 local, and runs the queue
# (manual runs first). Only with --all-tenants: an ok run's ideas go to the shared reel
# analysis, each pass drains that queue (the pass of `just reel-analysis-tick`) and its
# 30-day-old sources are purged daily; --tenant never writes those global rows nor R2. A
# run PAYS ScrapeCreators credits and Claude FOR REAL (QUALIFY_SCRAPECREATORS_PAID=0 makes
# it read nothing). Scope is mandatory:
#   just reels-tick --tenant <uuid> [--batch N]   # one pass, that tenant only (use this locally)
#   just reels-tick --tenant <uuid> --dry-run     # what a pass would enqueue now; writes nothing
#   just reels-worker --tenant <uuid>             # a pass every --interval seconds (default 5)
#   just reels-worker --all-tenants               # production (the compose service)
reels-tick *args:
    uv run --no-sync python -m qualify_api.referentes.worker --once {{args}}

reels-worker *args:
    uv run --no-sync python -m qualify_api.referentes.worker {{args}}

# ADR 44 F9 (VE-12, the R8 slice): delete the reel sources and frames the shared analysis
# stored in R2 more than 30 days ago. The reels-worker service does it at start and daily;
# this runs it once, now. DRY RUN unless --execute. Global (the sources belong to no
# business): no --tenant.
#   just reel-purge             # report what would be deleted
#   just reel-purge --execute   # delete for real
reel-purge *args:
    uv run --no-sync python -m qualify_api.referentes.reel_retention {{args}}

# m-25205412: keep in R2 the cover and the video of every reel «Ideas para tus reels» shows
# ONE business — its ideas and the first page of «Más reels revisados» — the copies the
# --all-tenants reels-worker makes after each ok run, which a --tenant worker never makes.
# Downloads FROM THE NETWORKS' CDNs and writes to R2 FOR REAL (public/reel-covers/ and
# public/reel-analyses/, 30-day retention); never ScrapeCreators, never a model (the
# analysis stays download-only). Only the business named: --tenant is mandatory. A reel
# already copied is not downloaded again; a video link older than 20 h is skipped.
#   just reel-keep --tenant <uuid> --dry-run         # what it would copy; writes nothing
#   just reel-keep --tenant <uuid> [--brand <uuid>] [--max-videos 48]
reel-keep *args:
    uv run --no-sync python -m qualify_api.referentes.reel_keep {{args}}

# RF-04 (m-25119461): fill the region of the shared `creators` pool from FREE sources only —
# the network's own country, TikTok's per-video region and Instagram reel locations already
# cached in vendor_payloads, the search country of creator_sightings. No ScrapeCreators, no
# Claude; idempotent (a re-run writes nothing new). Prints the business's coverage of
# referente/competencia accounts before and after. The rubro only comes from the account
# review (referentes.ai), never from here.
#   just creators-region-backfill --tenant <uuid>          # that business's labeled accounts
#   just creators-region-backfill --tenant <uuid> --pool   # the whole shared pool
creators-region-backfill *args:
    uv run --no-sync python -m qualify_api.creators.region_rubro {{args}}

# m-24921056 (ADR 44, VE-04a): the shared reel-analysis queue — claims a row (a URL still to
# download first, then what a business asked for), downloads the reel FROM THE NETWORK'S CDN
# for real (no ScrapeCreators credits), stores it under public/reel-analyses/ in R2 FOR REAL.
# Paying is opt-in: only with QUALIFY_REEL_ANALYSIS_DESCRIBE=1 (or --describe for one run) and
# QUALIFY_ANTHROPIC_API_KEY does it describe the reel with Haiku FOR REAL (VE-04c, m-24921058,
# ~USD 0.0055 a typical reel, at most 0.0099; cost on the row); --download-only forces it off.
# Global by design: no --tenant (the rows
# belong to no business). Runs as qualify_reels_worker (QUALIFY_REELS_WORKER_DSN). R8 runs
# the same pass inside the reels-worker service.
#   just reel-analysis-tick [--max 5]      # one pass, then exit
#   just reel-analysis-worker [--interval 5]
reel-analysis-tick *args:
    uv run --no-sync python -m qualify_api.referentes.reel_analysis_worker --once {{args}}

reel-analysis-worker *args:
    uv run --no-sync python -m qualify_api.referentes.reel_analysis_worker {{args}}

# QUA-226: the private-conversations outbox sender (claim → 24 h window → channel send →
# settle). With the real channel it SENDS FOR REAL through Instagram; with
# QUALIFY_CONVERSATIONS_DM_CHANNEL=memory nothing leaves the process. Scope is mandatory:
#   just conversations-tick --tenant <uuid> [--sync]   # one pass (use this locally)
#   just conversations-tick --all-tenants [--sync]     # one pass, every tenant (production)
conversations-tick *args:
    uv run --no-sync python -m qualify_api.conversations.worker --once {{args}}

# QUA-226: the conversations worker — a pass every --interval seconds (default 5) until
# Ctrl+C; `--sync` adds the Instagram reconciliation poll (at most every --sync-interval
# seconds, default 300 — Development Mode budgets 200 calls/h per Page/app pair).
#   just conversations-worker --tenant <uuid> [--sync]
#   just conversations-worker --all-tenants [--sync] [--interval 5] [--sync-interval 300]
conversations-worker *args:
    uv run --no-sync python -m qualify_api.conversations.worker {{args}}

# QUA-226: one pass of the reconciliation poll only (no sending).
#   just conversations-sync --tenant <uuid>
conversations-sync *args:
    uv run --no-sync python -m qualify_api.conversations.worker --once --sync-only {{args}}

# QUA-226: seed sample private conversations through the IN-MEMORY channel so /conversations
# can be validated on localhost without Meta. Refuses unless
# QUALIFY_CONVERSATIONS_DM_CHANNEL=memory is set (same value the app must run with).
#   QUALIFY_CONVERSATIONS_DM_CHANNEL=memory just conversations-seed --tenant <uuid> [--connection <uuid>]
conversations-seed *args:
    uv run --no-sync python -m qualify_api.conversations.devseed {{args}}

# m-24789644 (R1): does Meta serve a story's comments? Read-only probe for one REAL
# connection, with `story_comments` still off; prints a JSON report (no tokens, no comment
# text). Steps and how to record the result: docs/conversaciones-limitaciones-meta.md.
#   just story-probe --tenant <uuid> --connection <uuid>
story-probe *args:
    uv run --no-sync python -m qualify_api.inbox.story_probe {{args}}

# m-24957283 (CM-9): the ONE-TIME copy of the uploads volume to R2. DRY RUN unless --apply;
# --delete-local is a separate run. Writes to R2 FOR REAL with --apply: never run it
# locally against the .env's bucket (it is production). Production runbook:
# docs/mudanza-subidas-r2.md §4.
#   just uploads-to-r2 --tenant <uuid> [--apply | --delete-local] [--root uploads]
uploads-to-r2 *args:
    uv run --no-sync python -m qualify_api.creative.local_media_move {{args}}

# m-24852202: optional, one-off — keep in R2 the picture of publications monitored before
# pictures were stored. One Meta read per publication (200/hour ledger); idempotent.
#   just inbox-thumbs-backfill --tenant <uuid> --connection <uuid> [--limit 50]
inbox-thumbs-backfill *args:
    uv run --no-sync python -m qualify_api.inbox.thumbnails_backfill {{args}}

# m-25019220: bring «Publicar» publications made before 0159 into «Tu semana» (piece +
# published event + Instagram address). DRY RUN unless --execute (no write, no Graph call);
# --probe reads ONE media from Graph first (ADR 25 live check). --tenant is mandatory.
# Writes to R2 and reads Meta FOR REAL with --execute: never locally against the .env
# (production bucket). Production runbook: docs/despliegue-hetzner.md §7.3.
#   just publish-backfill --tenant <uuid> --probe [--attempt <uuid>]
#   just publish-backfill --tenant <uuid> [--connection <uuid>] [--since 2026-11-01] [--limit 50] [--execute]
publish-backfill *args:
    uv run --no-sync python -m qualify_api.planner.publish_backfill {{args}}

# m-24852203: dev-only Meta READ simulator for Interacciones. Run the app with
# QUALIFY_META_READS=fixture (synthetic dev/meta-fixtures/inbox.json, any connection, no
# token); refused where QUALIFY_DEPLOY_ENV=production. Replies/publishing stay real.
# This recipe writes a LOCAL fixture from a connection's own rows (real data: keep it out
# of git) to use with QUALIFY_META_READS_FIXTURE=<path>.
#   just inbox-fixture-export --tenant <uuid> --connection <uuid> --out <path>
inbox-fixture-export *args:
    uv run --no-sync python -m qualify_api.inbox.fixture_export {{args}}

# --- Production (Hetzner VPS, docs/despliegue-hetzner.md) ---------------------------------
# `target` = the server's ssh target, e.g. deploy@203.0.113.10.
#   just deploy deploy@<ip>               # origin/main
#   just deploy deploy@<ip> <sha|branch>  # a specific ref (rollback = an older sha)
# Ship a COMMITTED ref to the server: build there, migrate, restart, print health.
deploy target ref="origin/main":
    deploy/deploy.sh deploy {{target}} {{ref}}

# Containers + health checks through Caddy.
deploy-status target:
    deploy/deploy.sh status {{target}}

# m-25398457: the 20 queries that took most time in production, without their values.
# READ-ONLY. How to read it: docs/despliegue-hetzner.md §7.8.
deploy-slow-queries target:
    deploy/deploy.sh slow-queries {{target}}

# Read-only ads observations. Local scope is mandatory; no all-tenant wrapper.
ads-reads-tick tenant limit="100":
    uv run --no-sync python -m qualify_api.ads.reads_cli --tenant {{tenant}} --once --limit {{limit}}

ads-reads-worker tenant interval="60" limit="100":
    uv run --no-sync python -m qualify_api.ads.reads_cli --tenant {{tenant}} --interval {{interval}} --limit {{limit}}

# Synthetic real-DB load and GET-only fake Meta; disposable no-egress Docker network.
mem-ads-reads-worker image="qualify-memtest:deps":
    bash deploy/measure/ads-reads-workload-memory.sh {{image}}

# Follow production logs: all services, or one (api | reflex | caddy | migrate | postgres | redis).
deploy-logs target service="":
    deploy/deploy.sh logs {{target}} {{service}}

# m-24852538: webhook-worker's peak memory under its prod mem_limit, LOCALLY (idle, a webhook
# batch, one Alta prefill with fake vendors). Throwaway
# Postgres on a docker network with no route out; never touches production. Image: build
# `docker build -f deploy/Dockerfile --target deps -t qualify-memtest:deps .` first, or pass
# a CI image. `MEM_LIMIT=320m just mem-webhook-worker` tries another cap.
mem-webhook-worker image="qualify-memtest:deps" *args:
    deploy/measure/webhook-worker-memory.sh {{image}} -- {{args}}

# Measure the creative queue in an isolated no-egress test stack, with fake vendors.
mem-creative-worker image="qualify-memtest:deps" *args:
    deploy/measure/creative-worker-memory.sh {{image}} {{args}}

# pg_dump now (the nightly cron runs the same script on the server).
deploy-backup target:
    deploy/deploy.sh backup {{target}}

# The VPS edge proxy (deploy/edge/): the only listener on 80/443, TLS for every product on the
# box, owned by none of them. Copies deploy/edge/ to the server and runs install.sh there
# (idempotent). One-time cutover from the old setup (Qualify's Caddy on 80/443):
#   just edge-install <target> --wait-for-ports   # leave it waiting, THEN deploy Qualify
# Later route changes: edit deploy/edge/Caddyfile, run `just edge-install <target>` again.
# Runbook: docs/despliegue-hetzner.md, "Proxy de entrada".
edge-install target *args:
    ssh {{target}} 'rm -rf /tmp/qualify-edge && mkdir -p /tmp/qualify-edge'
    scp -q deploy/edge/Caddyfile deploy/edge/docker-compose.yml deploy/edge/.env.example deploy/edge/install.sh {{target}}:/tmp/qualify-edge/
    ssh -t {{target}} 'bash /tmp/qualify-edge/install.sh {{args}}'

# Values never reach argv or the terminal; the output shows an 8-char sha256 fingerprint per
# key, and a backup of .env.prod is kept. --dry-run compares without writing.
#   just env-push qualify-prod SCRAPECREATORS_API_KEY [MORE_KEYS...]
#   just env-push qualify-prod --dry-run SCRAPECREATORS_API_KEY
# Copy KEYs from your local .env into .env.prod; recreate only the services they change.
env-push target *keys:
    deploy/deploy.sh env-push {{target}} {{keys}}

# Stage named keys with backup + 0600, without restarting; deploy applies role passwords.
#   just env-stage qualify-prod --dry-run QUALIFY_DB_CREATIVE_WORKER_PASSWORD
#   just env-stage qualify-prod QUALIFY_DB_CREATIVE_WORKER_PASSWORD
env-stage target *keys:
    deploy/deploy.sh env-stage {{target}} {{keys}}

# Claude Code on the server as `deploy`, for Remote Control (docs/despliegue-hetzner.md §13).
# `target` must log in as ROOT (the `qualify-prod` alias). Login is by hand afterwards.
#   just claude-bootstrap qualify-prod
claude-bootstrap target:
    ssh {{target}} 'bash -s' < deploy/bootstrap-claude.sh
    ssh {{target}} 'cat > /opt/qualify/CLAUDE.md && chmod 644 /opt/qualify/CLAUDE.md' < deploy/claude-server.md

# Default test pass: unit + db, never external network. Mirrors CI.
# Tests use `qualify_test` + Redis db 15, NEVER the dev `qualify` (root conftest.py aborts
# otherwise). Data a run leaves in `qualify_test` is kept for inspection — no auto reset.
test:
    uv run pytest -m "not integration"

# Only the tests that need the local Postgres/Redis from docker-compose.
test-db:
    uv run pytest -m "db"

# DROP + CREATE + migrate `qualify_test` and flush Redis db 15. Explicit and destructive
# ONLY for the test database — refuses to run against `qualify`.
test-db-reset:
    uv run python testing/testdb.py reset

# A clean `qualify_test`, then the default test pass.
test-fresh:
    uv run pytest --reset-test-db -m "not integration"

lint:
    uv run ruff check .

fmt:
    uv run ruff format .

# Regenerate .agents/skills (from .claude/skills, the single source) and .codex/agents;
# `just agents-sync --check` only reports drift, as the `scope` job of CI does (m-25397975).
agents-sync *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; "$p" infra/agents/sync.py {{args}}

# --- CI mirrors (.github/workflows/ci.yml) ------------------------------------------
# Same commands the workflow runs, so a red job can be reproduced here before pushing.

# The lint steps of the `lint` job: ruff check + format --check.
ci-lint:
    uv run --no-sync ruff check .
    uv run --no-sync ruff format --check .

# `lint` job (m-24971869): import + dry-compile the whole Reflex app, as `reflex export` does
# in deploy.yml — catches a broken import or page that pytest never loads. No bun, no network.
# PYTHONPATH as in deploy/Dockerfile: qualify_models is on the path, never synced.
ci-compile:
    PYTHONPATH=packages/models/src uv run --no-sync python .github/scripts/reflex_compile_check.py

# The `offline` shards of CI in one process: offline tests with coverage per package. XML in
# coverage.xml, table in coverage-summary.md (what the PR comment shows). `db` tests run in
# their own job (`just test-db` here); `integration` never runs in CI.
ci-test:
    COVERAGE_CORE=sysmon uv run --no-sync pytest -m "not integration and not db and not slow" \
        --cov=packages/api/src --cov=packages/shared/src --cov=packages/scraper/src \
        --cov=packages/creative/src --cov=Qualify \
        --cov-report=xml:coverage.xml --cov-report=term-missing:skip-covered
    uv run --no-sync coverage json -o coverage.json
    uv run --no-sync python .github/scripts/coverage_summary.py coverage.json | tee coverage-summary.md

# `deps` job of security.yml: known vulnerabilities in the locked default groups (never
# `ml`) via pip-audit, plus `npm audit` for packages/render when it exists. Needs
# network (advisory DBs); informational, exit code is not a gate.
audit:
    uv export --frozen --no-hashes --no-emit-workspace --no-annotate --no-header -o requirements.txt
    -uvx "pip-audit==2.10.1" -r requirements.txt --no-deps --desc on
    if [ -f packages/render/package-lock.json ]; then (cd packages/render && npm audit --audit-level=high); fi

# `stop`, not `down`: redis has no named volume, so `down` would lose its data and leave an
# orphan anonymous volume each time. `stop` frees the ports and the containers stay stopped.
# Stop the local stack and KEEP its data.
down:
    docker compose --profile render stop

# m-25398463: a clean slate for the next `just dev`. Asks first; refuses a remote DSN.
# Delete this checkout's local volumes (every local database).
reset:
    p=python3; "$p" -c '' 2>/dev/null || p=python; "$p" dev/local-reset.py

# m-25398464: the local app in safe mode (dev/safe.env), one per machine; Ctrl+C leaves no
# process behind. Starts Postgres + Redis; a worktree gets its database. `--otra`: a second one.
# The local app, in safe mode.
app *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/local-app.py {{args}}

# The same, with the render service.
app-render *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/local-app.py --render {{args}}

# m-25456134: a phone screenshot (360x780) of one screen of the local app, signed in as a test
# business; needs `just app` running. `just shot /planner [--full-page]`; prints the image path.
[positional-arguments]
shot *args:
    p=python3; "$p" -c '' 2>/dev/null || p=python; exec "$p" dev/shot.py "$@"

# Rebuild assets/video-text-layout.js, the render's text layout for the editor's preview.
preview-layout:
    cd packages/render && npm run build:preview

# Remotion Studio on the host (hot reload) for authoring packages/render templates.
render-dev:
    cd packages/render && npm install && npm run dev

# Start the render service (:3200) on demand; `just up` does not. Recreates it after a rebuild.
render-up:
    docker compose --profile render up -d --wait render

# Rebuild the render service image (packages/render/Dockerfile). `just render-up` starts it.
render-build:
    docker compose build render

render-logs:
    docker compose logs -f render

# End-to-end smoke test against the running render service (uploads, renders, downloads).
# Needs `just render-up` first.
render-smoke base="http://127.0.0.1:3200":
    packages/render/scripts/smoke.sh {{base}}

# m-24987158: seasonal stickers, recipe C (Remotion) next to recipe E (Pillow), on a
# placeholder brand. Writes only to <out> (never R2: the local .env is the PROD bucket).
# Needs `just render-up` first.
bench-stickers out base="http://127.0.0.1:3200":
    uv run --no-sync python packages/creative/scripts/bench_stickers.py {{out}} --url {{base}}

# --- ScrapeCreators CLI (.claude/skills/qualify-scrapecreators) --------------------
# Runs the official CLI with the project's key. Live calls spend credits.
[positional-arguments]
sc *args:
    @if [ -z "${SCRAPECREATORS_API_KEY:-}" ] && [ -f .env ]; then export SCRAPECREATORS_API_KEY="$(grep -m1 '^SCRAPECREATORS_API_KEY=' .env | cut -d= -f2- | tr -d "\"' ")"; fi; [ -n "${SCRAPECREATORS_API_KEY:-}" ] || { echo "Falta SCRAPECREATORS_API_KEY (.env o shell)" >&2; exit 1; }; command -v scrapecreators >/dev/null || { echo "Instala la CLI: npm install -g @scrapecreators/cli" >&2; exit 1; }; scrapecreators "$@"

# ADR 42 R2 (m-24854847): reads the balance from the vendor's free route and records it in
# `vendor_balance`. The way back after a 402 stop or a balance under the 500-credit floor,
# once the plan is topped up. Spends no credits. LOCAL: loads the key and the DSNs from the
# checkout's `.env` (`--env-file`), so it writes the dev database; it fails loudly if the
# write fails. PRODUCTION (on the server, with the `dc` alias of docs/despliegue-hetzner.md
# §7): `dc exec api python -c "from qualify_api.vendors.scrapecreators import refresh_balance; print(refresh_balance())"`
sc-balance-refresh:
    uv run --no-sync $([ -f .env ] && echo --env-file .env) python -c "from qualify_api.vendors.scrapecreators import refresh_balance; print(refresh_balance())"

# --- Langfuse autoalojado (docs/plan-observabilidad-langfuse.md §3, etapa A) ----------
# Its own compose project: `just down` and `just reset` never touch the traces. UI on http://localhost:3100.
langfuse := "docker compose -f infra/langfuse/docker-compose.yml"

# Writes infra/langfuse/.env with random secrets, the first user and the project keys.
# Never overwrites an existing one (its secrets encrypt Langfuse's data).
langfuse-init:
    uv run --no-sync python infra/langfuse/init_env.py

# Starts Langfuse and waits until its API answers.
langfuse-up: langfuse-init
    {{langfuse}} up -d --wait
    for i in $(seq 1 90); do curl -fsS http://localhost:3100/api/public/health >/dev/null 2>&1 && { echo "Langfuse listo: http://localhost:3100"; exit 0; }; sleep 2; done; echo "Langfuse no respondió en 3 minutos: just langfuse-logs" >&2; exit 1

# Stops Langfuse and KEEPS its data (no -v).
langfuse-down:
    {{langfuse}} down

langfuse-logs *args:
    {{langfuse}} logs -f {{args}}

# Drops Langfuse's volumes: every trace, dataset and score. infra/langfuse/.env stays.
langfuse-reset:
    {{langfuse}} down -v

# Score configs + the «Revisión de imagen y video» annotation queue (plan §8). Once per
# Langfuse server; idempotent.
langfuse-setup:
    PYTHONUTF8=1 uv run --no-sync --env-file .env python -c "from qualify_api.creative.review import main; raise SystemExit(main())"

# BytePlus concurrency: demand + queue simulation behind docs/escalar-generacion-concurrencia.md
# §3 (m-24855154). Offline, stdlib only, seeded: `just sim-concurrencia --replicas 5`.
sim-concurrencia *args:
    PYTHONUTF8=1 uv run --no-sync python -m qualify_creative.concurrency_sim {{args}}

# Model experiments in Langfuse (docs/plan-observabilidad-langfuse.md §7). They SPEND REAL
# MONEY (Claude calls) and need `just langfuse-up`; never part of CI.
# `just eval-copy --limit 3` is a pilot; `--configs opus-5.5@low` runs one config.
eval-copy *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/copy_ai/run_experiment.py {{args}}

eval-hashtags *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/hashtag_ai/run_experiment.py {{args}}

# «Sugerir con IA» over a publication's text (m-25032581): 34 real captions, local scorer,
# no Langfuse. MONEY (Haiku calls, ~USD 0.004 each); `--rescore <file>` scores a saved run free.
eval-hashtags-caption *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/hashtag_caption/run_eval.py --env-file .env {{args}}

# m-25367364 «Mejorar con IA» los textos del video: 39 casos ficticios. `--check-cases` es
# gratis y sin red; `--count-tokens` usa el contador gratuito de Anthropic; `--live-once` gasta
# dinero real (una llamada, <= US$0,02) y solo corre con el OK escrito del dueño.
eval-textos-clip *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py --env-file .env {{args}}

# m-25367364 TEXTOS-CLIP-003: todos los casos (+ los de --private-cases) con Haiku y, si se pide,
# la base de captions con Opus. GASTA dinero real: `--max-usd` es obligatorio; solo con el OK
# escrito. P. ej. `just eval-textos-clip-all --max-usd 0.20 --tag v3 --private-cases
# packages/api/evals/textos_clip/private/real_cases_v2.json`.
eval-textos-clip-all *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/textos_clip/run_once.py --env-file .env --live-all {{args}}

# Fase 6 (plan §7): referentes (real labelled accounts), Brand Kit documents (fictional),
# ad-image scenes (Seedream, images go to the review queue).
eval-referentes *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/referentes_ai/run_experiment.py {{args}}

eval-documentos *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/brief_ai/run_experiment.py {{args}}

eval-escenas *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/scenes_ai/run_experiment.py {{args}}

# m-25112921: the avatar as a character in its scene, path A (Seedance 2.5 omni). `plan` and
# `--dry-run` quote it and send nothing; a paid run needs --i-have-spend-authorization and
# --max-usd (Deivid's written OK), and scenes run 23:00-05:00 Bogotá unless --allow-daytime.
eval-avatar-escena *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/avatar_escena/run_experiment.py {{args}}

# m-25129385 (ADR 50 §12.12): the realistic character drawn from a real person's photo
# (written permission required, photos never in the repo). Same guards as eval-avatar-escena.
# --estilo realista (AVFOTO-001, default) | animado (AVFOTO-002).
eval-avatar-foto *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/avatar_escena/personaje_foto.py {{args}}

# m-25129406 (ADR 50 §13): «Sigue a la anterior» after the owner's OWN video, Seedance 2.5
# extend at the 480p draft. `plan` and `extender --dry-run` quote it and send nothing; a paid
# `extender` needs --i-have-spend-authorization and --max-usd (Deivid's OK in session) and
# runs 23:00-05:00 Bogotá unless --allow-daytime. Videos and outputs stay outside the repo.
eval-extender-propio *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/extender_video_propio/run_experiment.py {{args}}

# m-24849234: Seedream 5.0 pro color/texture matrix. `--dry-run` quotes it and sends nothing;
# a paid run needs --i-have-spend-authorization (the founder authorizes each one).
eval-plantillas *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/plantillas_ai/run_experiment.py {{args}}

# The scene images from Langfuse to packages/api/evals/scenes_ai/imagenes/ (git-ignored).
eval-escenas-imagenes:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/scenes_ai/export_images.py

# ATENDER-4a (m-24848532): comment triage (Haiku 5.5) + public drafts for any comment.
# `--agreement` is free (κ only); `--classify`, `--baseline` and `--drafts` call Claude.
eval-replies *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/replies_ai/run_experiment.py {{args}}

# m-24854495: the sentiment golden set + blind labelling kit (offline, no API). Real
# comments are written OUTSIDE the repo (~/qualify-eval-data/sentiment/). Subcommands:
# public | anonymize --raw <csv> | build [--real <jsonl>] | merge --sheet name=<csv> ...
sentiment-kit *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/replies_ai/sentiment_kit.py {{args}}

# PB-6 (m-24852200): real cost of one Alta prefill — LIVE credits + tokens, local stack only.
eval-precarga *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/alta_prefill_cost/run_experiment.py {{args}}

# m-25017274: «Mejorar mi texto» — six fictional food briefs, two presses each, how much
# the answers repeat (similarity), new numbers and cost. Spends ≈ USD 0.08 per run.
eval-mejorar-texto *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/mejorar_texto/run_experiment.py {{args}}

# «Arma mi menú»: eleven fictional businesses, most not food — valid menu, the owner's
# literal words, expected facts and gaps. Spends ≈ USD 0.25-0.40 per run; stops at `--cap-usd`.
eval-menu-whatsapp *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/menu_whatsapp/run_experiment.py {{args}}

# m-25434965: «Pídele un cambio a la IA» — 42 fictional requests, three runs, against the agreed
# minimums: the right changes, unrequested ones, invented data, cost per request. Spends an
# estimated USD 1.3-3.2 (never measured); stops at `--cap-usd`. `--verdict` judges again for free.
eval-menu-whatsapp-cambios *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/menu_whatsapp_edit/run_experiment.py {{args}}

# m-25026482: awareness levels + business perks — angles, copy and video by parts, baseline
# vs change, Haiku 5.5 judge. `--suite identity` is free; a paid run stops at `--cap-usd`.
eval-niveles *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/niveles_consciencia/run_experiment.py {{args}}

# m-25042550: the layer that picks a recipe of the brand's style vs today's generic layer.
# Without `--i-have-spend-authorization` it only quotes; US$1.50 is the cap of every run together,
# kept in `~/.qualify-evals/capa_estilo.jsonl` (created once with `--create-ledger`).
eval-capa-estilo *args:
    PYTHONUTF8=1 uv run --no-sync --env-file .env python packages/api/evals/capa_estilo/run.py {{args}}

# m-25042555: whole rounds of brand style proposals (Opus 5.5) through the production executor.
# Without `--i-have-spend-authorization` it only quotes; US$2.00 is the cap of every run together,
# kept in `~/.qualify-evals/estilo_propuestas.jsonl` (created once with `--create-ledger`).
eval-estilo-propuestas *args:
    PYTHONUTF8=1 uv run --no-sync --env-file .env python packages/api/evals/estilo_propuestas/run.py {{args}}

# m-25446178: the tone proposed from the publications, on SYNTHETIC businesses, against labels
# frozen first by a stronger Claude model. Without `--i-have-spend-authorization` it only quotes;
# US$1.00 is the cap of every run together (`--create-ledger` makes its ledger once).
eval-tono *args:
    PYTHONUTF8=1 uv run --no-sync --env-file .env python packages/api/evals/tono_publicaciones/run.py {{args}}

# VE-14 (m-24921071): «Proponerme las partes» over REAL briefs (cases.json, git-ignored).
# `--dry-run` quotes and sends nothing; a paid run stops at `--cap-usd` (default 1.50).
eval-partes *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/proponer_partes/run_experiment.py {{args}}

# EF-20 (m-25026599): text and logo out of the subject, by Haiku 5.5 with vision, on a labelled
# golden set kept OUTSIDE the repo (`--cases`). Without `--i-have-spend-authorization` it only
# builds and quotes the requests; a paid run refuses to start over `--max-usd` (at most 2).
eval-lugar *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/lugar_por_vision/run_experiment.py {{args}}

# VE-05 (m-24921050): cut F1 at ±0.25 s and people/face accuracy of the reel analysis against
# the human sheet docs/modelos-generativos/ve05-anotacion-cortes-rostros.csv. Offline, free.
eval-cortes-rostros *args:
    PYTHONUTF8=1 uv run --no-sync python packages/api/evals/reel_shots_ai/score.py {{args}}

# m-24852161: fingerprints (never values) of the BytePlus keys in .env — the eval key
# (QUALIFY_BYTEPLUS_ARK_EVAL_API_KEY) must differ from the app's and from production's
# (QUALIFY_BYTEPLUS_ARK_PROD_KEY_FINGERPRINT). Exit 1 on a clash. Calls nothing.
byteplus-llaves *args:
    PYTHONUTF8=1 uv run --no-sync python -m qualify_api.evals.byteplus_eval_guard {{args}}

# --- Puerta de merge (infra/github/README.md) ---------------------------------------
# La regla de GitHub exige `test` en verde; esta puerta cubre además lo que ella no mira:
# `just merge 81` se niega si falta o falló alguno de los checks requeridos; un admin puede
# forzar a propósito con `just merge 81 --admin` (queda un comentario en el PR).
# `--check-only` corre toda la puerta (CI + «Pantalla» + migraciones + arquitectura) y para antes
# del merge. Un PR que cambia una pantalla (`Qualify/`, `assets/`) dice en «## Pantalla» si se vio
# en un celular (dev/screen_pr.py, m-25456134): con `--admin` avisa y lo anota en el comentario.
# La guarda de migraciones (`just migration-guard`, m-24971869) corre siempre, también con
# `--admin`: dos migraciones con el mismo número o una rama de Alembic rompen cada deploy.
# Después corre la de arquitectura (`just architecture-guard`, m-25397998): con `--admin` avisa,
# sigue adelante y lo anota en el comentario del PR.
#
# REST only (`gh api`), never `gh pr view/merge/comment`: those go through GraphQL, which
# Claude Code cloud sessions cannot reach — this way the same gate works from the Mac and
# from the cloud. The rollup = latest check run per name + commit statuses on the PR head.
merge pr *flags:
    #!/usr/bin/env bash
    set -euo pipefail
    # Ctrl-C stops here whatever the command that was running answers: with `--admin`, an
    # interrupted guard must never end in a merge.
    trap 'exit 130' INT
    trap 'exit 143' TERM
    repo=repos/AttitudeFactory/Qualify
    admin=false; check_only=false
    for flag in {{flags}}; do
      case "$flag" in
        --admin) admin=true ;;
        --check-only) check_only=true ;;
        *) echo "just merge: opción desconocida '$flag' (válidas: --admin, --check-only)." >&2; exit 2 ;;
      esac
    done
    # `test` must always report. The others live in path-filtered workflows (images.yml,
    # render.yml) that start no runner when the PR does not touch their inputs, so they are
    # required only when they reported — and then they must be green.
    # `test` appears only once the other jobs of `ci` end (it `needs` them), so they are named
    # too: an older green `test` on the same commit does not count while a new run is going.
    required="test"
    required_if_present="scope lint offline-1 offline-2 offline-3 offline-4 offline-5 offline-6 offline-7 offline-8 db-1 db-2 db-3 docker-deploy node-render docker-render"
    pr_state=$(gh api "$repo/pulls/{{pr}}" --jq '"\(.state) \(.merged) \(.head.sha)"')
    read -r state merged sha <<<"$pr_state"
    [ "$state" = open ] || { echo "just merge: #{{pr}} no está abierto (state=$state merged=$merged)." >&2; exit 1; }
    rollup=$(
      gh api "$repo/commits/$sha/check-runs?per_page=100" --jq '.check_runs[] | "\(.name)=\((.conclusion // .status) | ascii_upcase)"'
      gh api "$repo/commits/$sha/status" --jq '.statuses[] | "\(.context)=\(.state | ascii_upcase)"'
    )
    missing=""; failed=""
    for job in $required $required_if_present; do
      state=$(printf '%s\n' "$rollup" | awk -F= -v j="$job" '$1==j {print $2; exit}')
      case "${state:-}" in
        SUCCESS) ;;
        # A skipped `test` ran nothing (a draft's); the others are skipped on docs-only PRs.
        SKIPPED) case " $required " in *" $job "*) failed="$failed $job=$state" ;; esac ;;
        "") case " $required " in *" $job "*) missing="$missing $job" ;; esac ;;
        *) failed="$failed $job=$state" ;;
      esac
    done
    # The matrix of `render` reports one check per part, «brand-still-layout (1 2)»: every
    # one that reported counts, whatever its parts are called.
    parts=$(printf '%s\n' "$rollup" | awk -F= '$1 ~ /^brand-still-layout( |$)/ && $2 != "SUCCESS" && $2 != "SKIPPED" {printf " «%s»=%s", $1, $2}')
    failed="$failed$parts"
    # They need `docker-render`, so nothing of them exists for some seconds after it ends: once it
    # ran, the ten must have reported (render.yml's `matrix.parts`; the tests compare the number).
    layout_parts=10
    image=$(printf '%s\n' "$rollup" | awk -F= '$1=="docker-render" {print $2; exit}')
    reported=$(printf '%s\n' "$rollup" | awk -F= '$1 ~ /^brand-still-layout( |$)/ && $2 != "SKIPPED" && !seen[$1]++ {n++} END {print n+0}')
    if [ -n "$image" ] && [ "$image" != SKIPPED ] && [ "$reported" -lt "$layout_parts" ]; then
      missing="$missing brand-still-layout ($reported de $layout_parts partes)"
    fi
    if [ -n "$missing$failed" ] && [ "$admin" != true ]; then
      echo "just merge: NO se mergea #{{pr}}." >&2
      [ -n "$failed" ] && echo "  checks fallidos o en curso:$failed" >&2
      [ -n "$missing" ] && echo "  checks sin reportar:$missing" >&2
      echo "  Un administrador puede forzar a propósito: just merge {{pr}} --admin" >&2
      exit 1
    fi
    # m-25456134: a PR that changes a screen says in its body whether someone saw it on a phone
    # and, for a fix, where the bug came from. The script prints what is missing.
    p=python3; "$p" -c '' 2>/dev/null || p=python
    screen=""; screen_rc=0
    "$p" dev/screen_pr.py check {{pr}} --repo AttitudeFactory/Qualify || screen_rc=$?
    if [ "$screen_rc" != 0 ]; then
      # As with the architecture guard: only these two are results of the check.
      case "$screen_rc" in
        1) screen="la sección «## Pantalla» incompleta" ;;
        2) screen="la sección «## Pantalla» sin comprobar" ;;
        *) exit "$screen_rc" ;;
      esac
      if [ "$admin" != true ]; then
        echo "just merge: NO se mergea #{{pr}} ($screen)." >&2
        echo "  Un administrador puede forzar a propósito: just merge {{pr}} --admin" >&2
        exit "$screen_rc"
      fi
      echo "just merge: AVISO — --admin sigue adelante con $screen." >&2
    fi
    # Not bypassed by --admin: CI ran against an older main, and a parallel merge may have
    # taken this PR's migration number since (0131, 0134 and 0136 on 2026-11-06).
    # Blind spot: a merge landing on main between this check and the PUT (~1 s) goes unseen —
    # the merge API can pin the PR head (`sha`) but not the base.
    "{{just_executable()}}" --justfile "{{justfile()}}" migration-guard {{pr}} main "$sha"
    # CI never runs on main: two PRs can each pass and break the architecture tests together.
    arch=""; rc=0
    "{{just_executable()}}" --justfile "{{justfile()}}" architecture-guard {{pr}} main "$sha" || rc=$?
    if [ "$rc" != 0 ]; then
      # Only these two are results of the guard; anything else (interrupted, killed, broken)
      # stops the merge, `--admin` or not.
      case "$rc" in
        1) arch="la guarda de arquitectura en rojo" ;;
        3) arch="la arquitectura sin comprobar (la guarda no pudo correr)" ;;
        *) exit "$rc" ;;
      esac
      if [ "$admin" != true ]; then
        echo "just merge: NO se mergea #{{pr}} ($arch)." >&2
        echo "  Un administrador puede forzar a propósito: just merge {{pr}} --admin" >&2
        exit "$rc"
      fi
      echo "just merge: AVISO — --admin sigue adelante con $arch." >&2
    fi
    if [ "$check_only" = true ]; then
      if [ -n "$screen$arch" ]; then
        why="$screen"
        [ -z "$arch" ] || why="${why:+$why; y con }$arch"
        echo "just merge --check-only: #{{pr}} NO pasa la puerta ($why); con --admin se mergearía igual." >&2
        [ "$rc" != 0 ] || rc=$screen_rc
        exit "$rc"
      fi
      echo "just merge --check-only: #{{pr}} pasa la puerta en $sha (no se mergea)."
      exit 0
    fi
    if [ "$admin" = true ] && [ -n "$missing$failed$screen$arch" ]; then
      why=""
      [ -z "$missing$failed" ] || why="checks pendientes o fallidos:$failed$missing"
      [ -z "$screen" ] || why="${why:+$why; y con }$screen"
      [ -z "$arch" ] || why="${why:+$why; y con }$arch"
      gh api "$repo/issues/{{pr}}/comments" -f body="Merge forzado por un administrador con \`just merge --admin\` con $why" >/dev/null
    fi
    # `sha` pins the merge to the head that was checked: a push after the check is refused.
    gh api -X PUT "$repo/pulls/{{pr}}/merge" -f merge_method=merge -f sha="$sha" --jq '"#{{pr}}: \(.message) (\(.sha))"'

# Guarda de migraciones de `just merge` (m-24971869). Sola, en seco: `just migration-guard
# <pr> [base] [sha]` contra cualquier ref de GitHub, o `just migration-guard <base>..<head>`
# contra un repo git local (antes de abrir el PR; también es como se prueba). Silenciosa y
# exit 0 si el PR no toca migrations/postgres/versions/. Si lo toca, se niega cuando:
#   - modifica una migración que ya está en `base` (Alembic no re-corre una aplicada);
#   - borra o renombra una cuya `revision` desaparece (cada deploy siguiente: «Can't locate
#     revision»). Renumerar una que no se desplegó, como #510, sí pasa: su número sigue en base;
#   - agrega una con un número que `base` ya tiene, o cuyo nombre no empieza por su `revision`;
#   - su primera migración nueva no parte de las cabezas de `base`: un id si hay una cabeza,
#     o exactamente la tupla de todas si hay varias (revision de merge de Alembic);
#   - `base` (sin lo que el PR quita) tiene dos archivos con el mismo número.
# Supuestos: los ids de `base` salen del prefijo del nombre (`revision` == prefijo, se
# verifica en todos), las cabezas se calculan leyendo todos los archivos de `base`, y la API
# de contenidos lista hasta 1000 archivos por directorio. `down_revision` en tupla, en una
# línea. En modo rango hay que hacer `git fetch` antes: se niega si `base` está detrás de origin.
migration-guard pr base="main" sha="":
    #!/usr/bin/env bash
    set -euo pipefail
    repo=repos/AttitudeFactory/Qualify
    dir=migrations/postgres/versions
    pr="{{pr}}"; base="{{base}}"; sha="{{sha}}"
    # Data sources: GitHub (REST only) for a PR number, local git for `<base>..<head>`.
    if [[ "$pr" == *..* ]]; then
      base=${pr%%..*}; sha=${pr##*..}; label="$pr"
      # A stale local base would list main's newer files as "added" and pass: refuse unless
      # the base already contains the remote tip (`git fetch` first, then origin/main..HEAD).
      bname=${base#origin/}
      if git show-ref --verify -q "refs/remotes/origin/$bname"; then
        remote_tip=$(git ls-remote origin "refs/heads/$bname" 2>/dev/null | cut -f1) || remote_tip=""
        if [ -z "$remote_tip" ]; then
          echo "just migration-guard: aviso — no se pudo leer origin/$bname; se compara contra el $base local." >&2
        elif ! git merge-base --is-ancestor "$remote_tip" "$base" 2>/dev/null; then
          echo "just migration-guard: $base está detrás de origin ($bname = ${remote_tip:0:8}): corre \`git fetch origin\` y usa origin/$bname..HEAD." >&2
          exit 1
        fi
      fi
      changes() { git diff --name-status -M "$base...$sha" -- "$dir" | awk -F'\t' '
        $1=="A" {print "added", $2, "-"} $1=="M" {print "modified", $2, "-"} $1=="D" {print "removed", $2, "-"}
        $1 ~ /^R/ {print "renamed", $3, $2} $1 ~ /^C/ {print "copied", $3, $2}'; }
      raw() { git show "$2:$1"; }
      list_base() { git ls-tree --name-only "$base" "$dir/" | sed 's|.*/||'; }
    else
      label="#$pr"
      [ -n "$sha" ] || sha=$(gh api "$repo/pulls/$pr" --jq .head.sha)
      changes() { gh api "$repo/pulls/$pr/files?per_page=100" --paginate --jq \
        ".[] | \"\(.status) \(.filename) \(.previous_filename // \"-\")\""; }
      raw() { gh api -H "Accept: application/vnd.github.raw" "$repo/contents/$1?ref=$2"; }
      list_base() { gh api "$repo/contents/$dir?ref=$base" --jq '.[] | select(.type=="file") | .name'; }
    fi
    rev_of() { sed -nE "s/^revision(: [^=]+)? = ['\"]([^'\"]+)['\"][[:space:]]*(#.*)?$/\2/p" | head -n1; }
    # One id, or every id of a one-line tuple (merge revision), sorted; empty = unreadable.
    downs_of() { { sed -nE 's/^down_revision(: [^=]+)? = (.*)$/\2/p' | head -n1 |
      grep -oE "['\"][^'\"]+['\"]" | tr -d "'\"" | sort -u | paste -sd ' ' -; } || true; }
    is_mig() { awk -v d="$dir/" -v c="$1" '{ if (index($c, d) == 1 && $c ~ /\.py$/) print $c }'; }
    problems=""
    add() { problems="$problems"$'\n'"  $*"; }
    ch=$(changes)
    added=$(printf '%s\n' "$ch" | awk '$1=="added"||$1=="renamed"||$1=="copied"' | is_mig 2)
    gone=$(printf '%s\n' "$ch" | awk '$1=="removed" {print $1, $2} $1=="renamed" {print $1, $3}' | is_mig 2)  # paths
    edited=$(printf '%s\n' "$ch" | awk '$1=="modified"||$1=="changed"' | is_mig 2)
    [ -n "$added$gone$edited" ] || exit 0
    for path in $edited; do
      add "${path##*/} ya está en $base y el PR la modifica: Alembic no vuelve a correr una migración aplicada, así que producción y una base nueva quedan distintas. Escribe una migración nueva (y si es para unir dos cabezas, una de merge)."
    done
    kept=$(list_base | awk '/\.py$/' | { grep -vxF -f <(printf '%s\n' "$gone" | sed '/^$/d; s|.*/||') || true; } | sort)
    kept_revs=$(printf '%s\n' "$kept" | sed '/^$/d; s/_.*//' | sort -u)
    dups=$(printf '%s\n' "$kept" | sed '/^$/d; s/_.*//' | sort | uniq -d)
    for r in $dups; do
      add "$base ya tiene dos migraciones $r ($(printf '%s\n' "$kept" | awk -F_ -v r="$r" '$1==r' | paste -sd ' ' -)): arregla main primero, renumerando la que no se desplegó (como #510)."
    done
    # Heads = base revisions that no base file names as down_revision. Every base file is
    # read (8 in parallel: ~140 raw reads, a few seconds), so a fork far back is still seen.
    export -f raw rev_of downs_of; export repo dir base
    # shellcheck disable=SC2016 # expanded by the inner bash, per file
    wrows=$(printf '%s\n' "$kept" | sed '/^$/d' | xargs -P 8 -I{} bash -c \
      'b=$(raw "$dir/$1" "$base") || b=""; printf "%s|%s|%s\n" "$(printf "%s\n" "$b" | rev_of)" "$(printf "%s\n" "$b" | downs_of)" "$1"' _ {})
    bad=$(printf '%s\n' "$wrows" | awk -F'|' 'NF == 3 { split($3, p, "_"); if ($1 != p[1]) print $3 " (" $1 ")" }')
    while IFS= read -r b; do
      [ -z "$b" ] || add "$b en $base: revision distinta del número del nombre, o no se pudo leer; revisa a mano."
    done <<<"$bad"
    heads=$(printf '%s\n' "$wrows" | sed '/^$/d' | awk -F'|' '{rev[NR]=$1; nm[NR]=$3; n=split($2, a, " "); for (i=1; i<=n; i++) ref[a[i]]=1}
      END {for (i=1; i<=NR; i++) if (!(rev[i] in ref)) print rev[i] "|" nm[i]}')
    head_ids=$(printf '%s\n' "$heads" | cut -d'|' -f1 | sed '/^$/d' | sort -u | paste -sd ' ' -)
    head_desc=$(printf '%s\n' "$heads" | cut -d'|' -f2 | paste -sd ' ' -)
    rows=""; new_revs=""
    for path in $added; do
      body=$(raw "$path" "$sha")
      rev=$(printf '%s\n' "$body" | rev_of); downs=$(printf '%s\n' "$body" | downs_of); name=${path##*/}
      if [ -z "$rev" ] || [ -z "$downs" ]; then
        add "$name: no se pudo leer revision/down_revision (una tupla tiene que ir en una sola línea)."
        continue
      fi
      [ "$rev" = "${name%%_*}" ] || add "$name declara revision '$rev', pero su nombre empieza por '${name%%_*}': nombre y revision tienen que coincidir."
      taken=$(printf '%s\n' "$kept" | awk -F_ -v r="$rev" '$1==r' | paste -sd ' ' -)
      [ -z "$taken" ] || add "$base ya tiene la migración $rev ($taken); el PR agrega $name."
      rows="$rows$rev|$downs|$name"$'\n'; new_revs="$new_revs $rev"
    done
    # shellcheck disable=SC2086 # word splitting intended: one revision per line
    all_revs=$(printf '%s\n' $kept_revs $new_revs)
    for entry in $gone; do
      r=$(raw "$entry" "$base" | rev_of); name=${entry##*/}
      if ! printf '%s\n' "$all_revs" | awk -v r="$r" '$0 == r {f = 1} END {exit !f}'; then
        add "el PR quita $name (revision $r), que ya está en $base: si se desplegó, cada deploy siguiente falla con «Can't locate revision». Para deshacerla, escribe una migración nueva."
      fi
    done
    low=""
    if [ -n "$rows" ]; then
      IFS='|' read -r low_rev low_downs low_name < <(printf '%s' "$rows" | sort | head -n1)
      low="$low_rev"
      if [ "$low_downs" != "$head_ids" ]; then
        case "$head_ids" in
          *" "*) add "$base tiene varias cabezas ($head_desc) y $low_name parte de ($low_downs): la primera migración nueva tiene que ser una de merge con down_revision = exactamente esas cabezas." ;;
          *) add "$low_name ($low_rev) parte de ($low_downs), pero la última migración de $base es $head_ids ($head_desc)." ;;
        esac
      fi
    fi
    if [ -n "$problems" ]; then
      echo "just merge: NO se mergea $label — sus migraciones chocan con $base:$problems" >&2
      echo "  Mergea main en la rama y renumera o escribe una migración nueva — skill qualify-migration." >&2
      echo "  --admin no salta esta guarda: una migración repetida, borrada o editada rompe cada deploy." >&2
      exit 1
    fi
    if [ -n "$low" ]; then
      echo "just merge: migraciones de $label OK sobre $base ($low parte de $head_ids)."
    else
      echo "just merge: migraciones de $label OK sobre $base (no agrega; lo que quita conserva cada revision)."
    fi

# Guarda de arquitectura de `just merge` (m-25397998): corre tres pruebas estáticas (ciclos,
# pantallas sin base y topes de deuda de las pantallas, m-25418604) sobre el PR combinado con la base de hoy, porque el CI no corre sobre main.
# Sola: `just architecture-guard <pr> [base] [sha]`, o `just architecture-guard <base>..<head>`
# contra el repo git local (antes de abrir el PR). No toca ramas, índice ni árbol de trabajo,
# ni el venv del proyecto. Silenciosa y exit 0 si el PR no cambia ningún `.py`.
# Exit 1: las pruebas fallan (o el PR las deja sin archivo). Exit 3: no pudo correr.
# Corre código del PR en este equipo: nunca el de un fork, y sin las variables del entorno.
[no-exit-message]
architecture-guard pr base="main" sha="":
    #!/usr/bin/env bash
    set -euo pipefail
    # Signals are ignored from the first one, so a second one cannot cut the removal halfway.
    trap 'trap "" INT TERM; exit 130' INT
    trap 'trap "" INT TERM; exit 143' TERM
    pr="{{pr}}"; base="{{base}}"; sha="{{sha}}"
    ours=AttitudeFactory/Qualify
    tests="packages/api/tests/test_module_cycles.py packages/shared/tests/test_ui_database_sanctity.py Qualify/test_design_debt_guard.py"
    label="#$pr"
    [[ "$pr" != *..* ]] || label="$pr"
    update="Mergea main en la rama, corrige y espera a que el CI quede en verde."
    retry="No es un fallo de tu código. Resuelve la causa de arriba y vuelve a correr el comando."
    cannot() { # reason [next step]
      echo "just architecture-guard: la guarda NO PUDO CORRER sobre $label: $1" >&2
      echo "  ${2:-$retry}" >&2
      exit 3
    }
    if [[ "$pr" == *..* ]]; then
      base=${pr%%..*}; head=${pr##*..}
      base_sha=$(git rev-parse --verify -q "$base^{commit}") || cannot "no existe la ref $base."
      head_sha=$(git rev-parse --verify -q "${head:-HEAD}^{commit}") || cannot "no existe la ref $head."
      # Like migration-guard: a base behind origin would combine with an old main and pass.
      bname=${base#origin/}
      if git show-ref --verify -q "refs/remotes/origin/$bname"; then
        tip=$(git ls-remote origin "refs/heads/$bname" 2>/dev/null | cut -f1) || tip=""
        if [ -z "$tip" ]; then
          echo "just architecture-guard: aviso — no se pudo leer origin/$bname; se compara contra el $base local." >&2
        elif ! git merge-base --is-ancestor "$tip" "$base_sha" 2>/dev/null; then
          cannot "$base está detrás de origin: corre \`git fetch origin\` y usa origin/$bname..HEAD."
        fi
      fi
    else
      refs=$(git ls-remote origin "refs/heads/$base" "refs/pull/$pr/head") || cannot "no se pudo leer origin (¿sin red?)."
      base_sha=$(printf '%s\n' "$refs" | awk -v r="refs/heads/$base" '$2 == r {print $1}')
      head_sha=$(printf '%s\n' "$refs" | awk -v r="refs/pull/$pr/head" '$2 == r {print $1}')
      [ -n "$base_sha" ] && [ -n "$head_sha" ] || cannot "origin no tiene $base o el PR $pr."
      [ -z "$sha" ] || [ "$sha" = "$head_sha" ] || cannot "el PR cambió: origin tiene $head_sha y se revisó $sha. Vuelve a correr \`just merge\`."
      # By object and with no refmap: no shared ref nor FETCH_HEAD, which other sessions use.
      git fetch --quiet --no-tags --no-write-fetch-head --no-recurse-submodules --refmap= \
        origin "$base_sha" "$head_sha" || cannot "falló git fetch (¿sin red?)."
    fi
    merge_base=$(git merge-base "$base_sha" "$head_sha") || cannot "no hay un ancestro común con $base. Si el clon es superficial, corre \`git fetch --unshallow\`."
    changed=$(git diff --name-only --no-renames "$merge_base" "$head_sha" -- '*.py') || cannot "falló git diff."
    [ -n "$changed" ] || exit 0
    if [[ "$pr" != *..* ]]; then
      from=$(gh api "repos/$ours/pulls/$pr" --jq .head.repo.full_name) || cannot "no se pudo leer de qué repositorio viene el PR."
      [ "$from" = "$ours" ] || cannot "el PR viene de otro repositorio (${from:-desconocido}) y su código no se corre en este equipo." \
        "Que alguien del equipo revise el código y lo suba a una rama de $ours."
    fi
    rc=0
    merged=$(git merge-tree --write-tree "$base_sha" "$head_sha" 2>&1) || rc=$?
    if [ "$rc" = 1 ]; then
      cannot "el PR tiene conflictos con $base:"$'\n'"$(printf '%s\n' "$merged" | grep '^CONFLICT' | head -n 10)" "$update"
    fi
    [ "$rc" = 0 ] || cannot "falló git merge-tree (necesita git 2.38 o más): $(printf '%s\n' "$merged" | head -n 3)"
    # Read from the base, not from the PR: it ends up in the command that installs pytest. awk
    # reads it all: leaving early would break the pipe of a file this long, and fail.
    version=$(git show "$base_sha:uv.lock" | awk '$0 == "name = \"pytest\"" && !seen {getline; gsub(/version = |"/, ""); print; seen = 1}') || version=""
    [[ "$version" =~ ^[0-9]+(\.[0-9]+)*$ ]] || cannot "uv.lock de $base no dice qué versión de pytest usar."
    tmp=""; pids=""
    # The tests run in the background, which ignores Ctrl-C: end them before removing the tree.
    # `jobs -p` also covers a job not yet noted in `pids`. `wait` gets the pids: without
    # arguments, bash 5.3 can spin forever here after a signal.
    cleanup() {
      trap '' INT TERM
      pids=$(jobs -p)
      [ -z "$pids" ] || { kill $pids 2>/dev/null || true; wait $pids 2>/dev/null || true; }
      [ -z "$tmp" ] || rm -rf "$tmp"
    }
    trap cleanup EXIT
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/qualify-guard.XXXXXX") || cannot "no se pudo crear el directorio temporal."
    # Download with this shell's environment (proxy, certificates) while nothing of the PR is
    # there; the tests run later with a clean one and `--offline`, from the same cache.
    cache=$(uv --no-config cache dir) && pythons=$(uv --no-config python dir) ||
      cannot "uv no responde (¿está instalado?)."
    out=$(cd "$tmp" && UV_CACHE_DIR="$cache" UV_PYTHON_INSTALL_DIR="$pythons" \
      uv run --no-config --no-project --python 3.12 --with "pytest==$version" python -c pass 2>&1) ||
      cannot "uv no pudo preparar pytest $version (¿sin red?):"$'\n'"$(printf '%s\n' "$out" | tail -n 8)"
    # Not `git archive`: it obeys `export-ignore`, which would hide a file from the tests. No
    # attributes of the PR (no filters nor line-ending conversions) and no symlinks.
    empty=$(git hash-object -t tree /dev/null)
    export_tree() {
      GIT_INDEX_FILE="$tmp/index" GIT_ATTR_SOURCE="$empty" git -c core.symlinks=false \
        -c core.autocrlf=false -c core.hooksPath=/dev/null -c core.sparseCheckout=false "$@"
    }
    export_tree read-tree "${merged%%$'\n'*}" && export_tree checkout-index -a --prefix="$tmp/tree/" ||
      cannot "no se pudo extraer el árbol combinado."
    for t in $tests; do
      if [ ! -f "$tmp/tree/$t" ]; then
        echo "just architecture-guard: NO pasa $label: combinado con $base ya no existe $t." >&2
        echo "  Borrar o mover la prueba no apaga la guarda: restáurala (o cambia la receta en el mismo PR)." >&2
        exit 1
      fi
    done
    # From outside the tree, so uv reads no `.venv` nor `uv.toml` of the PR, and with a clean
    # environment, so no token of this shell reaches its code. Nothing of the project: no config,
    # no conftest (they import the application). Plain asserts: the output is the tests' own.
    # TEMP, TMP and SYSTEMROOT are Windows' own and hold no secret: without them uv writes its
    # temporary files under C:\WINDOWS and no test runs. Unset elsewhere, so nothing is added.
    path=""
    IFS=: read -r -a dirs <<<"$PATH"
    for d in "${dirs[@]}"; do
      [[ "$d" != /* ]] || path="${path:+$path:}$d"
    done
    cd "$tmp"
    i=0
    for t in $tests; do
      i=$((i + 1))
      env -i PATH="$path" HOME="${HOME:-}" TMPDIR="${TMPDIR:-/tmp}" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
        ${TEMP:+"TEMP=$TEMP"} ${TMP:+"TMP=$TMP"} ${SYSTEMROOT:+"SYSTEMROOT=$SYSTEMROOT"} \
        ${LANG:+"LANG=$LANG"} UV_CACHE_DIR="$cache" UV_PYTHON_INSTALL_DIR="$pythons" \
        uv run --offline --no-config --no-project --python 3.12 --with "pytest==$version" pytest -c /dev/null \
        --rootdir tree --confcutdir tree --noconftest -p no:cacheprovider --import-mode=importlib \
        --assert=plain --tb=short --color=no -q "tree/$t" >"out.$i" 2>&1 &
      pids="$pids $!"
    done
    passed=0; failed=""; broken=""; i=0
    set -- $pids
    for t in $tests; do
      i=$((i + 1)); rc=0
      wait "$1" || rc=$?
      shift
      out=$(cat "out.$i")
      summary=$(printf '%s\n' "$out" | tail -n 1)
      n=$(printf '%s\n' "$summary" | sed -nE 's/(^|.*[^0-9])([0-9]+) passed.*/\2/p')
      if [ "$rc" = 0 ] && [ "${n:-0}" -gt 0 ]; then
        passed=$((passed + n))
      elif [ "$rc" = 1 ] && printf '%s\n' "$summary" | grep -q '[0-9] failed'; then
        failed="$failed"$'\n'"--- $t ($summary)"$'\n'"$(printf '%s\n' "$out" | sed -n 's/^E //p' | sed -n '1,60p')"
      else
        broken="$broken"$'\n'"pytest no corrió ninguna prueba de $t como se esperaba (exit $rc):"$'\n'"$(printf '%s\n' "$out" | tail -n 15)"
      fi
    done
    if [ -n "$failed" ]; then
      echo "just architecture-guard: NO pasa $label: las pruebas de arquitectura FALLAN combinado con $base.$failed$broken" >&2
      echo "  $update" >&2
      exit 1
    fi
    [ -z "$broken" ] || cannot "${broken#?}"
    echo "just architecture-guard: arquitectura de $label OK combinado con $base ($passed pruebas)."

# Aplica la regla de `main` (requiere GitHub Team o repo público; ver infra/github/README.md).
protect-main:
    gh api -X POST repos/AttitudeFactory/Qualify/rulesets --input infra/github/ruleset-main.json

# --- Code graph (graphify, m-25129388) -------------------------------------------------
# The graph is built by .github/workflows/code-graph.yml from main (3×/day) and synced by
# the SessionStart hook; never `graphify update` locally (minutes, and through the worktree
# symlinks it would overwrite the shared copy with branch code).

# Sync now, in the foreground: link this worktree, download the latest graph if it changed.
graph-sync:
    p=python3; "$p" -c '' 2>/dev/null || p=python; "$p" dev/code-graph-sync.py --now

#   just graph-build          # skips if the published graph is already main's tip
#   just graph-build true     # rebuild anyway
# Ask CI to build and publish the graph of main now (REST dispatch, ~6 min of Actions).
graph-build force="false":
    gh api -X POST repos/AttitudeFactory/Qualify/actions/workflows/code-graph.yml/dispatches -f ref=main -f "inputs[force]={{force}}"
    @echo "Dispatched code-graph (force={{force}}): gh api 'repos/AttitudeFactory/Qualify/actions/workflows/code-graph.yml/runs?per_page=1' --jq '.workflow_runs[0].html_url'"

# The pytest command of the browser tests, without the paths. `e2e_with` adds packages for one
# run (`just e2e_with="--with <package>" …`, as `.github/workflows/e2e-daily.yml` does).
e2e_with := ""
e2e_pytest := 'uv run --no-sync --with pytest-playwright ' + e2e_with + ' pytest -p no:cacheprovider -o addopts="--import-mode=importlib"'

# Playwright browser tests (tests/e2e). In CI the chat group (`e2e-chat`) runs on PRs and the
# whole suite twice a day on main (`e2e-daily.yml`). Boots the
# app on 3390/8390 with fake auth and open signup, or uses QUALIFY_E2E_BASE_URL. Needs the
# compose Postgres (`just up`) and a Chromium
# (`uv run --with playwright playwright install chromium`).
# The specs that render also need `just render-up`; they are skipped without it.
e2e *ARGS:
    {{e2e_pytest}} tests/e2e {{ARGS}}

# The browser tests of the files given (one shard of `e2e-daily.yml`).
e2e-files +ARGS:
    {{e2e_pytest}} {{ARGS}}

# m-25455307: the chat tests that `.github/workflows/e2e-chat.yml` runs on a PR that touches a
# chat screen, in two parts that CI runs as parallel jobs. These two lists are the only ones of
# the group: every chat or reply screen fix adds its test to one of them (keep the parts about as
# long) and, if the file is new, to that workflow's `paths`. Fake bucket, no paid call.
# Left out on purpose: test_reply_box_tools_tap.py, 13 slow tests (about 13 more minutes).
e2e_chat_box := "\
    tests/e2e/test_reply_box_height.py \
    tests/e2e/test_reply_box_buttons_tap.py"
e2e_chat_others := "\
    tests/e2e/test_reply_box.py \
    tests/e2e/test_reply_box_width.py \
    tests/e2e/test_reply_box_font.py \
    tests/e2e/test_reply_box_name.py \
    tests/e2e/test_chat_thread.py \
    tests/e2e/test_inbox_whatsapp_chat.py \
    tests/e2e/test_chat_sent_previews.py \
    tests/e2e/test_phone_360_layout.py"

# The chat browser tests CI runs on a PR that touches a chat screen: both parts.
e2e-chat *ARGS:
    {{e2e_pytest}} {{e2e_chat_others}} {{e2e_chat_box}} {{ARGS}}

# The `box` part of `e2e-chat`: height of the reply box and taps on its buttons.
e2e-chat-box *ARGS:
    {{e2e_pytest}} {{e2e_chat_box}} {{ARGS}}

# The `others` part of `e2e-chat`: the rest of the group.
e2e-chat-others *ARGS:
    {{e2e_pytest}} {{e2e_chat_others}} {{ARGS}}

# m-24955929: Galería → Crear → «Por aprobar» (photo + clip, cut, choose, create), at
# 360 px and desktop. The app it boots — and media-worker — run on a fake bucket
# (QUALIFY_OBJECT_STORE_DIR, a temp dir) with fake copy (QUALIFY_COPY_FAKE=1): never the
# real R2, no paid call. Needs ffmpeg and the compose Postgres/Redis (`just up`); the run
# creates/migrates `qualify_test` itself, never the dev `qualify`.
e2e-galeria *ARGS:
    uv run --no-sync --with pytest-playwright pytest tests/e2e/test_galeria_to_por_aprobar.py -p no:cacheprovider -o addopts="--import-mode=importlib" {{ARGS}}

# m-25389196: «Editar video» of a made Clip, at 375 px and on a computer, and moving the texts
# and the logo in «Crear» (m-25454613). Its switches change
# other screens, so `just e2e` skips it. Fake bucket, no paid call, no render service.
e2e-editar-video *ARGS:
    QUALIFY_CLIP_EDITOR=on QUALIFY_CREATIVE_DISPATCHER=queue QUALIFY_CLIP_BLOCK_TRANSITIONS=on QUALIFY_CLIP_AI_PARTS=on {{e2e_pytest}} tests/e2e/test_edit_made_clip.py tests/e2e/test_move_in_create.py {{ARGS}}

# m-25042546 (ADR 52 §2.9): load ONE brand's existing style as its first `ported` version.
# Dry run unless --apply --confirm-target … --confirm-business … (both as the dry run prints them).
#   just brand-style-load --tenant <uuid> --brand <uuid> --folder <dir> --source "…" --loaded-by "…"
[positional-arguments]
brand-style-load *args:
    uv run --no-sync python -m qualify_api.creative.brand_style_load "$@"

# m-24852167: team-only, read-only queue/slots/waits report; no generation or messages.
creative-queue *args:
    uv run --no-sync python -m qualify_api.creative.worker.queue_cli {{args}}

# m-25398455, m-25398458: thread-pool wait and event-loop lag of `api` and `reflex`, and the
# Postgres connections of every process; with --events, time and bytes per event. Read only.
#   just runtime-metrics [--from <ISO>] [--to <ISO>] [--service <service>] [--json] [--events [--sort duration|bytes] [--limit N]]
runtime-metrics *args:
    uv run --no-sync python -m qualify_api.runtime_metrics.cli {{args}}

# m-24789547: scoped IG/FB deletion; dry run unless --execute. Always --tenant UUID.
# Manual support request: --tenant UUID --connection UUID --request --execute.
# Automatic production scheduling lives in connection-purge-worker (no cron setup).
connection-purge *args:
    uv run --no-sync python -m qualify_api.connections.purge_cli {{args}}

# Local scheduler loop, dry-run unless --execute. Scope is mandatory in the recipe.
connection-purge-worker tenant *args:
    uv run --no-sync python -m qualify_api.connections.purge_worker --tenant {{tenant}} {{args}}

# Isolated real loop, throwaway PostgreSQL + fake R2, no egress or production credentials.
mem-connection-purge-worker image="qualify-memtest:deps" *args:
    bash deploy/measure/connection-purge-worker-memory.sh {{image}} {{args}}
