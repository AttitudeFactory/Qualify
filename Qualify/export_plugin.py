"""Make the exported frontend fast to load: stable file names, few files, an early loader.

**Stable names** between builds of the same code.

`.web/utils/state.js` imports the whole `reflex.json` to read `.version`. The file also holds
build timestamps and a random project hash, and it lands in a shared chunk with lucide's icon
base, so every export renamed almost every chunk and browsers downloaded them all again.

**Few files** (m-25421989): the icons the app names in its code travel in one chunk.

**An early loader** (m-25421989): `FastFallbackPlugin` patches the HTML that answers every
dynamic route (`/drafts/<id>`), so its loader shows before the stylesheet and the screen's
files download next to the app's.

`rxconfig.py` imports this module while the config loads: import nothing else from `Qualify`.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Unpack

from reflex_base import constants
from reflex_base.plugins import Plugin, PreCompileContext
from reflex_base.plugins.base import PostBuildContext

logger = logging.getLogger(__name__)

PLUGIN_NAME = "qualify-stable-reflex-json"

_DEFINE_ANCHOR = "export default defineConfig"
_PLUGINS_ANCHOR = "alwaysUseReactDomServerNode(),"
_GROUPS_ANCHOR = re.compile(r"codeSplitting:\s*\{\s*groups:\s*\[")

# Build only, and only the bundled copy: in dev Reflex reads the whole file from disk.
_VITE_PLUGIN_DEF = """function qualifyStableReflexJson() {
  return {
    name: "qualify-stable-reflex-json",
    apply: "build",
    enforce: "pre",
    transform(code, id) {
      const path = id.split("?")[0];
      if (!path.endsWith("/reflex.json") || path.includes("/node_modules/")) return;
      return { code: JSON.stringify({ version: JSON.parse(code).version }), map: null };
    },
  };
}
"""

# Lucide's icon base (and the React core it imports) in its own chunk, so ~1,800 icons do not
# import one that changes with the app. If lucide renames these files, the group matches nothing.
_LUCIDE_GROUP = r"""
            {
              test: /node_modules\/lucide-react\/dist\/esm\/(createLucideIcon|Icon|defaultAttributes|context|shared)/,
              name: "lucide-core",
              priority: 10,
            },"""  # noqa: E501 (one JS regex literal)

# The icons two screens or more use, in one chunk instead of a request each (a piece's screen
# asked for 127). Lucide's dynamic import already makes every icon an entry, so the count of 3 is
# that one plus two screens: the ~1,600 nobody names stay out. An icon only one screen uses stays
# out too: a change of this chunk renames every screen's own.
_ICONS_GROUP = r"""
            {
              test: /node_modules[\\/]lucide-react[\\/]dist[\\/]esm[\\/]icons[\\/]/,
              name: "lucide-icons",
              priority: 5,
              minShareCount: 3,
            },"""


def stabilize_vite_config(content: str) -> str:
    """Patch `vite.config.js`; all or nothing.

    A missing anchor only warns: losing the optimisation must not stop a deploy, and
    `test_export_plugin.py` catches the template drift in CI.
    """
    if PLUGIN_NAME in content:
        return content
    groups = _GROUPS_ANCHOR.search(content)
    missing = [a for a in (_DEFINE_ANCHOR, _PLUGINS_ANCHOR) if a not in content]
    if groups is None:
        missing.append("codeSplitting: { groups: [")
    if missing:
        logger.warning(
            "%s: vite.config.js left unchanged, anchor not found: %s",
            PLUGIN_NAME,
            ", ".join(repr(a) for a in missing),
        )
        return content
    content = content[: groups.end()] + _LUCIDE_GROUP + _ICONS_GROUP + content[groups.end() :]
    content = content.replace(
        _PLUGINS_ANCHOR, f"qualifyStableReflexJson(),\n    {_PLUGINS_ANCHOR}", 1
    )
    return content.replace(_DEFINE_ANCHOR, f"{_VITE_PLUGIN_DEF}\n{_DEFINE_ANCHOR}", 1)


class StableExportNamesPlugin(Plugin):
    """Register `stabilize_vite_config` through Reflex's plugin hook."""

    def pre_compile(self, **context: Unpack[PreCompileContext]) -> None:
        """Ask the compiler to patch the generated `vite.config.js`."""
        context["add_modify_task"](constants.ReactRouter.VITE_CONFIG_FILE, stabilize_vite_config)


