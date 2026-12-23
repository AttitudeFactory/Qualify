"""«Fotos y videos de tu negocio» (CM-2, m-24955919): the texts and states of the
section, from the plain records the service returns. Pure — no Reflex, no database.

Pins (`docs/epica-galeria-medios-negocio.md` §5 CM-2):
1. The copy is the epic's, verbatim; the service's refusals are its own sentences.
2. A video being prepared (or that failed) is a tile of its own, read from the job, and
   can be neither chosen (CM-5) nor cut (CM-4); a failed one offers «Quitar».
3. Leaving mid-upload leaves nothing behind; leaving while «Preparando…» keeps the tile
   (it comes from the job), and the video replaces it once the job is done.
4. Every medium shows its thumbnail, a video its length («0:42») and a spoken label.
5. m-24976806: a video being cut leaves the grid for its card, and a placeholder per
   part sits where the parts will land; the card says the job's stage, then «Listo…»
   with the parts or the founder's failure sentence; «Intentar de nuevo» asks for the
   same timeline again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from qualify_api.catalog.business_media import (
    GALLERY_FULL_TEXT,
    PHOTO_TOO_HEAVY_TEXT,
    STYLE_MEDIA_TITLE,
    VIDEO_TOO_HEAVY_TEXT,
    VIDEOS_WAITING_TEXT,
)

from .catalog_gallery_vm import (
    ADD_LABEL,
    CUT_FAILED_NOTICE,
    CUT_LEAVE_OK,
    DROP_HINT,
    FAILED_TEXT,
    GALLERY_DESCRIPTION,
    GALLERY_EMPTY,
    GALLERY_TITLE,
    PREPARING_TEXT,
    REMOVE_DESCRIPTION,
    TRIMMED_TEXT,
    UPLOAD_CUT_TEXT,
    OutcomeRow,
    add_tags,
    build_cut_cards,
    build_gallery_items,
    count_videos,
    counter,
    cut_steps,
    cut_title,
    duration_label,
    duration_spoken,
    facts_text,
    outcome_messages,
    rejection_text,
    remove_title,
    retry_spans,
    style_group_title,
    trimmed_job_ids,
    upload_text,
    videos_waiting,
)

_T0 = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)


@dataclass(frozen=True)
class _Media:
    id: UUID
    media_type: str
    object_key: str
    poster_key: str | None = None
    duration_ms: int | None = None
    created_at: datetime = _T0
    title: str = ""
    description: str = ""
    tags: tuple[str, ...] = ()
    bytes: int | None = None


@dataclass(frozen=True)
class _Job:
    id: UUID
    kind: str = "ingest"
    status: str = "queued"
    source_media_id: UUID | None = None
    media_id: UUID | None = None
    trimmed: bool = False
    created_at: datetime = _T0
    part_ids: tuple[UUID, ...] = ()
    segments: tuple[tuple[int, int], ...] = ()


def _url(key: str, kind: str) -> str:
    return f"/r2media/{kind}:{key}"


_PHOTO = _Media(UUID(int=1), "image", "gallery/x/1/photo.jpg")
_VIDEO = _Media(UUID(int=2), "video", "gallery/x/2/video.mp4", "gallery/x/2/poster.jpg", 42_000)


def test_the_copy_is_the_epics() -> None:
    assert GALLERY_TITLE == "Fotos y videos de tu negocio"
    assert GALLERY_DESCRIPTION == (
        "Muestra tu local, tu equipo y cómo trabajas. Úsalas en tus publicaciones."
    )
    assert ADD_LABEL == "Agregar fotos o videos"
    assert UPLOAD_CUT_TEXT == "Se cortó la subida. Revisa tu conexión y vuelve a intentarlo."
    assert PREPARING_TEXT == (
        "Preparando tu video… Puedes salir; aparecerá aquí cuando esté listo."
    )
    assert FAILED_TEXT == "No pudimos preparar este video. Súbelo otra vez."
    assert VIDEO_TOO_HEAVY_TEXT == "Ese video es muy pesado. Prueba con uno más corto."
    assert VIDEOS_WAITING_TEXT == (
        "Ya estamos preparando 3 videos. Cuando termine uno, podrás subir el siguiente."
    )
    assert TRIMMED_TEXT == (
        "Tu video dura más de un minuto y guardamos solo el primero. Si quieres otra "
        "parte, recórtala en tu teléfono antes de subirla."
    )
    assert GALLERY_EMPTY == (
        "Todavía no tienes fotos ni videos de tu negocio. Sube algunas de tu local, tu "
        "equipo o tu trabajo."
    )
    assert remove_title("video") + " " + REMOVE_DESCRIPTION == (
        "¿Quitar este video de tu Galería? Las publicaciones que ya hiciste no cambian."
    )
    assert remove_title("image") == "¿Quitar esta foto de tu Galería?"


def test_the_upload_says_its_real_percentage() -> None:
    assert upload_text(45, videos=1, photos=0) == (
        "Subiendo tu video (45 %). Deja esta pantalla abierta hasta que termine."
    )
    assert upload_text(7, videos=0, photos=1).startswith("Subiendo tu foto (7 %).")
    assert upload_text(10, videos=0, photos=3).startswith("Subiendo tus fotos (10 %).")
    assert upload_text(10, videos=2, photos=0).startswith("Subiendo tus videos (10 %).")
    assert upload_text(150, videos=1, photos=2).startswith("Subiendo tus fotos y videos (100 %).")


def test_media_show_their_thumbnail_length_and_a_spoken_label() -> None:
    photo, video = build_gallery_items([_PHOTO, _VIDEO], [], _url)
    assert photo.state == "ready" and photo.media_type == "image"
    assert photo.thumb_url == "/r2media/image:gallery/x/1/photo.jpg"
    assert photo.video_url == "" and photo.duration == ""
    assert photo.label == "Foto de tu negocio"
    assert video.thumb_url == "/r2media/image:gallery/x/2/poster.jpg"
    assert video.video_url == "/r2media/video:gallery/x/2/video.mp4"
    assert video.duration == "0:42" and video.label == "Video de 42 segundos"
    assert all(i.can_remove and i.selectable for i in (photo, video))
    assert video.cuttable and not photo.cuttable


def test_a_preparing_or_failed_video_can_neither_be_chosen_nor_cut() -> None:
    preparing = _Job(UUID(int=10), status="running")
    failed = _Job(UUID(int=11), status="failed")
    items = build_gallery_items([_PHOTO], [preparing, failed], _url)
    first, second, last = items
    # what is pending sits first, right under the button
    assert (first.state, first.note, first.note_tone) == ("preparing", PREPARING_TEXT, "info")
    assert (second.state, second.note, second.note_tone) == ("failed", FAILED_TEXT, "error")
    for tile in (first, second):
        assert not tile.selectable and not tile.cuttable
        assert tile.media_type == "video" and tile.thumb_url == ""
    assert not first.can_remove  # nothing to take away while media-worker works
    assert second.can_remove and second.job_id == str(failed.id)  # «Quitar» on a failure
    assert last.media_id == str(_PHOTO.id)


def test_a_video_being_cut_leaves_the_grid_for_placeholders_of_its_parts() -> None:
    cut = _Job(
        UUID(int=12),
        kind="cut",
        status="running",
        source_media_id=_VIDEO.id,
        segments=((0, 8_000), (14_000, 20_000)),
    )
    first, second, photo = build_gallery_items([_VIDEO, _PHOTO], [cut], _url)
    # where the parts will land (the top), each with its length; the video itself is
    # the card's now (it can be neither removed, chosen nor cut meanwhile)
    assert (first.state, first.note, first.duration) == (
        "part_pending",
        "Parte 1 de 2: en camino…",
        "0:08",
    )
    assert (second.note, second.duration) == ("Parte 2 de 2: en camino…", "0:06")
    for tile in (first, second):
        assert not (tile.can_remove or tile.selectable or tile.cuttable)
        assert tile.job_id == str(cut.id) and tile.media_id == ""
    assert photo.media_id == str(_PHOTO.id)
    # saving: the parts are real tiles already (the original is tombstoned) — no
    # placeholders; failed: the video is back as it was
    saving = _Job(cut.id, kind="cut", status="parts_saved", source_media_id=_VIDEO.id)
    assert build_gallery_items([_PHOTO], [saving], _url)[0].media_id == str(_PHOTO.id)
    assert [i.state for i in build_gallery_items([_VIDEO], [], _url)] == ["ready"]


def _cut(status: str, **kw: object) -> _Job:
    return _Job(
        UUID(int=30),
        kind="cut",
        status=status,
        source_media_id=_VIDEO.id,
        segments=((0, 8_000), (14_000, 20_000)),
        **kw,  # type: ignore[arg-type]
    )


def test_a_cuts_card_says_its_stage_then_how_it_ended() -> None:
    (queued,) = build_cut_cards([_cut("queued")], [_VIDEO], _url)
    assert (queued.phase, queued.title, queued.detail) == (
        "active",
        "Cortando tu video en 2 partes…",
        CUT_LEAVE_OK,
    )
    assert queued.stage_text == "Paso 1 de 3: Esperando su turno…"
    assert queued.thumb_url == "/r2media/image:gallery/x/2/poster.jpg"
    assert [s["status"] for s in queued.steps] == ["running", "pending", "pending"]
    (running,) = build_cut_cards([_cut("running")], [_VIDEO], _url)
    assert running.stage_text == "Paso 2 de 3: Cortando las partes…"
    assert [s["status"] for s in running.steps] == ["done", "running", "pending"]
    # saving: the original is gone, the first part's poster stands in
    part_a = _Media(
        UUID(int=41), "video", "gallery/x/41/video.mp4", "gallery/x/41/poster.jpg", 8_000
    )
    part_b = _Media(
        UUID(int=42), "video", "gallery/x/42/video.mp4", "gallery/x/42/poster.jpg", 6_000
    )
    ids = (part_a.id, part_b.id)
    (saving,) = build_cut_cards([_cut("parts_saved", part_ids=ids)], [part_a, part_b], _url)
    assert saving.stage_text == "Paso 3 de 3: Guardando tus partes…"
    assert [s["title"] for s in saving.steps][2] == "Paso 3 de 3: Guardando tus partes…"
    assert saving.thumb_url.endswith("gallery/x/41/poster.jpg")
    (done,) = build_cut_cards([_cut("done", part_ids=ids)], [part_a, part_b], _url)
    assert (done.phase, done.title, done.steps) == (
        "done",
        "Listo: tu video quedó en 2 partes.",
        [],
    )
    assert [u.rsplit(":", 1)[1] for u in done.part_thumbs] == [
        "gallery/x/41/poster.jpg",
        "gallery/x/42/poster.jpg",
    ]
    (failed,) = build_cut_cards([_cut("failed")], [_VIDEO], _url)
    assert (failed.phase, failed.title) == ("failed", CUT_FAILED_NOTICE)
    assert CUT_FAILED_NOTICE == "No pudimos cortar este video. Tu video original sigue igual."


def test_a_trim_reads_in_the_singular() -> None:
    (trim,) = build_cut_cards(
        [
            _Job(
                UUID(int=60),
                kind="cut",
                status="running",
                source_media_id=_VIDEO.id,
                segments=((0, 3_000),),
            )
        ],
        [_VIDEO],
        _url,
    )
    assert trim.title == "Recortando tu video…"
    assert trim.stage_text == "Paso 2 de 3: Recortando tu video…"
    assert trim.steps[2]["title"] == "Paso 3 de 3: Guardando tu video…"


def test_cut_copy_and_stages() -> None:
    assert cut_title(1) == "Recortando tu video…"
    assert cut_title(3) == "Cortando tu video en 3 partes…"
    assert [s["status"] for s in cut_steps("parts_saved")] == ["done", "done", "running"]
    assert [s["status"] for s in cut_steps("done")] == ["done", "done", "done"]
    assert DROP_HINT == "Suelta aquí tus fotos y videos"


def test_newest_cut_first() -> None:
    old = _cut("done")
    new = _Job(
        UUID(int=31),
        kind="cut",
        status="running",
        source_media_id=_VIDEO.id,
        created_at=datetime(2026, 11, 6, 13, 0, tzinfo=UTC),
        segments=((0, 9_000),),
    )
    assert [c.job_id for c in build_cut_cards([old, new], [_VIDEO], _url)] == [
        str(new.id),
        str(old.id),
    ]


def test_retry_rebuilds_the_whole_timeline() -> None:
    assert retry_spans(((0, 8_000), (14_000, 20_000)), 20_000) == [
        (0, 8_000, True),
        (8_000, 14_000, False),
        (14_000, 20_000, True),
    ]
    assert retry_spans(((2_000, 9_000),), 12_000) == [
        (0, 2_000, False),
        (2_000, 9_000, True),
        (9_000, 12_000, False),
    ]
    assert retry_spans(((0, 9_000),), None) == [(0, 9_000, True)]


def test_leaving_mid_upload_leaves_nothing_and_preparing_survives_a_reload() -> None:
    # «Subiendo…» cut short: the service kept no job and no medium, so a fresh read after
    # coming back shows the Galería as it was — the owner simply uploads it again.
    before = build_gallery_items([_PHOTO], [], _url)
    after_leaving = build_gallery_items([_PHOTO], [], _url)
    assert after_leaving == before
    # «Preparando…»: the tile comes from the job, so a reload (or a deploy) shows it again
    job = _Job(UUID(int=20), status="queued")
    reloaded = build_gallery_items([_PHOTO], [job], _url)
    assert reloaded[0].state == "preparing" and reloaded[0].key == f"job-{job.id}"
    # …and once media-worker is done the video replaces the tile
    done = _Job(UUID(int=20), status="done", media_id=_VIDEO.id)
    finished = build_gallery_items([_PHOTO, _VIDEO], [done], _url)
    assert [i.state for i in finished] == ["ready", "ready"]
    assert finished[1].media_id == str(_VIDEO.id)


def test_videos_waiting_counts_only_active_uploads() -> None:
    jobs = [
        _Job(UUID(int=1), status="queued"),
        _Job(UUID(int=2), status="running"),
        _Job(UUID(int=3), status="failed"),
        _Job(UUID(int=4), status="done", media_id=UUID(int=9)),
        _Job(UUID(int=5), kind="cut", status="running", source_media_id=UUID(int=9)),
    ]
    assert videos_waiting(jobs) == 2


def test_the_over_a_minute_notice_follows_finished_trimmed_uploads() -> None:
    jobs = [
        _Job(UUID(int=1), status="done", media_id=UUID(int=9), trimmed=True),
        _Job(UUID(int=2), status="done", media_id=UUID(int=8), trimmed=False),
        _Job(UUID(int=3), status="running", trimmed=True),
    ]
    assert trimmed_job_ids(jobs) == [str(UUID(int=1))]


def test_durations_read_and_sound_like_minutes_and_seconds() -> None:
    assert duration_label(42_000) == "0:42"
    assert duration_label(60_000) == "1:00"
    assert duration_label(None) == ""
    assert duration_spoken(1_000) == "1 segundo"
    assert duration_spoken(60_000) == "1 minuto"
    assert duration_spoken(65_400) == "1 minuto y 5 segundos"


def test_videos_are_counted_by_name_like_the_service_stages_them() -> None:
    picked = [{"name": "IMG_1.MOV"}, {"name": "clip.mp4"}, {"name": "foto.heic"}, {"path": "a.m4v"}]
    assert count_videos(picked) == 3


def test_refused_picks_say_why_in_the_owners_words() -> None:
    too_big_video = {"file": {"path": "IMG_9.MOV"}, "errors": [{"code": "file-too-large"}]}
    too_big_photo = {"file": {"path": "foto.jpg"}, "errors": [{"code": "file-too-large"}]}
    wrong = {"file": {"path": "menu.pdf"}, "errors": [{"code": "file-invalid-type"}]}
    assert rejection_text([too_big_video]) == VIDEO_TOO_HEAVY_TEXT
    assert rejection_text([too_big_photo]) == PHOTO_TOO_HEAVY_TEXT
    assert "no es una foto ni un video" in rejection_text([wrong])
    assert rejection_text([]) == ""


def test_upload_outcomes_name_each_file_only_when_there_are_several() -> None:
    one = [OutcomeRow("IMG_1.MOV", error_text=VIDEO_TOO_HEAVY_TEXT, is_video=True)]
    assert outcome_messages(one) == (VIDEO_TOO_HEAVY_TEXT, "")
    many = [
        OutcomeRow("a.jpg"),
        OutcomeRow("b.mov", error_text=GALLERY_FULL_TEXT, is_video=True),
        OutcomeRow("c.mov", error_text=GALLERY_FULL_TEXT, is_video=True),
    ]
    error, info = outcome_messages(many)
    assert error == f"b.mov: {GALLERY_FULL_TEXT} · c.mov: {GALLERY_FULL_TEXT}"
    assert info == "Listo: tu foto ya está en tu Galería."
    dup = [OutcomeRow("a.jpg", duplicate=True)]
    assert outcome_messages(dup) == ("", "Esa foto ya estaba en tu Galería.")
    assert outcome_messages([OutcomeRow("v.mp4", duplicate=True, is_video=True)])[1] == (
        "Ese video ya estaba en tu Galería."
    )


def test_no_english_and_no_codes_in_what_the_owner_reads() -> None:
    texts = [
        GALLERY_TITLE,
        GALLERY_DESCRIPTION,
        ADD_LABEL,
        UPLOAD_CUT_TEXT,
        PREPARING_TEXT,
        FAILED_TEXT,
        TRIMMED_TEXT,
        GALLERY_EMPTY,
        REMOVE_DESCRIPTION,
        upload_text(45, videos=1, photos=0),
    ]
    banned = re.compile(r"\b(upload|post|error|click|clic|arrastra|MB|HTTP)\b", re.IGNORECASE)
    for text in texts:
        assert banned.search(text) is None, text


def test_a_single_failure_is_not_prefixed_with_the_phones_file_name() -> None:
    rows = [OutcomeRow("a.jpg"), OutcomeRow("IMG_4021.MOV", error_text=VIDEO_TOO_HEAVY_TEXT)]
    assert outcome_messages(rows)[0] == VIDEO_TOO_HEAVY_TEXT


def test_saved_photos_are_confirmed_and_repeats_say_which() -> None:
    three = [OutcomeRow("a.jpg"), OutcomeRow("b.jpg"), OutcomeRow("c.jpg")]
    assert outcome_messages(three)[1] == "Listo: subimos 3 fotos a tu Galería."
    one_repeat = [OutcomeRow("a.jpg"), OutcomeRow("b.jpg", duplicate=True)]
    assert outcome_messages(one_repeat)[1] == (
        "Listo: tu foto ya está en tu Galería. "
        "Una de las fotos ya estaba en tu Galería; subimos las demás."
    )
    video_repeat = [
        OutcomeRow("v.mp4", duplicate=True, is_video=True),
        OutcomeRow("w.mp4", is_video=True),
    ]
    assert outcome_messages(video_repeat)[1] == (
        "Uno de los videos ya estaba en tu Galería; subimos los demás."
    )
    two_repeats = [OutcomeRow("a.jpg", duplicate=True), OutcomeRow("v.mp4", duplicate=True)]
    assert (
        outcome_messages(two_repeats)[1] == "2 ya estaban en tu Galería; no los subimos de nuevo."
    )


def test_quitar_names_what_it_removes_for_screen_readers() -> None:
    photo, video = build_gallery_items([_PHOTO, _VIDEO], [], _url)
    assert photo.remove_label == "la foto de tu negocio"
    assert video.remove_label == "el video de 42 segundos"


def test_the_galeria_reads_newest_first_and_a_cuts_parts_keep_their_order() -> None:
    from datetime import timedelta

    old = _Media(UUID(int=31), "image", "gallery/x/31/photo.jpg", created_at=_T0)
    new = _Media(
        UUID(int=32), "image", "gallery/x/32/photo.jpg", created_at=_T0 + timedelta(hours=1)
    )
    part1 = _Media(UUID(int=33), "video", "k", "p", 5_000, created_at=_T0 + timedelta(hours=2))
    part2 = _Media(UUID(int=34), "video", "k", "p", 5_000, created_at=_T0 + timedelta(hours=2))
    # the service returns them in position order (oldest first; parts in cut order)
    items = build_gallery_items([old, new, part1, part2], [], _url)
    assert [i.media_id for i in items] == [str(part1.id), str(part2.id), str(new.id), str(old.id)]


def test_only_six_tiles_show_until_ver_todas() -> None:
    from .catalog_gallery_vm import VISIBLE_TILES, more_label, visible_items

    items = build_gallery_items([_PHOTO] * 9, [], _url)
    assert VISIBLE_TILES == 6
    assert len(visible_items(items, expanded=False)) == 6
    assert len(visible_items(items, expanded=True)) == 9
    assert more_label(9, expanded=False) == "Ver todas (9)"
    assert more_label(9, expanded=True) == "Ver menos"
    assert more_label(6, expanded=False) == ""


def test_the_services_per_file_three_waiting_refusal_adds_what_can_go_up() -> None:
    from .catalog_gallery_vm import VIDEOS_WAITING_NOTICE

    rows = [OutcomeRow("v.mov", error_text=VIDEOS_WAITING_TEXT, is_video=True)]
    assert outcome_messages(rows)[0] == VIDEOS_WAITING_NOTICE


def test_cortar_video_shows_on_every_ready_video_and_says_why_when_it_cannot() -> None:
    """m-24976897: a trim is a cut — a video that can keep one minimum part (3 s) and
    leave at least half a second out can be cut; a shorter one shows the button
    disabled with the reason. Boundaries just under, at and over 3 s, 3.5 s and 6 s
    (the old «two parts» rule)."""
    from .catalog_gallery_vm import NO_LENGTH_TO_CUT_TEXT, TOO_SHORT_TO_CUT_TEXT, can_cut

    for ms, ok in (
        (2_999, False),
        (3_000, False),
        (3_001, False),
        (3_499, False),
        (3_500, True),
        (3_900, True),
        (5_999, True),
        (6_000, True),
        (6_001, True),
    ):
        video = _Media(UUID(int=50), "video", "gallery/x/50/video.mp4", "p.jpg", ms)
        (tile,) = build_gallery_items([video], [], _url)
        assert can_cut(ms) is ok, ms
        assert (tile.cut_shown, tile.cuttable) == (True, ok), ms
        assert tile.cut_reason == ("" if ok else TOO_SHORT_TO_CUT_TEXT), ms
        # what the tile reads agrees: «0:03» never cuttable, «0:04» always
        assert (tile.duration == "0:03") is (not ok) or ms < 3_000 or ms >= 4_500, ms
    assert TOO_SHORT_TO_CUT_TEXT == (
        "Este video es muy corto para cortarlo: debe durar más de 3 segundos. "
        "Puedes usarlo así en tus publicaciones."
    )
    # a video without a known length cannot be cut, and says why; a photo has no button
    unknown = _Media(UUID(int=51), "video", "gallery/x/51/video.mp4", "p.jpg", None)
    (tile,) = build_gallery_items([unknown], [], _url)
    assert not tile.cuttable and tile.cut_reason == NO_LENGTH_TO_CUT_TEXT
    (photo,) = build_gallery_items([_PHOTO], [], _url)
    assert not photo.cut_shown and photo.cut_reason == ""


# -- the detail sheet (m-25264112) -------------------------------------------------------------


def test_a_tile_carries_what_the_owner_wrote_and_the_files_facts() -> None:
    """The sheet reads the tile: the service's shown name, the description, the tags, and
    «Foto · 2,4 MB · subida el …» dated in the business's own zone."""
    late = datetime(2026, 12, 21, 2, 30, tzinfo=UTC)  # still the 20th in Bogotá
    photo = _Media(
        UUID(int=3),
        "image",
        "gallery/x/3/fachada.jpg",
        created_at=late,
        title="Fachada",
        description="El local de noche",
        tags=("local", "noche"),
        bytes=2_500_000,
    )
    (tile,) = build_gallery_items([photo], [], _url, ZoneInfo("America/Bogota"))
    assert (tile.title, tile.description, tile.tags) == (
        "Fachada",
        "El local de noche",
        ["local", "noche"],
    )
    assert tile.facts == "Foto · 2,4 MB · subida el 20 de diciembre de 2026"
    (utc_tile,) = build_gallery_items([photo], [], _url)
    assert utc_tile.facts.endswith("subida el 21 de diciembre de 2026")


