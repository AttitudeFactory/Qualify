"""Production assembly for commercial intent (m-24789644) — the analogue of
`sentiment/composition.py`. `analyze_pending_intents` and `current_signals` are the
published seams (plain functions over ids); the Interacciones UI and QUA-229 call these,
never the repository or the classifier directly.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final
from uuid import UUID

from qualify_shared.db.session import tenant_session

from qualify_api.ads.interested_cost import ad_messages_since
from qualify_api.claude_tools import MissingAPIKey, api_key_from_env
from qualify_api.connections.models import SocialConnection
from qualify_api.intent.classifier import CLAUDE_INTENT_MODEL, ClaudeIntentClassifier
from qualify_api.intent.contract import IntentSignal
from qualify_api.intent.repository import PostgresIntentRepository
from qualify_api.intent.service import IntentAnalysisSummary, IntentService
from qualify_api.sentiment.repository import AnalysisVersion

#: The version this deployment analyzes under. Bumping any field (a new prompt, a new
#: model) makes every comment pending again under the new version — no backfill flag;
#: the old rows stay, append-only.
CURRENT_INTENT_VERSION: Final = AnalysisVersion(
    detector_version="intent-claude-v2",
    pipeline_version="intent-pipeline-v1",
    model_id=CLAUDE_INTENT_MODEL,
    model_revision=None,
)


class IntentModelUnavailable(Exception):
    """The classifier cannot run here (`QUALIFY_ANTHROPIC_API_KEY` is not set). Raised
    before any read, so a deployment without the key refuses cleanly."""


class UnknownIntentConnection(Exception):
    """No connection with this id is visible to this tenant. Duplicated rather than
    imported from `sentiment`, the same self-containment its own docstring explains."""


def _require_connection_visible(*, tenant_id: UUID, connection_id: UUID) -> None:
    """RLS filters out another tenant's connection, so missing and cross-tenant are the
    same case, on purpose — same shape as `sentiment.composition`'s."""
    with tenant_session(tenant_id) as session:
        connection_row = session.get(SocialConnection, connection_id)
    if connection_row is None:
        raise UnknownIntentConnection(
            f"connection {connection_id} is not visible to tenant {tenant_id}"
        )


def production_intent_service() -> IntentService:
    """Built per call (not cached like sentiment's): it holds the API key, read from the
    environment each time so a rotated key is picked up without a restart."""
    try:
        api_key = api_key_from_env()
    except MissingAPIKey as exc:
        raise IntentModelUnavailable(str(exc)) from exc
    from qualify_api.followups.capabilities import Capabilities, Capability  # noqa: PLC0415

    return IntentService(
        repository=PostgresIntentRepository(),
        version=CURRENT_INTENT_VERSION,
        classifier=ClaudeIntentClassifier(api_key=api_key),
        # m-24789646: story replies are classified only while their context is on.
        include_story_replies=Capabilities.from_env().enabled(Capability.STORY_REPLY_CONTEXT),
        # m-25091391: ad DMs/WhatsApp only with QUALIFY_ADS_DM_INTENT, and only recent ones.
        ad_messages_since=ad_messages_since,
    )


def analyze_pending_intents(
    *, tenant_id: UUID, connection_id: UUID, limit: int | None = None
) -> IntentAnalysisSummary:
    """Classify the pending comments of the connection under `CURRENT_INTENT_VERSION` —
    every one, or the newest `limit` (m-24852204's bounded automatic pass). Raises
    `UnknownIntentConnection` or `IntentModelUnavailable` before any work."""
    _require_connection_visible(tenant_id=tenant_id, connection_id=connection_id)
    return production_intent_service().analyze_pending_intents(
        tenant_id=tenant_id, connection_id=connection_id, limit=limit
    )


def analyze_comment_intent(*, tenant_id: UUID, connection_id: UUID, message_id: UUID) -> None:
    """The intent pass for ONE comment (ATENDER-4b, m-24848533): «Responder aquí»
    stores the analysis row a draft needs when the automatic pass (m-24852204) has not
    reached that comment yet. Raises like `analyze_pending_intents`."""
    _require_connection_visible(tenant_id=tenant_id, connection_id=connection_id)
    production_intent_service().analyze_pending_intents(
        tenant_id=tenant_id, connection_id=connection_id, message_ids=(message_id,)
    )


def current_signals(*, tenant_id: UUID, message_ids: Iterable[UUID]) -> dict[UUID, IntentSignal]:
    """The signal of each comment under the current version (absent = not analyzed)."""
    return PostgresIntentRepository().get_signals(
        tenant_id=tenant_id, message_ids=message_ids, version=CURRENT_INTENT_VERSION
    )
