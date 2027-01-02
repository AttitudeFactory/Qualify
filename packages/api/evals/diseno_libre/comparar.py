"""How alike the LAYOUTS of the pieces of «Diseño libre» v6 and v7 are, and blind sheets for a
person. No model, no money.

    python packages/api/evals/diseno_libre/comparar.py --v6 01=<folder> --v6 02=<folder> ... \
        --v6 05=<take 1> --v6 05=<take 2> --v6 05=<take 3> \
        [--v7 <out of v7.py>] [--sheets <folder outside the repo>]

Each folder holds a `final.png`. A case given more than once to `--v6` has extra takes, the first
one being the piece of that case. The layout of a piece is where its edges fall in a grid of 12x9
cells: 1 is the same layout. The pairs are between different requests, with the first take of each;
the takes of one request are compared apart.
"""

from __future__ import annotations

import argparse
import json
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from statistics import fmean

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(__file__).parent
SEED = "diseno-libre-comparar"
ALIKE = 0.75
SIDES = ("izquierda", "derecha")
CELL_WIDTH, LABEL, GAP = 540, 56, 24

#: case -> take number -> its `final.png`
Takes = dict[str, dict[int, Path]]


def layout(png: Path) -> np.ndarray:
    with Image.open(png) as image:
        grey = np.asarray(image.convert("L").resize((270, 338)), dtype=float)
    down, across = np.gradient(grey)
    cells = np.hypot(down, across)[:336, :270].reshape(12, 28, 9, 30).mean(axis=(1, 3))
    cells -= cells.mean()
    return cells / np.linalg.norm(cells)


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float((a * b).sum())


@dataclass(frozen=True)
class Summary:
    pairs: int
    mean: float
    top: float
    alike: int
    #: case -> every pair of its takes
    takes: dict[str, list[float]]


def summarize(found: Takes) -> Summary:
    prints = {
        case: {take: layout(png) for take, png in sorted(takes.items())}
        for case, takes in sorted(found.items())
    }
    first = [takes[1] for takes in prints.values() if 1 in takes]
    across = [similarity(a, b) for a, b in combinations(first, 2)]
    within = {
        case: [similarity(a, b) for a, b in combinations(takes.values(), 2)]
        for case, takes in prints.items()
        if len(takes) > 1
    }
    return Summary(
        len(across),
        fmean(across) if across else 0.0,
        max(across, default=0.0),
        sum(value > ALIKE for value in across),
        within,
    )


def given(items: Sequence[str]) -> Takes:
    """`case=folder`, in the order of the takes."""
    found: Takes = {}
    for item in items:
        case, equals, folder = item.partition("=")
        png = Path(folder).expanduser() / "final.png"
        if not (case and equals and png.is_file()):
            raise ValueError(f"--v6 {item!r}: case=folder, with a final.png in it")
        takes = found.setdefault(case, {})
        takes[len(takes) + 1] = png
    return found


def made(out: Path) -> Takes:
    """The finals of a `v7.py` folder: `05` and its takes `05-toma2`, `05-toma3`."""
    found: Takes = {}
    for png in sorted(out.glob("*/final.png")):
        extra = re.fullmatch(r"(.+)-toma(\d+)", png.parent.name)
        case, take = (extra[1], int(extra[2])) if extra else (png.parent.name, 1)
        found.setdefault(case, {})[take] = png
    return found


def grid(cells: Sequence[tuple[str, Path | None]], columns: int) -> Image.Image:
    """Each piece under its label, at one width."""
    heights = [CELL_WIDTH * 5 // 4]
    for _, png in cells:
        if png:
            with Image.open(png) as image:
                heights.append(CELL_WIDTH * image.height // image.width)
    height = max(heights)
    rows = -(-len(cells) // columns)
    size = (GAP + columns * (CELL_WIDTH + GAP), GAP + rows * (LABEL + height + GAP))
    sheet = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=32)
    for index, (label, png) in enumerate(cells):
        x = GAP + (index % columns) * (CELL_WIDTH + GAP)
        y = GAP + (index // columns) * (LABEL + height + GAP)
        draw.text((x, y), label, fill="black", font=font)
        if png is None:
            draw.text((x, y + LABEL), "sin pieza", fill="black", font=font)
            continue
        with Image.open(png) as image:
            fitted = ImageOps.contain(image.convert("RGB"), (CELL_WIDTH, height))
        sheet.paste(fitted, (x, y + LABEL))
    return sheet


def sheets(v6: Takes, v7: Takes, folder: Path) -> dict[str, dict[str, str]]:
    """One image per case with both pieces, on sides drawn with a fixed seed and named only by
    side; `clave.json` says which is which. Plus `contacto.png`, every v7 piece: it gives the key
    away, so it is looked at after voting."""
    folder.mkdir(parents=True, exist_ok=True)
    key: dict[str, dict[str, str]] = {}
    for case in sorted(v6.keys() | v7.keys()):
        pair = {"v6": v6.get(case, {}).get(1), "v7": v7.get(case, {}).get(1)}
        if not any(pair.values()):
            continue
        versions = list(pair)
        random.Random(f"{SEED}:{case}").shuffle(versions)
        key[case] = dict(zip(SIDES, versions, strict=True))
        cells = [(f"{case} {side}", pair[version]) for side, version in key[case].items()]
        grid(cells, 2).save(folder / f"caso-{case}.png")
    (folder / "clave.json").write_text(json.dumps(key, indent=2), "utf-8")
    contact = [(case, takes[1]) for case, takes in sorted(v7.items()) if 1 in takes]
    if contact:
        grid(contact, 5).save(folder / "contacto.png")
    return key


def report(name: str, found: Takes) -> None:
    summary = summarize(found)
    print(
        f"{name}: {len(found)} requests, {summary.pairs} pairs of different requests: "
        f"mean {summary.mean:.3f}, max {summary.top:.3f}, over {ALIKE}: {summary.alike}"
    )
    for case, values in summary.takes.items():
        print(f"{name}: takes of {case}: {' '.join(f'{value:.3f}' for value in values)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--v6", action="append", required=True, metavar="CASE=FOLDER")
    parser.add_argument("--v7", type=Path, help="the --out of v7.py")
    parser.add_argument("--sheets", type=Path, help="where the blind sheets go; needs --v7")
    args = parser.parse_args(argv)
    if args.sheets and args.v7 is None:
        print("--sheets needs --v7")
        return 2
    if args.sheets and args.sheets.resolve().is_relative_to(HERE.resolve().parents[3]):
        print("--sheets goes outside the repo")
        return 2
    try:
        old = given(args.v6)
    except ValueError as exc:
        print(exc)
        return 2
    report("v6", old)
    if args.v7 is None:
        return 0
    new = made(args.v7)
    if not new:
        print(f"no final.png under {args.v7}")
        return 2
    report("v7", new)
    missing = [case for case in sorted(old) if 1 not in new.get(case, {})]
    if missing:
        print(f"v7: no piece of {' '.join(missing)}")
    if args.sheets:
        sheets(old, new, args.sheets)
        print(f"sheets in {args.sheets}; vote before opening clave.json or contacto.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
