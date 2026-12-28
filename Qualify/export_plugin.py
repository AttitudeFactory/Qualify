"""Keep the names of the exported JS files stable between builds of the same code.

`.web/utils/state.js` imports the whole `reflex.json` to read `.version`. The file also holds
build timestamps and a random project hash, and it lands in a shared chunk with lucide's icon
base, so every export renamed almost every chunk and browsers downloaded them all again.

`rxconfig.py` imports this module while the config loads: import nothing else from `Qualify`.
"""

from __future__ import annotations

import logging
import re
from typing import Unpack

from reflex_base import constants
from reflex_base.plugins import Plugin, PreCompileContext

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
    content = content[: groups.end()] + _LUCIDE_GROUP + content[groups.end() :]
    content = content.replace(
        _PLUGINS_ANCHOR, f"qualifyStableReflexJson(),\n    {_PLUGINS_ANCHOR}", 1
    )
    return content.replace(_DEFINE_ANCHOR, f"{_VITE_PLUGIN_DEF}\n{_DEFINE_ANCHOR}", 1)


class StableExportNamesPlugin(Plugin):
    """Register `stabilize_vite_config` through Reflex's plugin hook."""

    def pre_compile(self, **context: Unpack[PreCompileContext]) -> None:
        """Ask the compiler to patch the generated `vite.config.js`."""
        context["add_modify_task"](constants.ReactRouter.VITE_CONFIG_FILE, stabilize_vite_config)
