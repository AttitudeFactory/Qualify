"""Median and p95 of each action and event over the runs of a label.

    python resumir.py <dir of runs> <label-flow> [<label-flow to compare>]

Percentiles are taken per run; the figure is their median across runs and `ruido` is the range
between runs as a percentage of that median. `todas` is the p95 of every sample of the label
together: the one to read for actions, because one browser does few per run. `Δ pareado` is the
median change of p95 between runs of the same round, and how many rounds improved.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any


def pct(values: list[float], q: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def load(folder: str, label: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for path in sorted(Path(folder).glob(f"{label}-*.acciones.jsonl")):
        rows = [json.loads(x) for x in path.read_text().splitlines()]
        start = rows[-1]["inicio_medicion"]
        groups: dict[str, list[dict]] = defaultdict(list)
        for row in rows[:-1]:
            groups["acción " + row["name"]].append(row)
        events = [
            json.loads(x)
            for x in Path(str(path).replace("acciones", "eventos")).read_text().splitlines()
        ]
        pulses = [e for e in events if e["k"] == "pulso" and e["t"] >= start]
        for e in events:
            if e["k"] == "evento" and e["t"] >= start:
                groups["evento " + e["e"].strip("_")].append(e)
                groups["TODOS (segundo plano)" if e["bg"] else "TODOS"].append(e)
        for name, items in groups.items():
            ms = [i["ms"] for i in items]
            row: dict[str, Any] = {
                "rep": path.name.split(".")[0].rsplit("-", 1)[1],
                "ms": ms,
                "n": len(ms),
                "p50": pct(ms, 0.5),
                "p95": pct(ms, 0.95),
                "malas": sum(not i.get("ok", True) for i in items),
            }
            if "q" in items[0]:
                row |= {k: median(i[k] for i in items) for k in ("q", "q_ms", "delta_ms")}
                row["delta_p95"] = pct([i["delta_ms"] for i in items], 0.95)
            out[name].append(row)
        if pulses:
            pauses = [p["pausa_ms"] for p in pulses]
            cpu = pulses[-1]["cpu_s"] - pulses[0]["cpu_s"]
            out["servidor"].append(
                {
                    "rep": path.name.split(".")[0].rsplit("-", 1)[1],
                    "ms": pauses,
                    "n": len(pulses),
                    "p50": pct(pauses, 0.5),
                    "p95": pct(pauses, 0.95),
                    "malas": 0,
                    "rss_mb": max(p["rss_mb"] for p in pulses),
                    "cpu_pct": 100 * cpu / max(1, pulses[-1]["t"] - pulses[0]["t"]),
                }
            )
    return out


def paired(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> str:
    old = {r["rep"]: r["p95"] for r in before}
    change = [100 * (r["p95"] / old[r["rep"]] - 1) for r in after if old.get(r["rep"])]
    if not change:
        return ""
    return f"Δ pareado {median(change):+.0f}% ({sum(c < 0 for c in change)}/{len(change)} mejoran)"


def fold(runs: list[dict[str, Any]]) -> dict[str, float]:
    row = {k: median(r.get(k, 0) for r in runs) for k in runs[0] if k not in ("ms", "rep")}
    row["todas"] = pct([x for r in runs for x in r["ms"]], 0.95)
    p95 = [r["p95"] for r in runs]
    row["ruido"] = 100 * (max(p95) - min(p95)) / (median(p95) or 1)
    row["corridas"] = len(runs)
    return row


if __name__ == "__main__":
    raw_before = load(sys.argv[1], sys.argv[2])
    raw_after = load(sys.argv[1], sys.argv[3]) if sys.argv[3:] else {}
    before = {k: fold(v) for k, v in raw_before.items()}
    after = {k: fold(v) for k, v in raw_after.items()}
    for name in sorted(before, key=lambda k: (k[0] == "e", -before[k]["n"] * before[k]["p50"])):
        b = before[name]
        extra = " ".join(
            f"{k}={b[k]:.1f}"
            for k in b
            if k not in ("n", "p50", "p95", "ruido", "corridas", "malas", "todas")
        )
        line = (
            f"{name:58} n={b['n']:<5.0f} p50={b['p50']:7.1f} p95={b['p95']:7.1f} "
            f"todas={b['todas']:7.1f} "
            f"ruido={b['ruido']:4.0f}% malas={b['malas']:.0f} {extra}"
        )
        if name in after and b["p95"]:
            a = after[name]
            line += (
                f" | p50={a['p50']:.1f} p95={a['p95']:.1f} "
                f"({100 * (a['p95'] / b['p95'] - 1):+.0f}%) "
                f"todas={a['todas']:.1f} ({100 * (a['todas'] / b['todas'] - 1):+.0f}%) "
                f"ruido={a['ruido']:.0f}% {paired(raw_before[name], raw_after[name])}"
            )
        print(line)
