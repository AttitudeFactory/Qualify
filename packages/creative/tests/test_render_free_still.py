"""The Python half of `free_still`: one job per drawing, and a price that is really seen."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from typing import Any

import pytest
from PIL import Image, ImageDraw

from qualify_creative.render import free_still
from qualify_creative.render.client import (
    AssetRef,
    JobStatus,
    OutputState,
    RemotionRenderClient,
    RenderJob,
    RenderPending,
    RenderServiceError,
    RenderTimeout,
)
from qualify_creative.render.registry import default_templates_dir

W, H = 1080, 1350


def _png(*rects: tuple[tuple[int, int, int, int], str], back: str = "white") -> bytes:
    image = Image.new("RGB", (W, H), back)
    for box, colour in rects:
        ImageDraw.Draw(image).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=colour)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


#: «$5»: two solid characters
AT = [(200, 200, 240, 260), (250, 200, 290, 260)]
BOXES = [[float(v) for v in box] for box in AT]


def _problems(
    whole: bytes, without: bytes, boxes: Any = None, at: Any = None, ratio: str = "4:5", **more: Any
) -> tuple[str, ...]:
    alone = _png(*((box, "black") for box in at or AT))
    return free_still.price_problems(whole, without, alone, [boxes or BOXES], "$5", ratio, **more)


def _placed(
    at: list[tuple[int, int, int, int]], ink: str = "red", ratio: str = "4:5", **more: Any
) -> tuple[str, ...]:
    """What is said of a price drawn over white in `at`."""
    boxes = [[float(v) for v in b] for b in at]
    return _problems(_png(*((b, ink) for b in at)), _png(), boxes, at, ratio, **more)


def test_a_price_that_is_seen() -> None:
    assert _problems(_png(*((b, "red") for b in AT), back="yellow"), _png(back="yellow")) == ()


def test_covered_cut_or_the_colour_of_the_background() -> None:
    plain = _png(back="yellow")
    assert _problems(plain, plain) == (free_still.HIDDEN,)  # white on white, or all under a photo
    half = _png((AT[0], "red"), ((250, 200, 270, 260), "red"), back="yellow")
    assert _problems(half, plain) == (free_still.HIDDEN,)
    pale = _png(*((b, "#fff8f8") for b in AT))
    assert _problems(pale, _png()) == (free_still.HIDDEN,)
    assert _problems(plain, plain, boxes=[BOXES[0], None]) == (free_still.HIDDEN,)


def test_outside_the_safe_zone() -> None:
    at = [(20, 200, 60, 260), (70, 200, 110, 260)]
    whole = _png(*((b, "red") for b in at))
    boxes = [[float(v) for v in b] for b in at]
    (problem,) = _problems(whole, _png(), boxes, at)
    assert "zona segura" in problem and "de 64 a 1016" in problem
    assert "(se pasa 44 px por la izquierda)" in problem
    gone = [[-90.0, 200.0, -50.0, 260.0], BOXES[1]]
    assert "zona segura" in _problems(_png((AT[1], "red")), _png(), gone, [AT[1]])[0]


def _moved(dx: int = 0, dy: int = 0) -> list[tuple[int, int, int, int]]:
    return [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in AT]


@pytest.mark.parametrize(
    ("dx", "dy", "ok"),
    [
        (-160, 0, True),  # 40 px of margin: under the 64 that are asked for, and good
        (-161, 0, False),
        (750, 0, True),
        (751, 0, False),
        (0, -160, True),
        (0, -161, False),
        (0, 1050, True),
        (0, 1051, False),
    ],
)
def test_forty_pixels_of_margin_are_enough(dx: int, dy: int, ok: bool) -> None:
    found = _placed(_moved(dx, dy))
    assert (found == ()) is ok
    # and what is asked for is still the whole zone
    assert ok or ("de 64 a 1016" in found[0] and "(se pasa 25 px " in found[0])


def test_a_story_keeps_the_zone_of_instagram_above_and_below() -> None:
    assert free_still.LIMIT_ZONE["9:16"][1::2] == free_still.SAFE_ZONE["9:16"][1::2]
    assert _placed(_moved(-160, 70), ratio="9:16") == ()
    assert "por arriba" in _placed(_moved(0, 69), ratio="9:16")[0]
    assert "por la izquierda" in _placed(_moved(-161, 70), ratio="9:16")[0]


def test_a_price_too_small_to_read() -> None:
    def tall(px: int) -> list[tuple[int, int, int, int]]:
        return [(200, 200, 210, 200 + px), (212, 200, 222, 200 + px)]

    assert _placed(tall(free_still.MIN_DIGIT)) == ()
    (problem,) = _placed(tall(free_still.MIN_DIGIT - 1))
    assert "27 px" in problem and "28" in problem


def test_a_price_with_almost_no_contrast() -> None:
    assert _placed(AT, "#909090") == ()  # 3.2 to 1
    assert _placed(AT, "#999999") == (free_still.PALE,)  # 2.8 to 1


def test_a_price_in_a_mirror_or_upside_down() -> None:
    assert _placed(AT, turned=[True]) == (free_still.TURNED,)
    assert _placed(AT, turned=[False]) == ()


@pytest.mark.parametrize(
    ("digit", "crowded"),
    [
        ((291, 200, 330, 260), True),  # «$5» and a «0» after it
        ((160, 200, 199, 260), True),
        ((337, 200, 360, 260), True),  # room for a point, no more
        ((339, 200, 360, 260), False),
        ((291, 262, 330, 322), False),  # another line
        ((230, 205, 270, 255), True),  # over the price
    ],
)
def test_another_figure_against_the_price(digit: Any, crowded: bool) -> None:
    said = (free_still.CROWDED,) if crowded else ()
    assert _placed(AT, digits=[digit]) == said


def test_a_false_price_is_not_repaired_by_a_good_one() -> None:
    other = _moved(0, 400)
    whole, alone = (_png(*((b, ink) for b in AT + other)) for ink in ("red", "black"))
    prices = [BOXES, [[float(v) for v in b] for b in other]]
    found = free_still.price_problems(
        whole, _png(), alone, prices, "$5", "4:5", digits=[(291, 200, 330, 260)]
    )
    assert found == (free_still.CROWDED,)


def test_one_good_place_is_enough() -> None:
    whole, alone = _png(*((b, "red") for b in AT)), _png(*((b, "black") for b in AT))
    prices = [[None, None], BOXES]
    assert free_still.price_problems(whole, _png(), alone, prices, "$5", "4:5") == ()


class FakeClient:
    def __init__(self, views: dict[str, tuple[bytes, dict[str, Any]]], fail: str = "") -> None:
        self.views, self.fail = views, fail
        self.jobs: dict[str, str] = {}
        self.sent: list[dict[str, Any]] = []
        #: what `wait` raises: the job is not done yet
        self.late: Exception | None = None

    def upload_asset(self, data: bytes, *, filename: str, content_type: str) -> AssetRef:
        assert content_type == "image/png"
        return AssetRef("a" * 64, "", content_type, len(data))

    def render(self, *, job_id: str, props: dict[str, Any], outputs: list[str], **_: Any) -> Any:
        self.sent.append(props)
        self.jobs[job_id] = props.get("view", "whole")
        report = self.views[self.jobs[job_id]][1]
        status = JobStatus.FAILED if self.fail else JobStatus.COMPLETED
        status = JobStatus.PENDING if self.late else status
        state = OutputState(
            port=outputs[0],
            kind="still",
            status=status,
            report=report,
            failure_reason=self.fail or None,
        )
        return RenderJob(job_id, "free_still", 1, status, {outputs[0]: state})

    def wait(self, job_id: str, *, timeout_seconds: float, cancel: bool) -> Any:
        assert not cancel and 3 * timeout_seconds <= 180
        assert self.late is not None
        raise self.late

    def download(self, job_id: str, port: str) -> tuple[bytes, str]:
        return self.views[self.jobs[job_id]][0], "image/png"


REQUEST = free_still.FreeStillRequest("<x>", {"logo": _png()}, ["Archivo"], "4:5", price="$5")


def _views(**moved: bool) -> dict[str, tuple[bytes, dict[str, Any]]]:
    pngs = {
        "whole": _png(*((b, "red") for b in AT)),
        "without": _png(),
        "alone": _png(*((b, "black") for b in AT)),
    }
    return {
        view: (png, {"measured": {"moved": moved.get(view, False), "prices": [BOXES]}})
        for view, png in pngs.items()
    }


def test_three_drawings_only_when_there_is_a_price() -> None:
    client = FakeClient(_views())
    drawn = free_still.draw_free_still(client, REQUEST)  # type: ignore[arg-type]
    assert drawn.price_problems == () and drawn.png == client.views["whole"][0]
    assert [p.get("view") for p in client.sent] == [None, "without", "alone"]
    assert all(p["measure"] == "$5" for p in client.sent) and len(client.jobs) == 3

    client = FakeClient(_views())
    free_still.draw_free_still(client, replace(REQUEST, price=None))  # type: ignore[arg-type]
    assert len(client.sent) == 1 and "measure" not in client.sent[0]


def test_a_price_that_cannot_be_measured_is_not_taken_for_good() -> None:
    drawn = free_still.draw_free_still(FakeClient(_views(alone=True)), REQUEST)  # type: ignore[arg-type]
    assert drawn.price_problems == (free_still.NOT_MEASURED,)
    views = _views()
    views["whole"] = (views["whole"][0], {"measured": {"moved": False, "prices": []}})
    drawn = free_still.draw_free_still(FakeClient(views), REQUEST)  # type: ignore[arg-type]
    assert drawn.price_problems == (free_still.NOT_WRITTEN,)


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        ("invalid_parameters", free_still.FreeStillRefused),
        ("timeout", free_still.FreeStillFailed),
        ("internal_error", free_still.FreeStillFailed),
    ],
)
def test_a_failed_job_says_which_kind(code: str, kind: type[Exception]) -> None:
    with pytest.raises(kind) as caught:
        free_still.draw_free_still(FakeClient(_views(), fail=code), REQUEST)  # type: ignore[arg-type]
    assert caught.value.code == code  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "late",
    [
        RenderPending("pending", 503, "in line"),
        RenderServiceError("not_found", 404, "the service started again"),
    ],
)
def test_a_job_that_is_not_done_says_nothing_of_the_design(late: Exception) -> None:
    client = FakeClient(_views())
    client.late = late
    with pytest.raises(RenderPending) as caught:
        free_still.draw_free_still(client, REQUEST)  # type: ignore[arg-type]
    assert caught.value.status == 503


def test_what_the_page_measured_is_what_is_judged() -> None:
    views = _views()
    views["whole"][1]["measured"]["digits"] = [[291, 200, 330, 260]]
    drawn = free_still.draw_free_still(FakeClient(views), REQUEST)  # type: ignore[arg-type]
    assert drawn.price_problems == (free_still.CROWDED,)
    views = _views()
    views["alone"][1]["measured"]["turned"] = [True]
    drawn = free_still.draw_free_still(FakeClient(views), REQUEST)  # type: ignore[arg-type]
    assert drawn.price_problems == (free_still.TURNED,)


def test_the_job_id_follows_what_is_drawn() -> None:
    others = [
        replace(REQUEST, html="<y>"),
        replace(REQUEST, images={"logo": _png(back="red")}),
        replace(REQUEST, fonts=["Lora"]),
        replace(REQUEST, format="9:16"),
        replace(REQUEST, view="alone"),
        replace(REQUEST, attempt=1),
    ]
    assert replace(REQUEST).job_id() == REQUEST.job_id()
    assert len({r.job_id() for r in [REQUEST, *others]}) == 7


def test_the_zones_and_sizes_are_the_ones_of_the_templates() -> None:
    def manifest(name: str) -> dict[str, Any]:
        return json.loads((default_templates_dir() / name / "manifest.json").read_text("utf-8"))

    formats = json.dumps(manifest("layer_still")["layer_catalog"]["formats"]).replace(" ", "")
    for zone in free_still.SAFE_ZONE.values():
        assert ",".join(map(str, zone)) in formats
    outputs = manifest("free_still")["outputs"]
    for name, port in free_still.PORT_FOR_FORMAT.items():
        size = (outputs[port]["width"], outputs[port]["height"])
        assert outputs[port]["format"] == name and size == free_still.SIZE_FOR_FORMAT[name]
    assert free_still.engine_revision() >= 1 and "Archivo" in free_still.bundled_families()


@pytest.mark.parametrize(
    ("cancel", "error", "cancelled"), [(True, RenderTimeout, 1), (False, RenderPending, 0)]
)
def test_a_wait_that_ends_leaves_the_job_alive_only_when_asked(
    monkeypatch: pytest.MonkeyPatch, cancel: bool, error: type[Exception], cancelled: int
) -> None:
    now = [0.0]
    client = RemotionRenderClient(
        "http://render:3200",
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        clock=lambda: now[0],
    )
    stopped: list[str] = []
    waiting = RenderJob("job", "free_still", 1, JobStatus.PENDING, {})
    monkeypatch.setattr(client, "job", lambda job_id: waiting)
    monkeypatch.setattr(client, "cancel", stopped.append)
    with pytest.raises(error):
        client.wait("job", timeout_seconds=5, cancel=cancel)
    assert len(stopped) == cancelled
