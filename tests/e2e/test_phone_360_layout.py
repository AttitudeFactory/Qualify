"""Phone layout at 360 px, in a browser: the reply card's «Aprobar y responder a @…» (view
and edit), the typography tile of «Tu letra» and «Subir documento» in «Marca» stay inside
their cards. The same flows run at 1280 px; with QUALIFY_E2E_SHOTS set, both widths write
screenshots and the measured boxes there.

Nothing is approved or sent: the drafts are seeded rows and the test only opens «Editar»
and «Cancelar».
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

import pytest

from .conftest import expect

_SHOTS = os.environ.get("QUALIFY_E2E_SHOTS", "")
#: The second one is as long as Instagram allows (30) and has no natural break.
_HANDLES = ("cliente.feliz", "clientamuyfelizdesancristobal1")
_APPROVE = re.compile(r"^\s*Aprobar y responder a @")

#: Box of the element, its text (a Range over every text node) and the content box of
#: the nearest ancestor matching `card`.
_MEASURE_JS = """(el, card) => {
  const box = (r) => ({x: r.left, y: r.top, w: r.width, h: r.height});
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const rects = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    rects.push(...range.getClientRects());
  }
  const host = el.parentElement.closest(card);
  const style = getComputedStyle(host);
  const outer = host.getBoundingClientRect();
  const left = outer.left + parseFloat(style.paddingLeft) + parseFloat(style.borderLeftWidth);
  const right = outer.right - parseFloat(style.paddingRight) - parseFloat(style.borderRightWidth);
  const text = rects.length ? {
    x: Math.min(...rects.map(r => r.left)), y: Math.min(...rects.map(r => r.top)),
    right: Math.max(...rects.map(r => r.right)), bottom: Math.max(...rects.map(r => r.bottom)),
    lines: new Set(rects.map(r => Math.round(r.top))).size,
  } : null;
  return {box: box(el.getBoundingClientRect()), card: {x: left, w: right - left}, text};
}"""


def _shot(page, name: str) -> None:  # noqa: ANN001 — a Playwright Page
    if _SHOTS:
        Path(_SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(_SHOTS) / f"{name}.png"), full_page=False)


def _record(name: str, measured: dict[str, Any]) -> None:
    if _SHOTS:
        Path(_SHOTS).mkdir(parents=True, exist_ok=True)
        (Path(_SHOTS) / f"{name}.json").write_text(json.dumps(measured, indent=1), "utf-8")


def _measure(locator, card: str = ".q-card") -> dict[str, Any]:  # noqa: ANN001
    return locator.evaluate(_MEASURE_JS, card)


def _outside(measured: dict[str, Any]) -> float:
    """How many px the element sticks out of its card's content box, on either side."""
    box, card = measured["box"], measured["card"]
    return max(card["x"] - box["x"], box["x"] + box["w"] - card["x"] - card["w"], 0.0)


def _sideways(page) -> int:  # noqa: ANN001
    return page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )


def _seed_drafts(tenant_id: uuid.UUID) -> None:
    """One reply waiting for approval per handle, on the business's own connection."""
    from qualify_api.connections.models import SocialConnection
    from qualify_api.inbox.models import Message, Thread
    from qualify_api.replies.repository import CandidateComment, PostgresReplyRepository
    from qualify_api.sentiment.models import CommentSentimentResult
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import select

    repo = PostgresReplyRepository()
    for handle in _HANDLES:
        with tenant_session(tenant_id) as session:
            connection_id = session.scalars(select(SocialConnection.id)).one()
            thread = Thread(
                tenant_id=tenant_id,
                connection_id=connection_id,
                channel="comment",
                external_thread_id=f"media-{uuid.uuid4()}",
                status="open",
            )
            session.add(thread)
            session.flush()
            source_id = f"comment-{uuid.uuid4()}"
            message = Message(
                tenant_id=tenant_id,
                thread_id=thread.id,
                connection_id=connection_id,
                external_message_id=source_id,
                direction="inbound",
                author_username=handle,
                text="Me encanta, excelente servicio!",
                shape_version="ig-comment-shapes-1.0.0",
            )
            session.add(message)
            session.flush()
            result = CommentSentimentResult(
                tenant_id=tenant_id,
                connection_id=connection_id,
                message_id=message.id,
                source_id=source_id,
                detector_version="e2e-phone-layout",
                pipeline_version="e2e-phone-layout",
                model_id="test/e2e-stub",
                model_revision=None,
                label="POS",
                score=0.95,
            )
            session.add(result)
            session.flush()
            candidate = CandidateComment(
                message_id=message.id,
                source_id=source_id,
                text=message.text or "",
                sentiment_result_id=result.id,
                sentiment_label="POS",
                author_username=handle,
                external_media_id=thread.external_thread_id,
            )
        assert repo.create_draft(
            tenant_id=tenant_id,
            connection_id=connection_id,
            candidate=candidate,
            gate_reason="e2e phone layout",
            generator_version="e2e:stub",
            generated_text="¡Gracias por tu comentario! Te esperamos pronto.",
        )


