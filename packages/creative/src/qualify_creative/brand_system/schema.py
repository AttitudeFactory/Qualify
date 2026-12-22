"""The two schemas as JSON Schema files, committed so the render service can validate the same
shape (ADR 52 §2.3.2). A test keeps them equal to the models.

    PYTHONPATH=packages/creative/src python -m qualify_creative.brand_system.schema
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from qualify_creative.brand_system.model_v1 import ProposalV1
from qualify_creative.brand_system.ported_v0 import BrandVisualSystem

SCHEMAS: dict[str, type[BaseModel]] = {
    "style_v1.schema.json": ProposalV1,
    "style_ported_v0.schema.json": BrandVisualSystem,
}


def render_schema(name: str) -> str:
    """The committed text of one schema file."""
    return json.dumps(SCHEMAS[name].model_json_schema(), ensure_ascii=False, indent=2) + "\n"


def export_json_schemas(folder: Path | None = None) -> list[Path]:
    target = folder or Path(__file__).parent
    paths = [target / name for name in SCHEMAS]
    for path in paths:
        path.write_text(render_schema(path.name), encoding="utf-8")
    return paths


if __name__ == "__main__":  # pragma: no cover
    for written in export_json_schemas():
        print(f"wrote {written}")
