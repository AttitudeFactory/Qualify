"""m-25389196: «Editar video» (`/drafts/<id>?editar=video`) of a made Clip that waits for
approval, in a real browser, at a phone's and a computer's width.

Run: `just e2e-editar-video`. The app must run with the switches of `_SWITCHES`: the harness
passes them on from the shell, and without them this file skips, because they change other
screens. Nothing here is paid: the pieces are made of files this test draws, and a save is
built by `creative-worker` for this business only, with no text on it (a text needs the
render service). The videos are VP9: Playwright's Chromium cannot play H.264.

`QUALIFY_E2E_SHOTS=<dir>` keeps a picture of every step (`375-03-quitar.png`)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from .conftest import _CLOSED_URL, OBJECTS_DIR, REPO_ROOT, expect, fake_env

_SWITCHES = {
    "QUALIFY_CLIP_EDITOR": "on",
    "QUALIFY_CREATIVE_DISPATCHER": "queue",
    "QUALIFY_CLIP_BLOCK_TRANSITIONS": "on",
}

pytestmark = pytest.mark.skipif(
    any(os.environ.get(name) != value for name, value in _SWITCHES.items()),
    reason="the app needs " + " ".join(f"{k}={v}" for k, v in _SWITCHES.items()),
)

_SAVE = "Guardar cambios"
_NOTHING = "Aún no cambiaste nada."
_TOUCH = "Toca un bloque para cambiarlo."
_MOVE = "Mantén pulsado un bloque y arrástralo para moverlo."
_TOUCH_JOIN = "Toca el punto entre dos bloques para elegir cómo pasa tu video de uno al otro."
_ENTRY_NOTE = (
    "Cambia el orden, los recortes, los efectos, las palabras y el logo de tu video. Gratis."
)
_OTHER_FILES = "Para usar otras fotos, videos o música, crea un video nuevo."


@pytest.fixture(scope="module", autouse=True)
def _only_the_fake_bucket() -> None:
    if os.environ.get("QUALIFY_E2E_BASE_URL") and not os.environ.get("QUALIFY_E2E_OBJECTS_DIR"):
        pytest.skip("the external test app must use the same fake object directory")


# -- the pieces ----------------------------------------------------------------------------


def _video(path: Path, rgb: tuple[int, int, int], seconds: int = 4) -> None:
    """A vertical video with a bar that moves and a quiet tone."""
    import av
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    fps, rate = 12, 48_000
    with av.open(str(path), "w", format="mp4") as box:
        picture = box.add_stream("libvpx-vp9", rate=fps, options={"deadline": "realtime"})
        picture.width, picture.height, picture.pix_fmt = 360, 640, "yuv420p"
        sound = box.add_stream("libopus", rate=rate)
        for n in range(fps * seconds):
            image = np.full((640, 360, 3), rgb, np.uint8)
            image[(n * 12) % 600 :][:40] = 255
            box.mux(picture.encode(av.VideoFrame.from_ndarray(image, format="rgb24")))
        box.mux(picture.encode())
        for n in range(seconds * rate // 960):
            at = np.arange(n * 960, (n + 1) * 960) / rate
            wave = (np.sin(at * 2 * np.pi * 440) * 3000).astype(np.int16)[None]
            frame = av.AudioFrame.from_ndarray(wave, format="s16", layout="mono")
            frame.sample_rate, frame.pts = rate, n * 960
            box.mux(sound.encode(frame))
        box.mux(sound.encode())


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    from PIL import Image

    root = tmp_path_factory.mktemp("editar-video")
    _video(root / "a.mp4", (18, 120, 110))
    _video(root / "b.mp4", (150, 80, 30))
    Image.new("RGB", (720, 1280), (90, 60, 140)).save(root / "foto.jpg")
    return {name: root / name for name in ("a.mp4", "b.mp4", "foto.jpg")}


class _Business:
    """A business just signed up, its own files in the fake bucket, and its made Clips."""

    def __init__(self, page: Any, files: dict[str, Path]) -> None:
        from Qualify.creative_provider import default_brand_id

        self.tenant: uuid.UUID = page._qualify_e2e_tenant_id
        self.user: uuid.UUID = page._qualify_e2e_user_id
        brand = default_brand_id(self.tenant)
        assert brand is not None
        self.brand = brand
        for name, path in files.items():
            self.put(self.key(name), path)
        self._made_video = files["a.mp4"]

    def key(self, name: str) -> str:
        return f"t/{self.tenant}/uploads/{name}"

    @staticmethod
    def put(key: str, source: Path) -> None:
        target = OBJECTS_DIR / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())

    def voice(self) -> None:
        """The brand's voice, which the app adopts when the kit is saved: nothing is made
        without one."""
        from qualify_api.creative.voice_service import VoiceProfileService

        VoiceProfileService().adopt_from_kit(
            tenant_id=self.tenant, brand_id=self.brand, user_id=self.user
        )

    def clip(self, *, dressed: bool = True, gone: bool = False, status: str = "") -> uuid.UUID:
        """Video, photo, video, the last one fading in. `dressed`: with an effect and a text
        on the last block. `gone`: the photo's file is not there any more."""
        from qualify_api.creative.media import MediaWrite
        from qualify_api.creative.service import PostgresContentRepository, VariantWrite
        from qualify_api.creative.video_pipeline.local import effects_version_for
        from qualify_creative.enums import ContentFormat, ContentKind
        from qualify_creative.schemas import (
            ContentBrief,
            EffectUse,
            MediaInputs,
            SourceSegment,
            VideoTextLayer,
        )
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import text

        fade = EffectUse(effect_id="fundido", version=2, params={"duration_s": 0.5})
        photo = "borrada.jpg" if gone else "foto.jpg"
        segments = (
            SourceSegment(key=self.key("a.mp4"), start_s=0, end_s=4),
            SourceSegment(kind="photo", key=self.key(photo), start_s=0, end_s=3),
            SourceSegment(key=self.key("b.mp4"), start_s=0, end_s=4, transition_in=fade),
        )
        texts = (VideoTextLayer(text="Ven hoy", start_s=7.5, end_s=10),) if dressed else ()
        effects = (
            (EffectUse(effect_id="humo_capa", version=1, start_s=1, end_s=3),) if dressed else ()
        )
        brief = ContentBrief(
            brand_id=self.brand,
            objective="sale",
            topic="Arepa de queso",
            image_route="from_upload",
            source_media_key=self.key("a.mp4"),
            kind=ContentKind.CLIP,
            format=ContentFormat.REELS_9_16,
            variants_requested=1,
            media=MediaInputs(
                clip_reference_mode="local",
                segments=segments,
                text_layers=texts,
                effects=effects,
            ),
        )
        stamp = {"effects_pipeline_version": effects_version_for(brief)}
        brief = brief.model_copy(update={"media": brief.media.model_copy(update=stamp)})
        repo = PostgresContentRepository()
        draft = repo.insert_brief_and_draft(
            tenant_id=self.tenant,
            user_id=self.user,
            brief=brief,
            voice_profile_version=1,
            pipeline_version="creative-v1",
        )
        key = f"t/{self.tenant}/generated/{draft}/r1/local.mp4"
        self.put(key, self._made_video)
        repo.finish_generation(
            tenant_id=self.tenant,
            draft_id=draft,
            brand_id=self.brand,
            new_status="generated",
            failure_reason=None,
            variants=(
                VariantWrite(
                    ordinal=0,
                    copy={"hook": "", "caption": "Prueba nuestra arepa hoy.", "script": ""},
                    fidelity={"passed": True, "hard_failures": []},
                    model_id="none",
                    model_revision=None,
                ),
            ),
            usage=(),
            spent_usd=Decimal(0),
            media=(
                MediaWrite(
                    position=0,
                    media_type="video",
                    media_url=key,
                    object_key=key,
                    width=360,
                    height=640,
                    aspect_ratio="9:16",
                    model_id="none",
                    provider="qualify",
                    ai_generated=False,
                    params={"local": {}},
                ),
            ),
        )
        if status:
            with tenant_session(self.tenant) as session:
                session.execute(
                    text("UPDATE content_drafts SET status = :s WHERE id = :d"),
                    {"s": status, "d": draft},
                )
        return draft

    def made_seconds(self, draft: uuid.UUID) -> float:
        """How long the video of the version shown lasts, from its own file."""
        import av
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import text

        with tenant_session(self.tenant) as session:
            key = session.scalar(
                text(
                    "SELECT a.object_key FROM image_assets a JOIN content_drafts d"
                    " ON d.id = a.draft_id AND d.active_version_id = a.version_id"
                    " WHERE d.id = :d AND a.media_type = 'video'"
                ),
                {"d": draft},
            )
        with av.open(str(OBJECTS_DIR / str(key))) as made:
            return float((made.duration or 0) / av.time_base)

    def newer_version(self, draft: uuid.UUID) -> None:
        """Another tab saved it meanwhile."""
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import text

        with tenant_session(self.tenant) as session:
            session.execute(
                text("UPDATE content_drafts SET revision = revision + 1 WHERE id = :d"),
                {"d": draft},
            )

    def in_1080p(self, draft: uuid.UUID) -> None:
        """Its video is already the final one: the editor is not offered."""
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import text

        with tenant_session(self.tenant) as session:
            session.execute(
                text(
                    "UPDATE image_assets SET params = params || "
                    "CAST(:p AS jsonb) WHERE draft_id = :d"
                ),
                {"p": '{"draft": {"status": "final"}}', "d": draft},
            )

    def spend_the_day(self, draft: uuid.UUID) -> int:
        """Every change of today used. How many a day has."""
        from qualify_api.creative.local_cap import local_daily_cap
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import text

        cap = local_daily_cap()
        with tenant_session(self.tenant) as session:
            for revision in range(100, 100 + cap):
                session.execute(
                    text(
                        "INSERT INTO creation_charges (tenant_id, brand_id, draft_id, revision,"
                        " request_kind, weight, monthly_quota, weights_version,"
                        " pricing_table_version, period_month, status) VALUES (:t, :b, :d, :r,"
                        " 'local_video', 0, 30, 'v3', 'v10', date_trunc('month', now())::date,"
                        " 'charged')"
                    ),
                    {"t": self.tenant, "b": self.brand, "d": draft, "r": revision},
                )
        return cap