@pytest.mark.parametrize("width", [360, 1280])
def test_the_approve_button_stays_inside_its_reply_card(
    pre_fase_c_page,  # noqa: ANN001
    app_server: str,
    width: int,
) -> None:
    page = pre_fase_c_page
    _seed_drafts(page._qualify_e2e_tenant_id)
    page.set_viewport_size({"width": width, "height": 780})
    page.goto(f"{app_server}/inbox")
    expect(page.get_by_role("button", name=_APPROVE)).to_have_count(2, timeout=60_000)

    measured: dict[str, Any] = {}
    problems: list[str] = []

    def check(card, label: str, buttons: tuple[str, ...]) -> None:  # noqa: ANN001
        approve = card.get_by_role("button", name=_APPROVE)
        approve.scroll_into_view_if_needed()
        got = measured[label] = _measure(approve)
        if width > 640:
            # desktop keeps Radix's size-3 button on one line
            if abs(got["box"]["h"] - 40) > 0.5 or got["text"]["lines"] != 1:
                problems.append(f"{label}: desktop approve changed: {got}")
            return
        box, text = got["box"], got["text"]
        if _outside(got) > 0.5:
            problems.append(f"{label}: approve sticks out {_outside(got):.1f}px")
        above = text["y"] - box["y"]
        below = box["y"] + box["h"] - text["bottom"]
        if min(above, below) < 6:
            problems.append(f"{label}: text has {above:.1f}px above, {below:.1f}px below")
        if text["x"] < box["x"] - 0.5 or text["right"] > box["x"] + box["w"] + 0.5:
            problems.append(f"{label}: text leaves the button sideways")
        heights = {"approve": box["h"]}
        for name in buttons:
            button = card.get_by_role("button", name=name, exact=True)
            heights[name] = button.bounding_box()["height"]
        for name, height in heights.items():
            if height < 43.5:
                problems.append(f"{label}: «{name}» is {height:.1f}px high")
        if "Cancelar" in buttons:
            cancel = measured[f"{label}-cancel"] = _measure(
                card.get_by_role("button", name="Cancelar", exact=True)
            )
            gap = cancel["box"]["y"] - box["y"] - box["h"]
            if gap < 7.5:
                problems.append(f"{label}: {gap:.1f}px between approve and «Cancelar»")
            if _outside(cancel) > 0.5:
                problems.append(f"{label}: «Cancelar» sticks out {_outside(cancel):.1f}px")

    for index, handle in enumerate(_HANDLES):
        card = page.locator(".q-card").filter(has=page.get_by_text(f"@{handle}", exact=True)).last
        check(card, f"view-{index}", ("Editar", "Regenerar", "Descartar"))
        _shot(page, f"replies-view-{index}-{width}")
        card.get_by_role("button", name="Editar", exact=True).click()
        expect(card.get_by_role("button", name="Cancelar", exact=True)).to_be_visible()
        check(card, f"edit-{index}", ("Cancelar",))
        _shot(page, f"replies-edit-{index}-{width}")
        if _sideways(page) > 1:
            problems.append(f"edit-{index}: the page scrolls sideways {_sideways(page)}px")
        card.get_by_role("button", name="Cancelar", exact=True).click()
        expect(card.get_by_role("button", name="Editar", exact=True)).to_be_visible()

    _record(f"replies-{width}", measured)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("width", [360, 1280])
