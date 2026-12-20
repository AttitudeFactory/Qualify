"""The bot's decisions: which events to trust, which to ignore, what runs after the answer.

Lark wants an answer within 3 s, so `handle` only verifies, deduplicates and decides; the
slow part (Claude, Meegle, the reply) comes back as `Outcome.job`, which the route runs
after answering (FastAPI background task).

Idempotency without a table: `larkbot:event:<event_id>` drops Lark's redeliveries, and
`larkbot:card:<message_id>` lets exactly one button of a card win — a double «Crear», or
«Crear» after «Descartar», changes nothing. Both are Redis `SET NX` with a TTL.

Who is heard: a person (`sender_type == "user"`, so never the bot itself) of the app's own
Lark tenant (an external user in a shared group carries another `tenant_key`). Which
members of the tenant can use the app is the app's availability in the Lark console.
"""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Protocol

from qualify_api.larkbot.draft import (
    ISSUE_TEMPLATE_ID,
    ISSUE_TYPE,
    ClaudeTicketDrafter,
    DraftError,
    TicketDraft,
    created_card,
    creating_card,
    discarded_card,
    draft_card,
    issue_fields,
    parse_draft,
)
from qualify_api.larkbot.lark import LarkClient, decrypt, signature_ok
from qualify_api.larkbot.settings import LarkBotSettings

logger = logging.getLogger("qualify_api.larkbot.bot")

EVENT_TTL_SECONDS = 24 * 3600
CARD_TTL_SECONDS = 30 * 24 * 3600
# While «Crear» runs: a restart that loses the job frees the card again after this.
CREATING_TTL_SECONDS = 10 * 60

HELP_TEXT = (
    "Escríbeme qué pasa o qué necesitas y te preparo el ticket de Meegle. Solo lo creo "
    "cuando tú lo confirmes. Por ahora leo solo texto (no audios ni fotos)."
)
DRAFT_FAILED_TEXT = (
    "No pude preparar el ticket con ese mensaje. Cuéntame un poco más: qué pasa o qué se "
    "quiere, y cómo sabremos que quedó listo."
)
CREATE_FAILED_NOTE = "**No se pudo crear el ticket en Meegle.** Vuelve a intentarlo con «Crear»."


class Unauthorized(Exception):
    """Not a Lark event the bot can trust: the route answers 401."""


class Claims(Protocol):
    def claim(self, key: str, ttl_seconds: int) -> bool: ...

    def keep(self, key: str, ttl_seconds: int) -> None: ...

    def release(self, key: str) -> None: ...


class RedisClaims:
    def __init__(self, redis: Any) -> None:
        self._redis = redis

    def claim(self, key: str, ttl_seconds: int) -> bool:
        return bool(self._redis.set(key, "1", nx=True, ex=ttl_seconds))

    def keep(self, key: str, ttl_seconds: int) -> None:
        self._redis.expire(key, ttl_seconds)

    def release(self, key: str) -> None:
        self._redis.delete(key)


class Drafter(Protocol):
    def draft(self, message: str) -> TicketDraft: ...


class LarkApi(Protocol):
    def reply(self, message_id: str, msg_type: str, content: Mapping[str, Any]) -> str: ...

    def update_card(self, message_id: str, card: Mapping[str, Any]) -> None: ...


@dataclass(frozen=True)
class Outcome:
    body: dict[str, Any] = field(default_factory=dict)
    job: Callable[[], None] | None = None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _toast(kind: str, text: str) -> dict[str, Any]:
    return {"type": kind, "content": text}


def message_text(message: Mapping[str, Any]) -> str:
    """The words of a text or rich-text message, without the @mentions."""
    try:
        content = _dict(json.loads(message.get("content") or "{}"))
    except ValueError:
        return ""
    kind = message.get("message_type")
    if kind == "text":
        text = str(content.get("text") or "")
    elif kind == "post":
        lines = [str(content.get("title") or "")]
        for row in content.get("content") or []:
            parts = row if isinstance(row, list) else []
            lines.append("".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)))
        text = "\n".join(lines)
    else:
        return ""
    for mention in message.get("mentions") or []:
        key = _dict(mention).get("key")
        if isinstance(key, str) and key:
            text = text.replace(key, "")
    return text.strip()