# -- the screen ----------------------------------------------------------------------------

#: What every step must keep: nothing wider than the screen, fingers' targets, and a foot
#: that covers neither its own reason nor «Quitar».
_LOOK = """() => {
  const seen = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden'; };
  const wrong = [];
  const wide = document.documentElement.scrollWidth - innerWidth;
  if (wide > 0) wrong.push(`the page is ${wide} px wider than the screen`);
  // the panel clips what does not fit, so the page alone would never tell
  for (const el of document.querySelectorAll('main.q-panel')) {
    const more = el.scrollWidth - el.clientWidth;
    if (more > 0) wrong.push(`the panel is ${more} px wider than its box`);
  }
  const places = '.q-edit__bar button, .q-tl__live button, ' +
    '.q-edit__main button, .q-edit__main [role=radio], ' +
    '.q-decision-foot button, [role=alertdialog] button, [role=dialog] button, ' +
    '.q-edit-preview button';
  for (const el of document.querySelectorAll(places)) {
    if (!seen(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.height < 43.5 || r.width < 43.5)
      wrong.push(`${el.innerText || el.ariaLabel}: ${r.width.toFixed(0)}x${r.height.toFixed(0)}`);
  }
  return wrong;
}"""

#: What the console says that is not this screen's: React's own advice on a library, only in
#: development.
_KNOWN = "UNSAFE_componentWillMount"

#: «Listo» of the open panel, whole between the page's head and its foot.
_DONE_SEEN = """() => {
  const done = document.querySelector('.q-tl-panel__done button');
  if (!done) return false;
  const r = done.getBoundingClientRect();
  // on a phone the foot hides while a field has the keyboard
  const foot =
    document.querySelector('.q-decision-foot').getBoundingClientRect().top || innerHeight;
  const above = document.elementFromPoint(r.x + r.width / 2, r.top + 2);
  return r.bottom <= foot && done.contains(above);
}"""

#: What a person reads under the tracks: the live line and the help.
_READ = """() => [...document.querySelectorAll('.q-tl__status, .q-tl-stack__track > .rt-Text')]
  .filter(el => el.innerText.trim() && el.getBoundingClientRect().height > 2)
  .map(el => el.innerText.trim())"""

#: The video and its blocks are on screen at once, between the page's head and its foot.
_TOGETHER = """() => {
  const box = selector => document.querySelector(selector).getBoundingClientRect();
  const video = box('.q-edit-preview__frame'), blocks = box('.q-tl__lane--media');
  const foot = box('.q-decision-foot').top;
  return video.top >= box('.q-page-header').bottom - 1 && video.bottom <= foot
    && blocks.top >= video.bottom - 1 && blocks.bottom <= foot;
}"""

_COVERED = """el => {
  const r = el.getBoundingClientRect();
  const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
  return !(top && (el === top || el.contains(top) || top.contains(el)));
}"""


