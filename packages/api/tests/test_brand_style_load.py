"""Offline tests of the hand-loaded style command (m-25042546, ADR 52 §2.9): the folder, the
dry run, the render control against a fake service, and the contrast exemption keyed on the
origin the server sets. Invented data only."""

from __future__ import annotations

import io
import json
import shlex
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote
from uuid import uuid4

import pytest
from PIL import Image
from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.brand_system.validator import BrandContext
from qualify_creative.render.brand_still import asset_ids
from qualify_creative.render.client import JobStatus, RenderServiceError

from qualify_api.creative import brand_style, brand_style_load

_SAMPLE = Path(__file__).parents[2] / "creative/tests/fixtures/brand_style_compiled.library_v1.json"
CONTEXT = BrandContext(
    business_name="Panadería Inventada",
    product_names=[],
    places=[],
    has_second_price=False,
)


class FakeRender:
    """What `compose_brand_still` asks of the render client."""

    def __init__(self, *, fail_on: str | None = None) -> None:
        self.jobs: list[dict] = []
        self.uploads: list[bytes] = []
        self.fail_on = fail_on

    def upload_asset(self, data: bytes, *, filename: str, content_type: str) -> SimpleNamespace:
        self.uploads.append(data)
        return SimpleNamespace(ref=f"asset://render-{len(self.uploads)}")

    def render(self, *, job_id: str, props: dict, outputs: list[str], **_: object):
        recipe = props["recipe"]
        if recipe == self.fail_on:
            raise RenderServiceError("render_error", 500, "boom")
        self.jobs.append(props)
        report = {"piece": recipe, "price_drawn": True, "smallest_text_scale": 1.0}
        state = SimpleNamespace(status=JobStatus.COMPLETED, report=report, width=1, height=1)
        return SimpleNamespace(status=JobStatus.COMPLETED, outputs={outputs[0]: state}, warnings=[])

    def download(self, job_id: str, port: str) -> tuple[bytes, str]:
        return b"png", "image/png"


