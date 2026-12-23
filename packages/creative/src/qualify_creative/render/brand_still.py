"""Compose one still with the brand's style (ADR 52 §2.3-§2.6, m-25042547).

The Python half of the `brand_still` template (``packages/render/templates/brand_still``): a
drawable style document (schema ``ported_v0`` — a ported style, or ``compile_to_v0`` of a
``v1`` proposal), the id of one of its recipes and the owner's slot data become ONE render job
for the port of the recipe's format.

- **Assets.** The style and the slot data name the brand's media as ``asset://<id>`` (Galería
  media, product photos, cut-outs, the brand's own font files). The render only knows its own
  content-addressed assets, so every reference is read through ``read_asset`` (the caller wires
  it to ``ObjectGate`` for THIS tenant — the render never sees a storage key or a signed URL),
  uploaded once, and rewritten to the service's ``asset://<sha256>`` before the job.
- **Job id** = ``uuid5`` over the template version, the ``engine_revision`` of the manifest
  (bumped with any change that can move a pixel), the style version id, the recipe, a digest of
  the drawable document and of the slot data, the port and the attempt. Same inputs → same job;
  any edit, or a new engine, → a new job and a new object, never «same key, different pixels».
- **Report.** The service answers per piece ``{piece, price_drawn, smallest_text_scale, …}``:
  ``piece_report`` turns it into the render gate's ``PieceReport``
  (``qualify_creative.brand_system.render_gate``). The caller decides with ``check_render``;
  a price that was in the data and not drawn is never published (rule B5).

Nothing here is wired to live generation (that is m-25192166, behind ``QUALIFY_BRAND_STYLE``).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Any

from qualify_creative.brand_system.render_gate import PieceReport
from qualify_creative.render.client import JobStatus, RemotionRenderClient, RenderServiceError
from qualify_creative.render.layer_compose import _MAX_RENEWALS, _failed_before

TEMPLATE_ID = "brand_still"
TEMPLATE_VERSION = 1
MODEL_ID = "remotion_selfhost"
ASSET_PREFIX = "asset://"
#: Recipe format → the template's output port.
PORT_FOR_FORMAT: dict[str, str] = {"4:5": "feed", "1:1": "square", "9:16": "story"}

#: Fixed namespace of the brand_still job ids (never change it: ids would stop matching).
_JOB_NAMESPACE = uuid.UUID("0b7d3f52-8c1e-4a96-b2d4-5e7f9a1c3d68")

#: ``read_asset(asset_id) -> (bytes, content_type)`` for an asset of THIS brand.
AssetReader = Callable[[str], tuple[bytes, str]]


@cache
def engine_revision() -> int:
    """The compositor revision of the published `brand_still` manifest."""
    from qualify_creative.render.registry import TemplateRegistry

    block = TemplateRegistry.from_dir().get(TEMPLATE_ID, TEMPLATE_VERSION).brand_still or {}
    rev = block.get("engine_revision")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 1:
        raise ValueError("brand_still manifest has no engine_revision")
    return rev


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def asset_ids(*nodes: Any) -> list[str]:
    """Every ``asset://<id>`` in the nodes, in first-seen order, deduplicated."""
    seen: dict[str, None] = {}

    def walk(node: Any) -> None:
        if isinstance(node, str):
            if node.startswith(ASSET_PREFIX):
                seen.setdefault(node.removeprefix(ASSET_PREFIX), None)
        elif isinstance(node, Mapping):
            for value in node.values():
                walk(value)
        elif isinstance(node, list | tuple):
            for value in node:
                walk(value)

    for n in nodes:
        walk(n)
    return list(seen)


def rewrite_assets(node: Any, mapping: Mapping[str, str]) -> Any:
    """A deep copy with every ``asset://<id>`` replaced by ``mapping[id]`` (a render ref)."""
    if isinstance(node, str):
        if node.startswith(ASSET_PREFIX):
            return mapping[node.removeprefix(ASSET_PREFIX)]
        return node
    if isinstance(node, Mapping):
        return {k: rewrite_assets(v, mapping) for k, v in node.items()}
    if isinstance(node, list | tuple):
        return [rewrite_assets(v, mapping) for v in node]
    return node


@dataclass(frozen=True)
class BrandStillRequest:
    """One piece: the drawable document of ONE style version, one recipe, the slot data.

    ``document`` is what ``brand_still`` draws (``ported_v0``; a ``v1`` version is compiled with
    its pinned library first). ``content`` is the owner's data by slot (``product.title``,
    ``product.price`` = ``{"amount": <catalog price formatted whole>, "code": <currency>}``,
    ``product.price_ref`` only when the business has a second price loaded, as written…)."""

    tenant_id: str
    draft_id: str
    style_version_id: str
    recipe: str
    document: Mapping[str, Any]
    content: Mapping[str, Any]
    #: which try (0, 1, 2): a transient failure is retried as a new job
    attempt: int = 0
    engine_rev: int | None = None

    @property
    def format(self) -> str:
        recipe = (self.document.get("recipes") or {}).get(self.recipe)
        if not isinstance(recipe, Mapping):
            raise ValueError(f"recipe {self.recipe!r} is not in the style")
        return str(recipe.get("format") or "")

    @property
    def port(self) -> str:
        try:
            return PORT_FOR_FORMAT[self.format]
        except KeyError:
            raise ValueError(f"the recipe has no known format ({self.format!r})") from None

    def job_id(self) -> str:
        name = "|".join(
            [
                f"{TEMPLATE_ID}@{TEMPLATE_VERSION}",
                f"engine{self.engine_rev or engine_revision()}",
                self.style_version_id,
                self.recipe,
                _digest(self.document),
                _digest(self.content),
                self.port,
                *([f"attempt{self.attempt}"] if self.attempt else []),
            ]
        )
        return str(uuid.uuid5(_JOB_NAMESPACE, name))

    def object_key(self) -> str:
        return (
            f"t/{self.tenant_id}/generated/{self.draft_id}/brand_still/{self.style_version_id}/"
            f"{self.job_id()}/{self.recipe}.jpg"
        )