class _Screen:
    def __init__(self, page: Any, base: str, width: int) -> None:
        self.page, self.base, self.width = page, base, width
        self.wrong: list[str] = []
        self._shots = os.environ.get("QUALIFY_E2E_SHOTS", "")
        page.set_viewport_size({"width": width, "height": 812 if width < 600 else 900})
        page.on("pageerror", lambda error: self.wrong.append(f"page error: {error}"))
        page.on(
            "console",
            lambda said: (
                self.wrong.append(f"console: {said.text} ({said.location.get('url', '')})")
                if said.type == "error"
                else None
            ),
        )

    def look(self, name: str) -> None:
        """The step's checks and its picture."""
        page = self.page
        page.wait_for_timeout(350)  # the panels' and the lens' own movements
        if self._shots:
            Path(self._shots).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(self._shots) / f"{self.width}-{name}.png"))
        self.wrong += [f"{name}: {said}" for said in page.evaluate(_LOOK)]
        if self.question.count() or self.page.get_by_role("dialog").count():
            return  # the question or the drawer covers the screen on purpose
        at = page.evaluate("document.querySelector('main.q-panel')?.scrollTop ?? 0")
        for shown in (page.locator("#q-step-reason-page:not(:empty)"), self.remove):
            if shown.count() and shown.first.is_visible():
                # to the middle: the page's head is fixed, and what is under it counts as seen
                shown.first.evaluate("el => el.scrollIntoView({block: 'center'})")
                if shown.first.evaluate(_COVERED):
                    self.wrong.append(f"{name}: covered: {shown.first.inner_text()}")
        # looking moves nothing: the page stays where the person left it
        page.evaluate("at => document.querySelector('main.q-panel')?.scrollTo(0, at)", at)

    def clean(self, *on_purpose: str) -> None:
        """Nothing wrong in any step, nor in the browser's console, where what this journey
        breaks `on_purpose` may be said."""
        known = (_KNOWN, *on_purpose)
        wrong = [
            said
            for said in self.wrong
            if not (said.startswith("console: ") and any(words in said for words in known))
        ]
        assert not wrong, "\n".join(wrong)

    def open(self, clip: uuid.UUID) -> None:
        self.page.goto(f"{self.base}/drafts/{clip}?editar=video")
        expect(self.title).to_be_visible(timeout=60_000)

    def opened(self, clip: uuid.UUID, blocks: int = 3) -> None:
        self.open(clip)
        expect(self.blocks).to_have_count(blocks, timeout=60_000)

    @property
    def title(self) -> Any:
        return self.page.locator("#q-clip-editor-title")

    @property
    def refusal(self) -> Any:
        return self.page.locator("#q-clip-editor-error")

    @property
    def blocks(self) -> Any:
        return self.page.locator(".q-tl__lane--media [data-tl-block]")

    def block(self, block_id: str) -> Any:
        return self.page.locator(f'[data-tl-block][data-tl-id="{block_id}"]')

    @property
    def remove(self) -> Any:
        return self.page.locator(".q-edit__bar").get_by_role("button", name=re.compile("^Quitar"))

    @property
    def status(self) -> Any:
        """What just happened, said to a screen reader too."""
        return self.page.locator(".q-tl__live").get_by_role("status")

    def read(self) -> list[str]:
        return self.page.evaluate(_READ)

    def done_seen(self) -> None:
        self.page.wait_for_function(_DONE_SEEN)

    @property
    def save(self) -> Any:
        return self.page.get_by_role("button", name=_SAVE, exact=True)

    @property
    def question(self) -> Any:
        return self.page.get_by_role("alertdialog")

    def order(self) -> list[str]:
        return self.blocks.evaluate_all("els => els.map(el => el.dataset.tlId)")

    def says(self, words: str | re.Pattern[str]) -> None:
        expect(self.page.get_by_text(words).first).to_be_visible(timeout=20_000)

    def take_out(self, block_id: str, left: int) -> None:
        self.block(block_id).click()
        self.remove.click()
        expect(self.blocks).to_have_count(left)

    def press(self, target: Any, key: str, times: int = 1) -> None:
        """One key at a time, as a person does: each one waits for the screen."""
        for _ in range(times):
            target.press(key)
            self.page.wait_for_timeout(250)


@pytest.fixture(params=[375, 1280])
def screen(request: pytest.FixtureRequest, signed_up_page: Any, app_server: str) -> Any:
    return _Screen(signed_up_page, app_server, request.param)


@pytest.fixture()
def business(signed_up_page: Any, files: dict[str, Path]) -> Iterator[_Business]:
    yield _Business(signed_up_page, files)


def test_blocks_are_moved_cut_joined_and_taken_out(screen: _Screen, business: _Business) -> None:
    clip = business.clip()
    page = screen.page
    screen.opened(clip)
    expect(screen.title).to_be_focused(timeout=20_000)
    screen.says(_NOTHING)
    # a photo's block shows its picture
    page.wait_for_function(
        "() => document.querySelector('[data-tl-id=\"block-2\"] img')?.naturalWidth > 0"
    )
    assert screen.read() == [_TOUCH, _MOVE, _TOUCH_JOIN]
    screen.says(_OTHER_FILES)
    if screen.width < 600:
        page.wait_for_function(_TOGETHER)
    screen.look("01-abrir")

    # the preview plays the whole video, in order
    play = page.locator("[data-edit-play-btn]")
    play.click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('[data-edit-seq-video]')]"
        ".some(v => v.currentTime > 0.4 && v.videoWidth > 0)",
        timeout=20_000,
    )
    screen.look("02-reproducir")
    play.click()

    # chosen, moved with the keyboard, and back
    first = screen.block("block-1")
    first.click()
    expect(screen.remove).to_be_visible()
    screen.done_seen()
    assert screen.read() == []
    screen.look("03-elegir")
    first.focus()
    screen.press(first, "ArrowRight")
    page.wait_for_function(
        "() => document.querySelector('.q-tl__lane--media [data-tl-block]').dataset.tlId"
        " === 'block-2'"
    )
    expect(screen.block("block-1")).to_be_focused()
    screen.look("04-mover")

    # cut: the end of the first video, half a second a key
    end = page.locator('[data-tl-handle="end"][data-tl-id="block-1"]')
    before = float(screen.block("block-1").get_attribute("data-tl-len"))
    screen.press(end, "ArrowLeft", 2)
    assert float(screen.block("block-1").get_attribute("data-tl-len")) == before - 1
    assert screen.read() == [screen.status.inner_text()]
    screen.look("05-recortar")
    page.get_by_role("button", name="Listo", exact=True).click()
    expect(screen.block("block-1")).to_be_focused()

    # the join into the last block
    join = page.locator('[data-join-id="block-3"]')
    join.click()
    page.get_by_role("radio", name="Barrido", exact=True).click()
    expect(join).to_have_attribute("data-join-kind", "barrido")
    screen.done_seen()  # the panel grew with the wipe's directions
    (line,) = screen.read()
    assert line.startswith("Tus partes suman")
    expect(screen.status).to_have_text(re.compile("^Pusiste un barrido"))
    screen.look("06-union")
    page.get_by_role("button", name="Listo", exact=True).click()
    expect(join).to_be_focused()

    # taken out: the block that takes its place is ready for the next key
    screen.take_out("block-2", 2)
    expect(screen.blocks.first).to_be_focused()
    screen.look("07-quitar")

    # leaving with changes asks first, with «Cancelar» and with the browser's «atrás»
    page.get_by_role("button", name="Cancelar", exact=True).click()
    expect(screen.question).to_be_visible()
    screen.look("08-salir-con-cambios")
    screen.question.get_by_role("button", name="Seguir editando", exact=True).click()
    expect(screen.question).not_to_be_visible()
    assert screen.order() == ["block-1", "block-3"]
    page.get_by_role("button", name="Cancelar", exact=True).click()
    screen.question.get_by_role("button", name="Salir sin guardar", exact=True).click()
    expect(page).not_to_have_url(re.compile("editar="))
    expect(screen.title).to_have_count(0)
    screen.clean()