def png(color: tuple = (200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA" if len(color) == 4 else "RGB", (40, 40), color).save(buffer, format="PNG")
    return buffer.getvalue()


def sample_doc(*, low_contrast: bool = True, image: str | None = None) -> dict:
    doc = json.loads(_SAMPLE.read_text("utf-8"))["document"]
    doc["name"] = f"Estilo {uuid4().hex[:8]}"
    if low_contrast:
        doc["colors"]["ink"] = doc["colors"]["background"]
    if image:
        doc["background"]["layers"] = [{"kind": "pattern_image", "image": f"asset://{image}"}]
    return doc


def make_folder(path: Path, doc: dict, *, images: dict[str, bytes] | None = None) -> Path:
    content = {
        recipe: {
            "brand": {"logo": "asset://logo"},
            "product": {
                "title": "Pan|integral",
                "price": {"amount": "12.000", "code": "COP"},
                "price_ref": "REF 3",
            },
        }
        for recipe in doc["recipes"]
        if recipe != "hours"
    }
    (path / "assets").mkdir(parents=True, exist_ok=True)
    (path / "style.json").write_text(json.dumps(doc), "utf-8")
    (path / "content.json").write_text(json.dumps(content), "utf-8")
    for name, data in {"logo": png((0, 0, 0, 0)), **(images or {})}.items():
        (path / "assets" / f"{name}.png").write_bytes(data)
    return path


def _no_media_service() -> None:
    raise AssertionError("a dry run must not build the media service")


@pytest.fixture(autouse=True)
def storage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invented storage settings: the loader reads them, the bucket itself is always a fake."""
    monkeypatch.delenv("QUALIFY_OBJECT_STORE_DIR", raising=False)
    for name in ("PGSERVICE", "PGHOSTADDR", "PGHOST", "PGPORT", "PGDATABASE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("ENDPOINT_URL", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "BUCKET"):
        monkeypatch.setenv(f"QUALIFY_R2_{name}", "invented")


def _dry_run(
    folder: Path, render: FakeRender, media: Any = _no_media_service
) -> brand_style_load.LoadResult:
    return brand_style_load.load_style(
        tenant_id=uuid4(),
        brand_id=uuid4(),
        folder=folder,
        source="carpeta de prueba",
        loaded_by="pruebas",
        apply=False,
        render_client=render,
        media_service=media,
        announce=lambda _: None,
    )


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("a dry run writes nothing")

    monkeypatch.setattr(brand_style_load, "_brand_facts", lambda *_: ("Negocio", CONTEXT))
    monkeypatch.setattr(brand_style, "save_version", forbidden)
    monkeypatch.setattr(brand_style, "activate", forbidden)


def test_a_dry_run_draws_each_recipe_and_writes_nothing(tmp_path: Path, offline: None) -> None:
    render = FakeRender()
    doc = sample_doc()
    result = _dry_run(make_folder(tmp_path, doc), render)
    assert result.version_id is None
    assert set(result.drawn) == set(doc["recipes"]) - {"hours"}
    assert any(w.startswith("contrast:") for w in result.warnings)
    # the second currency stays in the folder and never reaches the render
    assert render.jobs and all("price_ref" not in j["content"]["product"] for j in render.jobs)


def test_an_image_with_transparency_is_not_saved_as_media(tmp_path: Path, offline: None) -> None:
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": png((0, 0, 0, 10))})
    with pytest.raises(brand_style_load.LoadRefused, match="transparency"):
        _dry_run(folder, FakeRender())


def test_the_brand_s_example_travels_as_a_layer_nobody_sees(
    tmp_path: Path, offline: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """How the example of the free design is loaded: the last layer of the background, with
    `opacity: 0`. The first medium of the style is the example (`free_order._files`)."""
    monkeypatch.setattr(brand_style_load, "_new_images", lambda *_: 1)
    without, seen = FakeRender(), sample_doc()
    before = _dry_run(make_folder(tmp_path / "a", seen), without)
    doc = json.loads(json.dumps(seen))
    layer = {"kind": "pattern_image", "image": "asset://ejemplo", "opacity": 0}
    doc["background"]["layers"].append(layer)
    render = FakeRender()
    after = _dry_run(make_folder(tmp_path / "b", doc, images={"ejemplo": png()}), render, object)

    assert (after.drawn, after.warnings) == (before.drawn, before.warnings)
    for job, plain in zip(render.jobs, without.jobs, strict=True):
        *layers, last = job["system"]["background"]["layers"]
        assert layers == plain["system"]["background"]["layers"]
        assert last["kind"] == "pattern_image" and last["opacity"] == 0
    assert asset_ids(doc)[0] == "ejemplo"


@pytest.mark.parametrize(
    ("break_it", "message"),
    [
        (lambda f: (f / "assets" / "logo.png").unlink(), "missing in assets"),
        (lambda f: (f / "style.json").write_text("{", "utf-8"), "cannot read"),
        (lambda f: (f / "content.json").write_text("{}", "utf-8"), "no data for the recipe"),
    ],
)
def test_a_broken_folder_is_refused(
    tmp_path: Path, offline: None, break_it: object, message: str
) -> None:
    folder = make_folder(tmp_path, sample_doc())
    break_it(folder)  # type: ignore[operator]
    with pytest.raises(brand_style_load.LoadRefused, match=message):
        _dry_run(folder, FakeRender())


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["typography"]["body"].update(family="Comic Sans"),
        lambda d: d["typography"]["body"].update(src="asset://logo"),
    ],
)
def test_a_font_outside_the_closed_list_is_refused(
    tmp_path: Path, offline: None, change: object
) -> None:
    doc = sample_doc()
    change(doc)  # type: ignore[operator]
    with pytest.raises(brand_style.StyleRefused, match="font:"):
        _dry_run(make_folder(tmp_path, doc), FakeRender())


def test_only_a_ported_origin_is_exempt_from_contrast() -> None:
    doc = sample_doc()
    # what a document says about itself changes nothing
    doc["provenance"]["source"] = "transcribed"
    pieces = list(doc["recipes"])
    version = brand_style.NewStyleVersion(
        origin="ported",
        schema_version="ported_v0",
        doc=doc,
        brand=CONTEXT,
        render=brand_style.RenderGate(
            doc_sha256=brand_style.doc_sha256(doc),
            library_version=None,
            reports=[PieceReport(piece=p, price_drawn=True, smallest_text_scale=1) for p in pieces],
            priced=dict.fromkeys(pieces, True),
        ),
        pipeline_version="test",
    )
    assert brand_style.check_version(version)
    for origin in ("ai_proposal", "adjustment"):
        with pytest.raises(brand_style.StyleRefused, match="contrast:"):
            brand_style.check_version(
                brand_style.NewStyleVersion(**{**version.__dict__, "origin": origin})
            )


def test_the_render_draws_the_image_the_gallery_would_store(
    tmp_path: Path, offline: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(brand_style_load, "_new_images", lambda *_: 1)
    render = FakeRender()
    original = png()
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": original})
    brand_style_load.load_style(
        tenant_id=uuid4(),
        brand_id=uuid4(),
        folder=folder,
        source="s",
        loaded_by="p",
        apply=False,
        render_client=render,
        media_service=object,
        announce=lambda _: None,
    )
    drawn = [Image.open(io.BytesIO(data)) for data in render.uploads]
    assert any(i.format == "JPEG" and i.width == 1080 for i in drawn)
    assert original not in render.uploads


@pytest.mark.parametrize(
    ("apply", "confirm", "message"),
    [
        (True, None, "needs --confirm-target"),
        (True, "other/db/bucket", "needs --confirm-target"),
        (True, "localhost/db_test/qualify-artifacts", "production bucket"),
    ],
)
def test_apply_needs_the_right_target(
    tmp_path: Path,
    offline: None,
    monkeypatch: pytest.MonkeyPatch,
    apply: bool,
    confirm: str | None,
    message: str,
) -> None:
    monkeypatch.setenv("QUALIFY_APP_DSN", "postgresql+psycopg://u:secreto@localhost:5432/db_test")
    monkeypatch.setenv("QUALIFY_R2_BUCKET", "qualify-artifacts")
    render, lines = FakeRender(), []
    with pytest.raises(brand_style_load.LoadRefused, match=message):
        brand_style_load.load_style(
            tenant_id=uuid4(),
            brand_id=uuid4(),
            folder=make_folder(tmp_path, sample_doc()),
            source="s",
            loaded_by="p",
            apply=apply,
            confirm_target=confirm,
            render_client=render,
            media_service=_no_media_service,
            announce=lines.append,
        )
    shown = "\n".join(lines)
    assert "localhost:5432/db_test" in shown and "qualify-artifacts" in shown
    assert "style.json sha256: " in shown and "secreto" not in shown
    assert render.jobs == []


@pytest.mark.parametrize(
    ("host", "env", "local"),
    [
        ("localhost", "production", True),
        ("127.0.0.1", "", True),
        ("postgres", "", True),
        ("postgres", "production", False),
    ],
)
def test_what_counts_as_a_local_database(host: str, env: str, local: bool) -> None:
    target = brand_style_load.Target(host, 5432, "qualify", "b", env)
    assert target.local_database is local


def test_missing_storage_settings_fail_the_dry_run_in_one_sentence(
    tmp_path: Path, offline: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QUALIFY_R2_BUCKET")
    with pytest.raises(brand_style_load.LoadRefused, match="QUALIFY_R2_"):
        _dry_run(make_folder(tmp_path, sample_doc()), FakeRender())


@pytest.mark.parametrize(
    "key", ["host", "hostaddr", "port", "dbname", "service", "conninfo", "user", "x%3D1%20host"]
)
def test_a_dsn_that_overrides_the_target_is_refused(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv(
        "QUALIFY_APP_DSN", f"postgresql+psycopg://u:p@localhost:5432/db_test?{key}=1"
    )
    with pytest.raises(brand_style_load.LoadRefused, match=f"sets {unquote(key)} after"):
        brand_style_load.read_target()


def test_query_keys_that_cannot_move_the_connection_are_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query = "application_name=x&connect_timeout=5&sslmode=disable"
    monkeypatch.setenv(
        "QUALIFY_APP_DSN", f"postgresql+psycopg://u:p@localhost:5432/db_test?{query}"
    )
    assert brand_style_load.read_target().db_host == "localhost"


@pytest.mark.parametrize(
    "address",
    [
        "u:pa@ss-s3cr3t@localhost:5432/db_test",  # the password ends up in the host
        "u:pa@ss/s3cr3t@localhost:5432/db_test",  # in the database
        "u:pa@ss?s3cr3t=1@localhost:5432/db_test",  # in a query key
        "u:pa@ss:s3cr3t@localhost:5432/db_test",  # make_url quotes it in its error
        "u:p@localhost:s3cr3t/db_test",
    ],
)
def test_an_address_that_cannot_be_read_says_nothing_of_it(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    monkeypatch.setenv("QUALIFY_APP_DSN", f"postgresql+psycopg://{address}")
    with pytest.raises(brand_style_load.LoadRefused, match="cannot be read") as refused:
        brand_style_load.read_target()
    assert "s3cr3t" not in str(refused.value) and "localhost" not in str(refused.value)
    assert refused.value.__context__ is None  # no traceback can show the driver's error


def test_the_production_address_is_read_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUALIFY_APP_DSN", "postgresql+psycopg://u:p@postgres:5432/qualify")
    monkeypatch.setenv("QUALIFY_DEPLOY_ENV", "production")
    monkeypatch.setenv("QUALIFY_R2_BUCKET", "un-balde")
    assert brand_style_load.read_target().confirmation == "postgres/qualify/un-balde"


@pytest.mark.parametrize(
    ("address", "name", "value"),
    [
        ("localhost:5432/db_test", "PGSERVICE", "prod"),
        ("localhost:5432/db_test", "PGSERVICE", ""),
        ("localhost:5432/db_test", "PGHOSTADDR", "203.0.113.9"),
        ("localhost:5432/db_test", "PGHOSTADDR", "127.0.0.1"),
        ("/db_test", "PGHOST", "db.example"),
        ("localhost/db_test", "PGPORT", "6543"),
        ("localhost:0/db_test", "PGPORT", "6543"),  # the driver drops a port 0
        ("localhost:5432", "PGDATABASE", "otra"),
        ("localhost:5432/", "PGDATABASE", "otra"),
    ],
)
def test_a_libpq_variable_that_moves_the_connection_is_refused(
    monkeypatch: pytest.MonkeyPatch, address: str, name: str, value: str
) -> None:
    monkeypatch.setenv("QUALIFY_APP_DSN", f"postgresql+psycopg://u:p@{address}")
    monkeypatch.setenv(name, value)
    with pytest.raises(brand_style_load.LoadRefused, match=f"environment sets {name},"):
        brand_style_load.read_target()


def test_a_libpq_variable_does_not_matter_when_the_address_states_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QUALIFY_APP_DSN", "postgresql+psycopg://u:p@localhost:5432/db_test")
    for name, value in (("PGHOST", "db.example"), ("PGPORT", "6543"), ("PGDATABASE", "otra")):
        monkeypatch.setenv(name, value)
    target = brand_style_load.read_target()
    assert (target.db_host, target.db_port, target.db_name) == ("localhost", 5432, "db_test")


def test_the_dry_run_says_what_would_happen_and_how_to_apply(
    tmp_path: Path, offline: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(brand_style_load, "_brand_facts", lambda *_: ("La Tía's", CONTEXT))
    monkeypatch.setattr(brand_style_load, "_new_images", lambda *_: 2)
    folder = make_folder(tmp_path, sample_doc(image="trama"), images={"trama": png()})
    result = brand_style_load.load_style(
        tenant_id=uuid4(),
        brand_id=uuid4(),
        folder=folder,
        source="s",
        loaded_by="p",
        apply=False,
        render_client=FakeRender(),
        media_service=object,
        announce=lambda _: None,
    )
    shown = brand_style_load._report(result, apply=False)
    assert (
        "Se agregarán 2 imágenes a la Galería de La Tía's; el cliente las verá y no se podrán "
        "borrar del almacenamiento por 90 días"
    ) in shown
    assert "images saved" not in shown
    target = brand_style_load.read_target().confirmation
    words = shlex.split(shown.splitlines()[-1])
    assert words == [
        "--apply",
        "--confirm-target",
        target,
        "--confirm-business",
        "La Tía's/Panadería Inventada",
    ]


@pytest.mark.parametrize("named", [None, "Negocio/Otra marca", "negocio/Panadería Inventada"])
def test_apply_needs_the_business_and_brand_names(
    tmp_path: Path, offline: None, named: str | None
) -> None:
    render = FakeRender()
    with pytest.raises(brand_style_load.LoadRefused, match="needs --confirm-business"):
        brand_style_load.load_style(
            tenant_id=uuid4(),
            brand_id=uuid4(),
            folder=make_folder(tmp_path, sample_doc()),
            source="s",
            loaded_by="p",
            apply=True,
            confirm_target=brand_style_load.read_target().confirmation,
            confirm_business=named,
            render_client=render,
            media_service=_no_media_service,
            announce=lambda _: None,
        )
    assert render.jobs == []
