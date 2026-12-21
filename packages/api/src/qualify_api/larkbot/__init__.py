"""The Lark ticket bot (m-25369456, `docs/bot-lark-tickets.md`).

A message to the bot (DM, or @mention in a group) → Claude drafts a Meegle Issue in the
team's format (`docs/formato-tickets-meegle.md`) → the bot answers with a card «Crear» /
«Descartar» → only «Crear» creates the Issue (Reporter Herwin, no Assignee: Backlog).
Internal tool of Attitude Factory: no tenant data, no table — Lark's own event id and the
card's message id, claimed in Redis, make every step idempotent.
"""