def _text_in_the_preview(page: Any, words: str) -> Any:
    return page.locator(".q-edit-preview").get_by_text(words, exact=True)


def test_texts_are_written_dressed_moved_and_taken_out(
    screen: _Screen, business: _Business
) -> None:
    page = screen.page
    screen.opened(business.clip())
    text = screen.block("text-1")
    text.click()
    field = page.locator("#clip-text-field")
    expect(field).to_have_value("Ven hoy")
    screen.done_seen()
    screen.says("Se ve de 0:07,5 a 0:10. Para cambiarlo, arrastra las puntas de su bloque.")
    screen.look("b-01-texto-elegido")
    field.fill("Ven hoy mismo")
    expect(text).to_have_attribute("aria-label", re.compile("Ven hoy mismo"))
    page.get_by_role("button", name=re.compile("^Dónde va el texto")).click()
    screen.look("b-02-lugares")
    place = page.get_by_role("radio", name="Arriba", exact=True)
    place.scroll_into_view_if_needed()
    place.click()
    expect(screen.status).to_have_text("Cambiaste el lugar del texto.")
    screen.look("b-03-texto-cambiado")

    # moved and made shorter on the track
    start, end = (float(text.get_attribute(f"data-tl-{name}")) for name in ("start", "len"))
    screen.press(text, "ArrowLeft", 2)
    assert float(text.get_attribute("data-tl-start")) == start - 1
    screen.press(page.locator('[data-tl-handle="end"][data-tl-id="text-1"]'), "ArrowLeft")
    assert float(text.get_attribute("data-tl-len")) == end - 0.5
    if screen.width < 600:
        # both fit while trimming, one scroll away from the panel
        page.locator(".q-tl__lane--media").evaluate("el => el.scrollIntoView({block: 'end'})")
        page.wait_for_function(_TOGETHER)
    screen.look("b-03-texto-movido")
    page.get_by_role("button", name="Listo", exact=True).click()
    expect(text).to_be_focused()
    text.press("Escape")

    # a new one, over the first: it says so and nothing can be saved until they part
    page.get_by_role("button", name="Agregar", exact=True).click()
    screen.look("b-04-agregar")
    page.get_by_role("menuitem", name="Texto", exact=True).click()
    expect(field).to_be_focused(timeout=10_000)
    expect(field).to_have_value("")
    screen.look("b-05-texto-nuevo")
    field.fill("Dos por uno")
    new = page.locator(".q-tl__lane--text [data-tl-block]").filter(has_text="Dos por uno")
    expect(new).to_be_visible()
    screen.done_seen()
    page.get_by_role("button", name="Listo", exact=True).click()
    expect(new).to_be_focused()
    expect(screen.save).to_have_attribute("aria-disabled", "false")
    screen.look("b-06-dos-textos")

    # «Listo» right after the last letter: nothing of what was written is lost
    new.click()
    field.fill("Tres por dos")
    page.get_by_role("button", name="Listo", exact=True).click()
    new = page.locator(".q-tl__lane--text [data-tl-block]").filter(has_text="Tres por dos")
    expect(new).to_be_focused()

    # taken out, and back with «Deshacer»
    new.click()
    screen.remove.click()
    expect(screen.status).to_have_text("Quitaste un texto de tu video.")
    expect(new).to_have_count(0)
    expect(page.get_by_role("button", name="Agregar", exact=True)).to_be_focused()
    page.get_by_role("button", name="Deshacer", exact=True).click()
    expect(new).to_be_focused()
    expect(screen.status).to_have_text("Devolvimos «Tres por dos».")
    # React's advice on Reflex's own accordion, in the text panel shared with «Crear»
    screen.clean("true collapsible collapsible")


def test_effects_are_put_moved_and_taken_out(screen: _Screen, business: _Business) -> None:
    page = screen.page
    screen.opened(business.clip())
    smoke = screen.block("effect-1")
    smoke.click()
    screen.done_seen()
    screen.look("b-07-efecto-elegido")
    screen.press(smoke, "ArrowRight", 2)
    assert float(smoke.get_attribute("data-tl-start")) == 2
    screen.look("b-08-efecto-movido")
    page.get_by_role("button", name="Listo", exact=True).click()

    page.get_by_role("button", name="Agregar", exact=True).click()
    page.get_by_role("menuitem", name="Efecto", exact=True).click()
    panel = page.get_by_role("dialog")
    expect(panel.get_by_role("checkbox")).to_have_count(3)
    panel.get_by_role("checkbox").first.click()
    screen.look("b-09-elegir-efecto")
    panel.get_by_role("button", name=re.compile("Vapor")).click()
    expect(panel).to_have_count(0)
    expect(screen.status).to_have_text("Pusiste Vapor.")
    new = page.locator(".q-tl__lane--effect [data-tl-block]").filter(has_text="Vapor")
    expect(new).to_have_attribute("aria-pressed", "true")
    screen.done_seen()
    expect(screen.save).to_have_attribute("aria-disabled", "false")
    screen.look("b-10-efecto-puesto")
    screen.remove.click()
    expect(screen.status).to_have_text(re.compile("^Quitaste"))
    expect(new).to_have_count(0)
    screen.clean()


