"""The business categories as the owner reads them (Deivid, 2026-11-27).

`discovery_seed.NICHE_LABELS` keeps the words the prompts and the «Negocios parecidos al
tuyo» search were measured with («Fitness y salud»); the screens show these instead, with
no English word. The keys (`fitness_health`, …) never change."""

from __future__ import annotations

from qualify_api.referentes.discovery_seed import NICHE_LABELS

NICHE_DISPLAY_LABELS: dict[str, str] = {
    **NICHE_LABELS,
    "fitness_health": "Ejercicio y salud",
}

__all__ = ["NICHE_DISPLAY_LABELS"]
