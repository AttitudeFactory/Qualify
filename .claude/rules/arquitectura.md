---
paths:
  - "packages/**"
  - "migrations/**"
---

# Architecture rules

Detail behind `docs/reglas-desarrollo.md`, the rules for every developer.
`api/` = `packages/api/src/qualify_api/`. «Today» states what the code does; «Rule» binds new or
substantially changed code. Existing exceptions are debt: do not retrofit them, do not copy them.

## What runs today

- One Python monolith (`api/`), used in-process by the Reflex app through `Qualify/*_provider.py`
  and over HTTP through `api/http/`; one Postgres; Remotion (`packages/render`) is the only Node service.
- Background work is CLI loops (`python -m qualify_api.<module>.worker`) over Postgres queues.
- **Not in the code:** Celery, LangGraph, ClickHouse, n8n, an `agent_runs` table, an MCP server.
  `docs/arquitectura.md` §2–§5 draws some of them as the target (Celery and LangGraph, ADR 2, stay
  the goal: founder, 2026-12-23); never write code that assumes them, and do not start building
  them without a ticket and the founder's decision.

## Database

- Open the database only through a door in `packages/shared/src/qualify_shared/db/`. Never build an
  `Engine` or `Session` elsewhere (`test_session_sanctity.py`, which scans only `api`, `shared` and `scraper`).
- Use the narrowest door that works:

| Door | Use it for |
|---|---|
| `tenant_session(tenant_id)` | The default: anything about one business, under RLS |
| `global_session` | Global tables without tenant or RLS; importers pinned by `test_scrapecreators_gate_sanctity.py` |
| `credential_session(tenant_id)` | The only reader of credential ciphertext |
| `webhook_session` | Public webhook receiver, INSERT only |
| `webhook_worker_session` | Webhook processor and purge, before the tenant is known |
| `creative_worker_session` | Generation queue: order and slots, only from `api/creative/worker/` |
| `reels_worker_session` | Reel analysis and reel run queue workers |
| `connection_purge_session(tenant_id)` | The connection deletion worker |
| `admin_session` | BYPASSRLS: provisioning, operator CLIs, listing tenants for a worker. Never add it to a request path |

- A worker that finds work across businesses leaves its door with ids only, then reads and writes
  each business through `tenant_session` (`api/creative/worker/store.py`).
- Every table about a business has `tenant_id` + RLS in the same revision (`qualify-migration`).
- A table without `tenant_id` states the reason in its migration docstring (examples: 0117, 0119,
  0050). `test_rls_policy_shape.py` checks only tables that have the column, so review must catch it.
- Postgres is the only system of record. Put in Redis only what can be lost: locks, short-lived
  tokens, heartbeats, rate limits (`api/publishing/media_token.py`, `api/planner/heartbeat.py`).
- `Qualify/db.py` (SQLite) is a leftover used only by `Qualify/seed_data.py`: never import it.

## Modules

- Call another module through its service or the names its `__init__.py` exports; never through its
  tables, its SQL or a `_private` name.
- Do not add an import cycle between modules, not even with an import inside a function. Existing
  ones (`creative`↔`planner`, `conversations`↔`inbox`, `ads`↔`connections`…) are debt, not a
  precedent. `test_module_cycles.py` enforces it.
- Direct service calls are today's practice. ADR 6 (domain events as the contract) stays the goal
  (founder, 2026-12-23) but is not what the code does: the only event seam is
  `api/connections/events.py`. Do not build a bus without a ticket and the founder's decision.
- New UI code reaches data through a `Qualify/*_provider.py` that calls a service; it does not open a
  session itself. Several `Qualify/` modules still do; `test_ui_database_sanctity.py` blocks new ones.

## Copy these, do not invent another

| Need | Reference |
|---|---|
| Outbox: claim, retry, settle | `api/whatsapp/outbox.py` |
| Single writer + human approval | `api/conversations/outbox.py`, `test_conversations_outbox_sanctity.py` |
| Webhook inbox: record, then process | `api/webhooks/receiver.py`, `repository.py`, `processor.py` |
| Queue with leases and vendor slots | `api/creative/worker/` |
| «May this piece be published?» | `PostReader.get_publishable` → `api/planner/publishable.py` |
| Spend reserved before a paid call | `DollarMeter` (one run), `api/creative/suggestion_ledger.py` (caps), `metered_get` in `api/vendors/scrapecreators.py` |

- Call Claude only through `create_turn` or `messages_create` (`api/claude_tools.py`), with an
  `Attribution`. The exceptions listed in `test_claude_attribution.py` are not a precedent.
- A model's text is sent or published only after a person approves it (ADR 21c). Enforce it in code
  with `HumanApproval` (`api/assisted/approval.py`), never in the prompt.
- Keep slow or paid work out of the request path: enqueue a row and let a worker do it.
- Give every client of another service an explicit timeout, Redis and R2 included: the defaults wait
  up to minutes, or forever (`api/creative/queue_visibility.py` sets both Redis ones).
- In an async route, run blocking I/O (Redis, R2, database) through `asyncio.to_thread`: one
  synchronous call stops every other request of the process (`api/http/public_media_routes.py`).
- Do not wait for another service with a transaction open. The exception is a lock or row held on
  purpose, so that nothing is published twice (`api/planner/locks.py`) or for another reason listed in
  `docs/inventario-transacciones-abiertas.md`: do not move those calls out. A new case writes its
  reason beside the code, sets a timeout and is added there.
- Protect an invariant («only X writes Y») with a static test beside the existing `test_*_sanctity.py`.