def test_the_last_remove_is_undone_whole(screen: _Screen, business: _Business) -> None:
    """The last block leaves with its text, and all comes back; then there is nothing to
    save."""
    page = screen.page
    screen.opened(business.clip())
    undo = page.get_by_role("button", name="Deshacer", exact=True)
    expect(undo).to_have_count(0)
    screen.take_out("block-3", 2)
    expect(screen.block("text-1")).to_have_count(0)
    expect(undo).to_be_visible()
    # the line and the tracks go to the block in focus, never past the video's end
    expect(screen.blocks.last).to_be_focused()
    expect(screen.blocks.last).to_be_in_viewport(ratio=0.5)
    screen.look("b-11-deshacer")
    assert not undo.evaluate(_COVERED)
    assert undo.evaluate("el => el.getBoundingClientRect().bottom <= innerHeight")
    undo.focus()
    undo.press("Enter")
    expect(screen.blocks).to_have_count(3)
    expect(screen.block("block-3")).to_be_focused()
    expect(screen.block("text-1")).to_be_visible()
    expect(undo).to_have_count(0)
    expect(screen.status).to_have_text("Devolvimos el video 3.")
    expect(screen.blocks.last).to_be_in_viewport(ratio=0.3)
    expect(screen.save).to_have_attribute("aria-disabled", "true")
    screen.says(_NOTHING)
    screen.look("b-12-deshecho")

    # another change closes the door
    screen.take_out("block-2", 2)
    screen.press(screen.block("block-1"), "ArrowRight")
    expect(undo).to_have_count(0)
    screen.clean()


def test_a_link_with_changes_asks_first(screen: _Screen, business: _Business) -> None:
    page = screen.page
    screen.opened(business.clip())
    # nothing changed: a link is a link. On a phone the menu is folded away
    link = page.locator('a[href="/planner"]').first
    screen.take_out("block-2", 2)
    link.evaluate("el => el.click()")
    expect(screen.question).to_be_visible(timeout=20_000)
    expect(page).to_have_url(re.compile("editar=video"))
    screen.look("b-14-salir-por-el-menu")
    screen.question.get_by_role("button", name="Seguir editando", exact=True).click()
    expect(screen.question).not_to_be_visible()
    assert screen.order() == ["block-1", "block-3"]
    link.evaluate("el => el.click()")
    screen.question.get_by_role("button", name="Salir sin guardar", exact=True).click()
    expect(page).to_have_url(re.compile(r"/planner(\?|$)"), timeout=20_000)
    screen.clean()


def test_the_browsers_back_with_changes_asks_first(screen: _Screen, business: _Business) -> None:
    clip = business.clip()
    page = screen.page
    page.goto(f"{screen.base}/drafts/{clip}")
    expect(page.get_by_text("Prueba nuestra arepa hoy.").first).to_be_visible(timeout=60_000)
    button = page.get_by_role("button", name="Editar video", exact=True)
    expect(button).to_be_visible(timeout=20_000)
    screen.says(_ENTRY_NOTE)
    button.scroll_into_view_if_needed()
    screen.look("b-15-detalle-con-boton")
    assert button.evaluate("el => el.getBoundingClientRect().height") >= 43.5
    button.click()
    expect(screen.blocks).to_have_count(3, timeout=60_000)
    screen.take_out("block-2", 2)
    page.go_back()
    expect(screen.question).to_be_visible(timeout=20_000)
    expect(page).to_have_url(re.compile("editar=video"))
    assert screen.order() == ["block-1", "block-3"]
    screen.look("10-atras-con-cambios")
    screen.question.get_by_role("button", name="Salir sin guardar", exact=True).click()
    expect(page).not_to_have_url(re.compile("editar="))
    expect(screen.title).to_have_count(0)
    screen.clean()


#: The button is under the video: above the texts on a phone, over the fold on a computer.
_UNDER_THE_VIDEO = """() => {
  const top = el => el.getBoundingClientRect().top;
  const button = [...document.querySelectorAll('.q-rv-stage button')]
    .find(el => el.innerText.trim() === 'Editar video');
  const text = [...document.querySelectorAll('.q-rv-review button')]
    .find(el => el.innerText.trim() === 'Editar texto');
  return [top(document.querySelector('.q-rv-stage video')) < top(button),
          innerWidth > 600 || top(button) < top(text)];
}"""


#: What is under the video and its file card takes no room when it says nothing.
_NOTHING_LEFT = """() => [...document.querySelectorAll('.q-rv-stage > *')].slice(1).every(el => {
  const s = getComputedStyle(el);
  return el.getBoundingClientRect().height + parseFloat(s.marginTop) + parseFloat(s.marginBottom)
    === 0;
})"""


