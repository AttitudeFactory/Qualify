"""The export patch still applies to the installed Reflex's `vite.config.js` template."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from reflex_base import constants
from reflex_base.compiler.templates import vite_config_template

from .export_plugin import (
    PLUGIN_NAME,
    FastFallbackPlugin,
    StableExportNamesPlugin,
    speed_up_fallback,
    stabilize_vite_config,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_LUCIDE_NAME = 'name: "lucide-core"'
_ICONS_NAME = 'name: "lucide-icons"'

_STYLESHEET = '<link href="/assets/styles-abcdefgh.css" rel="stylesheet" type="text/css"/>'
_FALLBACK = (
    '<!DOCTYPE html><html><head><link rel="modulepreload" href="/assets/react.js"/>'
    f"<script>theme()</script>{_STYLESHEET}</head>"
    '<body><div data-is-root-theme="true" class="radix-themes"><div class="q-boot"></div>'
    "</div></body></html>"
)
_MANIFEST = {
    "routes": {
        "root": {"path": "", "module": "/assets/root.js", "imports": []},
        "list": {"path": "drafts", "module": "/assets/list.js", "imports": []},
        "piece": {
            "path": "drafts/:draft_id",
            "module": "/assets/piece.js",
            "imports": ["/assets/react.js", "/assets/pages.js"],
        },
        "missing": {"path": "*", "module": "/assets/404.js", "imports": []},
    }
}


def _template() -> str:
    return vite_config_template(
        base="/", hmr=True, force_full_reload=False, experimental_hmr=False, sourcemap=False
    )


def test_both_pieces_are_injected_once_into_the_installed_template() -> None:
    patched = stabilize_vite_config(_template())

    assert patched.count(f'name: "{PLUGIN_NAME}"') == 1
    assert patched.count("qualifyStableReflexJson(),\n    alwaysUseReactDomServerNode(),") == 1
    assert patched.count(_LUCIDE_NAME) == 1
    assert patched.count(_ICONS_NAME) == 1
    assert patched.index("function qualifyStableReflexJson") < patched.index(
        "export default defineConfig"
    )
    assert patched.index("groups: [") < patched.index(_LUCIDE_NAME) < patched.index("reflex-env")


def test_only_the_icons_several_screens_use_share_a_chunk() -> None:
    patched = stabilize_vite_config(_template())
    group = patched[patched.index("lucide-react[") : patched.index('name: "reflex-env"')]

    # Without the share count, lucide's ~1,800 icons would all land in the one chunk.
    assert "minShareCount: 3," in group
    assert r"[\\/]icons[\\/]/" in group


def test_patching_twice_changes_nothing() -> None:
    patched = stabilize_vite_config(_template())

    assert stabilize_vite_config(patched) == patched


@pytest.mark.parametrize(
    ("anchor", "named"),
    [
        ("export default defineConfig", "export default defineConfig"),
        ("alwaysUseReactDomServerNode(),", "alwaysUseReactDomServerNode(),"),
        ("groups: [", "codeSplitting: { groups: ["),
    ],
)
def test_a_missing_anchor_leaves_the_config_unchanged_and_warns(
    anchor: str, named: str, caplog: pytest.LogCaptureFixture
) -> None:
    drifted = _template().replace(anchor, "changed upstream")

    with caplog.at_level(logging.WARNING):
        assert stabilize_vite_config(drifted) == drifted

    assert repr(named) in caplog.text


def test_pre_compile_registers_one_task_on_the_vite_config() -> None:
    add_modify_task = Mock()

    StableExportNamesPlugin().pre_compile(add_modify_task=add_modify_task)

    add_modify_task.assert_called_once_with(
        constants.ReactRouter.VITE_CONFIG_FILE, stabilize_vite_config
    )


def test_rxconfig_registers_the_plugin(tmp_path: Path) -> None:
    # A copy in an empty folder and its own process: no `.env` is read or leaked into pytest.
    shutil.copyfile(REPO_ROOT / "rxconfig.py", tmp_path / "rxconfig.py")
    script = "import rxconfig; print([type(p).__name__ for p in rxconfig.config.plugins])"
    result = subprocess.run(  # noqa: S603 (our interpreter, fixed script)
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={
            **{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT")},
            "PYTHONPATH": os.pathsep.join([str(tmp_path), str(REPO_ROOT)]),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "'StableExportNamesPlugin'" in result.stdout
    assert "'FastFallbackPlugin'" in result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not on PATH")
def test_the_injected_transform_keeps_only_the_version() -> None:
    patched = stabilize_vite_config(_template())
    start = patched.index("function qualifyStableReflexJson")
    definition = patched[start : patched.index("export default defineConfig")]
    sample = json.dumps({"version": "0.9.12", "project_hash": 123, "last_reflex_run_datetime": "x"})
    ids = ["/app/.web/reflex.json", "/app/.web/reflex.json?import", "/app/.web/env.json"]
    ids.append("/app/.web/node_modules/pkg/reflex.json")
    script = (
        f"{definition}\n"
        "const plugin = qualifyStableReflexJson();\n"
        f"const results = {json.dumps(ids)}.map("
        f"(id) => plugin.transform({json.dumps(sample)}, id) ?? null);\n"
        "console.log(JSON.stringify(results));\n"
    )
    result = subprocess.run(  # noqa: S603 (fixed script)
        [shutil.which("node"), "-e", script], capture_output=True, text=True, timeout=60
    )

    assert result.returncode == 0, result.stderr
    stripped = {"code": '{"version":"0.9.12"}', "map": None}
    assert json.loads(result.stdout) == [stripped, stripped, None, None]


def test_the_fallback_paints_before_its_stylesheet() -> None:
    patched = speed_up_fallback(_FALLBACK, _MANIFEST)

    assert _STYLESHEET not in patched
    assert patched.count('media="print"') == 1
    # On load and on error: a blocked web font reports the whole sheet as failed.
    assert patched.count("this.media='all';document.getElementById('q-boot-css')?.remove()") == 2
    assert "visibility:hidden" in patched
    assert "q-boot-app 0s 10s forwards" in patched  # never hidden for good
    for mark in re.findall(r"url\((/[^)]+)\)", patched):
        assert (REPO_ROOT / "assets" / mark[1:]).is_file()


def test_the_fallback_preloads_only_what_the_dynamic_screen_adds() -> None:
    patched = speed_up_fallback(_FALLBACK, _MANIFEST)

    assert '[["^/drafts/[^/]+/?$",["/assets/pages.js","/assets/piece.js"]]]' in patched
    # After Reflex's inline scripts: React matches those by position.
    assert patched.index("theme()") < patched.index("modulepreload", patched.index("theme()"))


@pytest.mark.parametrize("piece", [_STYLESHEET, 'class="q-boot"', 'data-is-root-theme="true"'])
def test_an_unexpected_fallback_is_left_unchanged_and_warns(
    piece: str, caplog: pytest.LogCaptureFixture
) -> None:
    drifted = _FALLBACK.replace(piece, "")

    with caplog.at_level(logging.WARNING):
        assert speed_up_fallback(drifted, _MANIFEST) == drifted

    assert "left unchanged" in caplog.text


def test_post_build_patches_the_exported_page(tmp_path: Path) -> None:
    page = tmp_path / constants.ReactRouter.SPA_FALLBACK
    page.write_text(_FALLBACK, encoding="utf-8")
    (tmp_path / "assets").mkdir()
    source = f"window.__reactRouterManifest={json.dumps(_MANIFEST)};"
    (tmp_path / "assets" / "manifest-abcdefgh.js").write_text(source, encoding="utf-8")

    FastFallbackPlugin().post_build(static_dir=tmp_path)

    assert page.read_text(encoding="utf-8") == speed_up_fallback(_FALLBACK, _MANIFEST)


@pytest.mark.parametrize(
    "manifest",
    [
        None,
        "",
        "{broken",
        "{}",
        '{"routes": []}',
        '{"routes": {"piece": null}}',
        '{"routes": {"piece": {"path": "drafts/:draft_id"}}}',
        '{"routes": {"piece": {"path": "drafts/:draft_id", "module": "/a.js", "imports": null}}}',
        '{"routes": {"piece": {"path": 1, "module": "/a.js", "imports": []}}}',
    ],
)
def test_post_build_with_an_unexpected_manifest_only_warns(
    manifest: str | None, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    page = tmp_path / constants.ReactRouter.SPA_FALLBACK
    page.write_text(_FALLBACK, encoding="utf-8")
    if manifest is not None:
        (tmp_path / "assets").mkdir()
        source = f"window.__reactRouterManifest={manifest};"
        (tmp_path / "assets" / "manifest-abcdefgh.js").write_text(source, encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        FastFallbackPlugin().post_build(static_dir=tmp_path)

    assert page.read_text(encoding="utf-8") == _FALLBACK
    assert "left unchanged" in caplog.text
