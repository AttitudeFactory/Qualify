"""m-25205601 (D3, risk R1): a «Probar esta parte» draft is a loose AI part — no parent, with
a `try_key` — so `parent_draft_id IS NULL` alone no longer means «a piece the owner sees».

A static guard: no query of the application may filter on `parent_draft_id IS NULL` by
hand. Every list, counter and by-id lookup of a piece says `creative.pieces.top_level_piece`
(SQL text), `TOP_LEVEL_PIECE` or `orm_top_level_piece` (ORM), so a try is left out in ONE
place. The few places that may say it by hand are listed here, each with its reason; a new
one must be added here on purpose, not by accident (the retention purge and a Clip's
`COALESCE(parent_draft_id, id)` root deliberately never filter, so an expired try is purged
like any draft).

What it sees: only SQL text and ORM filters. The decisions made in Python on a draft
(`parent_draft_id is None` in `check_part_link`, `_purged_meanwhile`, the retry of a video by
parts…) are invisible to it and were reviewed by hand."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCES = (ROOT / "packages" / "api" / "src", ROOT / "Qualify")
HAND_WRITTEN = re.compile(
    r"parent_draft_id\s+IS\s+NULL|parent_draft_id\.is_\(None\)", re.IGNORECASE
)

#: file (relative to the repo root) → how many hand-written filters it may keep, and why
ALLOWED: dict[str, tuple[int, str]] = {
    "packages/api/src/qualify_api/creative/pieces.py": (
        3,
        "the definition itself (SQL text, docstring, ORM filter)",
    ),
    "packages/api/src/qualify_api/creative/service.py": (
        3,
        "`live_tries`, `lock_tries` and `adopt_tries`: they SELECT the tries (loose, try_key set)",
    ),
}

#: the owner-facing readers that must go through the helper (a try never shows in them)
MUST_USE_THE_HELPER = (
    "Qualify/promotion_unpublished_provider.py",
    "packages/api/src/qualify_api/ads/story_readiness.py",
    "packages/api/src/qualify_api/ads/unpublished_repository.py",
    "packages/api/src/qualify_api/creative/read.py",
    "packages/api/src/qualify_api/creative/retention_mail.py",
    "packages/api/src/qualify_api/creative/story_covers.py",
    "packages/api/src/qualify_api/creative/final_review.py",
    "packages/api/src/qualify_api/home/summary.py",
    "packages/api/src/qualify_api/mail/final_summary.py",
    "packages/api/src/qualify_api/planner/draft_post_reader.py",
    "packages/api/src/qualify_api/whatsapp/attachments.py",
)


def _python_files() -> list[Path]:
    return [p for base in SOURCES for p in base.rglob("*.py") if not p.name.startswith("test_")]


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def test_no_query_filters_on_parent_draft_id_by_hand() -> None:
    found: dict[str, int] = {}
    for path in _python_files():
        count = len(HAND_WRITTEN.findall(path.read_text(encoding="utf-8")))
        if count:
            found[_rel(path)] = count
    unexpected = {
        file: count
        for file, count in found.items()
        if file not in ALLOWED or count > ALLOWED[file][0]
    }
    assert not unexpected, (
        "a query filters on parent_draft_id IS NULL by hand, so it would list a «Probar esta "
        "parte» draft as a piece: use creative.pieces.top_level_piece / TOP_LEVEL_PIECE / "
        f"orm_top_level_piece, or allow it here with its reason: {unexpected}"
    )


def test_the_allowed_list_has_no_stale_entry() -> None:
    for file, (count, _reason) in ALLOWED.items():
        text = (ROOT / file).read_text(encoding="utf-8")
        assert len(HAND_WRITTEN.findall(text)) == count, f"{file}: update its count or drop it"


def test_the_owner_facing_readers_use_the_helper() -> None:
    for file in MUST_USE_THE_HELPER:
        text = (ROOT / file).read_text(encoding="utf-8")
        assert re.search(r"top_level_piece|TOP_LEVEL_PIECE|orm_top_level_piece", text), file
