"""«Programar publicación», step «Contenido», on a phone (m-25434926).

At 360x740 a ready publication and the fold «Cómo leer las publicaciones» are in sight
without scrolling, with one or many publications and with one or two kinds of them (the
type filters stay in one sideways row). At 768 and 1280 the explanation stays open at the
top of the step, with no fold.

Screenshots go to `QUALIFY_E2E_SHOTS` when it is set.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

from .conftest import OBJECTS_DIR, expect
from .test_planner_own_upload import (
    _CLIPS,
    _open_step_one,
    _seed_ready_piece,
    _skip_without_fake_bucket,
)

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
_FOLD = "Cómo leer las publicaciones"
_LEGEND_TEXT = "Marco sólido: puedes elegirla."

#: The second tile (the first is «Subir foto o video») and the fold: between the top of
#: the panel's body and its foot, with the body not scrolled and nothing wider than it.
_IN_SIGHT = """(label) => {
  const body = document.querySelector('.q-drawer .q-drawer-body');
  const foot = document.querySelector('.q-drawer .q-drawer-foot');
  const tile = document.querySelectorAll('.q-drawer .q-tile-grid .q-tile')[1];
  const fold = [...body.querySelectorAll('button')].find((b) => b.innerText.includes(label));
  const top = body.getBoundingClientRect().top;
  const floor = Math.min(foot.getBoundingClientRect().top, window.innerHeight);
  const media = tile.querySelector('.q-tile-media').getBoundingClientRect();
  const title = tile.querySelector('.q-tile-body').firstElementChild.getBoundingClientRect();
  const button = fold.getBoundingClientRect();
  return {scroll: body.scrollTop, floor, fold: button.bottom, mediaBottom: media.bottom,
          titleBottom: title.bottom, overflow: body.scrollWidth - body.clientWidth,
          ok: body.scrollTop === 0 && media.top >= top && media.height > 0
              && title.bottom <= floor && button.top >= top && button.bottom <= floor
              && body.scrollWidth <= body.clientWidth + 1};
}"""


#: The focused filter against the row that clips it: the room left on every side, and on
#: the right up to where the fade starts.
_FILTER_ROOM = """() => {
  const chip = document.activeElement;
  const row = chip.closest('.q-kind-filters');
  const c = chip.getBoundingClientRect();
  const r = row.getBoundingClientRect();
  return {text: chip.innerText, left: c.left - r.left, top: c.top - r.top,
          bottom: r.bottom - c.bottom, right: r.right - c.right,
          fade: parseFloat(getComputedStyle(document.documentElement).fontSize) * 2};
}"""


_ROW_AT = """() => ({
  row: document.querySelector('.q-drawer .q-kind-filters').scrollLeft,
  drawer: document.querySelector('.q-drawer .q-drawer-body').scrollTop,
})"""


def _check_the_filters_by_keyboard(page) -> None:  # noqa: ANN001 — a Playwright Page
    chips = page.locator(".q-drawer .q-kind-filters button")
    expect(chips).to_have_count(3)  # Todo, Imágenes, Videos
    chips.first.focus()
    first = page.evaluate(_FILTER_ROOM)
    assert min(first[side] for side in ("left", "top", "bottom", "right")) >= 3.9, first
    drawer_at = page.evaluate(_ROW_AT)["drawer"]
    for _ in range(2):
        page.keyboard.press("Tab")
    expect(chips.last).to_be_focused()
    page.wait_for_timeout(300)  # the row's own scroll to the focused chip
    last = page.evaluate(_FILTER_ROOM)
    print("filters", first, last)
    assert min(last[side] for side in ("left", "top", "bottom")) >= 3.9, last
    assert last["right"] >= last["fade"] - 0.5, last  # whole, and clear of the fade
    assert page.evaluate(_ROW_AT)["drawer"] == drawer_at

    for _ in range(2):
        page.keyboard.press("Shift+Tab")
    expect(chips.first).to_be_focused()
    page.wait_for_timeout(300)
    back = page.evaluate(_FILTER_ROOM)
    assert min(back[side] for side in ("left", "top", "bottom")) >= 3.9, back
    assert page.evaluate(_ROW_AT)["drawer"] == drawer_at


def _check_a_press_on_the_cut_filter(page) -> None:  # noqa: ANN001 — a Playwright Page
    """A real mouse click on the part of the last filter in sight selects it at once, and
    its focus does not slide the row from under the pointer."""
    last = page.locator(".q-drawer .q-kind-filters button").last
    row = page.locator(".q-drawer .q-kind-filters").bounding_box()
    chip = last.bounding_box()
    edge = row["x"] + row["width"]
    assert chip["x"] + 8 < edge < chip["x"] + chip["width"], (row, chip)  # partly hidden
    before = page.evaluate(_ROW_AT)
    page.mouse.click(chip["x"] + 8, chip["y"] + chip["height"] / 2)
    expect(last).to_have_attribute("aria-pressed", "true")
    page.wait_for_timeout(300)
    after = page.evaluate(_ROW_AT)
    print("press", before, after)
    assert after == before


def _shot(page, name: str) -> None:  # noqa: ANN001 — a Playwright Page
    if not _SHOTS:
        return
    Path(_SHOTS).mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        page.evaluate(
            """(theme) => {
                const root = document.documentElement;
                root.classList.remove('light', 'dark');
                root.classList.add(theme);
                root.style.colorScheme = theme;
                document.querySelectorAll('.radix-themes').forEach((el) => {
                    el.classList.remove('light', 'dark');
                    el.classList.add(theme);
                });
            }""",
            theme,
        )
        page.wait_for_timeout(700)  # the drawer's slide-in and the theme's transition
        page.screenshot(path=str(Path(_SHOTS) / f"{name}-{theme}.png"))


def _seed_ready_video(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """One ready own video, so the type filters have «Videos» besides «Imágenes»."""
    from qualify_api.creative.own_upload import OwnUpload, record_planner_upload
    from qualify_api.tenancy.models import Brand
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    with tenant_session(tenant_id) as session:
        brand_id = session.scalar(select(Brand.id).order_by(Brand.created_at))
    data = (_CLIPS / "video-portrait-2s.mp4").read_bytes()
    key = f"t/{tenant_id}/uploads/planner/{uuid.uuid4().hex}_cachapa.mp4"
    path = OBJECTS_DIR / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    record_planner_upload(
        tenant_id=tenant_id,
        brand_id=brand_id,
        user_id=user_id,
        upload=OwnUpload(
            upload_id=uuid.uuid4(),
            object_key=key,
            media_type="video",
            content_type="video/mp4",
            caption="Cachapa recién hecha",
            width=720,
            height=1280,
            size_bytes=len(data),
        ),
    )


def _open_with(page, app_server: str, width: int, height: int, photos: int, videos: int) -> None:  # noqa: ANN001
    page.set_viewport_size({"width": width, "height": height})
    tenant, user = page._qualify_e2e_tenant_id, page._qualify_e2e_user_id
    for _ in range(photos):
        _seed_ready_piece(tenant, user)
    for _ in range(videos):
        _seed_ready_video(tenant, user)
    _open_step_one(page, app_server)
    tiles = page.locator(".q-drawer .q-tile-grid .q-tile")
    expect(tiles).to_have_count(1 + photos + videos, timeout=60_000)
    expect(tiles.first).to_contain_text("Subir foto o video")
    page.wait_for_timeout(700)


@pytest.mark.parametrize(
    ("photos", "videos"), [(1, 0), (12, 0), (11, 1)], ids=["one", "twelve", "mixed"]
)
def test_a_publication_and_the_fold_are_in_sight_on_a_phone(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
    photos: int,
    videos: int,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    _open_with(page, app_server, 360, 740, photos, videos)
    name = f"360x740-{photos + videos}" + ("-mixed" if videos else "")
    _shot(page, name)
    measured = page.evaluate(_IN_SIGHT, _FOLD)
    print(name, measured)
    assert measured["ok"], measured
    if videos:
        _check_the_filters_by_keyboard(page)
        _check_a_press_on_the_cut_filter(page)

    drawer = page.locator(".q-drawer")
    fold = drawer.get_by_role("button", name=_FOLD)
    expect(fold).to_have_attribute("aria-expanded", "false")
    legend = drawer.get_by_text(_LEGEND_TEXT).filter(visible=True)
    expect(legend).to_have_count(0)
    fold.click()
    expect(fold).to_have_attribute("aria-expanded", "true")
    expect(legend).to_have_count(1)
    expect(legend).to_be_in_viewport()
    if videos:
        _shot(page, f"{name}-open")

    # closed again at the next opening
    drawer.get_by_role("button", name="Cerrar", exact=True).click()
    expect(drawer).to_have_count(0)
    page.get_by_role("button", name="Programar publicación").first.click()
    expect(fold).to_have_attribute("aria-expanded", "false")


@pytest.mark.parametrize(("width", "height"), [(768, 800), (1280, 800)])
def test_the_explanation_stays_open_on_a_wide_screen(
    pre_fase_c_page,  # noqa: ANN001 — a Playwright Page with an Instagram account
    app_server: str,
    width: int,
    height: int,
) -> None:
    _skip_without_fake_bucket()
    page = pre_fase_c_page
    _open_with(page, app_server, width, height, 1, 0)
    _shot(page, f"{width}x{height}")
    drawer = page.locator(".q-drawer")
    legend = drawer.get_by_text(_LEGEND_TEXT).filter(visible=True)
    expect(legend).to_have_count(1)
    expect(drawer.get_by_role("button", name=_FOLD)).to_be_hidden()
    # still the first thing of the step, above the question
    question = drawer.get_by_text("¿Qué vas a publicar?")
    assert legend.bounding_box()["y"] < question.bounding_box()["y"]
