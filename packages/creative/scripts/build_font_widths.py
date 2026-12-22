# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools[woff]"]
# ///
"""Writes ``brand_system/font_widths.v1.json``: how wide each letter of each bundled face is.

``content_fit`` answers with it whether a title fits before anything is paid. Read from the very
files the render service draws with; run it again only when ``fonts.vN.json`` changes.

    uv run --script packages/creative/scripts/build_font_widths.py
"""

from __future__ import annotations

import json
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[3]
SYSTEM = ROOT / "packages/creative/src/qualify_creative/brand_system"
BUNDLE = ROOT / "packages/render/templates/brand_still/fonts.bundle.json"
VERSION = 1
LETTERS = "".join(map(chr, range(32, 127))) + "ÁÉÍÓÚÜÑÇáéíóúüñç¡¿ªº°«»“”‘’–—…·•€"


def _widths(path: Path) -> dict[str, float]:
    font = TTFont(path)
    names, advances, em = font.getBestCmap(), font["hmtx"], font["head"].unitsPerEm
    return {c: advances[names[ord(c)]][0] / em for c in LETTERS if ord(c) in names}


def main() -> None:
    bundle = json.loads(BUNDLE.read_text("utf-8"))
    fonts = json.loads((SYSTEM / f"fonts.v{VERSION}.json").read_text("utf-8"))["families"]
    folder = ROOT / "packages/render/public" / bundle["dir"]
    lines = []
    for family, face in fonts.items():
        for weight in face["weights"]:
            files = bundle["files"][family][str(weight)]
            got = _widths(folder / files["latin-ext"]) if "latin-ext" in files else {}
            got |= _widths(folder / files["latin"])
            widest = max(got.values())  # a letter the face lacks is drawn by another: assume wide
            row = [round(1000 * got.get(c, widest)) for c in LETTERS]
            lines.append(f"  {json.dumps(f'{family} {weight}')}: {json.dumps(row)}")
    head = json.dumps(LETTERS, ensure_ascii=False)
    out = SYSTEM / f"font_widths.v{VERSION}.json"
    body = ",\n".join(line.replace(", ", ",") for line in lines)
    out.write_text(
        f'{{\n "fonts_version": {VERSION},\n "letters": {head},\n "faces": {{\n{body}\n }}\n}}\n',
        "utf-8",
    )
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
