"""`brand_still` from Python (m-25042547): the render's copies of the style schema and the font
list stay equal to the canonical ones, the manifest loads with its engine revision, the brand's
assets are uploaded once and rewritten, job ids move with every pixel input, and the report
becomes the render gate's ``PieceReport`` — against an in-memory render service. The style is the
synthetic compiled sample of ``test_brand_style`` (no client data)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from qualify_creative.brand_system import render_gate, schema
from qualify_creative.brand_system.library import HERE as BRAND_SYSTEM_DIR
from qualify_creative.brand_system.library import load_library
from qualify_creative.render.brand_still import (
    BrandStillJobFailed,
    BrandStillRefused,
    BrandStillRequest,
    asset_ids,
    build_props,
    compose_brand_still,
    engine_revision,
    owner_notes,
)
from qualify_creative.render.client import RemotionRenderClient
from qualify_creative.render.registry import TemplateRegistry, default_templates_dir

FIXTURES = Path(__file__).parent / "fixtures"
RENDER_DIR = default_templates_dir() / "brand_still"
DOCUMENT = json.loads((FIXTURES / "brand_style_compiled.library_v1.json").read_text("utf-8"))[
    "document"
]
CONTENT = {
    "brand": {"logo": "asset://logo-1"},
    "product": {
        "title": "Pan|artesanal",
        "description": "Masa madre",
        "price": {"amount": "12.000", "code": "COP"},
        "photo": "asset://photo-1",
    },
    "ticker": ["Abierto hoy"],
}


def _request(**over: Any) -> BrandStillRequest:
    base: dict[str, Any] = {
        "tenant_id": "t1",
        "draft_id": "d1",
        "style_version_id": "v1",
        "recipe": "product_hero",
        "document": DOCUMENT,
        "content": CONTENT,
    }
    return BrandStillRequest(**{**base, **over})


# ------------------------------------------------------------------ copies and manifest
def test_the_render_validates_with_the_exported_schema() -> None:
    copy = (RENDER_DIR / "style_ported_v0.schema.json").read_text("utf-8")
    assert copy == schema.render_schema("style_ported_v0.schema.json")


def test_the_render_draws_from_the_same_font_list_and_gate_minimum() -> None:
    manifest = TemplateRegistry.from_dir().get("brand_still", 1)
    block = manifest.brand_still or {}
    fonts = block["fonts"]
    assert (RENDER_DIR / fonts).read_bytes() == (BRAND_SYSTEM_DIR / fonts).read_bytes()
    assert block["min_text_scale"] == load_library().min_text_scale
    bundle = json.loads((RENDER_DIR / block["fonts_bundle"]).read_text("utf-8"))
    listed = json.loads((BRAND_SYSTEM_DIR / fonts).read_text("utf-8"))["families"]
    for family, weights in bundle["files"].items():
        assert family in listed, family
        assert {int(w) for w in weights} <= set(listed[family]["weights"]), family


def test_brand_still_is_never_picked_for_a_post() -> None:
    registry = TemplateRegistry.from_dir()
    manifest = registry.get("brand_still", 1)
    assert manifest.serves_angles == ("brand_style",)
    assert {o.format for o in manifest.outputs.values()} == {"4:5", "1:1", "9:16"}
    assert engine_revision() >= 1


# ------------------------------------------------------------------ keys
def test_job_id_moves_with_every_pixel_input() -> None:
    base = _request().job_id()
    assert base == _request().job_id()
    changed = {
        "style": _request(style_version_id="v2"),
        "recipe": _request(recipe="story"),
        "content": _request(content={**CONTENT, "ticker": ["Otro"]}),
        "document": _request(document={**DOCUMENT, "name": "Otro"}),
        "engine": _request(engine_rev=engine_revision() + 1),
        "attempt": _request(attempt=1),
    }
    ids = {name: r.job_id() for name, r in changed.items()}
    assert base not in ids.values()
    assert len(set(ids.values())) == len(ids)
    assert _request(recipe="story").port == "story"
    assert _request().object_key().startswith("t/t1/generated/d1/brand_still/v1/")


def test_an_unknown_recipe_has_no_port() -> None:
    with pytest.raises(ValueError):
        _ = _request(recipe="payments").port


def test_assets_are_collected_once_and_rewritten() -> None:
    doc = {
        **DOCUMENT,
        "background": {
            "base": "radial",
            "layers": [{"kind": "pattern_image", "image": "asset://logo-1"}],
        },
    }
    assert asset_ids(doc, CONTENT) == ["logo-1", "photo-1"]
    props = build_props(_request(document=doc), {"logo-1": "asset://aa", "photo-1": "asset://bb"})
    assert props["system"]["background"]["layers"][0]["image"] == "asset://aa"
    assert props["content"]["product"]["photo"] == "asset://bb"
    assert props["meta"] == {"templateId": "brand_still", "version": 1, "port": "feed"}
    assert DOCUMENT["background"] != doc["background"]  # the inputs are not mutated


# ------------------------------------------------------------------ against a fake service
class _Response:
    def __init__(self, status: int, body: Any = None, content: bytes = b"", headers: Any = None):
        self.status_code = status
        self._body = body
        self.content = content if content else json.dumps(body).encode()
        self.headers = headers or {"content-type": "application/json"}
        self.text = self.content.decode(errors="replace")

    def json(self) -> Any:
        return self._body


class FakeService:
    def __init__(
        self,
        *,
        report: dict[str, Any] | None = None,
        fail: str | None = None,
        refuse_submit: bool = False,
    ) -> None:
        self.refuse_submit = refuse_submit
        self.report = report
        self.fail = fail
        self.uploads: list[tuple[str, bytes]] = []
        self.jobs: dict[str, dict[str, Any]] = {}
        self.posts: list[dict[str, Any]] = []

    def __call__(self, **_: Any) -> FakeService:
        return self

    def __enter__(self) -> FakeService:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def post(self, path: str, json: Any = None, files: Any = None) -> _Response:
        if path == "/assets":
            name, data, ctype = files["file"]
            self.uploads.append((name, data))
            asset_id = f"{len(self.uploads):064x}"
            return _Response(201, {"assetId": asset_id, "url": "", "mimeType": ctype, "bytes": 1})
        assert path == "/render"
        self.posts.append(json)
        if self.refuse_submit:
            return _Response(
                422,
                {
                    "error": "invalid_parameters",
                    "message": "system.colors.ink: bad",
                    "problems": ["system.colors.ink: bad"],
                },
            )
        (port,) = json["outputs"]
        self.jobs[json["jobId"]] = {
            "jobId": json["jobId"],
            "templateId": json["templateId"],
            "version": json["version"],
            "status": "pending",
            "outputs": {port: {"kind": "still", "status": "pending", "progress": 0}},
            "warnings": [],
        }
        return _Response(202, self.jobs[json["jobId"]])

    def get(self, path: str) -> _Response:
        job = self.jobs[path.split("/")[2]]
        if "/outputs/" in path:
            return _Response(200, None, b"\x89PNG-still", {"content-type": "image/png"})
        out = next(iter(job["outputs"].values()))
        if self.fail:
            out.update(status="failed", failureReason=self.fail, errorMessage=self.fail)
            job["status"] = "failed"
        else:
            out.update(
                status="completed",
                progress=1,
                mimeType="image/png",
                bytes=10,
                width=1080,
                height=1350,
            )
            if self.report is not None:
                out["report"] = self.report
            job["status"] = "completed"
        return _Response(200, job)


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 1.0
        return self.t


def _client(service: FakeService) -> RemotionRenderClient:
    return RemotionRenderClient(
        "http://render:3200", http_factory=service, sleep=lambda _s: None, clock=_Clock()
    )


def _read(asset_id: str) -> tuple[bytes, str]:
    return f"bytes-of-{asset_id}".encode(), "image/png"


REPORT = {
    "piece": "product_hero",
    "format": "4:5",
    "price_drawn": True,
    "smallest_text_scale": 0.91,
    "engine_revision": 1,
    "font_source": "bundled",
    "fonts": None,
    "warnings": [],
}


def test_compose_uploads_rewrites_and_hands_back_the_gate_report() -> None:
    service = FakeService(report=REPORT)
    still = compose_brand_still(_client(service), _request(), read_asset=_read)
    assert [name for name, _ in service.uploads] == ["logo-1", "photo-1"]
    props = service.posts[0]["props"]
    assert props["content"]["product"]["photo"] == f"asset://{2:064x}"
    assert service.posts[0]["outputs"] == ["feed"]
    assert still.piece_report == render_gate.PieceReport(
        piece="product_hero", price_drawn=True, smallest_text_scale=0.91, format="4:5"
    )
    sent = {"product_hero": True}
    assert render_gate.check_render([still.piece_report], sent, library_version=None) == []
    assert still.provenance["engine_revision"] == 1
    assert still.provenance["cost_usd"] == "0"


def test_a_character_the_letter_lacks_is_told_to_the_owner_in_spanish() -> None:
    report = {**REPORT, "missing_characters": ["→", "♥"]}
    assert owner_notes(report) == [
        'Tu letra no tiene el signo "→". Cámbialo o quítalo.',
        'Tu letra no tiene el signo "♥". Cámbialo o quítalo.',
    ]
    assert owner_notes(REPORT) == []


def test_the_measured_layout_reaches_the_gate() -> None:
    text = {"item": "headline", "box": [75, 60, 700, 260], "px": 90, "contrast": None}
    layout = {
        "logo": [60, 40, 150, 150],
        "product": None,
        "cutout": None,
        "photo": None,
        "smallest_text_px": 36,
        "texts": [{**text, "on_logo": 0.26, "on_product": 0, "crossed": 0, "cut": 0}],
        "overlaps": [],
        "ornaments": [],
    }
    service = FakeService(report={**REPORT, "layout": layout})
    still = compose_brand_still(_client(service), _request(), read_asset=_read)
    assert render_gate.check_render([still.piece_report], {"product_hero": True}) == [
        "render: product_hero: the headline covers 26.0% of the logo"
    ]


def test_a_dropped_price_is_caught_by_the_gate() -> None:
    service = FakeService(report={**REPORT, "price_drawn": False})
    still = compose_brand_still(_client(service), _request(), read_asset=_read)
    sent = {"product_hero": True}
    assert render_gate.check_render([still.piece_report], sent, library_version=None) == [
        "render: product_hero: the price was not drawn"
    ]


def test_a_job_that_had_failed_is_submitted_again_only_when_asked() -> None:
    """The service answers a repeated job with what it kept of it."""

    class Remembers(FakeService):
        def post(self, path: str, json: Any = None, files: Any = None) -> _Response:
            if path == "/render" and json["jobId"] in self.jobs:
                self.posts.append(json)
                return _Response(200, self.jobs[json["jobId"]])
            return super().post(path, json, files)

    service = Remembers(report=REPORT, fail="render_error")
    for _ in range(2):
        with pytest.raises(BrandStillJobFailed):
            compose_brand_still(_client(service), _request(), read_asset=_read)
    assert len(service.jobs) == 1
    service.fail = None
    done = compose_brand_still(_client(service), _request(), read_asset=_read, renew_failed=True)
    assert done.job_id == _request(attempt=1).job_id() and done.provenance["attempt"] == 1
    again = compose_brand_still(_client(service), _request(), read_asset=_read, renew_failed=True)
    assert again.job_id == done.job_id and len(service.jobs) == 2  # the finished one is taken


def test_a_refusal_and_a_failure_are_typed() -> None:
    with pytest.raises(BrandStillRefused):
        compose_brand_still(
            _client(FakeService(fail="invalid_parameters")), _request(), read_asset=_read
        )
    with pytest.raises(BrandStillJobFailed):
        compose_brand_still(
            _client(FakeService(fail="dependency_failed")), _request(), read_asset=_read
        )
    with pytest.raises(BrandStillJobFailed, match="without a report"):
        compose_brand_still(_client(FakeService(report=None)), _request(), read_asset=_read)


def test_a_422_at_submit_is_a_refusal() -> None:
    with pytest.raises(BrandStillRefused):
        compose_brand_still(_client(FakeService(refuse_submit=True)), _request(), read_asset=_read)
