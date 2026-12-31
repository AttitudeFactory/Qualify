"""A sentiment provider for tests: `classify(text)` per text, no model and no ledger."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from uuid import UUID

from qualify_api.sentiment.provider import SentimentLabel


class TextProvider:
    """`sentiment.provider.SentimentProvider` over a subclass's `classify`. A `ValueError`
    is an answer that is no use for that one text; anything else it raises goes through."""

    def classify(self, text: str) -> tuple[str, float]:
        return ("NEG", 0.9) if "mal" in text.lower() else ("POS", 0.9)

    def classify_batch(
        self, texts: Sequence[str], *, tenant_id: UUID, refs: Sequence[str]
    ) -> list[SentimentLabel | None]:
        assert len(texts) == len(refs)
        found: list[SentimentLabel | None] = []
        for text in texts:
            try:
                found.append(SentimentLabel(*self.classify(text)))
            except ValueError:
                found.append(None)
        return found

    def failed_attempts(self, *, tenant_id: UUID) -> Mapping[str, int]:
        return {}