_FALLBACK_FILE = constants.ReactRouter.SPA_FALLBACK
_STYLESHEET = re.compile(r'<link href="([^"]+\.css)" rel="stylesheet" type="text/css"/>')
_HREFS = re.compile(r'href="([^"]+)"')

# The app's sheet no longer holds the first paint. The app itself stays hidden until it
# arrives (`assets/qualify.css` shows the root again), so nobody sees it without styles; only
# `.q-boot`, which carries its own, shows meanwhile. `error` also fires when only the web font
# it imports fails, so it applies the sheet too; if the sheet itself failed, the app shows bare.
# A sheet that never answers hides it 10 s at most.
_LATE_STYLESHEET = (
    '<style id="q-boot-css">.radix-themes[data-is-root-theme="true"]{visibility:hidden;'
    "animation:q-boot-late 0s 10s forwards}@keyframes q-boot-late{to{visibility:visible}}"
    ".q-boot{visibility:visible}</style>"
    '<link href="%s" rel="stylesheet" type="text/css" media="print"'
    " onload=\"this.media='all'\""
    " onerror=\"this.media='all';document.getElementById('q-boot-css').remove()\"/>"
)

# Starts the screen's files at once, instead of after the app's have run. It goes after
# Reflex's own inline scripts: React matches those by position when it hydrates.
_PRELOAD_SCRIPT = (
    "<script>for(const [path,files] of %s)if(new RegExp(path).test(location.pathname)){"
    "for(const href of files)document.head.append(Object.assign("
    'document.createElement("link"),{rel:"modulepreload",href}));break}</script>'
)


def _dynamic_route_files(manifest: dict[str, Any], loaded: set[str]) -> list[tuple[str, list[str]]]:
    """Path regex and files, minus the `loaded` ones, of every route with a parameter."""
    found = []
    for route in manifest["routes"].values():
        segments = (route.get("path") or "").split("/")
        if not any(segment.startswith(":") for segment in segments):
            continue
        path = "/".join("[^/]+" if s.startswith(":") else re.escape(s) for s in segments)
        files = [f for f in (*route["imports"], route["module"]) if f not in loaded]
        found.append((f"^/{path}/?$", files))
    return found


def speed_up_fallback(html: str, manifest: dict[str, Any]) -> str:
    """Patch the HTML of the dynamic routes; unchanged, with a warning, if it is not as expected."""
    stylesheet = _STYLESHEET.findall(html)
    if len(stylesheet) != 1 or 'class="q-boot"' not in html:
        logger.warning("%s left unchanged: stylesheet or loader not found", _FALLBACK_FILE)
        return html
    routes = _dynamic_route_files(manifest, set(_HREFS.findall(html)))
    preload = _PRELOAD_SCRIPT % json.dumps(routes, separators=(",", ":"))
    return _STYLESHEET.sub(lambda _: preload + _LATE_STYLESHEET % stylesheet[0], html)


class FastFallbackPlugin(Plugin):
    """Run `speed_up_fallback` on the export, before Reflex copies it to `404.html`."""

    def post_build(self, **context: Unpack[PostBuildContext]) -> None:
        """Patch the fallback page; a build that changed shape only warns."""
        static_dir: Path = context["static_dir"]
        try:
            page = static_dir / _FALLBACK_FILE
            html = page.read_text(encoding="utf-8")
            (script,) = (static_dir / "assets").glob("manifest-*.js")
            source = script.read_text(encoding="utf-8")
            manifest, _ = json.JSONDecoder().raw_decode(source, source.index("{"))
            patched = speed_up_fallback(html, manifest)
        except (OSError, ValueError, KeyError) as error:
            logger.warning("%s left unchanged: %r", _FALLBACK_FILE, error)
            return
        page.write_text(patched, encoding="utf-8", newline="")
