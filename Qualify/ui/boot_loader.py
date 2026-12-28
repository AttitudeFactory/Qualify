"""What the browser paints before the app's JavaScript arrives (`rx.Config.hydrate_fallback`).

The export writes it into the HTML that answers every dynamic route, so it shows with nothing
else loaded: its CSS travels with it. The spinner rules and colours are the ones
`assets/qualify.css` and Radix already use, repeated here because that sheet is not there yet;
`test_boot_loader.py` keeps the rules equal.
"""

from __future__ import annotations

import reflex as rx

from .primitives import loading_spinner

# No `>`, `&` or quotes: React may escape them inside a prerendered <style>.
SPINNER_CSS = """
.q-spinner { display: block; fill: none; stroke-width: 2; stroke-linecap: round;
  stroke-linejoin: round; }
.q-spinner .q-loader-faint { stroke: var(--q-loader-faint); }
.q-spinner .q-loader-faint circle { fill: var(--q-loader-faint); }
.q-spinner .q-loader-ink { stroke: var(--q-loader-ink); }
.q-spinner .q-loader-ink path { stroke-dasharray: 1; stroke-dashoffset: 1;
  animation: q-trace 2.8s var(--q-ease) infinite; }
.q-spinner .q-loader-ink circle { fill: var(--q-loader-ink); transform-box: fill-box;
  transform-origin: center; animation: q-pulse 0.7s var(--q-spring) infinite alternate; }
.q-spinner .q-loader-ink .q-loader-q path:nth-child(2) { animation-delay: 0.12s; }
.q-spinner .q-loader-ink .q-loader-q path:nth-child(3) { animation-delay: 0.24s; }
.q-spinner .q-loader-ink .q-loader-q path:nth-child(4) { animation-delay: 0.32s; }
.q-spinner .q-loader-ink .q-loader-waves path:nth-child(1) { animation-delay: 0.44s; }
.q-spinner .q-loader-ink .q-loader-waves path:nth-child(2) { animation-delay: 0.56s; }
.q-spinner .q-loader-ink .q-loader-waves path:nth-child(3) { animation-delay: 0.68s; }
@keyframes q-trace { 0% { stroke-dashoffset: 1; } 40%, 72% { stroke-dashoffset: 0; }
  100% { stroke-dashoffset: -1; } }
@keyframes q-pulse { to { scale: 1.12; } }
"""

# Slate 1, teal 11 and teal a5 of each theme. Reflex's own script in <head> has already put
# the saved theme's class on <html>; without JavaScript there is none, and dark is the default.
# The mark waits 150 ms, so a load from the browser's cache does not flash it.
_BOOT_CSS = """
.q-boot { position: fixed; inset: 0; z-index: 1; display: grid; place-items: center;
  background: #111113; --q-ease: cubic-bezier(0.22, 1, 0.36, 1);
  --q-spring: cubic-bezier(0.16, 1.18, 0.3, 1); }
.q-boot .q-spinner { --q-loader-faint: #00ffea3b; --q-loader-ink: #0bd8b6;
  animation: q-boot-in 200ms 150ms both; }
.light .q-boot { background: #fcfcfd; }
.light .q-boot .q-spinner { --q-loader-faint: #00b49047; --q-loader-ink: #008573; }
.q-boot-text { position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%); white-space: nowrap; }
@keyframes q-boot-in { from { opacity: 0; } }
@media (prefers-reduced-motion: reduce) {
  .q-boot .q-spinner, .q-boot .q-loader-ink circle { animation: none; }
  .q-boot .q-loader-ink path { animation: none; stroke-dasharray: none; stroke-dashoffset: 0; }
}
"""


def boot_loader() -> rx.Component:
    """The brand's loader, centred on the page background; «Cargando…» for screen readers."""
    return rx.el.div(
        rx.el.style(SPINNER_CSS + _BOOT_CSS),
        loading_spinner("lg", decorative=True),
        rx.el.span("Cargando…", class_name="q-boot-text"),
        class_name="q-boot",
        role="status",
    )
