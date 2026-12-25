"""Pure evaluation helpers: metrics, parametric cost models, the golden-set schema and
checkpoint provenance. See README.md in this directory.
"""

from __future__ import annotations

from qualify_models.eval.cost import CostEstimate, StageCost, estimate_cost
from qualify_models.eval.metrics import (
    FilterMetrics,
    SentimentMetrics,
    TranscriptionMetrics,
    filter_metrics,
    sentiment_accuracy,
    transcription_wer,
)
from qualify_models.eval.provenance import StageProvenance, resolve_revision
from qualify_models.eval.schema import GoldenItem, GoldenSet, load_golden_set

__all__ = [
    "CostEstimate",
    "FilterMetrics",
    "GoldenItem",
    "GoldenSet",
    "SentimentMetrics",
    "StageCost",
    "StageProvenance",
    "TranscriptionMetrics",
    "estimate_cost",
    "filter_metrics",
    "load_golden_set",
    "resolve_revision",
    "sentiment_accuracy",
    "transcription_wer",
]