class LarkTicketBot:
    def __init__(
        self,
        settings: LarkBotSettings,
        *,
        lark: LarkApi,
        drafter: Drafter,
        create_issue: Callable[[TicketDraft], int],
        claims: Claims,
    ) -> None:
        self._settings = settings
        self._lark = lark
        self._drafter = drafter
        self._create_issue = create_issue
        self._claims = claims

    # -- the request ---------------------------------------------------------------------

    def _token_ok(self, token: Any) -> bool:
        return isinstance(token, str) and hmac.compare_digest(
            token, self._settings.verification_token
        )

    def handle(self, body: bytes, headers: Mapping[str, str]) -> Outcome:
        try:
            encrypted = _dict(json.loads(body)).get("encrypt")
            event = json.loads(decrypt(self._settings.encrypt_key, str(encrypted)))
        except (ValueError, TypeError) as exc:
            raise Unauthorized("not an event encrypted with our key") from exc
        if not isinstance(encrypted, str) or not isinstance(event, dict):
            raise Unauthorized("not an encrypted event")
        if event.get("type") == "url_verification":
            if not self._token_ok(event.get("token")):
                raise Unauthorized("bad verification token")
            return Outcome({"challenge": str(event.get("challenge") or "")})
        header = _dict(event.get("header"))
        if not signature_ok(self._settings.encrypt_key, headers, body):
            raise Unauthorized("bad signature")
        if not self._token_ok(header.get("token")):
            raise Unauthorized("bad verification token")

        event_id = header.get("event_id")
        if not isinstance(event_id, str) or not event_id:
            return Outcome()
        if not self._claims.claim(f"larkbot:event:{event_id}", EVENT_TTL_SECONDS):
            logger.info("larkbot: redelivered event %s ignored", event_id)
            return Outcome()
        tenant = header.get("tenant_key")
        payload = _dict(event.get("event"))
        event_type = header.get("event_type")
        if event_type == "im.message.receive_v1":
            return self._on_message(payload, tenant)
        if event_type == "card.action.trigger":
            return self._on_card(payload, tenant)
        return Outcome()

    def _on_message(self, event: Mapping[str, Any], tenant: Any) -> Outcome:
        sender = _dict(event.get("sender"))
        if sender.get("sender_type") != "user" or not tenant or sender.get("tenant_key") != tenant:
            return Outcome()
        message = _dict(event.get("message"))
        message_id = message.get("message_id")
        if not isinstance(message_id, str) or not message_id:
            return Outcome()
        return Outcome(job=partial(self._draft_and_reply, message_id, message_text(message)))

    def _on_card(self, event: Mapping[str, Any], tenant: Any) -> Outcome:
        operator = _dict(event.get("operator"))
        if not tenant or operator.get("tenant_key") != tenant:
            return Outcome(
                {
                    "toast": _toast(
                        "error", "Solo el equipo de Attitude Factory puede usar este botón."
                    )
                }
            )
        value = _dict(_dict(event.get("action")).get("value"))
        message_id = _dict(event.get("context")).get("open_message_id")
        action = value.get("action")
        if not isinstance(message_id, str) or action not in ("create", "discard"):
            return Outcome()
        draft: TicketDraft | None = None
        if action == "create":
            try:
                draft = parse_draft(_dict(value.get("draft")))
            except DraftError:
                return Outcome(
                    {
                        "toast": _toast(
                            "error",
                            "No pude leer este borrador. Escríbeme el mensaje otra vez y te "
                            "preparo uno nuevo.",
                        )
                    }
                )
        ttl = CARD_TTL_SECONDS if draft is None else CREATING_TTL_SECONDS
        if not self._claims.claim(f"larkbot:card:{message_id}", ttl):
            return Outcome({"toast": _toast("info", "Este borrador ya se creó o se descartó.")})
        if draft is None:
            return Outcome(
                {
                    "toast": _toast("info", "Borrador descartado."),
                    "card": {"type": "raw", "data": discarded_card()},
                }
            )
        return Outcome(
            {
                "toast": _toast("info", "Creando el ticket…"),
                "card": {"type": "raw", "data": creating_card(draft)},
            },
            job=partial(self._create, message_id, draft),
        )

    # -- after the answer ----------------------------------------------------------------

    def _draft_and_reply(self, message_id: str, text: str) -> None:
        try:
            if not text:
                self._lark.reply(message_id, "text", {"text": HELP_TEXT})
                return
            try:
                draft = self._drafter.draft(text)
            except Exception as exc:  # noqa: BLE001 — Claude down or an unusable draft
                logger.warning("larkbot: no draft (%s)", type(exc).__name__)
                self._lark.reply(message_id, "text", {"text": DRAFT_FAILED_TEXT})
                return
            self._lark.reply(message_id, "interactive", draft_card(draft))
        except Exception:  # noqa: BLE001 — a background task has nobody to raise to
            logger.exception("larkbot: could not answer message %s", message_id)

    def _create(self, message_id: str, draft: TicketDraft) -> None:
        key = f"larkbot:card:{message_id}"
        try:
            work_item_id = self._create_issue(draft)
        except Exception as exc:  # noqa: BLE001
            # shortcut: a create that reached Meegle but timed out here can be retried into a
            # duplicate; upgrade to a lookup by title if that ever happens.
            logger.error("larkbot: Meegle create failed (%s)", type(exc).__name__)
            self._claims.release(key)
            self._safe_update(message_id, draft_card(draft, note=CREATE_FAILED_NOTE))
            return
        logger.info("larkbot: created m-%s from card %s", work_item_id, message_id)
        self._safe_update(message_id, created_card(draft, work_item_id))
        self._claims.keep(key, CARD_TTL_SECONDS)

    def _safe_update(self, message_id: str, card: Mapping[str, Any]) -> None:
        try:
            self._lark.update_card(message_id, card)
        except Exception:  # noqa: BLE001
            logger.exception("larkbot: could not update card %s", message_id)


def production_bot() -> LarkTicketBot:
    """Raises `LarkBotNotConfigured` / `MeegleNotConfigured` while the bot is off."""
    import redis  # noqa: PLC0415 — importing this module never needs a Redis

    from qualify_api.config import redis_url  # noqa: PLC0415
    from qualify_api.meegle.client import MeegleClient  # noqa: PLC0415
    from qualify_api.meegle.settings import MeegleSettings  # noqa: PLC0415

    settings = LarkBotSettings.from_env()
    meegle = MeegleClient(MeegleSettings.from_env())

    def create_issue(draft: TicketDraft) -> int:
        return meegle.create_workitem(
            work_item_type=ISSUE_TYPE,
            template_id=ISSUE_TEMPLATE_ID,
            name=draft.title,
            field_value_pairs=issue_fields(draft, settings.reporter_user_key),
        )

    return LarkTicketBot(
        settings,
        lark=LarkClient(settings),
        drafter=ClaudeTicketDrafter(),
        create_issue=create_issue,
        claims=RedisClaims(redis.Redis.from_url(redis_url(), decode_responses=True)),
    )
