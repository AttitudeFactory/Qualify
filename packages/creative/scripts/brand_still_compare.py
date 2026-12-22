"""Compare what `brand_still` draws with a style against pieces the business already published
(m-25042547). Local only: the style, the photos and the originals are client data and never enter
the repo — the script takes a folder.

    python packages/creative/scripts/brand_still_compare.py <folder> \\
        [--base-url http://127.0.0.1:3200] [--container <docker name>] [--runs 3] [--only a,b]

The folder:

    style.json               the style document (``ported_v0``), as ``brand-style-load`` reads
    assets/<id>.<ext>        the images the style or the slot data name as ``asset://<id>``
    compare/pieces.json      [{"name", "recipe", "content": "content/x.json", "original": <path>}]
    compare/content/*.json   the slot data of each piece

Each piece goes through ``compose_brand_still`` and the real HTTP service. Written to
``compare/out/``: ``<name>.png`` (the render), ``<name>.lado-a-lado.png`` (original | render),
``<name>.diferencia.png`` (absolute difference, x4) and ``report.json`` (metrics, the boxes where
the two differ, seconds per run and, with ``--container``, the container's memory peak).
"""

from __future__ import annotations

import argparse
import io
import json
import mimetypes
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from qualify_creative.render.brand_still import BrandStillRequest, compose_brand_still
from qualify_creative.render.client import RemotionRenderClient

#: A channel difference the eye can see on a flat area; below it is antialiasing or JPEG noise.
VISIBLE = 32
CELL = 40


def pixels(source: Path | bytes) -> np.ndarray:
    stream = io.BytesIO(source) if isinstance(source, bytes) else source
    return np.asarray(Image.open(stream).convert("RGB"), dtype=np.int16)


def difference_boxes(mask: np.ndarray) -> list[dict[str, int]]:
    """The visible differences as boxes: touching 40 px cells are one box, worst first."""
    height, width = mask.shape
    rows, cols = -(-height // CELL), -(-width // CELL)
    counts = np.zeros((rows, cols), dtype=int)
    for r in range(rows):
        for c in range(cols):
            counts[r, c] = mask[r * CELL : (r + 1) * CELL, c * CELL : (c + 1) * CELL].sum()
    boxes, seen = [], np.zeros_like(counts, dtype=bool)
    for start in zip(*np.nonzero(counts), strict=True):
        if seen[start]:
            continue
        todo, cells = [start], []
        seen[start] = True
        while todo:
            r, c = todo.pop()
            cells.append((r, c))
            for near in ((r + i, c + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                inside = 0 <= near[0] < rows and 0 <= near[1] < cols
                if inside and counts[near] and not seen[near]:
                    seen[near] = True
                    todo.append(near)
        rs, cs = [r for r, _ in cells], [c for _, c in cells]
        boxes.append(
            {
                "x": int(min(cs) * CELL),
                "y": int(min(rs) * CELL),
                "w": int((max(cs) - min(cs) + 1) * CELL),
                "h": int((max(rs) - min(rs) + 1) * CELL),
                "pixels": int(sum(counts[cell] for cell in cells)),
            }
        )
    return sorted(boxes, key=lambda b: -b["pixels"])


def compare(original: np.ndarray, render: np.ndarray) -> tuple[dict[str, Any], np.ndarray]:
    if original.shape != render.shape:
        raise ValueError(f"sizes differ: {original.shape} vs {render.shape}")
    diff = np.abs(original - render)
    visible = diff.max(axis=2) > VISIBLE
    metrics = {
        "mean_abs_diff": round(float(diff.mean()), 3),
        "max_diff": int(diff.max()),
        "visible_pct": round(float(visible.mean()) * 100, 3),
        "boxes": difference_boxes(visible),
    }
    return metrics, diff


def cgroup_mb(container: str, name: str) -> float:
    out = subprocess.run(
        ["docker", "exec", container, "cat", f"/sys/fs/cgroup/{name}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return round(int(out.stdout) / 2**20, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:3200")
    parser.add_argument("--container")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only", default="")
    args = parser.parse_args()

    files = {
        f.stem: f for f in sorted((args.folder / "assets").iterdir()) if not f.name.startswith(".")
    }

    def read_asset(asset_id: str) -> tuple[bytes, str]:
        file = files[asset_id]
        kind = "font/woff2" if file.suffix == ".woff2" else mimetypes.guess_type(file.name)[0]
        return file.read_bytes(), kind or "application/octet-stream"

    document = json.loads((args.folder / "style.json").read_text("utf-8"))
    compare_dir = args.folder / "compare"
    out = compare_dir / "out"
    out.mkdir(exist_ok=True)
    only = {name for name in args.only.split(",") if name}
    client = RemotionRenderClient(args.base_url)
    batch = str(time.time_ns())  # a new job per run: the service answers a known id from its map
    report: dict[str, Any] = {}
    if args.container:
        report["idle_mb"] = cgroup_mb(args.container, "memory.current")
    for piece in json.loads((compare_dir / "pieces.json").read_text("utf-8")):
        name = piece["name"]
        if only and name not in only:
            continue
        content = json.loads((compare_dir / piece["content"]).read_text("utf-8"))
        seconds = []
        for run in range(args.runs):
            request = BrandStillRequest(
                tenant_id="local",
                draft_id="compare",
                style_version_id=f"{batch}-{run}",
                recipe=piece["recipe"],
                document=document,
                content=content,
            )
            still = compose_brand_still(client, request, read_asset=read_asset)
            job = client.job(still.job_id)
            seconds.append(_elapsed(job.started_at, job.finished_at))
        (out / f"{name}.png").write_bytes(still.png)
        original, render = pixels(Path(piece["original"])), pixels(still.png)
        metrics, diff = compare(original, render)
        gutter = np.full((original.shape[0], 40, 3), 255, dtype=np.int16)
        _save(np.concatenate([original, gutter, render], axis=1), out / f"{name}.lado-a-lado.png")
        _save(diff * 4, out / f"{name}.diferencia.png")
        report[name] = {**metrics, "render_report": dict(still.report), "seconds": seconds}
        if args.container:
            report[name]["memory_peak_mb"] = cgroup_mb(args.container, "memory.peak")
        worst = metrics["boxes"][:4]
        print(f"{name}: {metrics['visible_pct']}% visible, {seconds} s, worst {worst}")
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(f"written to {out}")


def _elapsed(started: str | None, finished: str | None) -> float:
    from datetime import datetime

    if not started or not finished:
        return 0.0
    start, end = (datetime.fromisoformat(t.replace("Z", "+00:00")) for t in (started, finished))
    return round((end - start).total_seconds(), 2)


def _save(image: np.ndarray, path: Path) -> None:
    Image.fromarray(np.clip(image, 0, 255).astype(np.uint8)).save(path)


if __name__ == "__main__":
    main()