def test_without_the_button_nothing_is_left_under_the_video(
    screen: _Screen, business: _Business
) -> None:
    clip = business.clip()
    business.in_1080p(clip)
    page = screen.page
    page.goto(f"{screen.base}/drafts/{clip}")
    expect(page.locator(".q-rv-stage video").first).to_be_visible(timeout=60_000)
    page.wait_for_function(_NOTHING_LEFT, timeout=20_000)  # its place goes once it is read
    expect(page.get_by_role("button", name="Editar video", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Descargar").first.scroll_into_view_if_needed()
    screen.look("b-23-detalle-sin-boton")
    screen.clean()


def test_an_open_text_edit_is_kept(screen: _Screen, business: _Business) -> None:
    clip = business.clip()
    page = screen.page
    page.goto(f"{screen.base}/drafts/{clip}")
    button = page.get_by_role("button", name="Editar video", exact=True)
    expect(button).to_be_visible(timeout=60_000)
    assert page.evaluate(_UNDER_THE_VIDEO) == [True, True]
    button.click()  # and back: the browser's «adelante» leads to the editor again
    expect(screen.blocks).to_have_count(3, timeout=60_000)
    page.go_back()
    expect(button).to_be_visible(timeout=20_000)

    page.get_by_role("button", name="Editar texto", exact=True).click()
    field = page.get_by_placeholder("Ej.: ¿Ya probaste el sabor del mes?")
    field.fill("Hoy sale del horno")
    field.press("Tab")
    expect(button).to_have_attribute("aria-disabled", "true")
    screen.says("Guarda o cancela la edición del texto antes.")
    button.scroll_into_view_if_needed()
    screen.look("b-16-editar-texto-abierto")
    button.click(force=True)  # off, a tap does nothing
    page.wait_for_timeout(800)
    expect(page).not_to_have_url(re.compile("editar="))

    page.go_forward()
    page.wait_for_timeout(2500)
    expect(page).not_to_have_url(re.compile("editar="), timeout=20_000)
    expect(screen.title).to_have_count(0)
    expect(field).to_have_value("Hoy sale del horno")
    page.get_by_role("button", name="Cancelar", exact=True).first.click()
    expect(button).to_have_attribute("aria-disabled", "false")
    screen.clean()


def test_what_cannot_be_saved_says_why(screen: _Screen, business: _Business) -> None:
    clip = business.clip()
    page = screen.page
    screen.opened(clip)
    screen.take_out("block-1", 2)
    screen.take_out("block-3", 1)
    photo = screen.block("block-2")
    photo.click()
    screen.remove.click()
    screen.says("Si quitas esta parte, tu video se queda sin nada que mostrar.")
    expect(screen.blocks).to_have_count(1)
    screen.done_seen()  # the panel grew with the reason
    screen.look("11-unico-bloque")

    end = page.locator('[data-tl-handle="end"][data-tl-id="block-2"]')
    screen.press(end, "ArrowLeft", 2)
    screen.says(re.compile(r"^Tu video dura 2 s y necesita al menos 3 s\."))
    expect(screen.save).to_have_attribute("aria-disabled", "true")
    screen.look("12-menos-de-3-s")
    screen.clean()


def test_a_refused_save_keeps_the_changes(screen: _Screen, business: _Business) -> None:
    page = screen.page
    # a file that is gone: named, its block chosen, and saved once it is taken out
    screen.opened(business.clip(gone=True))
    screen.press(screen.block("block-1"), "ArrowRight")
    screen.save.click()
    expect(screen.refusal).to_contain_text("Ya no encontramos Foto 1.", timeout=30_000)
    expect(screen.refusal).to_be_focused()
    expect(screen.block("block-2")).to_have_attribute("aria-pressed", "true")
    expect(screen.save).to_have_attribute("aria-disabled", "true")
    screen.look("13-falta-un-archivo")
    screen.remove.click()
    expect(screen.save).to_have_attribute("aria-disabled", "false")

    # a newer version: never written over
    clip = business.clip()
    screen.opened(clip)
    screen.take_out("block-2", 2)
    business.newer_version(clip)
    screen.save.click()
    expect(screen.refusal).to_contain_text("Tu video cambió mientras tanto", timeout=30_000)
    expect(screen.refusal).to_be_focused()
    screen.look("14-version-mas-nueva")
    page.get_by_role("button", name="Abrir la versión nueva", exact=True).click()
    expect(screen.blocks).to_have_count(3, timeout=30_000)
    expect(screen.title).to_be_focused()

    # the day's changes used
    screen.take_out("block-2", 2)
    cap = business.spend_the_day(clip)
    screen.save.click()
    expect(screen.refusal).to_contain_text(f"Ya usaste los {cap} cambios de hoy", timeout=30_000)
    expect(screen.refusal).to_be_focused()
    assert screen.order() == ["block-1", "block-3"]
    screen.look("15-tope-del-dia")
    # another change does not open a save that would be refused again
    screen.press(screen.block("block-1"), "ArrowRight")
    expect(screen.save).to_have_attribute("aria-disabled", "true")
    screen.says(re.compile(f"^Ya usaste los {cap} cambios de hoy"))
    screen.clean("borrada.jpg")


def test_a_day_with_no_changes_left_says_so_on_opening(
    screen: _Screen, business: _Business
) -> None:
    clip = business.clip()
    business.spend_the_day(clip)
    screen.opened(clip)
    screen.says("Hoy ya no quedan cambios. Mañana podrás editar este video.")
    screen.take_out("block-2", 2)
    expect(screen.save).to_have_attribute("aria-disabled", "true")
    screen.look("b-13-sin-cambios-hoy")
    screen.clean()


def test_an_approved_clip_says_it_is_closed(screen: _Screen, business: _Business) -> None:
    screen.open(business.clip(status="approved"))
    screen.says("Ya aprobaste o descartaste este video, así que no se puede editar.")
    screen.look("16-ya-aprobado")
    screen.page.get_by_role("button", name="Volver a la publicación", exact=True).click()
    expect(screen.page).not_to_have_url(re.compile("editar="))
    screen.clean()


def _worker(tenant: uuid.UUID) -> str:
    """One round of `creative-worker` for THIS business, on the same fake bucket, with no
    render service nor any vendor within reach. What it said."""
    done = subprocess.run(  # noqa: S603 — fixed argv, our own module
        [
            sys.executable,
            "-m",
            "qualify_api.creative.worker",
            "--tenant",
            str(tenant),
            "--once",
        ],
        cwd=REPO_ROOT,
        env={**fake_env(), "QUALIFY_RENDER_URL": _CLOSED_URL},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stderr[-3000:]


def _saved(screen: _Screen, clip: uuid.UUID) -> None:
    screen.opened(clip)
    screen.take_out("block-2", 2)
    screen.save.click()
    screen.says("Estamos armando tu video.")
    screen.says("Puedes salir: te espera en Por aprobar. Tu versión anterior queda guardada.")
    expect(screen.page).not_to_have_url(re.compile("editar="))
    screen.page.wait_for_timeout(1500)  # the detail is read again
    screen.says("Estamos armando tu video.")


def _kinds(business: _Business, clip: uuid.UUID) -> tuple[str, int, list[str]]:
    """The Clip's state, version and blocks as they are stored."""
    from qualify_api.creative.service import PostgresContentRepository

    repo = PostgresContentRepository()
    draft = repo.get_draft(tenant_id=business.tenant, draft_id=clip)
    assert draft is not None
    brief = repo.get_brief(tenant_id=business.tenant, brief_id=draft.brief_id)
    assert brief is not None
    return draft.status, draft.revision, [s.kind for s in brief.media.segments]


def test_a_save_waits_and_becomes_the_new_video(screen: _Screen, business: _Business) -> None:
    business.voice()
    clip = business.clip(dressed=False)
    _saved(screen, clip)
    screen.look("17-espera")
    assert _kinds(business, clip)[:2] == ("drafting", 2)

    said = _worker(business.tenant)
    assert _kinds(business, clip) == ("generated", 2, ["video", "video"]), said
    assert abs(business.made_seconds(clip) - 7.5) < 0.2  # two videos of 4 s, joined over 0.5
    page = screen.page
    expect(page.get_by_text("Estamos armando tu video.")).to_have_count(0, timeout=60_000)
    # an H.264 video: Playwright's own Chromium shows the player but cannot play it
    expect(page.locator("video").first).to_be_visible(timeout=30_000)
    # said to a screen reader; nothing pops up over the page that already shows it
    expect(page.get_by_role("status").filter(has_text="lista")).to_have_count(1, timeout=20_000)
    expect(page.locator("[data-sonner-toast]")).to_have_count(0)
    screen.look("18-video-nuevo")
    screen.clean()


def test_a_video_that_could_not_be_made_leaves_the_one_before(
    screen: _Screen, business: _Business
) -> None:
    clip = business.clip(dressed=False)  # a business with no voice yet: nothing can be made
    _saved(screen, clip)
    said = _worker(business.tenant)
    assert _kinds(business, clip) == ("generated", 2, ["video", "photo", "video"]), said
    page = screen.page
    expect(page.get_by_text("Estamos armando tu video.")).to_have_count(0, timeout=60_000)
    expect(page.locator("video").first).to_be_visible(timeout=30_000)
    # why it was not made is seen, not only said to a screen reader
    expect(page.locator("[data-sonner-toast]").first).to_be_visible(timeout=20_000)
    screen.look("19-no-se-pudo-armar")
    screen.clean()


def _waiting_clip_with_a_queued_final(
    business: _Business, files: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[uuid.UUID, Any]:
    """A Clip of the owner's stretch and two parts with AI, approved and back at «Por
    aprobar» after its text changed, the parts' 1080p still in line. Made with the backend's
    own services for the business signed up; no vendor is asked."""
    from qualify_api.creative import clip_ai_parts as cap
    from qualify_creative.schemas import CopyPayload, SourceSegment, VideoPartPlan
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    from packages.api.tests import test_clip_ai_parts_db as parts_db
    from packages.api.tests import test_clip_mixed_db as mixed

    seeded = (business.tenant, business.brand, business.user)
    monkeypatch.setattr(parts_db.base, "seed_db_tenant", lambda: seeded)
    world = parts_db._world(monkeypatch)
    base = parts_db._clip(business.brand, business.tenant)
    own = business.key("a.mp4")
    media = base.media.model_copy(
        update={
            "segments": (
                SourceSegment(key=own, start_s=0, end_s=4, speed=1),
                SourceSegment(kind="ai_part", key="ai_part:0", start_s=0, end_s=5),
                SourceSegment(kind="ai_part", key="ai_part:1", start_s=0, end_s=5),
            ),
            "ai_parts": (
                VideoPartPlan(mode="reference", seconds=5, description="La arepa servida"),
                VideoPartPlan(mode="reference", seconds=5, description="La arepa con queso"),
            ),
        }
    )
    made = world["service"].create_clip_with_ai_parts(
        tenant_id=business.tenant,
        brand_id=business.brand,
        user_id=business.user,
        brief=base.model_copy(update={"media": media, "source_media_key": own}),
    )
    assert isinstance(made, cap.ClipWithAiParts)
    content = world["service"]._content  # noqa: SLF001
    world = {**world, "content": content, "repo": content.repository, "made": made}
    _video(files / "long.mp4", (40, 90, 160), seconds=6)
    for part in made.part_ids:
        business.put(mixed._key(business.tenant, part), files / "long.mp4")
        mixed._part_made(world, part)
    clip = made.clip_id
    record = content.repository.get_draft(tenant_id=business.tenant, draft_id=clip)
    asked = content.repository.get_brief(tenant_id=business.tenant, brief_id=record.brief_id)
    fresh, _ = content._clip_children_ready(business.tenant, record, asked)  # noqa: SLF001
    key = f"t/{business.tenant}/generated/{clip}/r1/local.mp4"
    business.put(key, files / "long.mp4")
    mixed._finish(world, fresh.id, mixed._video(key, "qualify", {"local": {}}))
    (variant,) = content.repository.variants_for(tenant_id=business.tenant, draft_id=clip)
    content.approve(
        tenant_id=business.tenant, draft_id=clip, variant_id=variant.id, user_id=business.user
    )
    assert not content.edit_variant(
        tenant_id=business.tenant,
        variant_id=variant.id,
        copy=CopyPayload.model_validate({**variant.copy, "caption": "Otro texto"}),
        user_id=business.user,
    )
    # A text change alone leaves the approval's mark on the video, and the editor closed.
    # What a version assembled again shows (as after «Rehacer esta parte») has none.
    with tenant_session(business.tenant) as session:
        session.execute(
            text(
                "UPDATE image_assets SET params = params - 'draft' "
                "WHERE draft_id = :d AND media_type = 'video'"
            ),
            {"d": clip},
        )
    return clip, content.creations


#: The notice whole on the screen: inside it, its words uncut, nothing over them.
_NOTICE_WHOLE = """el => {
  const r = el.getBoundingClientRect();
  if (r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight) return 'outside';
  for (const part of [el, ...el.querySelectorAll('*')])
    if (part.scrollWidth > part.clientWidth + 1 && getComputedStyle(part).overflow === 'hidden')
      return 'cut';
  const words = el.querySelector('[data-title]') || el;
  const w = words.getBoundingClientRect();
  for (const x of [w.left + 2, w.left + w.width / 2, w.right - 2])
    for (const y of [w.top + 2, w.bottom - 2])
      if (!el.contains(document.elementFromPoint(x, y))) return 'covered';
  return '';
}"""


@pytest.mark.skipif(
    os.environ.get("QUALIFY_CLIP_AI_PARTS") != "on", reason="the app needs QUALIFY_CLIP_AI_PARTS=on"
)
def test_taking_a_part_out_says_the_seconds_that_came_back(
    signed_up_page: Any,
    app_server: str,
    business: _Business,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """m-25460119, at a phone's width."""
    screen = _Screen(signed_up_page, app_server, 375)
    business.voice()
    clip, ledger = _waiting_clip_with_a_queued_final(business, tmp_path, monkeypatch)
    before = ledger.balance(tenant_id=business.tenant, brand_id=business.brand).videos_left
    screen.opened(clip)
    screen.take_out("block-3", 2)
    screen.save.click()
    notice = screen.page.locator("[data-sonner-toast]").filter(has_text="Te devolvimos")
    expect(notice).to_be_visible(timeout=30_000)
    screen.page.wait_for_timeout(600)  # it slides in
    after = ledger.balance(tenant_id=business.tenant, brand_id=business.brand).videos_left
    assert after - before == 5
    expect(notice).to_contain_text(f"Te devolvimos {after - before} segundos de lo que quitaste.")
    shots = os.environ.get("QUALIFY_E2E_SHOTS", "")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
        screen.page.screenshot(path=str(Path(shots) / "375-aviso-segundos.png"))
    assert notice.evaluate(_NOTICE_WHOLE) == ""


# -- the logo and the preview (m-25454613, m-25454614) -----------------------------------------


def _a_logo(business: _Business, folder: Path) -> str:
    from PIL import Image
    from qualify_api.creative.brand_kit_store import (
        BrandAsset,
        BrandKitStore,
        brand_asset_prefix,
    )

    picture = folder / "logo.png"
    Image.new("RGBA", (600, 300), (250, 200, 40, 255)).save(picture)
    key = f"{brand_asset_prefix(business.tenant, business.brand)}logo.png"
    business.put(key, picture)
    asset = BrandAsset(
        kind="logo",
        slot="main",
        object_key=key,
        filename="logo.png",
        content_type="image/png",
        label="",
    )
    BrandKitStore().replace_assets(
        tenant_id=business.tenant, brand_id=business.brand, assets=[asset]
    )
    return key


def _drag(page: Any, handle: Any, dx: float, dy: float) -> None:
    """With the finger still down half way, the page has not moved."""
    handle.evaluate("el => el.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    # a closing panel still covers the preview for a moment after it is hidden
    page.wait_for_function(
        """el => { const b = el.getBoundingClientRect();
           const x = b.x + b.width / 2, y = b.y + b.height / 2;
           return el.contains(document.elementFromPoint(x, y)); }""",
        arg=handle.element_handle(),
        timeout=10_000,
    )
    scrolled = "() => [scrollY, document.querySelector('main.q-panel')?.scrollTop ?? 0]"
    before = page.evaluate(scrolled)
    box = handle.bounding_box()
    assert box
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=8)
    assert page.evaluate(scrolled) == before
    assert handle.evaluate("el => getComputedStyle(el).touchAction") == "none"
    page.mouse.up()


def _stored(business: _Business, clip: uuid.UUID) -> Any:
    from qualify_api.creative.service import PostgresContentRepository

    repo = PostgresContentRepository()
    draft = repo.get_draft(tenant_id=business.tenant, draft_id=clip)
    brief = repo.get_brief(tenant_id=business.tenant, brief_id=draft.brief_id)
    return brief.media


def _add(page: Any, what: str) -> None:
    page.get_by_role("button", name="Agregar", exact=True).click()
    page.get_by_role("menuitem", name=what, exact=True).click()


def _our_logo(page: Any) -> Any:
    ours = page.get_by_role("radiogroup", name="¿Cuál logo usas?")
    return ours.get_by_role("radio", name="Tu logo", exact=True)


def test_the_logo_and_a_text_are_dragged_and_saved_where_they_were_left(
    signed_up_page: Any, app_server: str, business: _Business, tmp_path: Path
) -> None:
    screen = _Screen(signed_up_page, app_server, 375)
    page = screen.page
    business.voice()
    key = _a_logo(business, tmp_path)
    clip = business.clip(dressed=False)
    screen.opened(clip)

    _add(page, "Texto")
    page.locator("#clip-text-field").fill("2x1 hoy")
    page.get_by_role("button", name="Listo", exact=True).click()
    _add(page, "Logo")
    panel = page.locator('[data-tl-panel="logo"]')
    expect(panel).to_be_focused()
    _our_logo(page).click()
    expect(screen.status).to_have_text("Pusiste tu logo.")
    logo = page.locator('[data-vt-handle="logo"]')
    expect(logo).to_have_attribute("data-on", "", timeout=20_000)
    expect(screen.remove).to_have_count(0)  # «Quitar logo» is the only one
    screen.done_seen()
    screen.look("c-01-logo-puesto")
    # «Listo» brings the preview to him, with the logo ready to be moved
    panel.get_by_role("button", name="Listo", exact=True).click()
    expect(logo).to_be_in_viewport(ratio=1)
    expect(logo).to_be_focused()

    at = page.locator("[data-vt-logo]")
    before = at.get_attribute("data-y")
    _drag(page, logo, 30, 60)
    expect(at).not_to_have_attribute("data-y", before or "", timeout=15_000)
    across = at.get_attribute("data-x")
    logo.focus()
    screen.press(logo, "ArrowRight", 3)
    expect(at).not_to_have_attribute("data-x", across or "", timeout=15_000)

    text = page.locator('[data-vt-handle="text-1"]')
    words = page.locator("[data-seq-text]").first
    before = words.get_attribute("data-y")
    _drag(page, text, 0, -50)
    expect(words).not_to_have_attribute("data-y", before or "", timeout=15_000)
    expect(text).to_have_attribute("data-picked", "")
    screen.look("c-02-texto-movido")

    screen.save.click()
    screen.says("Estamos armando tu video.")
    expect(page.locator("[data-sonner-toast]").filter(has_text="Te devolvimos")).to_have_count(0)
    media = _stored(business, clip)
    assert media.brand_logo_key == key
    assert media.clip_logo.y > 0.15 and media.clip_logo.x > 0.06
    assert media.text_layers[0].position is not None
    screen.clean("true collapsible collapsible")


def test_a_logo_is_uploaded_without_losing_the_changes_and_can_be_given_back(
    signed_up_page: Any, app_server: str, business: _Business, tmp_path: Path
) -> None:
    screen = _Screen(signed_up_page, app_server, 375)
    page = screen.page
    screen.opened(business.clip(dressed=False))
    screen.take_out("block-2", 2)
    _add(page, "Logo")
    upload = page.get_by_role("link", name="Subir logo")
    expect(upload).to_be_visible()
    screen.look("c-03-sin-logo")

    upload.click()
    expect(page).to_have_url(re.compile(r"/brand/kit"), timeout=20_000)
    expect(screen.question).to_have_count(0)
    _a_logo(business, tmp_path)
    page.get_by_role("link", name=re.compile("Volver a tu publicación")).first.click()
    expect(page).to_have_url(re.compile("editar=video"), timeout=20_000)
    expect(screen.blocks).to_have_count(2, timeout=30_000)
    if not page.locator('[data-tl-panel="logo"]').count():
        _add(page, "Logo")
    _our_logo(page).click(timeout=30_000)
    logo = page.locator('[data-vt-handle="logo"]')
    expect(logo).to_have_attribute("data-on", "", timeout=20_000)

    page.get_by_role("button", name="Quitar logo", exact=True).click()
    expect(screen.status).to_have_text("Quitaste tu logo.")
    expect(logo).to_have_count(0)
    expect(page.get_by_role("button", name="Agregar", exact=True)).to_be_focused()
    screen.look("c-04-logo-quitado")
    page.get_by_role("button", name="Deshacer", exact=True).click()
    expect(screen.status).to_have_text("Devolvimos tu logo.")
    expect(logo).to_have_attribute("data-on", "", timeout=20_000)
    screen.clean("true collapsible collapsible")