def test_the_brand_kit_tiles_stay_inside_their_sections(
    signed_up_page,  # noqa: ANN001
    app_server: str,
    width: int,
) -> None:
    page = signed_up_page
    page.set_viewport_size({"width": width, "height": 780})
    page.goto(f"{app_server}/brand/kit")
    measured: dict[str, Any] = {}
    problems: list[str] = []

    section = page.locator("#seccion-tipografia")
    expect(section).to_be_visible(timeout=60_000)
    section.get_by_role("button", name=re.compile("^(Cambiar|Agregar) tu letra$")).click()
    dropzone = section.locator(".q-dropzone--compact").first
    expect(dropzone).to_be_visible()
    dropzone.scroll_into_view_if_needed()
    page.wait_for_timeout(1_000)  # the section's own scroll and settle
    tile = section.locator(".q-card").filter(has=page.locator(".q-dropzone--compact")).first
    measured["font-tile"] = _measure(tile, "#seccion-tipografia")
    measured["font-dropzone"] = _measure(dropzone, "#seccion-tipografia")
    _shot(page, f"brand-type-{width}")
    field = section.locator(".q-font-tile .rt-TextFieldRoot").first
    hint = dropzone.locator(".q-font-hint")
    measured["font-input"] = _measure(field, "#seccion-tipografia")
    heights = {name: measured[f"font-{name}"]["box"]["h"] for name in ("input", "dropzone")}
    if width <= 640:
        for name, height in heights.items():
            if height < 43.5:
                problems.append(f"font {name} is {height:.1f}px high")
        cut = hint.evaluate("el => el.scrollWidth - el.clientWidth")
        if cut > 0:
            problems.append(f"the font file hint is cut by {cut}px")
    else:
        style = hint.evaluate(
            "el => { const s = getComputedStyle(el);"
            " return [s.whiteSpace, s.textOverflow, s.overflow]; }"
        )
        if style != ["nowrap", "ellipsis", "hidden"]:
            problems.append(f"desktop font hint changed: {style}")
        if abs(heights["input"] - 32) > 0.5:
            problems.append(f"desktop font input is {heights['input']:.1f}px high")
    for label in ("font-tile", "font-dropzone"):
        if _outside(measured[label]) > 0.5:
            problems.append(f"{label} sticks out {_outside(measured[label]):.1f}px")
    if _sideways(page) > 1:
        problems.append(f"«Tu letra» scrolls the page sideways {_sideways(page)}px")

    section = page.locator("#seccion-marca")
    section.get_by_role("button", name=re.compile("^(Cambiar|Agregar) marca$")).click()
    upload = section.get_by_role("button", name="Subir documento", exact=True)
    expect(upload).to_be_visible()
    upload.scroll_into_view_if_needed()
    page.wait_for_timeout(1_000)
    got = measured["brief-button"] = _measure(upload, ".q-card")
    question = section.get_by_text("¿Tienes un documento de tu marca?", exact=True)
    measured["brief-question"] = _measure(question, ".q-card")
    _shot(page, f"brand-brief-{width}")
    if got["text"]["lines"] != 1:
        problems.append(f"«Subir documento» is on {got['text']['lines']} lines")
    if _outside(got) > 0.5:
        problems.append(f"«Subir documento» sticks out {_outside(got):.1f}px")
    if width <= 640 and got["box"]["h"] < 43.5:
        problems.append(f"«Subir documento» is {got['box']['h']:.1f}px high")
    if width > 640 and abs(got["box"]["h"] - 32) > 0.5:
        problems.append(f"desktop «Subir documento» is {got['box']['h']:.1f}px high")
    if _sideways(page) > 1:
        problems.append(f"«Marca» scrolls the page sideways {_sideways(page)}px")

    if width <= 640:
        # A file name with no spaces, as an uploaded document would show it. Taken as an
        # ElementHandle: the text locator stops matching once the words change.
        line = section.get_by_text("Súbelo y completamos tu marca", exact=False).element_handle()
        line.evaluate("el => { el.textContent = 'manualdemarca'.repeat(6) + '.pdf'; }")
        named = _measure(line, ".q-card")
        if _outside(named) > 0.5 or _sideways(page) > 1:
            problems.append(f"a long file name sticks out {_outside(named):.1f}px")

    _record(f"brand-{width}", measured)
    assert not problems, "\n".join(problems)
