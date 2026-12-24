"""Static guards on the production Dockerfiles: sentiment model, ffmpeg, layer layout.

Text checks on purpose: importing `qualify_models.sentiment` would drag the `ml` tree into
the default test run (R11(b)).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = (REPO_ROOT / "deploy" / "Dockerfile").read_text()
RENDER_DOCKERFILE = (REPO_ROOT / "packages" / "render" / "Dockerfile").read_text()


def test_baked_sentiment_model_is_the_one_the_code_loads() -> None:
    # The image pre-downloads SENTIMENT_MODEL_ID; the service loads MODEL_ID. If they drift,
    # production silently downloads the other model on the first analysis (or cannot).
    sentiment_py = (
        REPO_ROOT / "packages" / "models" / "src" / "qualify_models" / "sentiment.py"
    ).read_text()
    model_id = re.search(r'^MODEL_ID = "([^"]+)"', sentiment_py, re.M)
    baked = re.search(r"^ARG SENTIMENT_MODEL_ID=(\S+)$", DOCKERFILE, re.M)
    assert model_id and baked
    assert baked.group(1) == model_id.group(1)


def test_image_installs_the_sentiment_runtime_on_every_sync() -> None:
    # `SentimentService` refuses with SentimentModelUnavailable unless torch + transformers
    # are importable; every `uv sync` must carry the group or a later one prunes it.
    syncs = re.findall(r"uv sync --frozen[^\n]*", DOCKERFILE)
    assert len(syncs) == 3
    assert all("--group sentiment" in sync for sync in syncs)


def _stage(name: str) -> str:
    match = re.search(rf"^FROM \S+ AS {name}$(.*?)(?=^FROM |\Z)", DOCKERFILE, re.M | re.S)
    assert match, f"no {name} stage"
    return match.group(1)


def test_app_image_has_ffmpeg_for_clip_normalization() -> None:
    # m-24957792: `FfmpegVideoNormalizer` shells out to ffmpeg/ffprobe from the reflex
    # container (catalog upload); without the binaries every product clip upload failed with
    # «No pudimos abrir este video». CI's image smoke also runs `ffmpeg -version`.
    installs = re.findall(r"apt-get install[^\n]*", _stage("app"))
    assert any(re.search(r"\bffmpeg\b", line) for line in installs)


def _steps(dockerfile: str) -> list[str]:
    joined = re.sub(r"\\\n", " ", re.sub(r"^\s*#.*\n", "", dockerfile, flags=re.M))
    return [line for line in joined.splitlines() if re.match(r"(ADD|COPY|RUN)\b", line)]


def test_app_image_ships_the_venv_and_weights_apart_from_our_code() -> None:
    # m-25381468: a single `COPY /app /app` stored 2.7 GB per release on the server, even for
    # a one-line change. The heavy layers come from the source-free stage, before any source.
    steps = _steps(_stage("app"))
    assert not any(re.search(r"^COPY --from=\S+ .*\s/app/?\s+/app/?$", step) for step in steps)
    assert not any(re.search(r"chown (-R|--recursive)\b.*\s/app\b", step) for step in steps)
    heavy = [
        next(i for i, step in enumerate(steps) if "--from=venv" in step and f"/app/{path} " in step)
        for path in (".venv", ".cache")
    ]
    code = [i for i, step in enumerate(steps) if step.startswith("COPY") and "--from" not in step]
    assert max(heavy) < min(code)
    # The stage they come from must not see our sources, only the manifests. An allow-list:
    # `COPY . .` or `COPY packages/ …` would slip past a list of forbidden names.
    manifest = r"(pyproject\.toml|uv\.lock|packages/[\w-]+/(pyproject\.toml|README\.md))"
    for step in _steps(_stage("venv")):
        if step.startswith("RUN") or "--from=uv" in step.split():
            continue
        sources = step.split()[1:-1]
        assert sources and all(re.fullmatch(manifest, source) for source in sources), step


def test_frontend_layer_leaves_out_what_no_image_copies() -> None:
    # m-25406837: every code change stored npm's downloads and node_modules in the deploy cache.
    [export] = [step for step in _steps(_stage("frontend-build")) if "reflex export" in step]
    assert "--mount=type=cache,target=/root/.npm " in export
    # Same RUN: a later one would not shrink the layer.
    assert export.rstrip().endswith("&& rm -rf .web/node_modules")


def test_render_image_does_not_store_its_files_twice() -> None:
    # m-25381468: `chown -R /app` duplicated 1.45 GB and webpack's cache added 676 MB.
    steps = _steps(RENDER_DOCKERFILE)
    assert not any(re.search(r"chown (-R|--recursive)\b", step) for step in steps)
    # The service runs as `node` but only writes under /data: /app stays root's.
    assert not any(re.search(r"--chown|chown [^&;]*\s/app\b", step) for step in steps)
    bundle = [step for step in steps if "remotion bundle" in step]
    assert len(bundle) == 1 and "--bundle-cache=false" in bundle[0]


def test_reflex_has_room_for_the_clip_ffmpeg() -> None:
    # m-24957792: product clips are normalized inside `reflex`; ~260 MiB measured in prod
    # (2026-11-06) plus ~245 MiB ffmpeg peak does not fit the old 512m cap.
    yaml = pytest.importorskip("yaml")
    compose = (REPO_ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    reflex = yaml.safe_load(compose)["services"]["reflex"]
    assert reflex["mem_limit"] == reflex["memswap_limit"] == "768m"
