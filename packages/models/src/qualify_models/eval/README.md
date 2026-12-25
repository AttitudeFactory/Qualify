# Evaluation helpers

Pure code left from the retired multimodal cascade harness. Nothing here loads a model.

```
src/qualify_models/eval/
  schema.py             GoldenItem / GoldenSet + JSONL loader
  metrics.py            filter precision/recall/F1, sentiment accuracy, WER (via jiwer)
  provenance.py         StageProvenance + best-effort HF Hub revision resolver
  cost.py               parametric per-video cost model
  fase0_cost.py         Fase 0 cost model
  conversation_cost.py  cost per conversation
eval_data/
  golden_set_v1.jsonl   golden set (one JSON object per line)
```

## Labeling schema (`GoldenItem`)

| Field | Meaning |
|---|---|
| `post_id` | Stable id of the source post (idempotency key component). |
| `platform` | `tiktok` \| `instagram`. |
| `image_path` | Frame fixture, **relative to the manifest file**. |
| `audio_path` | Audio fixture, relative to the manifest file. |
| `caption` | Post caption; nullable. |
| `filter_relevant` | **Ground truth**: is this a candidate. |
| `reference_transcript` | **Ground truth**: human reference used as WER denominator. |
| `sentiment_label` | **Ground truth**: `POS` \| `NEU` \| `NEG`; nullable. |
| `labeler` | Who produced the labels (label provenance). |
| `labeled_at` | Date the labels were produced (`YYYY-MM-DD`). |
| `source_notes` | Free text: labeling rationale, provisional-label flags, etc. |

Lines starting with `#` and blank lines are ignored. Add a `# manifest_version: <n>` comment
line and bump it whenever labels change.
