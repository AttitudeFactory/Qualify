"""Triage prompts written to be measured (m-24854495, SENT-HAIKU-001).

A candidate lives here while it is measured; the one that wins moves, word for word, to
`qualify_api.replies.triage.TRIAGE_PROMPTS` together with its version name.
`atender4a.3-conf` did (m-24854496): it runs in production for the sentiment of comments and
mentions. This copy stays as the text that was measured, and a test keeps both equal. The
extra block has two sources:

- rules of `docs/guia-etiquetado-sentimiento.md` (S1, S3, S5, S6, S7) that
  `atender4a.1-conf` leaves out;
- clarifications drawn from the errors of the first run on `dev`, which the guide does not
  say: asking to be written to, clarifying a fact or asking how to get something is `neu`
  when there is no annoyance, and lack of space is a concrete complaint.

So `dev` scores of this prompt are optimistic; only `test` counts.
"""

from __future__ import annotations

from typing import Final

from qualify_api.replies.triage import SYSTEM_PROMPT_CONFIDENCE, TriagePrompt

_ANCHOR: Final = "\n2. kind — lo que hace el comentario:"

#: `atender4a.1-conf` word for word plus this block at the end of the sentiment section.
_GUIDE_RULES: Final = """\
Casos que se confunden:
- Las ganas claras de ir, probar o tener el producto ("quiero uno", "el viernes voy") son \
pos, aunque además pregunte. Pedir un precio o un dato sin entusiasmo es neu.
- Solo emojis, con o sin menciones: de amor, fuego, aplauso o antojo son pos; de rabia, \
asco o pulgar abajo son neg; la risa sola, los ojos o la duda son neu.
- Elogio con una queja concreta (demora, pedido incompleto, calidad, trato, espacio) es neg, \
aunque el elogio sea mayor o la persona diga que volvería. "Caro pero vale la pena" es pos.
- neg necesita un reclamo, molestia, desconfianza o burla hacia el negocio. Pedir que le \
escriban, aclarar un dato o preguntar cómo se consigue algo, sin molestia, es neu.
- Al etiquetar a otra persona se juzga el tono del texto: animarla con entusiasmo es pos; \
solo avisarle es neu; advertirle en contra del negocio es neg.
"""


def _with_guide_rules(prompt: str) -> str:
    if prompt.count(_ANCHOR) != 1:
        raise ValueError("the triage prompt changed: its `kind` section was not found once")
    return prompt.replace(_ANCHOR, _GUIDE_RULES + _ANCHOR, 1)


CANDIDATE_PROMPTS: Final = {
    "atender4a.3-conf": TriagePrompt(
        _with_guide_rules(SYSTEM_PROMPT_CONFIDENCE), with_confidence=True
    ),
}
