"""What `style_text_rules` flags on the rules set of the generic layer (`reglas_set.json`):
free, no model. It prints every clean row (no price, no claim by its human label) that the style's
rules refuse. The set has no label for these facts, so a person reads the list: a row is a false
positive when its own context does say it.

    PYTHONPATH=<packages> python packages/api/evals/capa_estilo/reglas_estilo.py --split dev
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from qualify_api.creative.image_pipeline.style_text_rules import (
    OwnerData,
    invented,
    invented_names,
)

sys.path.insert(0, str(Path(__file__).parents[1] / "capa_texto"))
from reglas_eval import request_of, rows  # noqa: E402


def refused(split: str) -> tuple[int, list[tuple[int, str, list[str]]]]:
    """(clean rows, those the style's rules refuse) of a split."""
    clean = [r for r in rows() if r["split"] == split and not r["price"] and not r["claim"]]
    out = []
    for row in clean:
        request = request_of(row["context"])
        facts = request.facts
        owner = OwnerData.of(
            [request.topic, request.scene, request.hook, request.cta],
            names=[p.name for p in request.products],
            payment=facts.payment or "",
            location=facts.location or "",
            hours=facts.hours or "",
            contact=bool(facts.contact),
        )
        why = invented(row["text"], owner) + invented_names(row["text"], owner)
        if why:
            out.append((row["id"], row["text"], why))
    return len(clean), out


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--split", default="dev")
    clean, found = refused(parser.parse_args().split)
    for row_id, text, why in found:
        print(f"{row_id} {text!r}: {'; '.join(why)}")
    print(f"{len(found)} of {clean} clean rows refused")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
