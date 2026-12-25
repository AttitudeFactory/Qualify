from __future__ import annotations

from qualify_models.providers import SentimentProvider
from qualify_models.schemas import SentimentResult

# Frozen: they identify the stored sentiment rows (robertuito, retired). Reads filter on
# these values, so changing either would hide every stored row.
MODEL_ID = "pysentimiento/robertuito-sentiment-analysis"
DETECTOR_VERSION = "robertuito-sentiment-v1"

LABELS = ("POS", "NEG", "NEU")


def run_sentiment(
    text: str,
    source_id: str,
    pipeline_version: str,
    provider: SentimentProvider,
) -> SentimentResult:
    """Classify polarity of one text fragment with `provider`, whose `model_id` is recorded
    on the result so the output carries the model it came from."""
    label, score = provider.classify(text)
    return SentimentResult(
        source_id=source_id,
        detector_version=DETECTOR_VERSION,
        pipeline_version=pipeline_version,
        label=label,
        score=score,
        model_id=provider.model_id,
    )
