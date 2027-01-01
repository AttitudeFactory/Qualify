"""Which model and prompt a sentiment row names (m-24854496).

New rows are Claude Haiku 5.5's. The rows of the retired local model stay valid next to them
(`AnalysisVersion.also_current`): they keep showing, and their texts are not analyzed again,
which would pay for labels the business already has. These are constants, not settings: every
process reads the same rows whether or not it may analyze, so turning the provider off never
hides a label.
"""

from __future__ import annotations

from typing import Final

from qualify_api.sentiment.repository import AnalysisVersion

HAIKU_MODEL_ID: Final = "claude-haiku-5-5"
#: The prompt of `replies.triage` this runs with; part of the detector version, so another
#: prompt never passes for this one.
HAIKU_PROMPT_VERSION: Final = "atender4a.3-conf"
HAIKU_DETECTOR_VERSION: Final = f"haiku-triage:{HAIKU_PROMPT_VERSION}"

#: SENT-HAIKU-001 (`docs/modelos-generativos/pruebas.md`): below this confidence a POS or a NEU
#: was right 2 times in 3, above it 19 in 20. It is no floor for NEG, which that test found
#: NOT reliable (8 of 12 complaints found, 3 of 11 invented): no code may read «no NEG rows»
#: as «no complaints», nor decide anything on NEG alone.
UNCERTAIN_BELOW: Final = 0.7

#: What the rows of the local model hold (retired by m-24854498). Frozen.
LEGACY_DETECTOR_VERSION: Final = "robertuito-sentiment-v1"
LEGACY_MODEL_ID: Final = "pysentimiento/robertuito-sentiment-analysis"

COMMENTS_PIPELINE_VERSION: Final = "owned-comments-0.1.0"


def current_version(pipeline_version: str) -> AnalysisVersion:
    """Haiku's version for one content pipeline. Its rows store the model Anthropic answered
    with; any of them counts, since the alias `claude-haiku-5-5` is not a pinned revision."""
    return AnalysisVersion(
        detector_version=HAIKU_DETECTOR_VERSION,
        pipeline_version=pipeline_version,
        model_id=HAIKU_MODEL_ID,
        model_revision=None,
        any_revision=True,
        uncertain_below=UNCERTAIN_BELOW,
        also_current=(
            AnalysisVersion(
                detector_version=LEGACY_DETECTOR_VERSION,
                pipeline_version=pipeline_version,
                model_id=LEGACY_MODEL_ID,
                model_revision=None,
            ),
        ),
    )