def test_the_facts_name_a_video_and_skip_an_unknown_size() -> None:
    assert facts_text(True, None, _T0, UTC) == "Video · subido el 6 de noviembre de 2026"
    assert facts_text(False, 300_000, _T0, UTC).startswith("Foto · 293 KB · ")


def test_adding_tags_cleans_them_the_services_way() -> None:
    assert add_tags(["local"], "#Cocina, equipo ,LOCAL") == (["local", "cocina", "equipo"], "")
    assert add_tags([], "  ") == ([], "")


def test_a_tag_over_a_limit_keeps_the_list_and_says_why() -> None:
    tags = [f"t{n}" for n in range(20)]
    assert add_tags(tags, "otra") == (
        tags,
        "Puedes poner hasta 20 etiquetas. Quita alguna e inténtalo otra vez.",
    )
    long_tag = "a" * 41
    assert add_tags(["local"], long_tag)[0] == ["local"]
    assert add_tags(["local"], long_tag)[1].startswith("Cada etiqueta puede tener hasta 40")


def test_counters_count_letters_and_tags() -> None:
    assert counter("Fachada", 120) == "7/120"
    assert counter(["a", "b"], 20) == "2/20"


def test_the_style_images_are_split_from_the_photos(monkeypatch: pytest.MonkeyPatch) -> None:
    """m-25389266: 3 photos and 6 style images; only photos; only style images."""
    from . import catalog_gallery_provider as provider

    photos = [_Media(UUID(int=n), "image", f"gallery/x/{n}/photo.jpg") for n in range(1, 4)]
    styles = [
        _Media(UUID(int=n), "image", f"gallery/x/{n}/photo.jpg", title=STYLE_MEDIA_TITLE)
        for n in range(4, 10)
    ]
    media: list[_Media] = []
    service = SimpleNamespace(
        list_business_media=lambda **_: tuple(media),
        list_gallery_jobs=lambda **_: (),
        list_cut_jobs=lambda **_: (),
    )
    monkeypatch.setattr(provider, "_service", lambda: service)
    monkeypatch.setattr(provider, "tenant_timezone", lambda _: "UTC")
    monkeypatch.setattr(provider, "issue_view_path", lambda _t, key, _k: f"/r2media/{key}")

    for given, shown, apart in ((photos + styles, 3, 6), (photos, 3, 0), (styles, 0, 6)):
        media[:] = given
        snapshot = provider.load_gallery(UUID(int=1), UUID(int=2))
        assert (len(snapshot.items), len(snapshot.style_items)) == (shown, apart)
    assert snapshot.style_items[1].label == "Imagen 2 de 6 del estilo de tu marca"
    assert style_group_title(6) == "Imágenes del estilo de tu marca (6)"
    assert style_group_title(1) == "Imagen del estilo de tu marca"


def test_the_style_group_only_shows_and_leads_to_tu_marca() -> None:
    """m-25389266: no remove, edit or choose in the group."""
    from .catalog_gallery_page import style_images_group

    def triggers(component: Any) -> set[str]:
        return set(component.event_triggers).union(*(triggers(c) for c in component.children))

    group = style_images_group()
    assert not triggers(group) & {"on_click", "on_key_down", "on_change"}
    drawn = str(group)
    assert "Ir a Tu marca" in drawn and "/brand/kit" in drawn