class BrandStillRefused(RenderServiceError):
    """The service answered ``invalid_parameters``: the style or the data do not match the
    contract (never retried — the same props refuse the same way)."""


class BrandStillJobFailed(RenderServiceError):
    """The job ran and failed (``render_error``, ``timeout``, ``dependency_failed``…)."""


@dataclass(frozen=True)
class ComposedBrandStill:
    job_id: str
    object_key: str
    png: bytes
    width: int | None
    height: int | None
    report: Mapping[str, Any]
    piece_report: PieceReport
    warnings: tuple[str, ...] = ()
    provenance: Mapping[str, Any] = field(default_factory=dict)


def build_props(
    request: BrandStillRequest, mapping: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """The props of ``brand_still`` with the brand's asset ids rewritten to render refs."""
    mapping = mapping or {}
    return {
        "meta": {"templateId": TEMPLATE_ID, "version": TEMPLATE_VERSION, "port": request.port},
        "system": rewrite_assets(dict(request.document), mapping),
        "recipe": request.recipe,
        "content": rewrite_assets(dict(request.content), mapping),
    }


def piece_report(report: Mapping[str, Any]) -> PieceReport:
    """The service's report → the render gate's ``PieceReport`` (missing fields fail)."""
    return PieceReport(
        piece=str(report["piece"]),
        price_drawn=bool(report["price_drawn"]),
        smallest_text_scale=float(report["smallest_text_scale"]),
        format=report.get("format"),
        layout=report.get("layout"),
    )


def owner_notes(report: Mapping[str, Any]) -> list[str]:
    """What the owner can fix in their own words, for the screen that shows the piece."""
    return [
        f'Tu letra no tiene el signo "{char}". Cámbialo o quítalo.'
        for char in report.get("missing_characters") or []
        if char != "·"  # the program's, for a line break of theirs: another font draws it
    ]


def upload_assets(
    client: RemotionRenderClient, request: BrandStillRequest, read_asset: AssetReader
) -> dict[str, str]:
    """Each brand asset the piece names, uploaded once → its render ``asset://<sha256>``."""
    mapping: dict[str, str] = {}
    for asset_id in asset_ids(request.document, request.content):
        data, content_type = read_asset(asset_id)
        mapping[asset_id] = client.upload_asset(
            data, filename=asset_id, content_type=content_type
        ).ref
    return mapping


def compose_brand_still(
    client: RemotionRenderClient,
    request: BrandStillRequest,
    *,
    read_asset: AssetReader,
    timeout_seconds: float = 180.0,
    renew_failed: bool = False,
) -> ComposedBrandStill:
    """Upload the assets, submit the one-port job, wait, download the PNG and hand back the
    still with its report. Nothing is stored here: the caller writes the still only after the
    gate passed, so a failed or rejected piece never replaces what the owner already had.

    ``renew_failed``: as in ``layer_compose.compose_layer``, for a caller that keeps no attempt
    count: an earlier failed job of this still is submitted again under the next attempt."""
    mapping = upload_assets(client, request, read_asset)
    last_attempt = request.attempt + (_MAX_RENEWALS if renew_failed else 0)
    while True:
        job_id = request.job_id()
        try:
            job = client.render(
                job_id=job_id,
                template_id=TEMPLATE_ID,
                version=TEMPLATE_VERSION,
                props=build_props(request, mapping),
                outputs=[request.port],
            )
        except RenderServiceError as exc:
            # the service's 422 at submit (style vs schema, recipe vs port, a non-asset reference)
            if exc.status == 422 or exc.code == "invalid_parameters":
                raise BrandStillRefused(exc.code, exc.status, exc.message) from exc
            raise
        if request.attempt >= last_attempt or not _failed_before(job, request.port):
            break
        request = replace(request, attempt=request.attempt + 1)
    if not job.status.terminal:
        job = client.wait(job_id, timeout_seconds=timeout_seconds)
    state = job.outputs.get(request.port)
    if state is None or state.status is not JobStatus.COMPLETED:
        code = (state.failure_reason if state else None) or job.status.value
        message = (state.error_message if state else None) or f"brand_still job {job_id} failed"
        if code == "invalid_parameters":
            raise BrandStillRefused(code, 422, message)
        raise BrandStillJobFailed(code, 500, message)
    report = dict(state.report or {})
    try:
        gate_report = piece_report(report)
    except (KeyError, TypeError, ValueError) as exc:
        raise BrandStillJobFailed(
            "internal_error", 500, f"brand_still job {job_id} completed without a report"
        ) from exc
    png, _mime = client.download(job_id, request.port)
    return ComposedBrandStill(
        job_id=job_id,
        object_key=request.object_key(),
        png=png,
        width=state.width,
        height=state.height,
        report=report,
        piece_report=gate_report,
        warnings=tuple(job.warnings),
        provenance={
            "provider": "remotion",
            "model_id": MODEL_ID,
            "template": f"{TEMPLATE_ID}@{TEMPLATE_VERSION}",
            "engine_revision": report.get(
                "engine_revision", request.engine_rev or engine_revision()
            ),
            "style_version_id": request.style_version_id,
            "recipe": request.recipe,
            "job_id": job_id,
            "attempt": request.attempt,
            "cost_usd": "0",
        },
    )
