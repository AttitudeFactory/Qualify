"""The ticket draft: Claude writes it in the team's format, the card shows it, Meegle gets
it. One shape (`TicketDraft`) travels the whole way — in the card's «Crear» button too, so
no draft is stored anywhere: Lark hands it back, signed, when the button is pressed.

Format and rules: `docs/formato-tickets-meegle.md` (title `<Área>: <qué>`, type label,
priority P0–P3 with P2 by default, sections in order, acceptance criteria always). Option
ids: the constants table of `.claude/skills/meegle-ticket/SKILL.md` (verified 2026-10-21).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Final

from qualify_shared import observability

from qualify_api.claude_tools import (
    Attribution,
    ClaudeToolError,
    ClientFactory,
    Meter,
    ModelConfig,
    api_key_from_env,
    create_turn,
    default_client,
    forced_or_auto,
    strict_tool,
    tool_uses,
)

logger = logging.getLogger("qualify_api.larkbot.draft")

ISSUE_TYPE: Final = "issue"
ISSUE_TEMPLATE_ID: Final = 617474  # Default Issue
SPACE_SIMPLE_NAME: Final = "5h2wsx"  # first segment of every Qualify ticket link
TICKET_URL: Final = "https://project.larksuite.com/" + SPACE_SIMPLE_NAME + "/issue/detail/{id}"

PRIORITIES: Final = {"P0": "0", "P1": "1", "P2": "2", "P3": "d1fa8b38n"}
KIND_LABELS: Final = {
    "Bug": "pcbvjwpb0",
    "Feature": "bxpvdp_ew",
    "Improvement": "jb3qc1dz9",
    "Deuda técnica": "deuda_tec",
    "Infraestructura": "o6g486gde",
    "Testing": "k9tlke8ug",
    "Documentación": "fu7g79hbu",
}
AREA_LABELS: Final = {
    "UI": "vhm8_ftor",
    "SEO": "qzozc4_rc",
    "i18n": "5np4j35r3",
    "Accesibilidad": "_fu0kxslv",
}

CRITERIA_HEADING: Final = "**Criterios de aceptación**"
MAX_TITLE: Final = 120
MAX_DESCRIPTION: Final = 6000  # a card holds ~30 KB; the draft travels in it twice

DRAFT_MODEL: Final = ModelConfig("claude-sonnet-5-5", effort="low")
PROMPT_VERSION: Final = "lark-ticket.1"
TOOL_NAME: Final = "proponer_ticket"
MAX_TOKENS: Final = 4000

SYSTEM_PROMPT: Final = f"""\
Eres quien redacta los tickets de Meegle del equipo de Qualify (Attitude Factory), una app \
para pequeños negocios. Recibes un mensaje de chat de alguien del equipo y lo conviertes en \
UN Issue, en español, con este formato:

Título: `<Área>: <qué pasa o qué se quiere>`, sin punto final, que se entienda sin abrir el \
ticket. El área es el módulo como lo llama el equipo (Altas en Meegle, Generador, \
Planificador, Conversaciones, WhatsApp, Conexiones, Brand Kit, Deploy, CI…).

Tipo: Bug (algo funciona mal), Feature (algo nuevo que ve el usuario), Improvement (mejorar \
algo que existe), o trabajo interno: Deuda técnica, Infraestructura, Testing, Documentación.
Etiquetas de área solo si aplican: UI, SEO, i18n, Accesibilidad.

Prioridad: P0 producción rota o un cliente bloqueado · P1 bloquea otro trabajo o es de esta \
semana · P2 lo normal · P3 cuando haya hueco. Ante la duda, P2.

Descripción en Markdown con secciones en negrita, en este orden; la sección que no aplica \
se omite, nunca se deja vacía; {CRITERIA_HEADING} va SIEMPRE, con criterios comprobables \
en forma `- [ ] …`.
- Bug: **Qué pasa**, **Cómo reproducirlo**, **Qué debería pasar**, **Causa**, **Arreglo**, \
{CRITERIA_HEADING}, **Fuera de alcance**.
- Feature o Improvement: **Contexto**, **Qué se quiere** («Como <rol> quiero <capacidad> \
para <resultado>»), **Propuesta**, {CRITERIA_HEADING}, **Fuera de alcance**, **Referencias**.
- Trabajo interno: **Contexto**, **Qué hay que hacer**, **Cómo verificarlo**, \
{CRITERIA_HEADING}, **Fuera de alcance**.

No inventes datos que el mensaje no da (clientes, fechas, causas): si falta algo, escríbelo \
como pregunta abierta dentro de la sección que corresponda. Responde llamando a \
{TOOL_NAME}."""


class DraftError(ValueError):
    """The draft is not usable as a ticket (empty title, no acceptance criteria…)."""


@dataclass(frozen=True)
class TicketDraft:
    title: str
    kind: str
    areas: tuple[str, ...]
    priority: str
    description: str

    def as_value(self) -> dict[str, Any]:
        return {**asdict(self), "areas": list(self.areas)}

    @property
    def labels(self) -> tuple[str, ...]:
        return (self.kind, *self.areas)


def parse_draft(raw: Mapping[str, Any]) -> TicketDraft:
    """Validate a draft — Claude's tool input or the value the card hands back."""
    title = " ".join(str(raw.get("title") or "").split()).rstrip(".")
    description = str(raw.get("description") or "").strip()[:MAX_DESCRIPTION]
    kind = str(raw.get("kind") or "")
    priority = str(raw.get("priority") or "P2")
    areas_raw = raw.get("areas") or []
    areas = tuple(
        dict.fromkeys(str(a) for a in areas_raw if str(a) in AREA_LABELS)
        if isinstance(areas_raw, list)
        else ()
    )
    if not title or ":" not in title:
        raise DraftError("the title is not `<Área>: <qué>`")
    if kind not in KIND_LABELS:
        raise DraftError(f"unknown ticket type {kind!r}")
    if priority not in PRIORITIES:
        priority = "P2"
    if CRITERIA_HEADING not in description:
        raise DraftError("the description has no acceptance criteria")
    return TicketDraft(
        title=title[:MAX_TITLE],
        kind=kind,
        areas=areas,
        priority=priority,
        description=description,
    )


