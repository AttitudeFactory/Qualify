from __future__ import annotations

from pydantic import BaseModel


class Provenance(BaseModel):
    source_id: str
    detector_version: str
    pipeline_version: str


class SentimentResult(Provenance):
    label: str
    score: float
    # Optional for backwards compatibility with results produced before the
    # SentimentProvider seam existed; populated by run_sentiment from here on.
    model_id: str | None = None
    # QUA-21. NULL is the honest value for the stored robertuito rows: no checkpoint
    # revision was pinned. Do not fabricate a value here to fill the column.
    model_revision: str | None = None