def issue_fields(draft: TicketDraft, reporter_user_key: str) -> list[dict[str, Any]]:
    """`field_value_pairs` of the Open API create: selects as `{"value", "label"}` (the
    shape `meegle.schema.select_field_value` writes), the Reporter as a role, no
    Assignee — the ticket stays in Backlog."""
    tag_ids = {**KIND_LABELS, **AREA_LABELS}
    return [
        {"field_key": "description", "field_value": draft.description},
        {
            "field_key": "priority",
            "field_value": {"value": PRIORITIES[draft.priority], "label": draft.priority},
        },
        {
            "field_key": "tags",
            "field_value": [{"value": tag_ids[label], "label": label} for label in draft.labels],
        },
        {
            "field_key": "role_owners",
            "field_value": [{"role": "reporter", "owners": [reporter_user_key]}],
        },
    ]


class ClaudeTicketDrafter:
    """The message → `TicketDraft` call. The client is built on the first draft."""

    def __init__(
        self,
        *,
        config: ModelConfig = DRAFT_MODEL,
        client_factory: ClientFactory = default_client,
    ) -> None:
        self._config = config
        self._client_factory = client_factory
        self._client: Any = None

    @observability.traced("redactar ticket desde Lark", tags=("larkbot",))
    def draft(self, message: str) -> TicketDraft:
        if self._client is None:
            self._client = self._client_factory(api_key_from_env())
        tool = strict_tool(
            TOOL_NAME,
            "El Issue propuesto, listo para crearse en Meegle.",
            {
                "title": {"type": "string", "description": "`<Área>: <qué>`, sin punto final."},
                "kind": {"type": "string", "enum": list(KIND_LABELS)},
                "areas": {"type": "array", "items": {"type": "string", "enum": list(AREA_LABELS)}},
                "priority": {"type": "string", "enum": list(PRIORITIES)},
                "description": {"type": "string", "description": "Markdown, secciones en orden."},
            },
        )
        meter = Meter(self._config)
        response = create_turn(
            self._client,
            self._config,
            meter,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": f"MENSAJE\n{message}"}],
            tools=[tool],
            tool_choice=forced_or_auto(self._config, TOOL_NAME),
            max_tokens=MAX_TOKENS,
            # Internal tool of Attitude Factory: no client business pays for it.
            attribution=Attribution.no_business("lark-ticket-bot", prompt_version=PROMPT_VERSION),
        )
        uses = [u for u in tool_uses(response) if getattr(u, "name", None) == TOOL_NAME]
        if not uses:
            raise ClaudeToolError(f"{self._config.model_id} answered without {TOOL_NAME}")
        stats = meter.stats()
        logger.info(
            "larkbot.draft model=%s input_tokens=%d output_tokens=%d cost_usd=%.6f",
            stats.model_revision or stats.model_id,
            stats.input_tokens,
            stats.output_tokens,
            stats.cost_usd,
        )
        return parse_draft(dict(uses[0].input))


# -- cards (Lark message card JSON 1.0) ------------------------------------------------


def _card(title: str, template: str, elements: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "config": {"wide_screen_mode": True, "update_multi": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": template},
        "elements": elements,
    }


def _draft_elements(draft: TicketDraft) -> list[dict[str, Any]]:
    summary = (
        f"**{draft.title}**\n"
        f"Tipo: {draft.kind} · Prioridad: {draft.priority} · "
        f"Etiquetas: {', '.join(draft.labels)}\nSin responsable: queda en Backlog."
    )
    return [
        {"tag": "div", "text": {"tag": "lark_md", "content": summary}},
        {"tag": "hr"},
        {"tag": "markdown", "content": draft.description},
    ]


def draft_card(
    draft: TicketDraft, *, note: str = "", title: str = "Borrador de ticket"
) -> dict[str, Any]:
    elements = _draft_elements(draft)
    if note:
        elements.append({"tag": "div", "text": {"tag": "lark_md", "content": note}})
    elements.append(
        {
            "tag": "action",
            "actions": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "Crear"},
                    "type": "primary",
                    "value": {"action": "create", "draft": draft.as_value()},
                },
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "Descartar"},
                    "type": "default",
                    "value": {"action": "discard"},
                },
            ],
        }
    )
    return _card(title, "blue", elements)


def creating_card(draft: TicketDraft) -> dict[str, Any]:
    """Keeps the buttons: if the job is lost (restart), «Crear» works again once the
    short claim expires; until then a click only gets the «ya se creó» toast."""
    return draft_card(draft, title="Creando el ticket…")


def created_card(draft: TicketDraft, work_item_id: int) -> dict[str, Any]:
    link = TICKET_URL.format(id=work_item_id)
    done = {"tag": "div", "text": {"tag": "lark_md", "content": f"[m-{work_item_id}]({link})"}}
    return _card(f"Ticket creado: m-{work_item_id}", "green", [done, *_draft_elements(draft)])


def discarded_card() -> dict[str, Any]:
    text = {"tag": "div", "text": {"tag": "lark_md", "content": "No se creó ningún ticket."}}
    return _card("Borrador descartado", "grey", [text])
